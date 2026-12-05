"""Identity of an Eden packet targeting published plugin binaries."""
import hashlib
from pathlib import Path, PureWindowsPath
import re
from urllib.parse import urlsplit


def validate(target, lineup=None):
    """Raise ValueError for an invalid declaration or a pin absent from the supplied name-to-SHA256 map."""
    if not isinstance(target, dict) or target.get('kind') != 'external-release':
        raise ValueError("kind must be 'external-release'")
    for field in ('name', 'version'):
        value = target.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f'{field} must be a nonempty string')
    source = target.get('source')
    if not isinstance(source, str) or any(char.isspace() or not char.isprintable() for char in source):
        raise ValueError('source must be an absolute HTTP(S) release URL')
    try:
        url = urlsplit(source)
        valid_url = url.scheme in ('http', 'https') and url.hostname
        # Accessing port validates its syntax and range.
        _ = url.port
    except ValueError:
        valid_url = False
    if not valid_url:
        raise ValueError('source must be an absolute HTTP(S) release URL')
    files = target.get('files')
    if not isinstance(files, dict) or not files:
        raise ValueError('files must be a nonempty map of plugin filenames to SHA-256 digests')
    for name, digest in files.items():
        if (not isinstance(name, str) or name == '.nro' or not name.endswith('.nro')
                or PureWindowsPath(name).name != name or ':' in name or not name.isprintable()):
            raise ValueError(f'files key {name!r} must be a plugin basename ending in .nro')
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError(f'files[{name!r}] must be a lowercase 64-hex SHA-256 digest')
        if lineup is not None:
            if name not in lineup:
                raise ValueError(f'files[{name!r}] is missing from the plugin lineup')
            if lineup[name] != digest:
                raise ValueError(f'files[{name!r}] requires {digest}, plugin lineup has {lineup[name]}')


def label(target):
    """Receipt label for a validated external target."""
    return f"external release, pinned by digest: {target['name']} {target['version']}"


def verify_config(target, config):
    """Verify each instance's effective plugin filenames, declared pins, and staged bytes."""
    validate(target)
    instances = config.get('instances') if isinstance(config, dict) else None
    if not isinstance(instances, list) or not instances:
        raise ValueError('release target needs at least one configured instance')
    for index, instance in enumerate(instances):
        if not isinstance(instance, dict):
            raise ValueError(f'instance {index}: expected an object')
        key = instance.get('key', index)
        plugins = instance.get('plugins', [])
        if not isinstance(plugins, list):
            raise ValueError(f'instance {key}: plugins must be a list')
        matched = {}
        for pin in plugins:
            if not isinstance(pin, dict):
                raise ValueError(f'instance {key}: plugin pin must be an object')
            name = pin.get('name')
            if 'name' not in pin and isinstance(pin.get('path'), str):
                name = Path(pin['path']).name
            if not isinstance(name, str) or name not in target['files']:
                continue
            if name in matched:
                raise ValueError(f'instance {key}: duplicate plugin {name!r}')
            matched[name] = pin
        for name, expected in target['files'].items():
            prefix = f'instance {key}: plugin {name!r}'
            if name not in matched:
                raise ValueError(f'{prefix} is missing')
            pin = matched[name]
            if pin.get('sha256') != expected:
                raise ValueError(f"{prefix} declares {pin.get('sha256')!r}, expected {expected}")
            try:
                path = Path(pin['path'])
                if not path.is_file():
                    raise ValueError(f'{path} is missing or is not a regular file')
                with path.open('rb') as contents:
                    actual = hashlib.file_digest(contents, 'sha256').hexdigest()
            except (KeyError, OSError, TypeError, ValueError) as error:
                raise ValueError(f'{prefix}: cannot read staged bytes: {error}') from error
            if actual != expected:
                raise ValueError(f'{prefix} staged SHA-256 is {actual}, expected {expected}')
