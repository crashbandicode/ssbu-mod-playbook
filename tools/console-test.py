"""Start a shared Switch test session or check its local prerequisites."""
import argparse
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

RUNNER = Path(__file__).resolve().parent / 'eden-runner'
SESSION = RUNNER / 'console_session.py'
sys.path.insert(0, str(RUNNER))
from parity_admission import require_switch_session_targets


def prerequisites(config, base, *, replay=False):
    """List local setup problems together, without opening a device or a network connection."""
    issues = []

    def location(label, value, *, directory=False):
        if not isinstance(value, str) or not value.strip():
            issues.append(f'{label}: supply a local {"directory" if directory else "file"}')
            return None
        path = (base / value).resolve()
        if not (path.is_dir() if directory else path.is_file()):
            issues.append(f'{label}: missing {path}')
        return path

    if not isinstance(config, dict):
        return ['session: expected a JSON object']
    try:
        require_switch_session_targets(config, base)
    except (ValueError, OSError) as error:
        return [str(error)]
    rig, ftp = config.get('rig'), config.get('ftp')
    if not isinstance(rig, dict) or not isinstance(ftp, dict):
        return ['session: supply the rig and ftp objects from the example']
    packets = config.get('packets')
    if not isinstance(packets, list) or not packets or not all(isinstance(p, dict) for p in packets):
        issues.append('packets: select at least one object with a packet family or manifest')
        packets = []
    if any(p.get('manual_guest_pick') is True for p in packets) and not config.get('manual_guest_authorization'):
        issues.append('manual_guest_authorization: record who authorized the guest fighter pick for this session')
    authored = [p for p in packets if 'manifest' not in p]
    if authored and not replay:
        location('source_tree', config.get('source_tree'), directory=True)
        if any(p.get('family') in ('hw-cpu-vis', 'hw-ldn', 'hw-saves') or p.get('solo_eggs') for p in authored):
            location('bridge_tree', config.get('bridge_tree'), directory=True)
    for name in ('pins', 'navigation_profile'):
        location('rig.' + name, rig.get(name))
    for name in ('baseline', 'source'):
        location('ftp.' + name, ftp.get(name))
    if 'bridge_fallback' in config:
        fallback = config['bridge_fallback']
        if isinstance(fallback, dict):
            for name in ('source', 'pins'):
                location('bridge_fallback.' + name, fallback.get(name))
            manifests = fallback.get('manifests', {})
            if isinstance(manifests, dict):
                for name, filename in manifests.items():
                    location('bridge_fallback.manifests.' + name, filename)
            else:
                issues.append('bridge_fallback.manifests: supply a packet-name to manifest-path map')
        else:
            issues.append('bridge_fallback: supply the fallback bridge file and plugin pins')
    for name in ('owner', 'device', 'firmware', 'log_host', 'bridge_host'):
        if not rig.get(name) or '.invalid' in str(rig.get(name)) or 'OPERATOR-PAD' in str(rig.get(name)):
            issues.append('rig.' + name + ': enter the value for your rig')
    if not ftp.get('host') or '.invalid' in str(ftp['host']):
        issues.append('ftp.host: enter the address of the console exposing SD-only FTP')
    obs = rig.get('obs') or {}
    if not isinstance(obs, dict):
        issues.append('rig.obs: supply an object with the capture scene, source and directory')
        obs = {}
    location('rig.obs.directory', obs.get('directory'), directory=True)
    if not obs.get('source') or not obs.get('scene'):
        issues.append('rig.obs: name your Switch capture source and scene')
    if os.name == 'nt':
        location('PowerShell 7 MSI', r'C:\Program Files\PowerShell\7\pwsh.exe')
        try:
            serial_version = importlib.metadata.version('pyserial')
        except importlib.metadata.PackageNotFoundError:
            serial_version = None
        if serial_version != '3.5':
            issues.append('Python: install pyserial==3.5 for the Windows COM controller')
        executable = obs.get('executable')
        if not isinstance(executable, dict):
            executable = {}
        location('rig.obs.executable.path', executable.get('path'))
        if not executable.get('sha256'):
            issues.append('rig.obs.executable.sha256: enter the hash of your OBS executable')
    client_dir = rig.get('switch_remote_dir') or os.environ.get('SWITCH_REMOTE_DIR') or str(Path.home() / 'ssbu-switch-remote/tools/host')
    client = location('rig.switch_remote_dir', client_dir, directory=True)
    if client and client.is_dir():
        for module in ('switch_remote.py', 'obsws.py', 'usbpad.py'):
            location('Switch Remote ' + module, str(client / module))
    admission = rig.get('parity_session')
    if isinstance(admission, str):
        location('rig.parity_session', admission)
    elif isinstance(admission, dict):
        for name in ('cold_title', 'post_chord_main'):
            reference = admission.get(name)
            location('rig.parity_session.' + name, reference.get('reference') if isinstance(reference, dict) else None)
    else:
        issues.append('rig.parity_session: supply the two native admission references')
    for i, packet in enumerate(packets):
        for name in ('manifest', 'pair', 'bridge_pin'):
            if name in packet:
                location(f'packets[{i}].{name}', packet[name])
    if importlib.util.find_spec('PIL') is None:
        issues.append('Python: install Pillow in the selected interpreter')
    for command in ('git', 'ffprobe', 'ffmpeg'):
        if not shutil.which(command):
            issues.append(command + ': install it and add it to PATH')
    return issues


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('config', type=Path, help='private rig JSON, or an existing session directory for recovery/report')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--dry-run', action='store_true', help='check files and packet plans offline')
    mode.add_argument('--recover', action='store_true', help='finish an interrupted checkout')
    mode.add_argument('--report', action='store_true', help='read results offline')
    parser.add_argument('--out', type=Path, help='fresh local output directory for a run or dry-run')
    args = parser.parse_args(argv)
    replay = args.recover or args.report
    if bool(args.out) == bool(replay):
        parser.error('use --out for a new session or dry-run only')
    config_path = (args.config / 'session.json' if replay else args.config).resolve()
    try:
        cfg = json.loads(config_path.read_bytes())
    except (OSError, ValueError) as exc:
        print(f'Cannot read rig configuration: {exc}', file=sys.stderr)
        return 2
    if not replay:
        issues = prerequisites(cfg, config_path.parent)
        if args.out.exists():
            issues.append(f'--out: use a fresh directory ({args.out} exists)')
        if issues:
            print('Complete these local prerequisites:\n' + '\n'.join('  - ' + issue for issue in issues), file=sys.stderr)
            return 2
    env = os.environ.copy()
    client = cfg.get('rig', {}).get('switch_remote_dir')
    if client:
        if not Path(client).is_absolute():
            print('rig.switch_remote_dir: use an absolute directory so interrupted sessions can reopen it', file=sys.stderr)
            return 2
        env['SWITCH_REMOTE_DIR'] = str(Path(client).resolve())
    command = 'report' if args.report else 'restore-from-baseline' if args.recover else 'dry-run' if args.dry_run else 'run'
    target = args.config if replay else config_path
    options = ['--out', str(args.out)] if args.out else []
    return subprocess.call([sys.executable, '-I', '-B', str(SESSION), command, str(target), *options], env=env)


if __name__ == '__main__':
    raise SystemExit(main())
