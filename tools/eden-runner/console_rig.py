"""Owned Switch rig, recorder and bridge lifecycle for a console session."""
import contextlib
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import console_navigation
import host_os
import parity_admission
import physical_bridge
import switch_hw
from portable_lock import lock_exclusive

COUNTERS = ('outputSkippedFrames', 'outputTotalFrames', 'renderSkippedFrames', 'renderTotalFrames')
MIN_RECORDING_FREE = 60_000_000_000
OBS_COMMAND = '/usr/bin/obs'
OBS_WEIGHT = '10000'
OBS_PROPERTIES = ('LoadState', 'ActiveState', 'Transient', 'MainPID', 'InvocationID', 'CPUWeight')
CRASH = re.compile(rb'\b(panicked at|kernel panic|data abort|fatal error|crash dump|unmapped (access|read|write))\b', re.I)


def _open_obs(source, directory=None, url=None):
    obsws = switch_hw.switch_remote_module('obsws', directory)
    if url is None:
        client = obsws.ObsClient()
    else:
        _, password = obsws.load_credentials()
        client = obsws.ObsClient(url=url, password=password)
    return obsws.ObsCapture(client, source=source)


def _windows_obs_endpoint(config):
    try:
        url = urlsplit(config.get('websocket_url', 'ws://127.0.0.1:4455'))
        if (url.scheme == 'ws' and url.hostname in ('127.0.0.1', '::1') and url.port
                and not url.username and not url.password and url.path in ('', '/')
                and not url.query and not url.fragment):
            return url.geturl(), url.port
    except (TypeError, ValueError):
        pass
    raise ValueError('Windows OBS websocket_url must use a local loopback address and a port')


def validate_platform(config):
    if not host_os.WINDOWS:
        return
    if not re.fullmatch(r'COM[1-9][0-9]*', config.get('device', ''), re.I):
        raise ValueError('Windows rig.device must name a controller COM port (for example COM4)')
    pins = config['obs'].get('executable') or {}
    path = Path(pins.get('path', ''))
    if not path.is_absolute() or path.suffix.lower() != '.exe' or not path.is_file():
        raise ValueError('Windows obs.executable.path must name the installed absolute OBS executable')
    with path.open('rb') as contents:
        if hashlib.file_digest(contents, 'sha256').hexdigest() != pins.get('sha256'):
            raise ValueError('Windows OBS executable does not match the configured SHA-256')
    _windows_obs_endpoint(config['obs'])


def _windows_obs_identity(config):
    _, port = _windows_obs_endpoint(config)
    listeners = {row['pid'] for row in host_os.tcp_listeners(port)}
    if len(listeners) != 1:
        raise RuntimeError('start the configured idle OBS and its local WebSocket before running the rig')
    pid = next(iter(listeners))
    process = next((p for p in host_os.windows_processes(include_birth=True) if p['pid'] == pid), {})
    image = process.get('exe')
    declared = Path(config['executable']['path']).resolve()
    if (not image or Path(image).resolve() != declared or not process.get('created')
            or {row['pid'] for row in host_os.tcp_listeners(port)} != {pid}):
        raise RuntimeError('OBS WebSocket does not have the configured executable and process identity')
    return {'pid': pid, 'created': process['created'], 'image': str(declared), 'port': port}


def _read_json(value):
    return value if isinstance(value, (dict, list)) else json.loads(Path(value).read_text(encoding='utf-8'))


def _user_command(*argv):
    return subprocess.run(argv, timeout=15, capture_output=True, text=True)


def _unit_status(unit):
    result = _user_command('/usr/bin/systemctl', '--user', 'show', unit,
                           *(f'--property={name}' for name in OBS_PROPERTIES))
    props = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if props.get('LoadState') == 'not-found':
        return props
    if result.returncode or not all(name in props for name in OBS_PROPERTIES):
        raise RuntimeError('could not verify the OBS user unit')
    return props


def _counter_snapshot(client, config):
    values = client.request('GetStats')
    if not all(type(values.get(key)) is int and values[key] >= 0 for key in COUNTERS):
        raise RuntimeError('OBS did not provide valid cumulative frame counters')
    return {'wall': time.time(), 'scene': config['scene'], 'source': config['source'],
            **{key: values[key] for key in COUNTERS}}


class _Client:
    """Canonical runner control interface on the already claimed physical rig."""
    def __init__(self, rig, pad):
        self.rig = rig
        self.pad = pad

    def request(self, method, params=None):
        with self.rig._obs_lock:
            self.rig._owned()
            self.rig._healthy()
            params = params or {}
            if method == 'ui.screenshot':
                return {'ok': True, 'result': self.rig._obs().handle(method, params)}
            if method.startswith('recording.'):
                return {'ok': True, 'result': self.rig._row_recording(method, params)}
            return self.pad.request(method, params)

    def close(self):
        if self.pad is not None:
            pad, self.pad = self.pad, None
            if self.rig._pad is self:
                self.rig._pad = None
            pad.close()


class RigAdapter:
    def __init__(self, config, out, *, grant_session=None):
        self.config = dict(config)
        if grant_session is not None and Path(out).resolve() != Path(grant_session).resolve() / 'fallback':
            raise ValueError('only the exact session fallback may reuse the DBI grant')
        self.dbi_mode = console_navigation.dbi_mode(config, grant_session or out)
        self.root = Path(out).resolve() / 'rig'
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'session-state.json'
        self.state = {}
        self._lock = None
        self._recorder = None
        self._pad = None
        self._logger = None
        self._obs_lock = threading.RLock()
        self._watch_stop = threading.Event()
        self._watch_thread = None
        self.run = self.root
        console_navigation.validate_profile(config['navigation_profile'])

    @property
    def boot_log(self):
        return self.run / 'skyline.log'

    def _save(self):
        physical_bridge.atomic_json(self.path, self.state)

    def _boot(self):
        return self.state.setdefault('boots', {}).setdefault(self.run.name, {})

    def _owned(self):
        if self._lock is None or not self.state.get('claim') or self.state.get('released'):
            raise RuntimeError('this process does not hold the console session claim')
        return switch_hw.require_claim(self.run, self.state['claim'])

    def claim(self, *, existing=False):
        if self._lock is not None:
            self._owned()
            return self.state['claim']
        lock = (self.root / 'session.lock').open('a+b')
        try:
            lock_exclusive(lock, blocking=False)
            self.state = _read_json(self.path) if self.path.is_file() else {}
            if self.state.get('released'):
                raise RuntimeError('this console session was already released')
            boot = self.state.get('boot')
            if boot:
                if not isinstance(boot, str) or not re.fullmatch(r'boot-[1-9][0-9]*', boot):
                    raise RuntimeError('persisted boot is outside the console session')
                self.run = self.root / boot
            claim = self.state.get('claim')
            owner, device = self.config['owner'], self.config['device']
            if claim:
                if (claim['owner'], claim['device'], claim.get('session_root')) != (owner, device, str(self.root)):
                    raise RuntimeError('persisted claim differs from the private console configuration')
                switch_hw.require_claim(self.run, claim)
            elif existing:
                raise RuntimeError('no persisted console claim to reopen for checkout')
            else:
                claim = switch_hw.claim_rig(self.root, device, owner)
                self.state['claim'] = {**claim, 'session_root': str(self.root)}
                self._save()
        except BaseException:
            lock.close()
            raise
        self._lock = lock
        if existing and self.state.get('obs', {}).get('path') and not self.state['obs'].get('finalized'):
            self._check_service(self.state.get('obs_service') or {})
            self._active_recorder()
            self._start_monitor()
        return self.state['claim']

    def _obs(self):
        self._owned()
        if self._recorder is None:
            self._recorder = self._connect_obs()
        recorder = self._recorder
        cfg = self.config['obs']
        scene = recorder.client.request('GetCurrentProgramScene').get('currentProgramSceneName')
        items = recorder.client.request('GetSceneItemList', {'sceneName': scene}).get('sceneItems', [])
        if host_os.WINDOWS:
            inputs = recorder.client.request('GetInputList').get('inputs', [])
            capture_names = {item.get('inputName') for item in inputs if item.get('inputKind') == 'dshow_input'}
            names = [item.get('sourceName') for item in items
                     if item.get('sceneItemEnabled') and item.get('sourceName') in capture_names]
        else:
            names = [item.get('sourceName') for item in items if item.get('sceneItemEnabled')
                     and item.get('inputKind') in ('v4l2_input', 'v4l2_input_source')]
        if scene != cfg['scene'] or names != [cfg['source']]:
            raise RuntimeError('OBS program is not the selected physical Switch capture')
        directory = recorder.client.request('GetRecordDirectory').get('recordDirectory')
        if not directory or Path(directory).resolve() != Path(cfg['directory']).resolve():
            raise RuntimeError('OBS output directory differs from the authorized directory')
        return recorder

    def _connect_obs(self):
        cfg = self.config['obs']
        directory = self.config.get('switch_remote_dir')
        if not host_os.WINDOWS:
            return _open_obs(cfg['source'], directory)
        receipt = self.state['obs_service']
        self._check_service(receipt)
        recorder = _open_obs(cfg['source'], directory, _windows_obs_endpoint(cfg)[0])
        try:
            self._check_service(receipt)
        except BaseException:
            recorder.client.close()
            raise
        return recorder

    def _stats(self):
        return _counter_snapshot(self._obs().client, self.config['obs'])

    def _obs_unit(self):
        label = hashlib.sha256(os.fsencode(self.root)).hexdigest()[:16]
        return f'hw-console-obs-{label}.service'

    def _check_service(self, receipt):
        if host_os.WINDOWS:
            current = _windows_obs_identity(self.config['obs'])
            if receipt.get('backend') != 'operator-obs' or current != receipt.get('identity'):
                raise RuntimeError('Windows OBS does not match this session ownership')
            return current
        current = _unit_status(self._obs_unit())
        if (receipt.get('unit') != self._obs_unit() or not receipt.get('invocation')
                or current.get('InvocationID') != receipt['invocation']
                or current.get('Transient') != 'yes' or current.get('CPUWeight') != OBS_WEIGHT
                or current.get('ActiveState') != 'active'
                or not host_os.argv_has(int(current['MainPID']), OBS_COMMAND)):
            raise RuntimeError('OBS user unit does not match this session ownership')
        return current

    def _start_service(self):
        self._owned()
        receipt = self.state.get('obs_service')
        if receipt:
            self._check_service(receipt)
            return
        if host_os.WINDOWS:
            validate_platform(self.config)
            self.state['obs_service'] = {'backend': 'operator-obs',
                                         'identity': _windows_obs_identity(self.config['obs'])}
            self._save()
            return
        unit = self._obs_unit()
        if _unit_status(unit).get('LoadState') != 'not-found':
            raise RuntimeError('OBS user unit already exists without a session receipt')
        existing = _user_command('/usr/bin/pgrep', '-u', str(os.getuid()), '-x', 'obs')
        if existing.returncode != 1:
            raise RuntimeError('a separate OBS process is already running or could not be excluded')
        args = ['/usr/bin/systemd-run', '--user', '--collect', '--service-type=exec', f'--unit={unit}',
                f'--property=CPUWeight={OBS_WEIGHT}']
        for key in ('DISPLAY', 'WAYLAND_DISPLAY', 'XAUTHORITY'):
            if os.environ.get(key):
                args.append(f'--setenv={key}={os.environ[key]}')
        self.state['obs_service'] = {'unit': unit, 'starting_wall': time.time()}
        self._save()
        started = _user_command(*args, OBS_COMMAND)
        if started.returncode:
            raise RuntimeError('could not start the owned OBS user unit')
        current = _unit_status(unit)
        receipt = {**self.state['obs_service'], 'invocation': current.get('InvocationID'),
                   'initial_pid': current.get('MainPID'), 'cpu_weight': OBS_WEIGHT}
        self._check_service(receipt)
        self.state['obs_service'] = receipt
        self._save()

    def _stop_service(self):
        receipt = self.state['obs_service']
        if receipt.get('stopped'):
            return
        self._check_service(receipt)
        if host_os.WINDOWS:
            if self._obs().client.request('GetRecordStatus').get('outputActive') is not False:
                raise RuntimeError('Windows OBS is not idle after the owned recording closed')
            receipt.update(stopped=True, stopped_wall=time.time())
            self._save()
            return
        result = _user_command('/usr/bin/systemctl', '--user', 'stop', receipt['unit'])
        current = _unit_status(receipt['unit'])
        if result.returncode or not (current.get('LoadState') == 'not-found' or (
                current.get('InvocationID') == receipt['invocation']
                and current.get('ActiveState') == 'inactive' and current.get('MainPID') == '0')):
            raise RuntimeError('owned OBS user unit did not verify stopped')
        receipt.update(stopped=True, stopped_wall=time.time())
        self._save()

    def _recording_free(self):
        return shutil.disk_usage(Path(self.config['obs']['directory']).resolve()).free

    def _healthy(self):
        fault = self.state.get('recording_fault')
        if fault:
            raise RuntimeError(f"console recording stopped: {fault['reason']}")
        if self.state.get('navigation_stop'):
            raise RuntimeError('a native screen stop is awaiting operator handback')

    def _monitor(self, ready):
        config = self.config['obs']
        try:
            recorder = self._connect_obs()
            try:
                with (self.root / 'obs-stats.jsonl').open('a', encoding='utf-8', buffering=1) as log:
                    while not self._watch_stop.is_set():
                        tick = time.monotonic()
                        stats = _counter_snapshot(recorder.client, config)
                        free = self._recording_free()
                        log.write(json.dumps({**stats, 'free_bytes': free}) + '\n')
                        if free < MIN_RECORDING_FREE:
                            self._disk_stop(free, recorder, stats)
                            return
                        ready.set()
                        self._watch_stop.wait(max(0, 1 + tick - time.monotonic()))
            finally:
                recorder.client.close()
        except Exception as error:
            with self._obs_lock:
                self.state.setdefault('recording_fault', {'reason': str(error), 'wall': time.time()})
                self._save()
        finally:
            ready.set()

    def _disk_stop(self, free, recorder, stats):
        with self._obs_lock:
            if self._watch_stop.is_set():
                return
            fault = {'reason': 'free space below 60 GB on the OBS output volume', 'free_bytes': free,
                     'wall': time.time()}
            self.state['recording_fault'] = fault
            self._save()
            self._owned()
            self._check_service(self.state['obs_service'])
            # The monitor uses its own websocket but stops only the current owned output.
            recording = self.state['obs']
            if recording.get('finalized'):
                return
            file = self._movie(recording['path'])
            if file.stat().st_ino != recording['inode'] or Path(recorder.newest_output() or '') != file:
                raise RuntimeError('disk guard could not identify the owned output')
            recorder.current_file = str(file)
            result = recorder.handle('recording.session_stop', {})
            fault['stop'] = result
            if (result.get('finalized') is True and result.get('was_active') is True
                    and result.get('path') == str(file) and not result.get('late_paths')):
                recording.update(result, final_obs=stats)
            self._save()

    def _start_monitor(self):
        if self._watch_thread is None:
            ready = threading.Event()
            self._watch_stop.clear()
            self._watch_thread = threading.Thread(target=self._monitor, args=(ready,), daemon=True)
            self._watch_thread.start()
            if not ready.wait(timeout=8):
                raise RuntimeError('OBS statistics monitor did not acknowledge startup')
        self._healthy()

    def _stop_monitor(self):
        if self._watch_thread is not None:
            self._watch_stop.set()
            self._watch_thread.join(timeout=10)
            if self._watch_thread.is_alive():
                raise RuntimeError('OBS statistics monitor did not stop')
            self._watch_thread = None

    def _movie(self, path):
        if not isinstance(path, str) or not path:
            raise RuntimeError('OBS did not identify the owned output file')
        file = Path(path)
        directory = Path(self.config['obs']['directory']).resolve()
        if file.resolve().parent != directory or file.resolve() != file or file.suffix.lower() != '.mp4':
            raise RuntimeError('OBS output is outside the authorized MP4 directory')
        return file

    def _active_recorder(self):
        recorder = self._obs()
        recording = self.state.get('obs') or {}
        path = recording.get('path')
        if not path or recording.get('finalized'):
            raise RuntimeError('the session has no admitted active recorder')
        file = self._movie(path)
        status = recorder.client.request('GetRecordStatus')
        current = recorder.current_file
        if not status.get('outputActive') or status.get('outputPaused'):
            raise RuntimeError('owned OBS recording was stopped or paused')
        if not file.is_file() or file.stat().st_ino != recording.get('inode'):
            raise RuntimeError('owned OBS output inode differs from its receipt')
        if current is None:
            # After a client restart, rebind only the exact retained inode and newest output.
            latest = recorder.newest_output()
            if Path(latest or '') != file:
                raise RuntimeError('cannot rebind the owned OBS output after interruption')
            recorder.current_file = path
        elif current != path:
            raise RuntimeError('native OBS output no longer matches its ownership receipt')
        if hasattr(recorder.client, 'pump'):
            recorder.client.pump(0)
            changed = recorder.client.take_events('RecordStateChanged')
            changed = [event for event in changed if not (
                event['data'].get('outputState') == 'OBS_WEBSOCKET_OUTPUT_STARTING'
                and recording['starting_wall'] <= event['wall'] <= recording['started_wall'])]
            splits = recorder.client.take_events('RecordFileChanged')
            if changed or splits:
                raise RuntimeError('OBS output changed outside this console session')
        return recorder

    def start_obs(self):
        self._owned()
        self._healthy()
        if self._recording_free() < MIN_RECORDING_FREE:
            raise RuntimeError('console recording requires at least 60 GB free on the OBS output volume')
        self._start_service()
        until = time.monotonic() + 30
        while self._recorder is None:
            try:
                self._recorder = self._connect_obs()
            except (ConnectionError, OSError):
                if time.monotonic() >= until:
                    raise RuntimeError('owned OBS did not expose its configured websocket')
                time.sleep(.25)
        recorder = self._obs()
        if self.state.get('obs', {}).get('path'):
            self._active_recorder()
            self._start_monitor()
            return self.state['obs']
        if recorder.client.request('GetRecordStatus').get('outputActive'):
            raise RuntimeError('OBS is already recording another output')
        stats = self._stats()
        self.state['obs'] = {'starting_wall': stats['wall']}
        self._save()
        started = recorder.handle('recording.session_start', {'idle_cap': 0.5})
        path = self._movie(started.get('path'))
        if started.get('already_active') is not False:
            raise RuntimeError('OBS start did not establish ownership')
        # Preserve the same output inode as an additional reconciliation fact after a client loss.
        deadline = time.monotonic() + 3
        while not path.is_file() and time.monotonic() < deadline:
            time.sleep(.05)
        self.state['obs'].update(started, inode=path.stat().st_ino, obs=stats)
        self._save()
        self._start_monitor()
        return self.state['obs']

    def _split(self, params):
        recorder = self._active_recorder()
        old = self.state['obs']['path']
        result = recorder.handle('recording.session_split', params)
        if (result.get('active') is not True or result.get('split_ok') is not True or result.get('late_paths')
                or result.get('prev_path') != old or result.get('new_path') == old
                or not any(item.get('path') == old and item.get('finalized') is True
                           for item in result.get('closed', []))):
            raise RuntimeError('OBS did not establish the next owned file boundary')
        path = self._movie(result.get('new_path'))
        self.state['obs'].update(path=str(path), inode=path.stat().st_ino)
        self.state.setdefault('splits', []).append(result)
        self._save()
        return result

    def _row_recording(self, method, params):
        recorder = self._active_recorder()
        if method == 'recording.session_start':
            if self.state.get('rows_recording'):
                raise RuntimeError('another console packet has an open recorder interval')
            self.state['rows_recording'] = True
            self._save()
            return {**self.state['obs'], 'already_active': True}
        if method == 'recording.session_ensure':
            return {'active_before': True, 'restarted': False, 'path': self.state['obs']['path']}
        if method == 'recording.session_split':
            before = self._stats()
            return {**self._split(params), 'obs': before}
        if method == 'recording.session_mark':
            result = recorder.handle(method, params)
            return {**result, 'obs': self._stats()}
        if method == 'recording.session_stop':
            split = self._split({'label': 'console rows ended', 'cap_s': 10})
            self.state['rows_recording'] = False
            self._save()
            return {'path': split['prev_path'], 'stopped_wall': split['file_wall'], 'finalized': True,
                    'was_active': True, 'late_paths': [], 'obs': self._stats()}
        if method in ('recording.status', 'recording.split_check'):
            return recorder.handle(method, params)
        raise RuntimeError(f'physical rows must use the owned continuous recorder, got {method}')

    def _new_pad(self, device):
        directory = self.config.get('switch_remote_dir')
        if host_os.WINDOWS:
            return switch_hw._client(device, directory=directory, capture=self._obs)
        return switch_hw._client(device, directory=directory) if directory else switch_hw._client(device)

    @contextlib.contextmanager
    def _verified_pad(self):
        self._owned()
        pad = self._new_pad(self.config['device'])
        try:
            status = pad.request('status', {})
            if status.get('ok') is not True:
                raise RuntimeError('physical pad status did not verify')
            parity_admission.verify_pad(status['result'], self.config['firmware'], self.config['mode'])
            if pad.request('input.reset', {}).get('ok') is not True:
                raise RuntimeError('cannot verify physical pad neutral')
            yield pad
        finally:
            pad.close()

    def _navigate(self, operation, route, *, context=None):
        if route in console_navigation.DBI_PAD_ROUTES and self.dbi_mode != 'session-authorized-pad':
            raise ValueError('pad-driven DBI needs recorded authorization for this session')
        self._healthy()
        self._owned()
        self._active_recorder()
        if self.state.get('navigation_stop'):
            raise RuntimeError('a native screen stop is awaiting operator handback')
        def navigate(client):
            return console_navigation.Navigator(client, self.config['navigation_profile'],
                                                self.run).route(route, context=context)
        try:
            if route in console_navigation.OPERATOR_PROMPTS:
                result = navigate(_Client(self, None))
            elif self._pad is None:
                with self._verified_pad() as pad:
                    result = navigate(_Client(self, pad))
                    if pad.request('input.reset', {}).get('ok') is not True:
                        raise RuntimeError('cannot verify the physical pad returned to neutral')
            elif (route == 'join-failure' and context == 'join-request'
                  or route in ('leave', 'leave-guest', 'leave-list-back') and context == 'ordered-leave'):
                result = navigate(self._pad)
            else:
                raise RuntimeError('close the row input client before native navigation')
        except console_navigation.NavigationBlocked as blocked:
            self.state['navigation_stop'] = blocked.evidence
            self._save()
            raise
        self._boot()[operation] = result
        self._save()
        return result

    def resume_checkout(self):
        """After an explicit recovery invocation, observe the current scene before admitting checkout."""
        stop = self.state.get('navigation_stop')
        if not stop:
            return
        self._owned()
        self._healthy()
        self._active_recorder()
        pad = self._new_pad(self.config['device'])
        try:
            result = console_navigation.Navigator(_Client(self, pad), self.config['navigation_profile'],
                                                  self.run).route('observe-checkout-screen')
        finally:
            pad.close()
        if (result['state'] == 'ftp-active' and self._boot().get('launch')
                and not self.witnessed_software_close()):
            raise RuntimeError('live FTP has no witnessed software Close for this boot')
        self.state.setdefault('checkout_handbacks', []).append({'stop': stop, 'observed': result})
        del self.state['navigation_stop']
        self._save()
        return result

    def dismiss_dialog(self, route, *, context):
        if console_navigation.DIALOG_CONTEXT.get(route) != context or not context:
            raise ValueError('native dialog route needs an authorized, explicitly ordered context')
        return self._navigate(route, route, context=context)

    def join_failure(self, seat, reason):
        if seat != 'sw' or not reason:
            raise ValueError('join failure requires a physical guest and recorded reason')
        return self.dismiss_dialog('join-failure', context='join-request')

    def open_dbi(self):
        route = 'operator-expose-sd' if self.dbi_mode == 'operator-exposed' else 'home-dbi-sd-ftp'
        return self._navigate('open_dbi', route)

    def _start_skyline(self):
        boot = self._boot()
        command = [sys.executable, '-I', '-B', str(Path(switch_hw.__file__).resolve()), 'capture-log',
                   str(self.boot_log), '--log-host', self.config['log_host']]
        if host_os.WINDOWS and 'logger_command' in boot:
            if boot['logger_command'] != command or self.boot_log.with_suffix('.stop').exists():
                raise RuntimeError('owned Skyline capture command changed or has already stopped')
            matches = switch_hw.windows_capture_pids(command)
            if len(matches) != 1 or boot.get('logger', matches[0]) != matches[0]:
                raise RuntimeError('owned Skyline capture was lost; reconcile before launch')
            boot['logger'] = matches[0]
            self._save()
            return
        if 'logger' in boot:
            pid = boot['logger']
            if host_os.argv_has(pid, str(Path(switch_hw.__file__).resolve()), 'capture-log', str(self.boot_log)):
                return
            raise RuntimeError('owned Skyline capture was lost; reconcile before launch')
        self.run.mkdir(parents=True, exist_ok=True)
        self.boot_log.touch(exist_ok=True)
        boot['boot_log_start'] = self.boot_log.stat().st_size
        if host_os.WINDOWS:
            boot['logger_command'] = command
            self._save()
        with (self.run / 'capture-log.err').open('ab') as errors:
            self._logger = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                            stderr=errors, **host_os.detached())
        boot['logger'] = self._logger.pid
        self._save()
        if self._logger.poll() is not None:
            raise RuntimeError('Skyline capture stopped before game launch')

    def _stop_skyline(self):
        boot = self._boot()
        pid = boot.get('logger')
        argv = (str(Path(switch_hw.__file__).resolve()), 'capture-log', str(self.boot_log))
        if host_os.WINDOWS:
            command = boot.get('logger_command')
            if command:
                expected = [sys.executable, '-I', '-B', *argv, '--log-host', self.config['log_host']]
                if command != expected:
                    raise RuntimeError('refusing to stop a different Skyline capture')
                switch_hw.stop_windows_capture(self.boot_log.with_suffix('.stop'), command)
                boot.pop('logger_command')
            elif pid:
                raise RuntimeError('owned Skyline capture has no saved Windows command')
        elif pid and host_os.argv_has(pid, *argv):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            until = time.monotonic() + 5
            while host_os.argv_has(pid, *argv) and time.monotonic() < until:
                if self._logger is not None and self._logger.pid == pid:
                    self._logger.poll()
                time.sleep(.05)
            if host_os.argv_has(pid, *argv):
                raise RuntimeError('owned Skyline capture did not stop')
        boot.pop('logger', None)
        if not self.boot_log.is_file() or not self.boot_log.stat().st_size:
            self._save()
            return {'clean': False, 'issue': 'no retained Skyline output'}
        with self.boot_log.open('rb') as source:
            source.seek(boot.get('boot_log_start', 0))
            matches = [line.decode('utf-8', errors='replace').strip()[:400] for line in source if CRASH.search(line)]
            source.seek(0)
            digest = hashlib.file_digest(source, 'sha256').hexdigest()
        result = {'clean': not matches, 'sha256': digest, 'bytes': self.boot_log.stat().st_size, 'matches': matches}
        physical_bridge.atomic_json(self.run / 'close-log.json', result)
        self._save()
        return result

    def launch(self):
        self._active_recorder()
        self._start_skyline()
        if self.dbi_mode == 'operator-exposed':
            self._navigate('operator_home', 'operator-exit-dbi')
            return self._navigate('launch', 'launch-game-from-home')
        return self._navigate('launch', 'dbi-exit-launch-game')

    def admit(self, *, card_receipt=None, parity_session=None):
        self._owned()
        if 'launch' not in self._boot():
            raise RuntimeError('admission needs the verified fresh stock launch')
        self._active_recorder()
        cfg = self.config
        spec = _read_json(parity_session or cfg['parity_session'])
        physical_bridge.atomic_json(self.run / 'parity-session.json', spec)
        receipt = card_receipt or cfg['card_receipt']
        client = {'client_factory': self._new_pad} if host_os.WINDOWS or cfg.get('switch_remote_dir') else {}
        switch_hw.up(self.run, cfg['device'], cfg['log_host'], cfg['owner'], bridge_host=cfg['bridge_host'],
                     log_file=self.boot_log, pins=cfg['pins'], card_receipt=receipt, firmware=cfg['firmware'],
                     mode=cfg['mode'], fixture_files=cfg.get('fixture_files', []), tr_version=cfg['tr_version'],
                     guard_mask=cfg['guard_mask'], own_bridge_backup=False, session_claim=self.state['claim'],
                     boot_log_start=self._boot().get('boot_log_start', 0), **client)
        journal, instances = self.run / 'journal.json', self.run / 'instances.json'
        raw = _read_json(journal)
        if raw.get('fixture_state') != 'read_only' or not raw.get('physical_identity', {}).get('boot'):
            raise RuntimeError('the physical boot lacks read-only bridge admission')
        result = {'instances': str(instances), 'journal': str(journal), 'boot': raw['physical_identity']['boot']}
        self._boot()['admission'] = result
        self._save()
        return result

    def runner_client(self, socket):
        self._owned()
        if str(socket) != f"usb://{self.config['device']}":
            raise RuntimeError('physical row client does not name the owned USB pad')
        if self._pad is not None:
            return self._pad
        client = _Client(self, self._new_pad(self.config['device']))
        self._pad = client
        return client

    def down(self):
        self._owned()
        if self._pad is not None:
            self._pad.close()
            self._pad = None
        journal = self.run / 'journal.json'
        record = _read_json(journal) if journal.is_file() else {}
        boot = self._boot()
        if (boot.get('launch') and not boot.get('admission') and not record.get('physical_identity')
                and not record.get('bridge_pid') and not record.get('capture_pid')
                and not self.state.get('rows_recording')):
            # A preceding setter can have admitted the bridge, while this
            # title stopped before it did. Software Close still verifies pad
            # neutrality and the SD-only state before checkout.
            if record:
                if record.get('session_managed') is not True:
                    raise RuntimeError('incomplete bridge journal does not belong to the session')
                switch_hw.require_claim(self.run, record)
            outcome = {'bridge_admitted': False, 'boot': self.run.name}
            boot['down_without_admission'] = outcome
            self._save()
            return outcome
        if not record:
            raise RuntimeError('no owned bridge lifecycle journal')
        if self.state.get('rows_recording'):
            # Finalize the owned movie but preserve the packet's interruption and missing row marks.
            final = self._row_recording('recording.session_stop', {})
            self._boot()['interrupted_recording'] = final
            self._save()
        result = record.get('down_result', {})
        if result.get('reset') is not True or result.get('released') is not False:
            client = {'client_factory': self._new_pad} if host_os.WINDOWS or self.config.get('switch_remote_dir') else {}
            switch_hw.down(self.run, **client)
            result = _read_json(journal)['down_result']
        if (result.get('released') is not False or result.get('reset') is not True
                or result.get('bridge_restore', {}).get('sent') is not False):
            raise RuntimeError('Down did not keep the console claim and verify neutral pad')
        self._boot()['down'] = result
        self._save()
        return result

    def witnessed_software_close(self):
        boot = self._boot()
        software = boot.get('close_game', {})
        combined = boot.get('close_to_dbi', {})
        return ((software.get('route'), software.get('state')) == ('close-game-to-home', 'home-smash')
                or (combined.get('route'), combined.get('state')) ==
                ('game-home-close-dbi-sd-ftp', 'ftp-active'))

    def close_to_dbi(self):
        self._owned()
        journal = self.run / 'journal.json'
        if journal.is_file():
            switch_hw.retire_session_bridge(self.run, _read_json(journal))
        boot = self._boot()
        prior = boot.get('close_to_dbi', {})
        if self.witnessed_software_close() and prior.get('state') == 'ftp-active':
            self._navigate('close_sd_rechecked', 'observe-active-ftp')
            result = prior
        elif self.dbi_mode == 'operator-exposed':
            if not self.witnessed_software_close():
                self._navigate('close_game', 'close-game-to-home')
            result = self._navigate('close_to_dbi', 'operator-expose-sd')
        else:
            result = self._navigate('close_to_dbi', 'game-home-close-dbi-sd-ftp')
        result['skyline'] = self._stop_skyline()
        self._save()
        return result

    def cold_restart(self, *, parity_session=None, card_receipt=None):
        self._owned()
        boot = self._boot()
        if not boot.get('admission'):
            raise RuntimeError('cold restart needs an admitted source boot')
        self.down()
        closed = boot.get('close_to_dbi')
        if closed is None:
            closed = self.close_to_dbi()
        if not closed.get('skyline', {}).get('clean'):
            raise RuntimeError('Skyline close evidence could not qualify a fresh boot')
        number = self.state.get('boot_index', 1) + 1
        next_run = self.root / f'boot-{number}'
        next_run.mkdir()
        self.state.update(boot=next_run.name, boot_index=number)
        self.run = next_run
        self._save()
        self.launch()
        return self.admit(parity_session=parity_session, card_receipt=card_receipt)

    def finish_home(self):
        route = 'operator-exit-dbi' if self.dbi_mode == 'operator-exposed' else 'dbi-exit-home'
        return self._navigate('home', route)

    def stop_obs(self):
        self._owned()
        self._stop_monitor()
        if self.state.get('obs', {}).get('finalized'):
            self._stop_service()
            return self.state['obs']
        self._check_service(self.state['obs_service'])
        recorder = self._active_recorder()
        stats = self._stats()
        stopped = recorder.handle('recording.session_stop', {})
        if (stopped.get('was_active') is not True or stopped.get('finalized') is not True
                or stopped.get('path') != self.state['obs']['path'] or stopped.get('late_paths')):
            raise RuntimeError('OBS shutdown did not finalize the exact owned output')
        self.state['obs'].update(stopped, final_obs=stats)
        self._save()
        self._stop_service()
        return self.state['obs']

    def release_before_install(self):
        """Retire a setup whose only card operation was reading its baseline."""
        claim, _ = self._owned()
        root = self.root.parent
        if (self.state.get('boot') or self._boot().get('launch') or self._boot().get('logger') or self._boot().get('logger_command')
                or any((root / name).exists() for name in ('bridge-add', 'installed.json'))
                or (self.root / 'journal.json').exists()):
            raise RuntimeError('bridge installation or title activity requires full checkout')
        recording = self.state.get('obs', {})
        service = self.state.get('obs_service', {})
        if recording.get('path'):
            self.stop_obs()
        elif service and not service.get('stopped'):
            # A lost Start reply leaves the output owner unknown. Keep the
            # claim until that recording is reconciled, even though SD was read-only.
            self._check_service(service)
            if self._obs().client.request('GetRecordStatus').get('outputActive') is not False:
                raise RuntimeError('cannot retire OBS with an unidentified recording')
            self._stop_service()
        return self._release_claim(claim, {'phase': 'before-install', 'card_writes': False})

    def release(self, checkout):
        claim, _ = self._owned()
        if checkout.get('verified') is not True:
            raise RuntimeError('verified card checkout is required to release the rig')
        for key, relative, field in (('plugins', 'bridge-remove/journal.json', 'phase'),
                                     ('fixtures', 'data/restore.json', 'operation')):
            path = Path(checkout.get(key) or '')
            expected = self.root.parent / relative
            if path != expected or path.resolve() != path or not path.is_file():
                raise RuntimeError(f'checkout lacks the session-owned {key} journal')
            journal = _read_json(path)
            if (not isinstance(journal, list) or not journal or not isinstance(journal[-1], dict)
                    or journal[-1].get(field) != 'verified'
                    or (key == 'plugins' and (not isinstance(journal[0], dict) or journal[0].get('mode') not in ('remove', 'unchanged')))):
                raise RuntimeError(f'checkout {key} transaction has no terminal verification')
        boot = self._boot()
        if (not boot.get('home') or boot.get('logger') or boot.get('logger_command') or not self.state.get('obs', {}).get('finalized')
                or not self.state.get('obs_service', {}).get('stopped')):
            raise RuntimeError('HOME, Skyline and OBS checkout are incomplete')
        if boot.get('admission') and not boot.get('down'):
            raise RuntimeError('bridge Down is incomplete')
        for directory in (self.root, *sorted(self.root.glob('boot-*'))):
            if directory != self.root and not re.fullmatch(r'boot-[1-9][0-9]*', directory.name):
                continue
            journal = directory / 'journal.json'
            if directory.resolve() == directory and journal.is_file() and switch_hw.session_bridge_pids(
                    directory, _read_json(journal)):
                raise RuntimeError('owned bridge capture is still running')
        return self._release_claim(claim, checkout)

    def _release_claim(self, claim, checkout):
        self.state['checkout'] = {key: str(value) if isinstance(value, Path) else value for key, value in checkout.items()}
        self._save()
        claim.unlink()
        self.state['released'] = True
        self._save()
        self.close()
        return {'released': True, 'checkout': self.state['checkout']}

    def close(self):
        """Close local handles; physical state and ownership remain journaled for checkout."""
        if self._pad is not None:
            self._pad.close()
            self._pad = None
        self._stop_monitor()
        if self._recorder is not None:
            self._recorder.client.close()
            self._recorder = None
        if self._lock is not None:
            self._lock.close()
            self._lock = None

