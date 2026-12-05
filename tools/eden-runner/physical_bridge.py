"""Boot-scoped Switch bridge admission. All commands before admission are reads."""
import base64
import hashlib
import json
import re
import state_gate
import socket
import time
from pathlib import Path


def fields(line):
    return dict(word.split('=', 1) for word in line.split() if '=' in word)


def absent_file_reply(line, name):
    """Return the exact not-found receipt emitted by Windows/Linux or Horizon."""
    prefix = r'\[Bridge\] req file result=error reason=read name=' + re.escape(name) + r' error='
    suffix = r'(?: ev=\d+)? frame=\d+ wall=\d+'
    if re.fullmatch(prefix + 'Result code: 514' + suffix, line):
        return {'state': 'absent', 'horizon_result': 514}
    missing = re.fullmatch(prefix + r'([^\r\n]+ \(os error 2\))' + suffix, line)
    if missing:
        return {'state': 'absent', 'errno': 2, 'error': missing[1]}
    return None


class Session:
    def __init__(self, sock, cap=15):
        self.sock = sock
        self.cap = cap
        self.pending = bytearray()

    def lines(self):
        deadline = time.monotonic() + self.cap
        while time.monotonic() < deadline:
            while b'\n' in self.pending:
                raw, _, self.pending = self.pending.partition(b'\n')
                yield raw.decode('utf-8', 'replace').rstrip('\r')
            self.sock.settimeout(min(1, max(.001, deadline - time.monotonic())))
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                continue
            if not data:
                raise RuntimeError('physical bridge disconnected')
            self.pending.extend(data)
            if len(self.pending) > 262144:
                raise RuntimeError('physical bridge returned an oversized line')
        raise RuntimeError('physical bridge response timed out')

    def command(self, request):
        self.sock.sendall(request.encode('ascii') + b'\n')

    def response(self, prefix):
        return next(line for line in self.lines() if line.startswith(prefix))

    def identity(self, expected_tr, required_guards, expected_port, expected_boot=None, cold=False, allow_main=False):
        self.hello_line = self.response('[Bridge] hello ')
        hello = fields(self.hello_line)
        boot = hello.get('boot', '')
        if (hello.get('plugin') != 'ssbu-hw-bridge/0.1.0' or hello.get('abi') != '1'
                or hello.get('port') != str(expected_port) or hello.get('tr') != expected_tr or not required_guards
                or int(hello.get('guards', '0'), 16) & required_guards != required_guards
                or not hello.get('toggle_gen', '').isdigit() or int(hello['toggle_gen']) < 1
                or hello.get('state_api') != '1' or not re.fullmatch('0x[0-9a-f]{16}', boot)
                or expected_boot is not None and boot != expected_boot):
            raise RuntimeError(f'physical bridge hello identity mismatch: {hello}')
        if cold and (hello.get('toggle_reason') != 'pad_chord' or hello.get('toggle_gen') != '1'
                     or (allow_main and hello.get('reconnects') != '0')):
            raise RuntimeError(f'cold first activation unconfirmed: {hello}')
        self.command('providers')
        fence = fields(self.response('[Bridge] req providers '))
        if fence.get('boot') != boot or fence.get('result') != 'ok':
            raise RuntimeError('physical provider fence belongs to a different boot')
        providers = {}
        for name in ('ssbu.ui', 'tr.menu'):
            self.command('state ' + name)
            prefix = f'[Bridge] state begin name={name} '
            lines = [self.response(prefix)]
            for line in self.lines():
                lines.append(line)
                if line.startswith(f'[Bridge] state end name={name} '):
                    break
            state = state_gate.latest('\n'.join(lines), name)
            if (not state or state['boot'] != boot or state['schema'] != name + '/1'
                    or state['rev'] < 1 or state['filtered']):
                raise RuntimeError(f'incomplete or foreign {name} provider state')
            values = state['values']
            if cold and name == 'ssbu.ui':
                title = (values.get('screen'), values.get('focus'), values.get('observation.active'))
                main = {'screen': 'main_menu', 'focus': 'main_menu.top.smash', 'observation.active': 'yes',
                        'input.owner': 'native', 'input.ready': 'yes', 'dialog': 'none', 'focus.source': 'native'}
                if title != ('title', 'title.press_any', 'yes') and not (
                        allow_main and all(values.get(key) == value for key, value in main.items())):
                    raise RuntimeError('cold provider did not qualify Title or the admitted Main/Smash transition')
            if cold and allow_main and name == 'tr.menu' and values.get('open') != '0':
                raise RuntimeError('cold admission requires the TrainingRooms menu closed')
            providers[name] = {'schema': state['schema'], 'rev': state['rev'], 'values': values}
        return {'boot': boot, 'hello': hello, 'providers': providers}

    def file_hash(self, name, *, allow_absent=False):
        if (not re.fullmatch(r'[A-Za-z0-9._/-]{1,96}', name)
                or any(part in ('', '.', '..') for part in name.split('/'))):
            raise ValueError(f'invalid physical fixture file: {name!r}')
        self.command('file ' + name)
        digest, size, seq = hashlib.sha256(), 0, 0
        for line in self.lines():
            row = fields(line)
            if row.get('name') != name:
                continue
            if line.startswith('[Bridge] req file '):
                # Rust std::io::Error includes the raw errno in its Display text. Only
                # ENOENT establishes absence; a read failure after data is a torn transfer.
                missing = re.fullmatch(
                    r'\[Bridge\] req file result=error reason=read name=' + re.escape(name)
                    + r' error=([^\r\n]+ \(os error 2\))(?: ev=\d+)? frame=\d+ wall=\d+', line)
                horizon_missing = re.fullmatch(
                    r'\[Bridge\] req file result=error reason=read name=' + re.escape(name)
                    + r' error=Result code: 514(?: ev=\d+)? frame=\d+ wall=\d+', line)
                if allow_absent and seq == 0 and horizon_missing:
                    return {'state': 'absent', 'horizon_result': 514}
                if allow_absent and seq == 0 and missing:
                    return {'state': 'absent', 'errno': 2, 'error': missing[1]}
                raise RuntimeError(f'fixture read failed: {line}')
            if line.startswith('[Bridge] file_data '):
                if row.get('seq') != str(seq):
                    raise RuntimeError('incomplete fixture transfer')
                chunk = base64.b64decode(row['b64'], validate=True)
                digest.update(chunk)
                size += len(chunk)
                seq += 1
            if line.startswith('[Bridge] file_end '):
                if (row.get('result'), row.get('bytes'), row.get('sha256')) != ('ok', str(size), digest.hexdigest()):
                    raise RuntimeError('fixture file readback hash mismatch')
                return digest.hexdigest()


def connect_cold(host, port, cap=12):
    deadline = time.monotonic() + cap
    while True:
        try:
            return socket.create_connection((host, port), timeout=2)
        except OSError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(.2)


def atomic_json(path, data):
    target = Path(path)
    temporary = target.with_suffix('.pending')
    temporary.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    temporary.replace(target)


def cold_chord(client, log, start, run, title_ref, cap=420, *, read_only=False):
    """Require fresh Skyline installation and an OBS title prompt before the first chord."""
    import routes
    from runner import Runner
    if not isinstance(title_ref, dict) or not {'reference', 'roi', 'tolerance', 'frame'} <= title_ref.keys():
        raise RuntimeError('parity-session.json needs a calibrated cold_title image gate')
    ref = Path(title_ref['reference'])
    if hashlib.sha256(ref.read_bytes()).hexdigest() != title_ref.get('sha256'):
        raise RuntimeError('cold title calibration image differs from its pin')
    deadline = time.monotonic() + cap
    observed = False
    still = Path(run) / 'cold-title.png'
    while time.monotonic() < deadline:
        if not observed and Path(log).is_file():
            with Path(log).open('rb') as stream:
                stream.seek(start)
                observed = any(b'plugin=ssbu-hw-bridge/' in line and b'toggle=off reason=boot_default' in line
                               and (b'fixture=closed' in line or read_only and b'fixture=open' in line)
                               and b'result=installed' in line for line in stream)
        if observed:
            still.unlink(missing_ok=True)
            shot = client.request('ui.screenshot', {'path': str(still)})
            if shot.get('ok') and still.is_file():
                diff, _ = routes.match_frame(still, title_ref, Runner.compare_region)
                if diff <= title_ref['tolerance']:
                    break
        time.sleep(.25)
    else:
        raise RuntimeError('no fresh boot-default-Off installation and calibrated physical Title prompt')
    def request(method, args):
        reply = client.request(method, args)
        if not reply.get('ok'):
            raise RuntimeError(f'{method} failed: {reply}')
    request('input.reset', {})
    time.sleep(.3)
    try:
        for button in ('lstick', 'rstick', 'zl', 'zr'):
            request('input.button', {'button': button, 'state': 'press', 'lease_ms': 5500})
        time.sleep(3.6)
    finally:
        request('input.reset', {})
