"""Offline checks of a parity packet's declared card lineup and the claimed USB pad."""
import json
from pathlib import Path
import re

PLUGIN_DIR = 'atmosphere/contents/01006A800016E000/romfs/skyline/plugins'
TR = 'libtraining_rooms.nro'
BRIDGE = 'libssbu_hw_bridge.nro'
DELUXE = 'libssbu_online_deluxe_rewrite.nro'


def is_external_release(plan):
    target = plan.get("target") if isinstance(plan, dict) else None
    return isinstance(target, dict) and target.get("kind") == "external-release"


def require_switch_target(plan):
    if is_external_release(plan):
        raise ValueError("external-release targets cannot run on the Switch backend")


def require_switch_session_targets(config, base):
    """Check explicit targets in local packet inputs before opening the physical rig."""
    require_switch_target(config)
    manifests = []
    packets = config.get("packets")
    if isinstance(packets, list):
        for packet in packets:
            if isinstance(packet, dict):
                require_switch_target(packet)
                manifests.append(packet.get("manifest"))
    fallback = config.get("bridge_fallback")
    if isinstance(fallback, dict):
        if isinstance(fallback.get("session"), dict):
            require_switch_session_targets(fallback["session"], base)
        overrides = fallback.get("manifests")
        if isinstance(overrides, dict):
            manifests.extend(overrides.values())
    for manifest in manifests:
        if isinstance(manifest, str) and (path := base / manifest).is_file():
            require_switch_target(json.loads(path.read_bytes()))


def verify_lineup(pins, receipt):
    """Compare exported read-back hashes, without opening the card or a path from the receipt."""
    if receipt.get('state') != 'verified_in_place' or receipt.get('all_operations_closed') is not True:
        raise ValueError('need a completed card read-back receipt')
    plugins = pins.get('plugins', {})
    if not isinstance(plugins, dict) or not {TR, BRIDGE, DELUXE}.issubset(plugins):
        raise ValueError('packet needs TrainingRooms, the test bridge and Deluxe pins')
    if len(plugins) != 21:
        raise ValueError('expected the 20 card plugins plus the test bridge (21 total)')
    names = receipt.get('plugin_names_verify')
    if not isinstance(names, list) or sorted(names) != sorted(plugins):
        raise ValueError('card plugin names differ from the parity packet')
    for name, digest in plugins.items():
        if not re.fullmatch(r'[^/\\]+\.nro', name) or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError(f'invalid plugin pin: {name}')
        readback = receipt.get('verify', {}).get(f'{PLUGIN_DIR}/{name}', {})
        if readback.get('sha256') != digest or readback.get('bytes', 0) <= 0:
            raise ValueError(f'card file did not verify: {name}')
    return {'plugins': plugins, 'plugin_count': len(plugins), 'release_sha256': plugins[TR],
            'bridge_sha256': plugins[BRIDGE], 'deluxe_sha256': plugins[DELUXE]}


def verify_pad(status, firmware, mode):
    """Read switch-remote's STATUS result; no mode change or input as a side effect."""
    if status.get('backend') != 'usb' or status.get('state') != 'reachable':
        raise ValueError('physical USB pad did not answer STATUS')
    if status.get('fw') != firmware or not firmware or mode not in ('pro', 'gc') or status.get('mode') != mode:
        raise ValueError('pad firmware or controller mode differs from the session')
    if str(status.get('usb_mounted')) != '1':
        raise ValueError('console has not mounted the pad')
    if mode == 'gc' and int(status.get('gc_init', 0)) <= 0:
        raise ValueError('console has not initialized the GameCube adapter')
    return {key: status[key] for key in ('fw', 'mode', 'usb_mounted', 'gc_init') if key in status}


def fixture_inventory(card_root):
    """Hash native courses and named saves on an already exposed card."""
    import hashlib
    from pathlib import Path
    tr = Path(card_root) / 'ultimate' / 'TrainingRooms'
    if not (tr / 'settings.json').is_file():
        raise ValueError('missing ultimate/TrainingRooms/settings.json on the nominated card')
    result = {}
    for field, dirname in (('layout_inventory', 'layouts'), ('save_inventory', 'saves')):
        root = tr / dirname
        if root.is_symlink() or root.exists() and not root.is_dir():
            raise ValueError(f'invalid native {dirname} directory')
        files = {}
        if root.exists():
            for path in sorted(root.iterdir()):
                if path.suffix.lower() == '.json':
                    if path.is_symlink() or not path.is_file():
                        raise ValueError(f'unexpected native {dirname} entry: {path.name}')
                    files[f'{dirname}/{path.name}'] = hashlib.sha256(path.read_bytes()).hexdigest()
        result[field] = files
    return result


if __name__ == '__main__':
    import argparse
    import json
    parser = argparse.ArgumentParser(description='Print a read-only course and named-save inventory for session staging or checkout.')
    parser.add_argument('exposed_card_root')
    parser.add_argument('--boot', help='bridge boot ID recorded by the runner; required for checkout')
    args = parser.parse_args()
    record = fixture_inventory(args.exposed_card_root)
    if args.boot is not None:
        if not re.fullmatch(r'0x[0-9a-f]{16}', args.boot):
            parser.error('invalid bridge boot ID')
        record['boot'] = args.boot
    print(json.dumps(record, sort_keys=True))
