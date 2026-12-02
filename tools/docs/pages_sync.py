#!/usr/bin/python3
"""Keep every listed repository's GitHub Pages branch in step with its main (2026-12-01).

For each entry of pages-repos.json: a bare clone in ~/.cache/pages-sync/<name>.git is fetched from Forgejo (main and
gh-pages only). When gh-pages was not built from the current main by the current site format (pages_build.py writes
"docs of <sha8> ... (site v<N>)" in its commit subject), the branch is rebuilt with pages_build.py and pushed to Forgejo. forgejo-github-sync mirrors it to
GitHub, which serves the site. A repository already in step costs one fetch. One failing repository does not stop
the others; the exit code is 1 if any failed.

  pages_sync.py [--config pages-repos.json] [--only NAME] [--dry-run]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument('--config', default=os.path.join(HERE, 'pages-repos.json'))
ap.add_argument('--only', default='')
ap.add_argument('--dry-run', action='store_true')
a = ap.parse_args()
cfg = json.load(open(a.config))
CACHE = os.path.expanduser(cfg.get('cache', '~/.cache/pages-sync'))
FORGE, GITHUB = cfg['forge_base'].rstrip('/'), cfg['github_base'].rstrip('/')
os.makedirs(CACHE, exist_ok=True)
with open(os.path.join(HERE, 'pages_build.py'), encoding='utf-8') as fh:
    SITE_MARK = '(site v%s)' % re.search(r'^SITE_VERSION = (\d+)$', fh.read(), re.M).group(1)


def log(line):
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {line}", flush=True)


def git(repo, *args, check=True, timeout=1800):
    r = subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, timeout=timeout,
                       stdin=subprocess.DEVNULL)
    if check and r.returncode:
        raise RuntimeError(f'git {" ".join(args[:2])}: {r.stderr.strip()[-300:]}')
    return r


def title_of(bare, name):
    r = git(bare, 'show', 'refs/remotes/origin/main:README.md', check=False)
    for line in r.stdout.splitlines():
        if line.startswith('# '):
            return line[2:].strip().replace('"', "'")
    return name


def sync(entry):
    name = entry['name']
    bare = os.path.join(CACHE, f'{name}.git')
    url = f'{FORGE}/{name}.git'
    if not os.path.isdir(bare):
        r = subprocess.run(['git', 'clone', '--bare', '--quiet', url, bare], capture_output=True, text=True,
                           timeout=3600, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise RuntimeError(f'clone: {r.stderr.strip()[-300:]}')
    git(bare, 'fetch', '--quiet', '--prune', 'origin', '+refs/heads/main:refs/remotes/origin/main')
    has_pages = git(bare, 'ls-remote', '--exit-code', 'origin', 'refs/heads/gh-pages', check=False).returncode == 0
    if has_pages:
        git(bare, 'fetch', '--quiet', 'origin', '+refs/heads/gh-pages:refs/remotes/origin/gh-pages')
    main = git(bare, 'rev-parse', 'refs/remotes/origin/main').stdout.strip()
    if has_pages:
        subject = git(bare, 'log', '-1', '--format=%s', 'refs/remotes/origin/gh-pages').stdout.strip()
        if f'docs of {main[:8]}' in subject and SITE_MARK in subject:
            log(f'{name}: up to date ({main[:8]} {SITE_MARK})')
            return 'current'
        git(bare, 'update-ref', 'refs/heads/gh-pages', 'refs/remotes/origin/gh-pages')
    else:
        git(bare, 'update-ref', '-d', 'refs/heads/gh-pages', check=False)
    cmd = [sys.executable, '-I', '-B', os.path.join(HERE, 'pages_build.py'), '--repo', bare,
           '--ref', 'refs/remotes/origin/main', '--forge', f'{FORGE}/{name}', '--github', f'{GITHUB}/{name}',
           '--title', entry.get('title') or title_of(bare, name), '--author', cfg['author']]
    if a.dry_run:
        cmd.append('--dry-run')
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError(f'pages_build: {(r.stdout + r.stderr).strip()[-300:]}')
    log(f'{name}: ' + ' | '.join(l for l in r.stdout.splitlines() if l.strip()))
    if a.dry_run:
        return 'would-build'
    git(bare, 'push', '--quiet', 'origin', 'refs/heads/gh-pages:refs/heads/gh-pages')
    log(f'{name}: pushed gh-pages to Forgejo')
    return 'built'


failed = 0
for entry in cfg['repos']:
    if a.only and entry['name'] != a.only:
        continue
    try:
        sync(entry)
    except (RuntimeError, subprocess.TimeoutExpired, OSError) as e:
        failed += 1
        log(f"{entry['name']}: FAILED {e}")
log(f'end failed={failed}')
sys.exit(1 if failed else 0)
