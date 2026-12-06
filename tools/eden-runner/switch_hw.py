#!/usr/bin/env python3
"""Up and Down for a REAL Switch run: the hardware counterpart of eden-lifecycle for tools/eden-runner.

    switch_hw.py up   <run dir> [--device /dev/ttyACM0] [--log-host 192.168.0.224:6969] [--owner TEXT]
                      [--bridge-host HOST:6970 --pins PINS --card-receipt VERIFY --tr-version VERSION --guard-mask MASK]
    switch_hw.py down <run dir>
    switch_hw.py release-layout <run dir> --receipt CHECKOUT_JSON
    switch_hw.py capture-log <file> --log-host HOST:PORT      (started by `up`; you don't run it by hand)
    switch_hw.py capture-bridge <run dir> --bridge-host HOST:PORT --console FILE   (started by `up --bridge-host`)
    switch_hw.py state <run dir> [--fresh pos,speed,roster,status] [--cap S]   (a bridge run: the console's state as JSON)

`up` writes <run dir>/instances.json with one instance, "sw":
  socket          usb://<device>; the runner's client factory hands it to switch-remote's client (macro.play is
                  uploaded and played by the pad at 60 Hz of its own clock; ui.screenshot is an OBS still)
  console_log     the live Skyline TCP log, captured into <run dir>/skyline.log one COMPLETE line at a time (no
  skyline_log     headers between chunks), so the runner's log gates and routes.LogCursor read it like an Eden log
  screenshot_target "switch"
The accepted Tile Cursor frame-repeat NRO is on the card. Its SD event log is read after the session.
A bridge-enabled Tile Cursor publishes live tile selection state through the bridge's plugin-state interface.

With `--bridge-host` (the test-only ssbu-hw-bridge NRO installed beside TrainingRooms, which serves TR's oracle lines and
native reads on its own port) the instance also gets, as on Eden:
  diag_log        <run dir>/bridge.log: the bridge's lines (TR's own oracle text plus ` frame= wall=`), also appended to
                  console_log, so log gates, LogCursor and routes.read_state read them unchanged
  settings        <run dir>/bridge/settings.json: TR's settings.json, fetched over the bridge at connect and after every
                  `settings.json written` line, so json gates read it unchanged
  bridge_files    <run dir>/bridge/files: other TR files (`bridge-file.req` beside settings.json names them, one per line)
The folder beside settings.json is a request spool: `diag-pos.req`, `diag-save.req`, `diag-load.req`, `diag-item.req`
and `diag-settings-next.json` (what Eden rows write beside TR's settings.json) become the bridge's `pos`, `save`, `load`,
`item N` and `set <base64>` requests (`bridge-speed.req`, `bridge-roster.req` and `bridge-status.req` ask for a fresh
speed, roster or status-id line). `bridge.requests.jsonl` records each one sent.

`state` (and `bridge_state()` for a row) reads the console without Eden: the last B-FRAME (` frame= wall=` on every
line), B-POS (`state pos`, both bodies), B-STAGE, B-ROSTER, B-ITEM, B-SPEED and B-STATUS-NAMES (`cpu_ids` ids) lines in
bridge.log. `--fresh` first writes the named requests to the spool and waits for their new lines.

Before writing anything, `up` checks:
  - no other process holds the pad's tty (one driver per console);
  - the claim file is free (~/.cache/switch-pad.claim, O_EXCL, released by `down`);
  - the pad answers VERSION;
  - OBS gives a still;
  - OBS can split the recording per row (recording.split_check; refused when off unless --allow-no-split; the
    result is journal.json "obs_split").
`up` then starts the log capture (pid in journal.json). `down` sends RESET, stops the capture and removes the claim.
It never powers, sleeps or reboots the console; HOME → X → A (`switch.terminate`) closes the game when a row needs it.
"""
import argparse
import base64
import contextlib
import hashlib
import importlib
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import physical_bridge
import host_os  # noqa: E402
from portable_lock import lock_exclusive  # noqa: E402
CLAIM = Path.home() / '.cache' / 'switch-pad.claim'
DEFAULT_DEVICE = '/dev/ttyACM0'
DEFAULT_LOG = '192.168.0.224:6969'
# The bridge's port (ssbu-hw-bridge; Skyline's own log stays on 6969).
BRIDGE_PORT = 6970
# Native Save writes both even if this is the player's first save.
SAVE_FILES = ('save_states.json', 'recording-index.json')
REQUEST_FILES = {'diag-pos.req': 'pos', 'diag-save.req': 'save', 'diag-load.req': 'load',
                 'bridge-backup.req': 'backup', 'bridge-restore.req': 'restore', 'bridge-verify.req': 'verify',
                 'bridge-speed.req': 'speed', 'bridge-roster.req': 'roster', 'bridge-status.req': 'status_names'}
SETTINGS_WRITTEN = b'[TrainingRooms] settings.json written by the writer thread'
# Protocol v2 (bridge slice 3): written as `bridge-v2*.req` spool files, one request per line (`bridge_v2`).
V2_VERBS = {'caps', 'mem', 'scene', 'fighters', 'status_names', 'hid', 'input_watch', 'inject', 'inject_start', 'inject_stop', 'peek', 'chain', 'watch',
            # plugin state and same-boot reconnect (ssbu-hw-bridge docs/PLUGIN-STATE.md)
            'state', 'state_watch', 'await', 'providers', 'since', 'events',
            # Runtime toggle requests: bridge status and bridge off.
            'bridge'}


def publish_bytes(path, data):
    """Expose the complete file in one rename; spool consumers ignore temporary names."""
    temporary = path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def bridge_v2(run, *requests):
    """Queue protocol v2 request lines for the run's bridge capture (one spool file per call, sent in order)."""
    spool = Path(run) / 'bridge'
    spool.mkdir(parents=True, exist_ok=True)
    path = spool / f'bridge-v2-{time.time_ns()}.req'
    publish_bytes(path, b''.join(r.encode() + b'\n' for r in requests))
    return path


def holders(device):
    """PIDs other than ours with the device open (a scan of /proc/*/fd)."""
    if host_os.WINDOWS:
        # Windows checks exclusive COM ownership when the serial transport opens.
        return []
    target = os.path.realpath(device)
    found = []
    for proc in Path('/proc').iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            for fd in (proc / 'fd').iterdir():
                if os.path.realpath(fd) == target:
                    found.append(int(proc.name))
                    break
        except OSError:
            continue
    return found


class LineWriter:
    """Bytes in, complete lines out: a partial line waits for its newline (and is flushed at the end)."""

    def __init__(self, handle):
        self.handle, self.pending = handle, b''

    def feed(self, data):
        data = self.pending + data
        lines = data.split(b'\n')
        self.pending = lines.pop()
        for line in lines:
            self.handle.write(line.rstrip(b'\r') + b'\n')
        self.handle.flush()

    def close(self):
        if self.pending:
            self.handle.write(self.pending.rstrip(b'\r') + b'\n')
            self.pending = b''
        self.handle.flush()


CONNECTED = '[capture] connected'
# None: a quiet connection is kept. Skyline's TCP logger takes ONE client per game boot, so dropping a quiet but live
# connection (switch-hw-session-2, 17:53Z: "idle 120 s: reconnecting") lost the log for the rest of the boot; a dead
# peer is found by the TCP keepalive below instead. A number re-enables the old drop-and-reconnect (tests, Eden).
IDLE_S = None


def _keepalive(sock):
    """TCP keepalive (idle 10 s, 5 s apart, 3 probes): a peer that vanished without a FIN (console asleep, Wi-Fi drop)
    errors the recv instead of leaving a half-open socket that times out forever. switch-hw-session-1's capture
    stopped writing at 15:25:58Z while its process lived on: the loop below only reconnected on EOF or an error."""
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in (('TCP_KEEPIDLE', 10), ('TCP_KEEPINTVL', 5), ('TCP_KEEPCNT', 3)):
            if hasattr(socket, name):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
    except (OSError, AttributeError):
        pass


def capture_log(path, host, port, stop=None, connect=socket.create_connection, retry_s=0.5, idle_s=IDLE_S,
                clock=time.monotonic):
    """Read Skyline's TCP log forever (reconnecting) and append complete lines to path. Read-only. Each connection
    writes a `[capture] connected host:port <UTC>` line (up's liveness gate reads it). A quiet connection is kept
    (idle_s None, the default: TCP keepalive ends a half-open one); with idle_s set, a connection with no data for
    idle_s seconds is dropped and made again."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as f:
        writer = LineWriter(f)
        while not (stop and stop()):
            try:
                sock = connect((host, port), timeout=3)
            except OSError:
                time.sleep(retry_s)
                continue
            _keepalive(sock)
            sock.settimeout(1.0)
            writer.feed(f'{CONNECTED} {host}:{port} {time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}\n'.encode())
            last = clock()
            try:
                while not (stop and stop()):
                    try:
                        data = sock.recv(65536)
                    except socket.timeout:
                        if idle_s is not None and clock() - last > idle_s:
                            writer.feed(f'[capture] idle {idle_s:.0f} s: reconnecting\n'.encode())
                            break
                        continue
                    if not data:
                        break
                    last = clock()
                    writer.feed(data)
            except OSError:
                pass
            finally:
                sock.close()
                writer.close()
            time.sleep(retry_s)


def spool_requests(spool):
    """The request files Eden rows write beside TR's settings.json, oldest first, as bridge request lines; each file
    is removed once read (what TR does with its diag-*.req files)."""
    return [request for request, _, _ in _spool_requests(spool)]


def _spool_requests(spool):
    spool = Path(spool)
    found = []
    for path in spool.iterdir() if spool.is_dir() else []:
        name = path.name
        v2 = name.startswith('bridge-v2') and name.endswith('.req')
        if path.is_file() and (v2 or name in REQUEST_FILES or name in ('diag-item.req', 'diag-settings-next.json', 'bridge-file.req')):
            found.append((path.stat().st_mtime_ns, name, path))
    for _, name, path in sorted(found):
        data = path.read_bytes()
        path.unlink()
        if name.startswith('bridge-v2'):
            # One protocol v2 request per line; only v2 verbs pass (the fixture verbs keep their own files).
            for index, line in enumerate(data.splitlines()):
                line = line.strip()
                if line.split(b' ', 1)[0].decode('ascii', 'replace') in V2_VERBS:
                    yield line, name, index
        elif name in REQUEST_FILES:
            yield REQUEST_FILES[name].encode(), name, 0
        elif name == 'diag-item.req':
            yield b'item ' + data.strip(), name, 0
        elif name == 'diag-settings-next.json':
            yield b'set ' + base64.b64encode(data), name, 0
        else:
            for index, line in enumerate(data.splitlines()):
                if line.strip():
                    yield b'file ' + line.strip(), name, index


class BridgeTiming:
    """Recent host-monotonic timing metadata, separate from the existing log and request journal."""

    SEGMENT_BYTES = 1024 * 1024
    SPOOL_ID = re.compile(r'bridge-v2-[0-9]{1,20}\.req')
    COMMANDS = {b'providers': 'providers', b'state': 'state', b'state_watch': 'state_watch'}

    def __init__(self, run, transport):
        self.path = run / 'bridge.timing.jsonl'
        self.transport = transport
        self.connection = 0
        self.file = None
        self.failed = False

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.file is not None:
            with contextlib.suppress(OSError):
                self.file.close()

    def event(self, event, t_ns=None, **fields):
        if self.failed:
            return
        line = (json.dumps({'event': event, 't_ns': time.monotonic_ns() if t_ns is None else t_ns,
                            'transport': self.transport, 'connection': self.connection, **fields},
                           separators=(',', ':')) + '\n').encode('ascii')
        try:
            if self.file is None:
                self.file = self.path.open('ab')
            if self.file.tell() + len(line) > self.SEGMENT_BYTES:
                self.file.close()
                os.replace(self.path, self.path.with_suffix('.jsonl.1'))
                self.file = self.path.open('ab')
            self.file.write(line)
            self.file.flush()
        except OSError:
            # Diagnostics must not stop the capture or change which requests it sends.
            self.failed = True
            if self.file is not None:
                with contextlib.suppress(OSError):
                    self.file.close()
                self.file = None

    def dequeue(self, spool, wanted):
        queued = [(request, None) for request in wanted]
        for request, name, index in _spool_requests(spool):
            fields = None
            command = self.COMMANDS.get(request.split(b' ', 1)[0])
            if command is not None and self.SPOOL_ID.fullmatch(name):
                fields = {'spool_id': name, 'line_index': index, 'command': command, 'bytes': len(request) + 1}
                self.event('dequeue', **fields)
            queued.append((request, fields))
        return queued


class BridgeMirror:
    """Lines from the bridge in: file transfers are reassembled into files (settings.json also to the instance's
    `settings`), every other line goes to the bridge log and the console log, whole."""
    FILE_DATA = re.compile(rb'^\[Bridge\] file_data name=(\S+) seq=(\d+) b64=(\S*)')
    FILE_END = re.compile(rb'^\[Bridge\] file_end name=(\S+) bytes=(\d+) sha256=([0-9a-f]{64}) result=ok')

    def __init__(self, run, logs, timing=None):
        self.run, self.logs, self.parts, self.wanted = Path(run), logs, {}, []
        self.timing = timing
        self.recovered = False
        # The bridge boot the latest hello named, and the boot in which the bridge opened a backup for this capture.
        self.boot = self.backup_boot = None

    def line(self, raw, received_ns=None):
        raw = raw.rstrip(b'\r')
        hello = HELLO_BOOT.search(raw)
        if hello:
            self.parts.clear()
            self.boot = hello[1]
        elif raw.startswith(b'[Bridge] req backup result=ok'):
            self.backup_boot = self.boot
        data = self.FILE_DATA.match(raw)
        if data:
            name, sequence, encoded = data.groups()
            if sequence == b'0':
                self.parts.pop(name, None)
            parts = self.parts.setdefault(name, [])
            try:
                parts.append(base64.b64decode(encoded, validate=True))
            except ValueError:  # a cut or damaged chunk: the transfer's file_end then reports mirrored=false
                parts.append(b'\0damaged')
            return
        end = self.FILE_END.match(raw)
        if end:
            name, body = end.group(1), b''.join(self.parts.pop(end.group(1), []))
            ok = len(body) == int(end.group(2)) and hashlib.sha256(body).hexdigest().encode() == end.group(3)
            if ok:
                target = self.run / 'bridge' / 'files' / name.decode()
                target.parent.mkdir(parents=True, exist_ok=True)
                publish_bytes(target, body)
                if name == b'settings.json':
                    publish_bytes(self.run / 'bridge' / 'settings.json', body)
            raw += b' mirrored=' + (b'true' if ok else b'false')
        if raw.startswith(SETTINGS_WRITTEN):
            self.wanted.append(b'file settings.json')
        if raw.startswith(b'[Bridge] req backup result=refused reason=backup_open') and not self.recovered:
            if self.backup_boot is not None and self.backup_boot == self.boot:
                # This capture's own backup, opened earlier in this bridge boot: the capture reconnected (a bridge
                # Off -> On, a dropped socket) and asked again. Restoring here would put the boot-time files back in
                # the middle of the run (TrainingRooms docs boots 6 to 8, 2026-11-27: the CPU fighter changed and the
                # run's saves were removed). `down` restores at the end of the run.
                pass
            else:
                # A session that never restored: put the player's files back first, then open a fresh backup. Once
                # per connection: a restore that can't complete yet must not loop.
                self.recovered = True
                self.wanted.extend([b'restore', b'backup'])
        line = raw + b'\n'
        fence = None
        if self.timing is not None:
            if raw.startswith(b'[Bridge] req providers result='):
                fence = 'catalog_fence'
            elif raw.startswith(b'[Bridge] state end name='):
                fence = 'state_end'
        flushed_ns = None
        for index, log in enumerate(self.logs):
            log.write(line)
            log.flush()
            if index == 0 and fence:
                flushed_ns = time.monotonic_ns()
                end = log.tell()
        if flushed_ns is not None:
            self.timing.event(fence, flushed_ns, received_ns=received_ns, start=end - len(line), end=end)


def validate_physical_request(request, *, read_only):
    if not request or any(value < 32 or value > 126 for value in request):
        raise ValueError('physical request must be a single ASCII command')
    words = request.split()
    if not words or words[0] in (b'backup', b'restore'):
        raise ValueError('physical backup and restore belong to the lifecycle')
    if read_only:
        # A bare pos subscribes to the next fighter callback. With arguments it moves a fighter.
        simple = {b'pos', b'providers', b'caps', b'scene', b'fighters', b'speed', b'roster', b'status_names'}
        if (request in simple or request == b'bridge status' or
                words[0] in (b'state', b'state_watch', b'await', b'file', b'input_watch')):
            return
        raise ValueError('read-only console session cannot issue ' + words[0].decode())


def confirm_post_chord_main(run, device, gate, make_client=None):
    import routes
    from runner import Runner
    if not gate or hashlib.sha256(Path(gate['reference']).read_bytes()).hexdigest() != gate['sha256']:
        raise RuntimeError('cold Main admission requires the pinned post-chord still')
    client = (make_client or _client)(device)
    try:
        still = Path(run) / 'post-chord-main.png'
        reply = client.request('ui.screenshot', {'path': str(still)})
        if not reply.get('ok') or routes.match_frame(still, gate, Runner.compare_region)[0] > gate['tolerance']:
            raise RuntimeError('post-chord Main/Smash picture disagrees with the provider')
    finally:
        client.close()


def capture_bridge(run, host, port, console, stop=None, connect=socket.create_connection, retry_s=0.5,
                   heartbeat_s=2.0, idle_s=6.0, max_backoff_s=5.0, owner_pid=None, expected_boot=None,
                   run_token=None, physical_boot=None):
    """Hold the bridge's socket (reconnecting): its lines to bridge.log and the console log, the spool's requests out."""
    run = Path(run)
    spool = run / 'bridge'
    spool.mkdir(parents=True, exist_ok=True)
    # One capture per run: the bridge serves one client, so a second capture would wait unaccepted and take the spool's
    # requests (seen in Eden bridge-proof-yoga-7).
    lock = (run / 'bridge.lock').open('a+b')
    try:
        lock_exclusive(lock, blocking=False)
    except BlockingIOError:
        lock.close()
        raise SystemExit(f'refused: another capture-bridge holds {run / "bridge.lock"}') from None
    with lock, BridgeTiming(run, 'tcp') as timing, (run / 'bridge.log').open('ab') as blog, Path(console).open('ab') as clog, \
            (run / 'bridge.requests.jsonl').open('a') as sent:
        mirror = BridgeMirror(run, [blog, clog], timing)
        # Same-boot reconnect: the bridge's hello names its boot; ring lines carry ` ev=<seq>` once `events on` is
        # sent, and after a reconnect `since <cursor>` replays what was missed (or answers `result=gap`). A request
        # whose answer was lost is never sent again by the capture: the row's gate re-reads state instead.
        link = {'boot': None, 'cursor': 0, 'connects': 0}
        backoff = retry_s  # capped doubling 0.5 -> 5 s between attempts, reset by a hello
        while not (stop and stop()):
            try:
                sock = connect((host, port), timeout=3)
            except OSError:
                timing.event('connect_failed')
                time.sleep(backoff)
                backoff = min(backoff * 2, max_backoff_s)
                continue
            sock.settimeout(0.1)
            pending = b''
            link['connects'] += 1
            timing.connection = link['connects']
            timing.event('connected', offset=blog.tell())
            first_data = None
            if physical_boot is not None:
                try:
                    physical = physical_bridge.Session(sock)
                    journal = json.loads((run / 'journal.json').read_text())
                    contract = journal['bridge_contract']
                    read_only = journal['fixture_state'] == 'read_only'
                    physical.identity(**contract, expected_boot=physical_boot)
                    first_received_ns = time.monotonic_ns()
                    first_data = physical.hello_line.encode() + b'\n' + physical.pending
                    sock.settimeout(.1)
                except BaseException:
                    sock.close()
                    raise
            if owner_pid is not None or expected_boot is not None or run_token is not None:
                if owner_pid is None or (expected_boot is None and run_token is None):
                    sock.close()
                    raise RuntimeError('capture-bridge: owner pid and a run boot or token are required')
                try:
                    rows = host_os.tcp_listeners(int(port))
                except RuntimeError as error:
                    sock.close()
                    raise RuntimeError(f'capture-bridge: cannot verify listener owner for port {port}: {error}') from error
                owns = bool(rows) and all(row['pid'] == int(owner_pid) for row in rows)
                if not owns:
                    sock.close()
                    listener = '\n'.join(row['line'] for row in rows)
                    raise RuntimeError(f'capture-bridge: port {port} listener is not this run Eden pid {owner_pid}: '
                                       f'{listener.strip() or "no listener"}')
                greeting = bytearray()
                deadline = time.monotonic() + 3
                match = None
                while match is None and time.monotonic() < deadline:
                    try:
                        chunk = sock.recv(65536)
                    except socket.timeout:
                        continue
                    if not chunk:
                        break
                    first_received_ns = time.monotonic_ns()
                    greeting.extend(chunk)
                    match = HELLO_BOOT.search(greeting.rpartition(b'\n')[0])
                if match is None:
                    sock.close()
                    raise RuntimeError(f'capture-bridge: listener pid {owner_pid} did not greet this run before '
                                       'the first request')
                boot = match[1].decode()
                if expected_boot is not None and boot != str(expected_boot):
                    sock.close()
                    raise RuntimeError(f'capture-bridge: foreign bridge boot {boot} on run port {port}; '
                                       f'expected this run boot {expected_boot}; no request was sent')
                if run_token is not None:
                    identity_path = run / 'bridge-identity.json'
                    if identity_path.is_file():
                        try:
                            identity = json.loads(identity_path.read_text())
                        except (OSError, ValueError, TypeError):
                            sock.close()
                            raise RuntimeError('capture-bridge: this run bridge identity is unreadable; no request was sent')
                        if (identity.get('run_token') != run_token or identity.get('owner_pid') != int(owner_pid)
                                or identity.get('port') != int(port) or identity.get('boot') != boot):
                            sock.close()
                            raise RuntimeError(f'capture-bridge: bridge boot {boot} does not match this run identity '
                                               f'(token={run_token}, pid={owner_pid}, port={port}); no request was sent')
                    else:
                        identity_path.write_text(json.dumps({'run_token': run_token, 'owner_pid': int(owner_pid),
                                                             'port': int(port), 'boot': boot}, indent=2) + '\n')
                first_data = bytes(greeting)
            # A connection that delivers nothing is dead even without an EOF (a dropped network or a peer that closed
            # without a FIN reaching us: Eden after the bridge replaced this client): a heartbeat request after
            # `heartbeat_s` of silence, a reconnect after `idle_s`.
            last_rx, last_beat = time.monotonic(), 0.0
            disconnect = 'stop'
            try:
                # The fixture backup (D-Q12) comes first: the bridge refuses fixture requests until it is open.
                if physical_boot is None:
                    sock.sendall(b'backup\nfile settings.json\n')
                else:
                    sock.sendall(b'file settings.json\n')
                    mirror.recovered = True  # never recover a different session's backup  # the bridge greets each new client by itself
                link['resumed'] = False  # `events on` + `since` wait for this connection's hello (link_line)
                while not (stop and stop()):
                    for request, fields in timing.dequeue(spool, mirror.wanted):
                        if physical_boot is not None:
                            validate_physical_request(request, read_only=read_only)
                        sock.sendall(request + b'\n')
                        if fields is not None:
                            timing.event('send', **fields)
                        sent.write(json.dumps({'wall': time.time(), 'request': request[:80].decode('ascii', 'replace')}) + '\n')
                        sent.flush()
                    mirror.wanted.clear()
                    try:
                        if first_data is not None:
                            data, first_data = first_data, None
                            received_ns = first_received_ns
                        else:
                            data = sock.recv(65536)
                            received_ns = time.monotonic_ns()
                    except socket.timeout:
                        quiet = time.monotonic() - last_rx
                        if quiet > idle_s:
                            disconnect = 'idle'
                            blog.write(b'[Adapter] connection idle %.1f s: reconnecting\n' % quiet)
                            blog.flush()
                            break
                        if quiet > heartbeat_s and time.monotonic() - last_beat > heartbeat_s:
                            sock.sendall(b'providers\n')
                            last_beat = time.monotonic()
                            timing.event('heartbeat', bytes=len(b'providers\n'))
                        continue
                    if not data:
                        disconnect = 'eof'
                        break
                    last_rx = time.monotonic()
                    lines = (pending + data).split(b'\n')
                    pending = lines.pop()
                    for raw in lines:
                        note = link_line(link, raw)
                        if note:
                            blog.write(note + b'\n')
                            blog.flush()
                            timing.event('hello', received_ns=received_ns, offset=blog.tell())
                        if link.get('resume') is not None:
                            sock.sendall(link.pop('resume'))
                            backoff = retry_s
                        try:
                            mirror.line(raw, received_ns)
                        except (OSError, ValueError) as error:  # one bad line never stops the capture
                            blog.write(b'[Adapter] line not handled: ' + repr(error).encode() + b'\n')
                            blog.flush()
            except OSError:
                disconnect = 'io_error'
            finally:
                sock.close()
                timing.event('disconnected', reason=disconnect, offset=blog.tell())
            # A connection that ended before a valid hello (accept then EOF) backs off like a refused connect.
            time.sleep(backoff)
            backoff = min(backoff * 2, max_backoff_s)


HELLO_BOOT = re.compile(rb'\[Bridge\] hello .*?boot=(0x[0-9a-f]+) .*?reconnects=(\d+)')
EV = re.compile(rb' ev=(\d+) frame=')


def link_line(link, raw):
    """Track the boot and the confirmed event cursor. On a hello it queues `link['resume']` for this connection:
    `events on`, then for the same boot `since <last confirmed cursor>` (zero included); a new boot resets the cursor.
    Returns an `[Adapter]` note for the hello, else None."""
    m = EV.search(raw)
    if m:
        link['cursor'] = max(link['cursor'], int(m[1]))
        return None
    m = HELLO_BOOT.search(raw)
    if not m:
        return None
    boot = m[1].decode()
    same = link['boot'] == boot
    if link['boot'] is None:
        note = f'[Adapter] bridge connected boot={boot}'
    elif same:
        note = f'[Adapter] reconnect same_boot=1 boot={boot} connects={link["connects"]} cursor={link["cursor"]}'
    else:
        note = f'[Adapter] reconnect same_boot=0 boot={boot} was={link["boot"]} (the console restarted)'
        link['cursor'] = 0
    link['resume'] = b'events on\n' + (b'since %d\n' % link['cursor'] if same else b'')
    link['boot'] = boot
    return note.encode()


def capture_bridge_file(run, sd_dir, console, stop=None, poll_s=0.05):
    """The bridge's file transport (Eden's room backend: every guest socket made after the room join is a room proxy
    socket, so the host can't reach the bridge's TCP port). `sd_dir` is the instance's sdmc `ultimate/ssbu-hw-bridge`
    folder: its `stream.log` (truncated by the bridge at boot) is mirrored like the socket, and requests are handed over
    as one whole `requests.txt` (written aside, renamed in), the next batch only after the bridge took the last."""
    run, sd_dir = Path(run), Path(sd_dir)
    spool = run / 'bridge'
    spool.mkdir(parents=True, exist_ok=True)
    lock = (run / 'bridge.lock').open('a+b')
    try:
        lock_exclusive(lock, blocking=False)
    except BlockingIOError:
        lock.close()
        raise SystemExit(f'refused: another capture-bridge holds {run / "bridge.lock"}') from None
    stream, requests = sd_dir / 'stream.log', sd_dir / 'requests.txt'
    with lock, BridgeTiming(run, 'sd') as timing, (run / 'bridge.log').open('ab') as blog, Path(console).open('ab') as clog, \
            (run / 'bridge.requests.jsonl').open('a') as sent:
        mirror = BridgeMirror(run, [blog, clog], timing)
        queue = [(b'backup', None), (b'file settings.json', None)]
        offset, pending, first_line = 0, b'', None
        link = {'boot': None, 'cursor': 0, 'connects': 0}
        while not (stop and stop()):
            queue.extend(timing.dequeue(spool, mirror.wanted))
            mirror.wanted.clear()
            if queue and not requests.exists():
                publish_bytes(requests, b''.join(request + b'\n' for request, _ in queue))
                sent_ns = time.monotonic_ns()
                for r, fields in queue:
                    if fields is not None:
                        timing.event('send', sent_ns, **fields)
                    sent.write(json.dumps({'wall': time.time(), 'request': r[:80].decode('ascii', 'replace')}) + '\n')
                sent.flush()
                queue = []
            if stream.exists():
                try:
                    with stream.open('rb') as f:
                        first = f.readline(512)
                        size = os.fstat(f.fileno()).st_size
                        if first.endswith(b'\n') or len(first) == 512:
                            reset = first != first_line or size < offset
                            start = 0 if reset else offset
                            f.seek(start)
                            data = f.read(size - start)
                            received_ns = time.monotonic_ns()
                            # Drop buffered read-ahead before rechecking the identity.
                            f.seek(0, os.SEEK_END)
                            f.seek(0)
                            if f.readline(512) != first:
                                data = b''
                            else:
                                if reset:
                                    offset, pending = 0, b''
                                first_line = first
                        else:
                            data = b''
                except FileNotFoundError:
                    data = b''
                if data:
                    offset += len(data)
                    lines = (pending + data).split(b'\n')
                    pending = lines.pop()
                    for raw in lines:
                        if HELLO_BOOT.search(raw):
                            if timing.connection:
                                timing.event('disconnected', reason='new_hello', offset=blog.tell())
                            link['connects'] += 1
                            timing.connection = link['connects']
                            timing.event('connected', received_ns, offset=blog.tell())
                        note = link_line(link, raw)
                        if note:
                            blog.write(note + b'\n')
                            blog.flush()
                            queue.extend((request, None) for request in link.pop('resume').splitlines())
                            if link['connects'] > 1:
                                queue.extend([(b'backup', None), (b'file settings.json', None)])
                        try:
                            mirror.line(raw, received_ns)
                        except (OSError, ValueError) as error:
                            blog.write(b'[Adapter] line not handled: ' + repr(error).encode() + b'\n')
                            blog.flush()
            time.sleep(poll_s)
        if timing.connection:
            timing.event('disconnected', reason='stop', offset=blog.tell())


SUFFIX = re.compile(r' frame=(\d+) wall=(\d+)$')
STATE_POS = re.compile(r'\[TrainingRooms\] state pos entry=(\d+) kind=(-?\d+) x=(\S+) y=(\S+) lr=(\S+) dmg=(\S+) '
                       r'status=(-?\d+) situation=(-?\d+)')
STAGE = re.compile(r'\[Bridge\] stage id=(-?\d+)')
ROSTER = re.compile(r'\[Bridge\] roster entry=(\d+) kind=(-?\d+) nana=(true|false)')
ROSTER_REPLY = re.compile(r'\[Bridge\] req roster result=ok(?: entries=0x([0-9a-f]+))? frame=(\d+) wall=')
ITEM = re.compile(r'\[Bridge\] item entry=(\d+) held=(true|false) kind=(-?\d+)')
SPEED = re.compile(r'\[Bridge\] speed fps=(\S+) ratio=(\S+) frames=(\d+) ms=(\d+)')
STATUS_ID = re.compile(r'(FIGHTER_STATUS_KIND_[A-Z0-9_]+)=(-?\d+)')
# Protocol v2 lines (TR-independent: the bridge's own hooks).
CAPS = re.compile(r'\[Bridge\] caps proto=(\d+) (.*?) ?tr=(\S+)')
SCENE = re.compile(r'\[Bridge\] scene mode=(0x[0-9a-f]+) melee=(0x[0-9a-f]+) init=([01]) ldn=(\w+) class=(\w+)'
                   r'(?: battle=([01]) netplay=([01]))?')
FIGHTER = re.compile(r'\[Bridge\] fighter entry=(\d+) kind=(-?\d+) x=(\S+) y=(\S+) lr=(\S+) dmg=(\S+) status=(-?\d+) '
                     r'situation=(-?\d+) stock=(-?\d+) dead=(-?\d+) item=(-?\d+)')
GONE = re.compile(r'\[Bridge\] fighter entry=(\d+) gone')
INPUT = re.compile(r'\[Bridge\] input slot=(\d+) src=(\w+) buttons=(0x[0-9a-f]+) lx=(-?\d+) ly=(-?\d+) rx=(-?\d+) ry=(-?\d+)')
WATCH = re.compile(r'\[Bridge\] watch addr=(\S+) len=(\d+) val=(0x[0-9a-f]+) left=(\d+)')
# Each fresh read: its spool file, the line that answers it, and the file's bytes (speed answers with its own line;
# roster re-sends the roster lines on the next frames after its reply; status_names sends the id lines, then its reply;
# pos also needs both bodies' `state pos` lines, checked below; the v2 reads are one-line v2 spool files).
FRESH = {'pos': ('diag-pos.req', r'\[Bridge\] req pos result=', b''),
         'speed': ('bridge-speed.req', r'\[Bridge\] speed fps=', b''),
         'roster': ('bridge-roster.req', r'\[Bridge\] roster entry=', b''),
         'status': ('bridge-status.req', r'\[Bridge\] req status_names result=', b''),
         'scene': ('bridge-v2-scene.req', r'\[Bridge\] scene mode=', b'scene'),
         'fighters': ('bridge-v2-fighters.req', r'\[Bridge\] fighters entries=', b'fighters'),
         'caps': ('bridge-v2-caps.req', r'\[Bridge\] caps proto=', b'caps'),
         'status_names': ('bridge-v2-status.req', r'\[Bridge\] req status_names result=', b'status_names')}


def parse_bridge_state(lines):
    """The newest value of each native read in bridge.log lines (oldest first): B-FRAME, B-POS, B-STAGE, B-ROSTER,
    B-ITEM, B-SPEED and B-STATUS-NAMES. A key is absent until its line has been seen."""
    out = {'pos': {}, 'roster': {}, 'items': {}, 'status_ids': {}, 'fighters': {}, 'inputs': {}}
    for line in lines:
        tail = SUFFIX.search(line)
        if tail:
            out['frame'], out['wall_ms'] = int(tail.group(1)), int(tail.group(2))
        frame = tail and int(tail.group(1))
        if (m := FIGHTER.search(line)):
            g = m.groups()
            out['fighters'][int(g[0])] = {'kind': int(g[1]), 'x': float(g[2]), 'y': float(g[3]), 'lr': float(g[4]),
                                          'dmg': float(g[5]), 'status': int(g[6]), 'situation': int(g[7]),
                                          'stock': int(g[8]), 'dead': int(g[9]), 'item': int(g[10]), 'frame': frame}
        elif (m := GONE.search(line)):
            out['fighters'].pop(int(m.group(1)), None)
        elif (m := INPUT.search(line)):
            g = m.groups()
            out['inputs'].setdefault(g[1], {})[int(g[0])] = {'buttons': int(g[2], 16), 'lx': int(g[3]), 'ly': int(g[4]),
                                                              'rx': int(g[5]), 'ry': int(g[6]), 'frame': frame}
        elif (m := SCENE.search(line)):
            out['scene'] = {'mode': int(m.group(1), 16), 'melee': int(m.group(2), 16), 'init': m.group(3) == '1',
                            'ldn': m.group(4), 'class': m.group(5), 'frame': frame}
            if m.group(6) is not None:  # the game's live state (bridge since 2026-11-18 slice 3 s3-6)
                out['scene'].update(battle=m.group(6) == '1', netplay=m.group(7) == '1')
        elif (m := CAPS.search(line)):
            out['caps'] = {'proto': int(m.group(1)), 'tr': m.group(3), 'features': m.group(2).split()}
        elif (m := WATCH.search(line)):
            out['watch'] = {'addr': m.group(1), 'len': int(m.group(2)), 'val': int(m.group(3), 16), 'left': int(m.group(4)),
                            'frame': frame}
        elif (m := STATE_POS.search(line)):
            out['pos'][int(m.group(1))] = {'kind': int(m.group(2)), 'x': float(m.group(3)), 'y': float(m.group(4)),
                                           'lr': float(m.group(5)), 'dmg': float(m.group(6)), 'status': int(m.group(7)),
                                           'situation': int(m.group(8)), 'frame': tail and int(tail.group(1))}
        elif (m := STAGE.search(line)):
            out['stage'] = int(m.group(1))
        elif (m := ROSTER.search(line)):
            out['roster'][int(m.group(1))] = {'kind': int(m.group(2)), 'nana': m.group(3) == 'true'}
        elif (m := ITEM.search(line)):
            out['items'][int(m.group(1))] = {'held': m.group(2) == 'true', 'kind': int(m.group(3))}
        elif (m := SPEED.search(line)):
            out['speed'] = {'fps': float(m.group(1)), 'ratio': float(m.group(2)), 'frames': int(m.group(3)),
                            'ms': int(m.group(4))}
        elif '[TrainingRooms] cpu_ids ' in line or line.startswith('[Bridge] status_names '):
            out['status_ids'].update({name: int(v) for name, v in STATUS_ID.findall(line)})
    return out


def roster_response(lines, entries=(), *, with_frames=False):
    """The roster that answers the newest request reply in this request's log lines."""
    reply = None
    start = 0
    for index, line in enumerate(lines):
        match = ROSTER_REPLY.search(line)
        if match:
            reply, start = match, index + 1
    if reply is None:
        return None
    mask, frame = reply.group(1), int(reply.group(2))
    required = {bit for bit in range(int(mask, 16).bit_length()) if int(mask, 16) & (1 << bit)} \
        if mask is not None else set(entries)
    roster = {}
    for line in lines[start:]:
        match, tail = ROSTER.search(line), SUFFIX.search(line)
        if match and tail and int(tail.group(1)) >= frame:
            body = {'kind': int(match.group(2)), 'nana': match.group(3) == 'true'}
            if with_frames:
                body['frame'] = int(tail.group(1))
            roster[int(match.group(1))] = body
    if not required.issubset(roster) or (mask is None and not required and not roster):
        return None
    return {entry: value for entry, value in roster.items() if mask is None or entry in required}


def fighters_response(lines, *, full=False):
    """Return bodies bound to the newest complete fighters reply, or None."""
    reply = None
    start = 0
    for index, line in enumerate(lines):
        match = re.search(r'\[Bridge\] req fighters result=ok frame=(\d+)(?: |$)', line)
        if match:
            reply, start = int(match.group(1)), index + 1
    if reply is None:
        return None
    bodies = {}
    for line in lines[start:]:
        tail = SUFFIX.search(line)
        frame = int(tail.group(1)) if tail else None
        if (summary := re.search(r'\[Bridge\] fighters entries=0x([0-9a-f]+)(?: |$)', line)):
            if frame is None or frame < reply:
                return None
            mask = int(summary.group(1), 16)
            required = {bit for bit in range(mask.bit_length()) if mask & (1 << bit)}
            if not required.issubset(bodies):
                return None
            return {entry: bodies[entry] for entry in sorted(required)}
        match = FIGHTER.search(line)
        if match and frame is not None and frame >= reply:
            values = match.groups()
            bodies[int(values[0])] = {'kind': int(values[1]), 'x': float(values[2]), 'y': float(values[3]),
                                      'lr': float(values[4]), 'dmg': float(values[5]), 'status': int(values[6])}
            if full:
                bodies[int(values[0])].update(situation=int(values[7]), stock=int(values[8]), dead=int(values[9]),
                                             item=int(values[10]), frame=frame)
    return None


def fighters_now(run, cap=6.0):
    """Request and return fresh fighters bound to their reply."""
    run = Path(run)
    log = run / 'bridge.log'
    start = log.stat().st_size if log.exists() else 0
    filename, _, payload = FRESH['fighters']
    publish_bytes(run / 'bridge' / filename, payload)
    until = time.monotonic() + cap
    while True:
        if log.exists():
            with log.open('rb') as stream:
                stream.seek(start)
                lines = stream.read().decode(errors='replace').splitlines()
            result = fighters_response(lines)
            if result is not None:
                return result
        if time.monotonic() >= until:
            raise RuntimeError(f'bridge fighters: no complete answer within {cap} s')
        time.sleep(min(.1, max(0, until - time.monotonic())))


def bridge_state(run, fresh=(), cap=6.0, *, roster_entries=(), complete_fighters=False):
    """The console's state from a bridge run (`up --bridge-host`): `fresh` names (pos, speed, roster, status) are asked
    for first through the spool and must answer within `cap` s; everything else is the newest line already seen."""
    run = Path(run)
    log = run / 'bridge.log'
    start = log.stat().st_size if log.exists() else 0
    for name in fresh:
        filename, _, payload = FRESH[name]
        publish_bytes(run / 'bridge' / filename, payload)
    want = {name: re.compile(FRESH[name][1]) for name in fresh}
    if complete_fighters and 'fighters' not in want:
        raise ValueError('complete_fighters needs a fresh fighters request')
    seen, until = set(), time.monotonic() + cap
    while len(seen) < len(want):
        with log.open('rb') as f:
            f.seek(start)
            new = f.read().decode(errors='replace').splitlines()
        seen = {name for name, regex in want.items() if any(regex.search(line) for line in new)}
        if 'pos' in want and len({int(m.group(1)) for line in new if (m := STATE_POS.search(line))}) < 2:
            seen.discard('pos')
        if complete_fighters:
            fighters = fighters_response(new, full=True)
            if fighters is None:
                seen.discard('fighters')
        if 'roster' in want:
            response = roster_response(new, roster_entries, with_frames=True)
            if response is None:
                seen.discard('roster')
            else:
                seen.add('roster')
        if len(seen) < len(want):
            if time.monotonic() > until:
                raise RuntimeError(f'bridge state: no answer for {sorted(set(want) - seen)} within {cap} s')
            time.sleep(0.1)
    state = parse_bridge_state(log.read_text(errors='replace').splitlines())
    if complete_fighters:
        state['fighters'] = fighters
    if 'roster' in want:
        state['roster_frames'] = {entry: body.pop('frame') for entry, body in response.items()}
        state['roster'] = response
    return state


def bridge_bodies(run, cap=1.5):
    """Each live body's numbers for a still, in the judge's `pos` shape: the bridge's own `fighters` (protocol v2: every
    battle scene, any mod, TR or not) when its caps line serves them, else TR's `state pos` (Training only). The
    returned state's `pos` holds whichever answered and `bodies_from` says which. Without a caps line yet it asks for
    one; a slice 2 bridge never answers it, and the TR read follows."""
    log = Path(run) / 'bridge.log'
    known = parse_bridge_state(log.read_text(errors='replace').splitlines() if log.exists() else [])
    if 'caps' not in known:
        try:
            known = bridge_state(run, ('caps',), cap)
        except RuntimeError:
            known = {}
    v2 = 'fighters' in known.get('caps', {}).get('features', [])
    # A slice 3 bridge names the statuses itself (the game's own binds) once per run; TR's cpu_ids still count.
    names = ('status_names',) if v2 and 'status_names' in known.get('caps', {}).get('features', []) \
        and not known.get('status_ids') else ()
    state = bridge_state(run, (('fighters',) + names) if v2 else ('pos',), cap)
    state['bodies_from'] = 'fighters' if v2 else 'pos'
    state['pos'] = state['fighters'] if v2 else state['pos']
    return state


def wait_scene(run, cls, cap=30.0, every=0.25):
    """Wait until the bridge's scene class is `cls` (training, local_vs, menu, local_wireless, internet_online, unknown):
    a fresh `scene` read each poll, so a class already reached answers at once. Returns the scene."""
    until = time.monotonic() + cap
    scene = None
    while True:
        try:
            scene = bridge_state(run, ('scene',), cap=max(0.5, min(6.0, until - time.monotonic()))).get('scene')
        except RuntimeError:
            scene = None
        if scene and scene['class'] == cls:
            return scene
        if time.monotonic() > until:
            raise RuntimeError(f'scene class {cls} not reached within {cap} s: last {scene}')
        time.sleep(every)


def bridge_request(host, port, request, cap=60.0, connect=socket.create_connection):
    """One request on a fresh connection to the bridge (the capture is stopped first): its `[Bridge] req <verb>` reply."""
    verb = request.split()[0].encode()
    deadline = time.monotonic() + cap
    while time.monotonic() < deadline:
        try:
            sock = connect((host, port), timeout=3)
        except OSError:
            time.sleep(0.5)
            continue
        with sock:
            sock.settimeout(1.0)
            sock.sendall(request.encode() + b'\n')
            pending = b''
            while time.monotonic() < deadline:
                try:
                    data = sock.recv(65536)
                except socket.timeout:
                    continue
                if not data:
                    break
                lines = (pending + data).split(b'\n')
                pending = lines.pop()
                for line in lines:
                    if line.startswith(b'[Bridge] req ' + verb + b' '):
                        return line.decode(errors='replace')
    return None


def restore_fixture(run, journal, connect=socket.create_connection):
    """D-Q12 at Down: the bridge writes back the files it backed up at Up and reads each one back; the receipt is kept."""
    host, _, port = journal['bridge_host'].rpartition(':')
    if journal.get('physical_identity'):
        try:
            with connect((host, int(port)), timeout=5) as connection:
                physical = physical_bridge.Session(connection)
                physical.identity(**journal['bridge_contract'], expected_boot=journal['physical_identity']['boot'])
                if journal.get('fixture_state') not in ('owned', 'restore_sent'):
                    raise RuntimeError('cannot establish ownership of the open backup')
                had_ack = journal.get('restore_ack', False)
                journal['fixture_state'] = 'restore_sent'
                physical_bridge.atomic_json(Path(run) / 'journal.json', journal)
                physical.command('restore')
                reply = physical.response('[Bridge] req restore ')
                result = physical_bridge.fields(reply)
                clean = (result.get('result') == 'ok' and result.get('live_readback') == 'ok'
                         and result.get('slots_reloaded') == 'true')
                if not clean and not (had_ack and result.get('reason') == 'no_backup'):
                    raise RuntimeError(reply)
                journal['restore_ack'] = True
                physical_bridge.atomic_json(Path(run) / 'journal.json', journal)
                expected = {k: v for k, v in journal['original_hashes'].items() if not k.startswith('layouts/')}
                hashes = {name: physical.file_hash(name, allow_absent=name in SAVE_FILES) for name in expected}
                if hashes != expected:
                    raise RuntimeError('physical fixture independent readback differs from original')
                receipt = {'wall': time.time(), 'ok': True, 'state': 'restored', 'restore': reply,
                           'boot': journal['physical_identity']['boot'], 'hashes': hashes}
        except (OSError, RuntimeError, ValueError) as exc:
            receipt = {'ok': False, 'state': 'incomplete', 'restore': str(exc)}
        physical_bridge.atomic_json(Path(run) / 'bridge-restore.json', receipt)
        return receipt
    reply = bridge_request(host, int(port), 'restore', connect=connect)
    # `refused reason=no_backup` means no fixture backup is open: an earlier explicit restore already put the files back
    # and read them back (it deletes the backup only then), or none was ever opened, in which case the bridge refused
    # every fixture request. Either way nothing is outstanding (switch-hw-sol-3, 14:11Z).
    closed = bool(reply and ' result=ok ' in reply + ' ')
    absent = bool(reply and ' result=refused reason=no_backup' in reply)
    receipt = {'wall': time.time(), 'restore': reply, 'ok': closed or absent,
               'state': 'restored' if closed else 'no_open_backup' if absent else 'incomplete'}
    (Path(run) / 'bridge-restore.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def switch_remote_module(name, directory=None):
    from runner import switch_remote_dir
    source = Path(directory or switch_remote_dir()).resolve()
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    module = importlib.import_module(name)
    if Path(module.__file__).resolve().parent != source:
        raise RuntimeError(f'{name} was loaded from a different Switch Remote directory')
    return module


def _client(device, *, directory=None, capture=None):
    if not directory and not capture:
        from runner import default_client_factory
        return default_client_factory()(f'usb://{device}')
    module = switch_remote_module('switch_remote', directory)
    pad = module.make_client(f'usb://{device}', **({'capture_backend': 'obs'} if capture else {}))
    if capture is not None:
        pad.obs = capture()
    return pad


def wait_log_line(log, cap_s, start=None, poll=0.25, clock=time.monotonic):
    """The first complete line written to `log` past byte `start` (default: its size now), or None within cap_s."""
    log = Path(log)
    if start is None:
        start = log.stat().st_size if log.is_file() else 0
    until = clock() + cap_s
    while clock() < until:
        if log.is_file() and log.stat().st_size > start:
            with log.open('rb') as f:
                f.seek(start)
                line = f.readline()
            if line.endswith(b'\n'):
                return line.decode(errors='replace').rstrip()[:300]
        time.sleep(poll)
    return None


def external_log_connected(path):
    """The last connection line of another process's Skyline capture, or None. This module's capture writes
    `[capture] connected …`; switch-remote's skyline_tcplog.py writes `### <UTC> connected (#n)`."""
    path = Path(path)
    if not path.is_file():
        return None
    lines = [line for line in path.read_bytes().decode(errors='replace').splitlines()
             if line.startswith(CONNECTED) or re.match(r'### \S+ connected \(#\d+\)', line)]
    return lines[-1] if lines else None


def claim_rig(run, device, owner):
    others = holders(device)
    if others:
        raise SystemExit(f'refused: {device} is open in pid(s) {others}; one driver per console')
    CLAIM.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(CLAIM, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise SystemExit(f'refused: claim held: {CLAIM.read_text().strip()}') from None
    since = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    os.write(fd, json.dumps({'owner': owner, 'run': str(run), 'pid': os.getpid(), 'device': device,
                             'since': since}).encode())
    os.close(fd)
    journal = {'claim': str(CLAIM), 'claim_since': since, 'device': device, 'owner': owner, 'up': time.time()}
    return journal


def up(run, device, log_host, owner, allow_no_split=False, bridge_host=None, log_cap_s=30.0,
       log_file=None, pins=None, card_receipt=None, firmware='switch-pad/0.2.1', mode='pro', fixture_files=(), tr_version=None, guard_mask=None,
       own_bridge_backup=False, session_claim=None, boot_log_start=None, client_factory=None):
    if host_os.WINDOWS and (session_claim is None or client_factory is None or log_file is None):
        raise ValueError('Windows physical Up requires its configured console session and owned logger')
    make_client = client_factory or _client
    if session_claim is not None and 'session_root' in session_claim:
        require_claim(Path(run), session_claim)
        if session_claim.get('device') != device or session_claim.get('owner') != owner:
            raise RuntimeError('rig claim differs from this session')
    run = Path(run).resolve()
    run.mkdir(parents=True, exist_ok=True)
    lineup = session_spec = None
    if bridge_host:
        from parity_admission import verify_lineup, verify_pad
        if bridge_host.rpartition(':')[0].casefold() != log_host.rpartition(':')[0].casefold():
            raise ValueError('physical bridge and Skyline captures must nominate the same console host')
        if not tr_version or not guard_mask or guard_mask < 0:
            raise SystemExit('physical bridge Up needs --tr-version and a nonzero --guard-mask from the staged contract')
        if not pins or not card_receipt:
            raise SystemExit('physical bridge Up needs --pins and --card-receipt for the installed 21-plugin lineup')
        if any((run / name).exists() for name in ('journal.json', 'bridge', 'bridge.log', 'instances.json')):
            raise SystemExit('physical bridge Up needs a fresh run directory')
        session_spec = json.loads((run / 'parity-session.json').read_text())
        for field, dirname in (('layout_inventory', 'layouts'), ('save_inventory', 'saves')):
            files = session_spec.get(field)
            if not isinstance(files, dict) or not all(
                    re.fullmatch(dirname + r'/[^/\\]+\.json', k) and re.fullmatch('[0-9a-f]{64}', v)
                    for k, v in files.items()):
                raise ValueError(f'parity-session.json requires the complete baseline {field}')
        layout_inventory = session_spec['layout_inventory']
        lineup = verify_lineup(json.loads(Path(pins).read_text()), json.loads(Path(card_receipt).read_text()))
        if lineup['plugin_count'] != 21:
            raise ValueError('physical parity expects 20 released plugins plus the test bridge')
    if session_claim is None:
        journal = claim_rig(run, device, owner)
    else:
        require_claim(run, session_claim)
        if session_claim['device'] != device or session_claim['owner'] != owner:
            raise RuntimeError('rig claim differs from this session')
        journal = dict(session_claim)
        journal['session_managed'] = True
    try:
        with contextlib.closing(make_client(device)) as client:
            version = client.request('switch.version')
            if not version.get('ok'):
                raise SystemExit(f'pad did not answer VERSION: {version}')
            if bridge_host:
                status = client.request('status', {})
                if not status.get('ok'):
                    raise RuntimeError(f'pad status failed: {status}')
                journal.update(lineup=lineup, pad=verify_pad(status['result'], firmware, mode))
            still = run / 'up-still.png'
            shot = client.request('ui.screenshot', {'path': str(still)})
            if not shot.get('ok') or not still.is_file():
                raise SystemExit(f'no OBS still: {shot}')
            # Per-row files (plan session_recording.per_row_files) need OBS's manual file splitting on. Checked here,
            # read-only: neither `up` nor the runner changes OBS settings (obsws.py split-enable does, by hand).
            split = client.request('recording.split_check', {})
            journal['obs_split'] = split.get('result') if split.get('ok') else {'ok': False, 'why': split.get('error')}
            if not journal['obs_split'].get('ok') and (bridge_host or not allow_no_split):
                raise SystemExit(f'refused: OBS cannot split the recording per row: {journal["obs_split"].get("why")}. '
                                 'Fix: run obsws.py split-enable with the selected Python interpreter (then up '
                                 'again), or up --allow-no-split for a plan without "per_row_files"')
            client.request('input.reset')
        journal.update(version=version['result'], still=str(still))
        if log_file:
            # Skyline's logger takes ONE client per game boot. When another process already holds it (the card
            # installer's capture), a second capture would never connect: use that capture's file instead, and
            # prove it is the live one by its connection line, never by opening our own.
            log = Path(log_file)
            log_start = boot_log_start if boot_log_start is not None else (log.stat().st_size if log.exists() else 0)
            connected = external_log_connected(log)
            if not connected and not bridge_host:
                raise SystemExit(f'refused: {log} has no capture connection line: not a live capture')
            # With the bridge, no gate depends on the one-client Skyline logger: a missing one is only a warning.
            journal.update(log=str(log), log_external=True, log_live=(connected or '')[:200],
                           **({} if connected else {'log_warning': 'no live external logger capture (bridge gates only)'}))
        else:
            host, _, port = log_host.rpartition(':')
            log = run / 'skyline.log'
            log_start = log.stat().st_size if log.is_file() else 0  # lines from this capture on count as live
            with (run / 'capture-log.err').open('ab') as errors:
                proc = subprocess.Popen([sys.executable, '-I', str(Path(__file__).resolve()), 'capture-log', str(log),
                                         '--log-host', log_host], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=errors, **host_os.detached())
            journal.update(capture_pid=proc.pid, log=str(log), log_host=log_host)
            live = wait_log_line(log, log_cap_s, start=log_start)
            if live is None and not bridge_host:
                proc.terminate()
                raise SystemExit(f'refused: no Skyline log line in {log} within {log_cap_s:.0f} s (log gates would '
                                 f'be blind); is the console on the network and the plugin logging to {log_host}?')
            journal['log_live'] = live
            if live is None:
                # The bridge carries every gate: the logger capture keeps trying, but is not needed.
                journal['log_warning'] = f'no Skyline log line within {log_cap_s:.0f} s (bridge gates only)'
        instances = {'sw': {'socket': f'usb://{device}', 'console_log': str(log), 'skyline_log': str(log),
                            'screenshot_target': 'switch', 'hardware': True}}
        if bridge_host:
            pad = make_client(device)
            try:
                physical_bridge.cold_chord(pad, log, log_start, run, session_spec.get('cold_title'), read_only=not own_bridge_backup)
            finally:
                pad.close()
            host, _, port = bridge_host.rpartition(':')
            with physical_bridge.connect_cold(host, int(port)) as connection:
                physical = physical_bridge.Session(connection)
                contract = {'expected_tr': tr_version, 'required_guards': guard_mask, 'expected_port': int(port)}
                identity = physical.identity(**contract, cold=True, allow_main=not own_bridge_backup)
                if identity['providers']['ssbu.ui']['values'].get('screen') == 'main_menu':
                    if client_factory is None:
                        confirm_post_chord_main(run, device, session_spec.get('post_chord_main'))
                    else:
                        confirm_post_chord_main(run, device, session_spec.get('post_chord_main'), make_client)
                names = dict.fromkeys(('settings.json', *SAVE_FILES, *fixture_files, *layout_inventory))
                originals = {name: physical.file_hash(name, allow_absent=name in SAVE_FILES) for name in names}
                if any(originals[name] != digest for name, digest in layout_inventory.items()):
                    raise RuntimeError('nominated layout bytes disagree with the staged baseline')
                journal.update(layout_inventory=layout_inventory, save_inventory=session_spec["save_inventory"], layout_checkout=False)
                journal.update(bridge_host=bridge_host, bridge_contract=contract, physical_identity=identity, original_hashes=originals,
                               fixture_state='backup_requested' if own_bridge_backup else 'read_only')
                physical_bridge.atomic_json(run / 'journal.json', journal)
                if own_bridge_backup:
                    physical.command('backup')
                    backup = physical.response('[Bridge] req backup ')
                    journal['backup'] = backup
                    if physical_bridge.fields(backup).get('result') != 'ok':
                        journal['fixture_state'] = 'refused'
                        raise RuntimeError('physical fixture backup refused: ' + backup)
                    journal['fixture_state'] = 'owned'
                    physical_bridge.atomic_json(run / 'journal.json', journal)
            (run / 'bridge' / 'files').mkdir(parents=True, exist_ok=True)
            if session_claim is not None:
                # Persist the expected command before spawning. Recovery can
                # identify it even if the process dies before publishing a PID.
                journal['bridge_capture_script'] = str(Path(__file__).resolve())
                journal['bridge_capture_python'] = sys.executable
                physical_bridge.atomic_json(run / 'journal.json', journal)
            with (run / 'capture-bridge.err').open('ab') as errors:
                bridge = subprocess.Popen(bridge_capture_command(run, journal), stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=errors, **host_os.detached())
            journal.update(bridge_pid=bridge.pid, bridge_host=bridge_host)
            deadline = time.monotonic() + 20
            mirrored = run / 'bridge' / 'settings.json'
            while not mirrored.exists():
                if bridge.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError('physical capture did not complete its authenticated settings read')
                time.sleep(.1)
            if hashlib.sha256(mirrored.read_bytes()).hexdigest() != originals['settings.json']:
                raise RuntimeError('settings changed before physical fixture admission completed')
            instances['sw'].update(diag_log=str(run / 'bridge.log'), bridge_log=str(run / 'bridge.log'),
                                   settings=str(run / 'bridge' / 'settings.json'), bridge_files=str(run / 'bridge' / 'files'))
        if bridge_host:
            journal['layout_checkout'] = True  # rows become eligible to write layouts when instances.json is published
            physical_bridge.atomic_json(run / 'journal.json', journal)
            physical_bridge.atomic_json(run / 'parity-session.json', {
                **session_spec, 'lineup': lineup, 'pad': journal['pad'], 'bridge': identity,
                'layout_inventory': layout_inventory,
                'fixture_state': journal['fixture_state'],
            })
        physical_bridge.atomic_json(run / 'instances.json', instances)
    except BaseException:
        if host_os.WINDOWS:
            if journal.get('bridge_capture_script'):
                try:
                    retire_session_bridge(run, journal)
                except (OSError, RuntimeError) as error:
                    journal['capture_retire_error'] = str(error)
                else:
                    journal.pop('bridge_pid', None)
        else:
            for pid in ('bridge_pid', 'capture_pid'):
                if journal.get(pid):
                    try:
                        os.kill(journal[pid], signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    journal.pop(pid)
        physical_bridge.atomic_json(run / 'journal.json', journal)
        if session_claim is None and journal.get('fixture_state') not in ('owned', 'backup_requested'):
            CLAIM.unlink(missing_ok=True)
        else:
            held = json.loads(CLAIM.read_text())
            held['dirty'] = 'interrupted physical Up; finish Down before reusing the console'
            physical_bridge.atomic_json(CLAIM, held)
        raise
    physical_bridge.atomic_json(run / 'journal.json', journal)
    print(json.dumps({**journal, 'up': True}))


def require_claim(run, journal):
    run = Path(run)
    root = Path(journal.get('session_root', run))
    if 'session_root' in journal:
        child = run.parent == root and re.fullmatch(r'boot-[1-9][0-9]*', run.name)
        if not root.is_absolute() or root.resolve() != root or run.resolve() != run or not (run == root or child):
            raise RuntimeError('physical run is outside its owned session')
    claim = Path(journal['claim'])
    session_managed = 'session_root' in journal
    if session_managed and (claim != CLAIM or claim.resolve() != claim or not journal.get('claim_since')):
        raise RuntimeError('this session has no authoritative physical claim')
    held = json.loads(claim.read_text())
    if (Path(held['run']).resolve() != root.resolve() or held.get('owner') != journal.get('owner')
            or (session_managed and (Path(held['run']) != root or held.get('device') != journal.get('device')))
            or held.get('since') != journal.get('claim_since', held.get('since'))):
        raise RuntimeError('this run does not own the physical claim')
    return claim, held


def release_layout(run, receipt):
    run = Path(run)
    journal = json.loads((run / 'journal.json').read_text())
    claim, held = require_claim(run, journal)
    proof = json.loads(Path(receipt).read_text())
    if journal.get('session_managed'):
        raise RuntimeError('the session releases this claim after DBI checkout')
    if not journal.get('layout_checkout') and journal.get('layout_restore') == proof:
        claim.unlink()  # recover after checkout was durably recorded but unlink was interrupted
        return
    if not journal.get('layout_checkout') or not journal.get('down_result', {}).get('bridge_restore', {}).get('ok'):
        raise RuntimeError('no pending layout checkout with a verified bridge restore')
    if (proof.get('boot') != journal['physical_identity']['boot']
            or any(proof.get(key) != journal[key] for key in ('layout_inventory', 'save_inventory'))):
        raise RuntimeError('checkout requires exact course and named-save inventories for the same boot')
    journal.update(layout_checkout=False, layout_restore=proof)
    journal['down_result'].update(released=True, layout_checkout=False)
    journal['down_result'].pop('dirty', None)
    physical_bridge.atomic_json(run / 'journal.json', journal)
    claim.unlink()


def bridge_capture_command(run, journal):
    script = journal.get('bridge_capture_script', str(Path(__file__).resolve()))
    return [journal.get('bridge_capture_python', sys.executable), '-I', script, 'capture-bridge', str(run),
            '--bridge-host', journal['bridge_host'], '--physical-boot', journal['physical_identity']['boot'],
            '--console', journal['log']]


def session_bridge_pids(run, journal):
    if (not journal.get('session_managed') or journal.get('fixture_state') != 'read_only'
            or not journal.get('physical_identity', {}).get('boot')):
        return []
    expected = bridge_capture_command(run, journal)
    if host_os.WINDOWS:
        return windows_capture_pids(expected)
    return [pid for pid, argv in host_os.process_commands() if argv[1:] == expected[1:]]


def windows_capture_pids(command):
    expected = subprocess.list2cmdline(command)
    return [pid for pid, argv in host_os.process_commands() if argv == expected]


def stop_windows_capture(marker, command):
    # The exact child observes its own sidecar before connecting or reconnecting.
    # Never use a signal by PID on Windows; an unrelated process can reuse it.
    physical_bridge.atomic_json(marker, {'stop': True})
    until = time.monotonic() + 12
    while windows_capture_pids(command):
        if time.monotonic() >= until:
            raise RuntimeError('owned physical capture did not acknowledge its Windows stop marker')
        time.sleep(.15)


def retire_session_bridge(run, journal):
    pids = session_bridge_pids(run, journal)
    if host_os.WINDOWS and journal.get('session_managed') and journal.get('fixture_state') == 'read_only':
        require_claim(run, journal)
        stop_windows_capture(run / 'bridge.stop', bridge_capture_command(run, journal))
        return pids
    if not pids:
        return []
    require_claim(run, journal)
    for pid in pids:
        try:
            fd = os.pidfd_open(pid)
        except ProcessLookupError:
            continue
        try:
            if pid in session_bridge_pids(run, journal):
                signal.pidfd_send_signal(fd, signal.SIGTERM)
        except ProcessLookupError:
            pass
        finally:
            os.close(fd)
    until = time.monotonic() + 5
    while session_bridge_pids(run, journal):
        if time.monotonic() >= until:
            raise RuntimeError('owned physical bridge capture did not stop')
        time.sleep(.05)
    return pids


def down(run, *, client_factory=None):
    run = Path(run)
    journal = json.loads((run / 'journal.json').read_text())
    require_claim(run if 'session_root' in journal else run.resolve(), journal)
    run = run.resolve()
    out = {'down': True}
    if host_os.WINDOWS and (not journal.get('session_managed') or client_factory is None):
        raise ValueError('Windows physical Down requires its configured console session')
    if journal.get('session_managed') and journal.get('fixture_state') == 'read_only':
        stopped = retire_session_bridge(run, journal)
        if stopped:
            out['bridge_stopped'] = stopped
        journal.pop('bridge_pid', None)
    try:
        with contextlib.closing((client_factory or _client)(journal['device'])) as client:
            out['reset'] = client.request('input.reset').get('ok')
            # A session recording this run's runner started and didn't stop (it crashed or was killed): stop it. Only
            # that one: OBS is shared, so a recording without our open start in recording.jsonl is never touched.
            log = run / 'out' / 'recording.jsonl'
            if not journal.get('session_managed') and log.is_file():
                events = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
                # per_row_files logs a "clip" event after the stop: look at the last start/stop, not the last line
                bounds = [e.get('event') for e in events if e.get('event') in ('start', 'stop')]
                if bounds and bounds[-1] == 'start':
                    stopped = client.request('recording.session_stop', {})
                    out['session_stop'] = stopped.get('result') if stopped.get('ok') else stopped.get('error')
                    journal['session_recording'] = out['session_stop']
    except Exception as error:  # noqa: BLE001 - Down always continues to the release
        out['reset_error'] = repr(error)
    for key, label in (('capture_pid', 'capture_stopped'), ('bridge_pid', 'bridge_stopped')):
        pid = journal.get(key)
        if pid:
            if journal.get('physical_identity'):
                owner_args = ('capture-bridge', str(run)) if key == 'bridge_pid' else ('capture-log', journal['log'])
                if not host_os.argv_has(pid, str(Path(__file__).resolve()), *owner_args):
                    out[label] = 'owned process gone'
                    journal.pop(key, None)
                    continue
            try:
                os.kill(pid, signal.SIGTERM)
                out[label] = pid
            except ProcessLookupError:
                out[label] = 'gone'
            if journal.get('physical_identity'):
                journal.pop(key, None)
    if journal.get('fixture_state') == 'read_only':
        out['bridge_restore'] = {'ok': True, 'state': 'read_only', 'sent': False}
    elif journal.get('bridge_host'):
        time.sleep(1.0)  # the bridge accepts the next client once the capture's connection has closed
        out['bridge_restore'] = restore_fixture(run, journal)
    claim = Path(journal['claim'])
    ours = claim.is_file() and json.loads(claim.read_text()).get('run') == journal.get('session_root', str(run))
    restored = not journal.get('bridge_host') or out['bridge_restore']['ok']
    if ours and journal.get('session_managed'):
        out.update(released=False, checkout='session owns the DBI checkout')
        physical_bridge.atomic_json(claim, {**json.loads(claim.read_text()), 'dirty': out['checkout']})
    elif ours and restored and journal.get('layout_checkout'):
        out.update(released=False, layout_checkout=True, dirty='awaiting complete externally restored layout inventory')
        held = json.loads(claim.read_text())
        held['dirty'] = out['dirty']
        physical_bridge.atomic_json(claim, held)
    elif ours and restored:
        claim.unlink()
        out['released'] = True
    else:
        out['released'] = False
    if ours and not restored:
        # The player's TR files may still hold fixture data: the console stays claimed until `restore` succeeds.
        held = json.loads(claim.read_text())
        held['dirty'] = f"fixture restore incomplete: {out['bridge_restore'].get('restore')}"
        claim.write_text(json.dumps(held, indent=2) + '\n')
        out['dirty'] = held['dirty']
    journal['down'] = time.time()
    journal['down_result'] = out
    physical_bridge.atomic_json(run / 'journal.json', journal)
    print(json.dumps(out))
    if out.get('layout_checkout'):
        raise SystemExit('bridge fixture restored; layout checkout pending: use release-layout with the complete restored inventory')
    if out.get('dirty'):
        raise SystemExit(f"down: {out['dirty']}; the claim stays until `switch_hw.py restore {run}` succeeds")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('up')
    p.add_argument('run')
    p.add_argument('--device', default=DEFAULT_DEVICE)
    p.add_argument('--log-host', default=DEFAULT_LOG)
    p.add_argument('--owner', default=os.environ.get('USER', 'runner'))
    p.add_argument('--allow-no-split', action='store_true',
                   help='go up even when OBS cannot split the recording per row (plans without per_row_files)')
    p.add_argument('--bridge-host', default=None,
                   help=f'HOST[:PORT] of the ssbu-hw-bridge NRO (port {BRIDGE_PORT} when omitted)')
    p.add_argument('--pins', help='staged card-pins.json')
    p.add_argument('--card-receipt', help='installed 21-plugin readback receipt')
    p.add_argument('--tr-version', help='required TR runtime semantic version from staged contract')
    p.add_argument('--guard-mask', type=lambda raw: int(raw, 0), help='minimum required bridge guards from staged contract')
    p.add_argument('--firmware', default='switch-pad/0.2.1')
    p.add_argument('--mode', choices=('pro', 'gc'), default='pro')
    p.add_argument('--own-bridge-backup', action='store_true', help='explicitly acquire a new bridge fixture backup on a closed fixture')
    p.add_argument('--fixture-file', action='append', default=[], help='additional existing fixture file to hash before/after')
    p.add_argument('--log-file', help="another process's live Skyline capture (the logger takes one client per "
                                      'boot): use it instead of opening a connection')
    p = sub.add_parser('down')
    p.add_argument('run')
    p = sub.add_parser('release-layout', help='verify complete restored layout inventory and release claim')
    p.add_argument('run')
    p.add_argument('--receipt', required=True)
    p = sub.add_parser('capture-log')
    p.add_argument('file')
    p.add_argument('--log-host', default=DEFAULT_LOG)
    p = sub.add_parser('restore', help='put back the TR files the bridge backed up (also done by down)')
    p.add_argument('run')
    p = sub.add_parser('state', help="a bridge run's console state (B-POS, FRAME, STAGE, ROSTER, ITEM, SPEED, STATUS) as JSON")
    p.add_argument('run')
    p.add_argument('--fresh', default='', help='comma list of pos,speed,roster,status,scene,fighters,caps to ask for first')
    p.add_argument('--cap', type=float, default=6.0)
    p = sub.add_parser('capture-bridge')
    p.add_argument('run')
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument('--bridge-host')
    source.add_argument('--bridge-files', help="the instance's sdmc ultimate/ssbu-hw-bridge folder (file transport)")
    p.add_argument('--console', required=True)
    p.add_argument('--physical-boot')
    p.add_argument('--owner-pid', type=int)
    p.add_argument('--linux-guest', nargs=3, metavar=('PID', 'START', 'HOST_BOOT'),
                   help='Linux lifecycle guest leader identity for the lifetime of this reader')
    p.add_argument('--expected-boot')
    p.add_argument('--run-token')
    args = parser.parse_args(argv)
    if getattr(args, 'bridge_host', None) and ':' not in args.bridge_host:
        args.bridge_host = f'{args.bridge_host}:{BRIDGE_PORT}'
    if args.cmd == 'up':
        up(args.run, args.device, args.log_host, args.owner, args.allow_no_split, args.bridge_host,
           log_file=args.log_file, pins=args.pins, card_receipt=args.card_receipt, firmware=args.firmware,
           mode=args.mode, fixture_files=args.fixture_file, tr_version=args.tr_version, guard_mask=args.guard_mask, own_bridge_backup=args.own_bridge_backup)
    elif args.cmd == 'down':
        down(args.run)
    elif args.cmd == 'release-layout':
        release_layout(args.run, args.receipt)
    elif args.cmd == 'restore':
        journal = json.loads((Path(args.run) / 'journal.json').read_text())
        require_claim(args.run, journal)
        if journal.get('fixture_state') == 'read_only':
            raise SystemExit('read-only admission owns no bridge backup')
        if journal.get('physical_identity') and not journal.get('down'):
            raise SystemExit('stop the owned captures with Down before retrying physical restore')
        receipt = restore_fixture(args.run, journal)
        print(json.dumps(receipt))
        claim = Path(journal['claim'])
        if not receipt['ok']:
            raise SystemExit('restore failed; the claim stays')
        if journal.get('layout_checkout'):
            journal.setdefault('down_result', {})['bridge_restore'] = receipt
            physical_bridge.atomic_json(Path(args.run) / 'journal.json', journal)
            raise SystemExit('bridge fixture restored; layout checkout pending')
        if claim.is_file() and json.loads(claim.read_text()).get('dirty') and json.loads(claim.read_text()).get('run') == str(Path(args.run)):
            claim.unlink()
    elif args.cmd == 'state':
        print(json.dumps(bridge_state(args.run, [f for f in args.fresh.split(',') if f], args.cap), indent=2))
    elif args.cmd == 'capture-bridge':
        if args.bridge_host and not args.owner_pid and not args.physical_boot:
            if args.bridge_host.rpartition(':')[0] not in ('localhost', '127.0.0.1', '::1'):
                raise SystemExit('remote TCP capture needs the physical Up admission and boot identity')
        if args.physical_boot:
            run = Path(args.run)
            journal = json.loads((run / 'journal.json').read_text())
            require_claim(run, journal)
            if (args.bridge_host != journal.get('bridge_host') or args.physical_boot != journal['physical_identity']['boot']
                    or journal.get('fixture_state') not in ('read_only', 'owned')):
                raise RuntimeError('physical capture does not match admitted endpoint and fixture ownership')
        stopping = []
        signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
        with host_os.capture_guest_exited(args.linux_guest) as guest_exited:
            if args.bridge_files:
                capture_bridge_file(args.run, args.bridge_files, args.console, stop=lambda: bool(stopping) or guest_exited())
            else:
                host, _, port = args.bridge_host.rpartition(':')
                marker = Path(args.run) / 'bridge.stop'
                capture_bridge(args.run, host, int(port), args.console,
                               stop=lambda: bool(stopping) or guest_exited() or (host_os.WINDOWS and marker.exists()),
                               owner_pid=args.owner_pid, expected_boot=args.expected_boot, run_token=args.run_token, physical_boot=args.physical_boot)
    else:
        host, _, port = args.log_host.rpartition(':')
        stopping = []
        signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
        marker = Path(args.file).with_suffix('.stop')
        capture_log(args.file, host, int(port),
                    stop=lambda: bool(stopping) or (host_os.WINDOWS and marker.exists()))


if __name__ == '__main__':
    main()
