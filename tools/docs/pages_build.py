#!/usr/bin/python3
"""Build a GitHub Pages branch from a repository's docs, reusing the same media files (2026-12-01).

GitHub strips every <video> tag from rendered markdown, wherever its src points, so README and docs clips play
only on Forgejo. GitHub Pages serves the same markdown as HTML, where <video autoplay muted loop> plays. This tool
writes a `gh-pages` commit whose tree holds README.md, LICENSE* and docs/** of <ref>:
  - every Forgejo media link `<forge>/media/blob/<sha>` becomes a relative path to the file with that blob in the
    tree (a blob missing from <ref> is added under docs/media/_by-blob/);
  - every Forgejo `src|raw|media/(branch|commit|tag)/<ref>/<path>` link becomes a relative link when <path> is in the
    site, else a link to the same path on GitHub;
  - each page is wrapped in {% raw %} so Liquid leaves its text alone;
  - `assets/css/style.scss` extends the theme so clips and images size and flow as on Forgejo: never wider than the
    column or table cell (the Primer theme caps images but not videos, which then render at 1280 px);
  - unchanged files reuse their blob objects, so the branch adds only the rewritten pages to the repository.
The commit subject names the source commit and SITE_VERSION; pages_sync.py rebuilds a site when either changes.
Nothing is checked out and the working tree is untouched. The branch is created or advanced locally; pushing it is
a separate, explicit step.

  pages_build.py --repo <dir> --ref origin/main --forge https://git.example/owner/Repo \
      --github https://github.com/owner/Repo --title "Repo" [--branch gh-pages] [--dry-run]
"""
import argparse
import os
import posixpath
import re
import subprocess
import sys
import tempfile

ap = argparse.ArgumentParser()
ap.add_argument('--repo', required=True)
ap.add_argument('--ref', default='origin/main')
ap.add_argument('--forge', required=True, help='Forgejo repository URL, no trailing slash')
ap.add_argument('--github', required=True, help='GitHub repository URL, no trailing slash')
ap.add_argument('--title', required=True)
ap.add_argument('--branch', default='gh-pages')
ap.add_argument('--dry-run', action='store_true')
ap.add_argument('--author', default='', help='"Name <email>" for the gh-pages commit (else the repository user config)')
a = ap.parse_args()
FORGE, GITHUB = a.forge.rstrip('/'), a.github.rstrip('/')

# Bump when the generated site changes without its source changing; pages_sync.py reads this line.
SITE_VERSION = 2
# Forgejo's markdown view caps media at the column (`max-width: 100%`), shrinks clips into table cells and keeps a
# paragraph's spacing below a clip on its own line. kramdown leaves such a <video> outside any <p>, hence the margin.
STYLE = '''---
---

@import "{{ site.theme }}";

.markdown-body video,
.markdown-body img {
  max-width: 100%;
  height: auto;
}

.markdown-body > video {
  display: block;
  margin: 0 0 16px;
}

.markdown-body td video {
  display: inline-block;
  vertical-align: middle;
}
'''


def git(*args, inp=None, env=None):
    r = subprocess.run(['git', '-C', a.repo, *args], input=inp, capture_output=True, env=env)
    if r.returncode:
        raise SystemExit(f'git {" ".join(args)} failed: {r.stderr.decode(errors="replace").strip()}')
    return r.stdout


ref_sha = git('rev-parse', '--verify', a.ref + '^{commit}').decode().strip()
entries = []  # (mode, sha, path)
for rec in git('ls-tree', '-r', '-z', ref_sha).split(b'\0'):
    if not rec:
        continue
    meta, path = rec.split(b'\t', 1)
    mode, kind, sha = meta.decode().split()
    if kind == 'blob':
        entries.append((mode, sha, path.decode()))


def in_site(path):
    return path == 'README.md' or path.startswith('LICENSE') or path.startswith('docs/')


site = {p: (m, s) for m, s, p in entries if in_site(p)}
by_blob = {}
for p, (m, s) in sorted(site.items()):
    by_blob.setdefault(s, p)  # first path in sorted order holding that blob

esc = re.escape(FORGE)
MEDIA_BLOB = re.compile(esc + r'/media/blob/([0-9a-f]{40})')
TREE_LINK = re.compile(esc + r'/(?:src|raw|media)/(?:branch|commit|tag)/([^/\s)"\'>]+)/([^\s)"\'>#?]+)')
extra, stats = {}, {'pages': 0, 'video': 0, 'links': 0, 'external': 0, 'missing': 0}


def rel(target, page):
    return posixpath.relpath(target, posixpath.dirname(page) or '.')


def media_sub(page):
    def sub(m):
        sha = m[1]
        target = by_blob.get(sha)
        if target is None:
            if subprocess.run(['git', '-C', a.repo, 'cat-file', '-e', sha], capture_output=True).returncode:
                stats['missing'] += 1
                return m[0]
            target = f'docs/media/_by-blob/{sha}.mp4'
            extra[target] = sha
        stats['video'] += 1
        return rel(target, page)
    return sub


def tree_sub(page):
    def sub(m):
        path = m[2]
        if path in site:
            stats['links'] += 1
            return rel(path, page)
        stats['external'] += 1
        return f'{GITHUB}/blob/main/{path}'
    return sub


new_blobs = {}
for path in sorted(site):
    if not path.endswith('.md'):
        continue
    text = git('cat-file', 'blob', site[path][1]).decode('utf-8', errors='surrogateescape')
    out = MEDIA_BLOB.sub(media_sub(path), text)
    out = TREE_LINK.sub(tree_sub(path), out)
    if '{% endraw %}' not in out:
        out = '{% raw %}\n' + out + '\n{% endraw %}\n'
    stats['pages'] += 1
    new_blobs[path] = out.encode('utf-8', errors='surrogateescape')

config = (f'title: "{a.title}"\n'
          'theme: jekyll-theme-primer\n'
          'markdown: kramdown\n'
          'plugins:\n  - jekyll-relative-links\n  - jekyll-optional-front-matter\n  - jekyll-readme-index\n'
          'relative_links:\n  enabled: true\n  collections: false\n').encode()
print(f"{stats['pages']} pages, {stats['video']} media links rewritten, {stats['links']} site links, "
      f"{stats['external']} to GitHub, {len(extra)} blobs added under _by-blob, {stats['missing']} unresolved; "
      f"source {ref_sha[:8]}", flush=True)
if a.dry_run:
    sys.exit(0)

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, 'index'))
    lines = []
    for path, (mode, sha) in site.items():
        if path in new_blobs:
            sha = git('hash-object', '-w', '--stdin', inp=new_blobs[path]).decode().strip()
        lines.append(f'{mode} {sha}\t{path}')
    for path, sha in extra.items():
        lines.append(f'100644 {sha}\t{path}')
    cfg = git('hash-object', '-w', '--stdin', inp=config).decode().strip()
    lines.append(f'100644 {cfg}\t_config.yml')
    css = git('hash-object', '-w', '--stdin', inp=STYLE.encode()).decode().strip()
    lines.append(f'100644 {css}\tassets/css/style.scss')
    git('read-tree', '--empty', env=env)
    git('update-index', '--index-info', inp=('\n'.join(lines) + '\n').encode(), env=env)
    tree = git('write-tree', env=env).decode().strip()

parents = []
for cand in (f'refs/heads/{a.branch}', f'refs/remotes/origin/{a.branch}'):
    r = subprocess.run(['git', '-C', a.repo, 'rev-parse', '--verify', '-q', cand], capture_output=True, text=True)
    if r.returncode == 0:
        parents = ['-p', r.stdout.strip()]
        break
msg = f'Pages: docs of {ref_sha[:8]} with playable media (site v{SITE_VERSION})\n'
ident_env = None
if a.author:
    m = re.fullmatch(r'(.+?)\s*<([^>]+)>', a.author)
    if not m:
        raise SystemExit('--author must be "Name <email>"')
    ident_env = dict(os.environ, GIT_AUTHOR_NAME=m[1], GIT_AUTHOR_EMAIL=m[2],
                     GIT_COMMITTER_NAME=m[1], GIT_COMMITTER_EMAIL=m[2])
commit = git('commit-tree', tree, *parents, inp=msg.encode(), env=ident_env).decode().strip()
git('update-ref', f'refs/heads/{a.branch}', commit)
print(f'{a.branch} -> {commit[:8]} (tree {tree[:8]})')
