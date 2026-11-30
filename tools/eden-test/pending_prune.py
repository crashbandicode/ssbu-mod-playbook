"""Discover deferred cleanups; apply one without ever stopping or releasing an Eden."""
import csv
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def eden_running():
    try:
        if os.name == 'nt':
            # The image name and PID are available across accounts; do not need command lines.
            result = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True,
                                    encoding='ascii', errors='replace', timeout=10, check=True)
            rows = list(csv.reader(io.StringIO(result.stdout), strict=True))
            if any(row and row[0].casefold() == 'eden.exe' for row in rows):
                return True
            return False if rows and all(len(row) == 5 and row[1].isdecimal() for row in rows) else None
        mounts = Path('/proc/mounts').read_text().splitlines()
        if not any(m.split()[1:3] == ['/proc', 'proc'] and not re.search(
                r'(?:^|,)hidepid=(?!0(?:,|$)|off(?:,|$))', m.split()[3]) for m in mounts):
            return None
        unknown = False
        for pid in Path('/proc').iterdir():
            if not pid.name.isdecimal():
                continue
            try:
                if (pid / 'exe').readlink().name.removesuffix(' (deleted)') == 'eden':
                    return True
            except OSError:
                try:
                    if (pid / 'comm').read_bytes().rstrip(b'\n') == b'eden':
                        return True
                except (FileNotFoundError, ProcessLookupError):
                    continue
                except OSError:
                    unknown = True
        return None if unknown else False
    except (OSError, subprocess.SubprocessError, csv.Error, UnicodeError):
        return None


def plain(path):
    return all(not p.is_symlink() and not getattr(p, 'is_junction', lambda: False)()
               for p in (path, *path.parents))


def pending(run):
    receipt, journal = run / 'out/down-cleanup.json', run / 'state/lifecycle.json'
    if not plain(receipt) or not plain(journal):
        return None
    r = json.loads(receipt.read_text(encoding='utf-8'))
    j = json.loads(journal.read_text(encoding='utf-8'))
    if (r.get('label') != run.name or r.get('skipped') or not isinstance(r.get('utc'), str)
            or not isinstance(r.get('kept'), list) or not r['kept'] or j.get('phase') != 'down'
            or j.get('release_pending') or j.get('cleanup_failures')
            or (j.get('released') is not True and j.get('claimed') is not False)
            or not re.fullmatch('[a-f0-9]{32}', j.get('token') or '')):
        return None
    kept = [item['what'] for item in r['kept']]
    stage = run.parent / '_eden-test/stage' / run.name
    copies = (run / 'work', *sorted((run / 'state').glob('snapshot-*')), *sorted((run / 'state').glob('post-run-*')))
    if not (any(p.exists() for p in copies) or 'stage copy' in kept and stage.exists()
            or 'collect archive' in kept and (run / 'collect.tar.gz').exists() or r.get('deferred_in_progress')):
        return None
    return r, j


def query(root):
    entries = []
    for run in root.iterdir():
        if run.name.startswith('_') or not run.is_dir():
            continue
        try:
            pair = pending(run)
            if pair:
                r, j = pair
                entries.append((r['utc'], run.name, {'label': run.name, 'token': j['token'],
                                                      'kept': [item['what'] for item in r['kept']]}))
        except (KeyError, OSError, TypeError, ValueError, AttributeError):
            continue
    data = {'utc': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()), 'eden_running': eden_running(),
            'pending': [item for _, _, item in sorted(entries)]}
    folder = root / '_eden-test'
    if not plain(folder):
        raise ValueError('linked status directory')
    folder.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=folder, delete=False) as f:
        json.dump(data, f)
        f.write('\n')
    Path(f.name).replace(folder / 'pending-prune.json')
    return data


if __name__ == '__main__':
    print(json.dumps(query(Path(sys.argv[1]))))


def apply(e, root, host, label, token):
    e._target_label(label)
    run = root / label
    pair = pending(run)
    if pair is None or pair[1]['token'] != token:
        raise ValueError('no matching pending run')
    life = e._lifecycle_module
    config = pair[1]['config']
    if (config['label'] != label or config['host'] != host
            or config['hostname'].casefold() != socket.gethostname().casefold()
            or Path(config['state_dir']) != run / 'state' or Path(config['work_root']) != run / 'work'
            or ('ports_root' in config and Path(config['ports_root']) != root)):
        raise ValueError('foreign executor or lifecycle paths')
    tool = life.Lifecycle(config)
    # Up takes these locks in this order and commits its claim before launching.
    # No new managed boot can enter between our empty-ledger check and deletion.
    with tool.lock(), tool.host_port_lock():
        pair = pending(run)
        if pair is None or pair[1]['token'] != token:
            raise ValueError('pending lifecycle changed')
        record, tool.state = pair
        tool.check_state()
        if eden_running() is not False or e.active_runners(run):
            raise ValueError('host is not known idle')
        if e._cleanup_claims(run, config) != []:
            raise ValueError('host claims open or unreadable')
        stages = root / '_eden-test/stage' / label
        archive = run / 'collect.tar.gz'
        receipt = run / 'out/down-cleanup.json'
        old = [item['what'] for item in record['kept']]
        # Work/snapshot/post-run are pruned as one lifecycle operation; never interpret
        # a path from the discovery result or receipt as authority to remove it.
        copies = [run / 'work', *(p for i in tool.state['instances'] for p in (
            Path(i['snapshot']), run / 'state' / ('post-run-' + i['key'])))]
        extras = [(p, name) for p, name in ((archive, 'collect archive'), (stages, 'stage copy')) if name in old]

        def guard(targets):
            if eden_running() is not False:
                raise ValueError('host no longer known idle')
            checks = e._DownGuard(run, root, [], token)
            for path in targets:
                if not plain(path) or checks.blocked or (path.exists() and checks.reason(path)):
                    raise ValueError(f'cleanup guarded: {path.name}')

        guard(copies)
        record['deferred_in_progress'] = True
        life.save(receipt, record)
        sizes = [(p, e._path_bytes(p)) for p in copies if p.exists()]
        previous = tool.state.get('prune') or {}
        if previous.get('evidence_saved') and Path(previous['evidence']) != run / 'out':
            raise ValueError('previous evidence not in run out/')
        if sizes or not previous.get('done'):
            tool.prune(run / 'out', preserve_existing=True, before_remove=lambda tree: guard([tree]))
        if any(p.exists() for p in copies):
            raise ValueError('some profile copies still held')
        for path, size in sizes:
            record['removed'].append({'what': f'{path.relative_to(run)}/', 'path': str(path), 'bytes': size})
        life.save(receipt, record)
        for path, name in extras:
            guard([path])
            if path.exists():
                if path != archive:
                    path = e._owned_target_directory(root, ('_eden-test', 'stage', label))
                    if path is None:
                        continue
                size = e._path_bytes(path)
                if path == archive:
                    path.unlink()
                else:
                    e._remove_target_tree(path)
                if path.exists():
                    raise ValueError(f'still held: {name}')
                record['removed'].append({'what': name, 'path': str(path), 'bytes': size})
        completed = {p.relative_to(run).as_posix() + '/' for p in copies} | {name for _, name in extras}
        record['kept'] = [item for item in record['kept'] if item['what'].replace('\\', '/') not in completed]
        record.pop('deferred_in_progress')
        record['disk_free'] = e.shutil.disk_usage(run).free
        life.save(receipt, record)
