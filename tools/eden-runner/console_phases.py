"""Keep the admitted Switch session and its recorder supervisor alive across CLI commands."""

from contextlib import contextmanager
import codecs
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback
import uuid

import host_os
from parity_admission import require_switch_session_targets
from portable_lock import lock_exclusive


MODES = ('up', 'run', 'down')
_TICK = 0.1


def _child(directory, name):
    path = directory / name
    if path.resolve() != path:
        raise RuntimeError('Switch owner journal contains a redirected path: ' + name)
    return path


def _read(path):
    try:
        return json.loads(path.read_bytes())
    except FileNotFoundError:
        return None


def _write(path, value):
    temporary = _child(path.parent, '.' + path.name + '-' + uuid.uuid4().hex)
    with temporary.open('xb') as stream:
        stream.write((json.dumps(value) + '\n').encode('utf-8'))
    temporary.replace(path)


@contextmanager
def _lock(path, *, wait=False):
    with path.open('a+b') as stream:
        try:
            lock_exclusive(stream, blocking=wait)
        except BlockingIOError:
            yield False
        else:
            yield True


@contextmanager
def _pending_file(directory):
    # On Windows the reader must close the file before the controller replaces or unlinks it.
    with _lock(_child(directory, 'request.lock'), wait=True):
        yield _child(directory, 'request.json')


def _request(directory):
    with _pending_file(directory) as path:
        record = _read(path)
    if record is None:
        return None
    if (not isinstance(record, dict) or set(record) != {'id', 'mode', 'log_offset'}
            or not isinstance(record['id'], str) or not re.fullmatch('[a-f0-9]{32}', record['id'])
            or record['mode'] not in MODES or type(record['log_offset']) is not int or record['log_offset'] < 0):
        raise RuntimeError('invalid local Switch owner request')
    return record


def _response_path(directory, request):
    return _child(directory, request['id'] + '.json')


def _response(directory, request):
    result = _read(_response_path(directory, request))
    if result is not None and (not isinstance(result, dict) or result.get('id') != request['id']
                               or result.get('mode') != request['mode'] or type(result.get('status')) is not int):
        raise RuntimeError('Switch owner response belongs to another request')
    return result


def _finish(directory, request, status):
    _write(_response_path(directory, request), {**request, 'status': status})


def _active(directory):
    with _lock(_child(directory, 'owner.lock')) as held:
        return not held


def _follow(directory, request, child=None):
    """Forward the current phase log, including attended pickup and failure messages."""
    offset = request['log_offset']
    decoder = codecs.getincrementaldecoder('utf-8')('replace')

    def emit(*, final=False):
        nonlocal offset
        log = _child(directory, 'owner.log')
        if log.is_file():
            with log.open('rb') as stream:
                stream.seek(offset)
                payload = stream.read()
                offset += len(payload)
        else:
            payload = b''
        if text := decoder.decode(payload, final=final):
            print(text, end='', flush=True)

    while True:
        result = _response(directory, request)
        if result is not None:
            emit(final=True)
            return result['status']
        if ((child is None or child.poll() is not None)
                and not _active(directory)):
            # The worker may have written the response immediately before releasing its lock.
            result = _response(directory, request)
            emit(final=True)
            return result['status'] if result is not None else None
        emit()
        time.sleep(_TICK)


def _worker_args(run, request_id):
    code = ('import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); '
            'from console_phases import _production_worker; '
            'raise SystemExit(_production_worker(Path(sys.argv[2]),sys.argv[3]))')
    return [sys.executable, '-I', '-B', '-X', 'utf8', '-u', '-c', code, str(Path(__file__).resolve().parent),
            str(run), request_id]


def _worker(run, initial, open_owner):
    directory = _child(run, 'console-owner')
    with _lock(_child(directory, 'owner.lock')) as held:
        if not held:
            return 1
        request = _request(directory)
        started = _child(directory, 'started.json')
        if (request is None or request['id'] != initial or request['mode'] != 'up'
                or _response(directory, request) is not None or started.exists()):
            return 1
        _write(started, {'pid': os.getpid(), 'initial_request': initial})
        status = 1
        try:
            with open_owner(run) as owner:
                status = owner.phase('up')
                if status == 0:
                    _finish(directory, request, status)
                    while True:
                        request = _request(directory)
                        if request is None or _response(directory, request) is not None:
                            time.sleep(_TICK)
                            continue
                        if request['mode'] == 'down':
                            status = owner.phase('down')
                            break
                        if request['mode'] == 'run':
                            try:
                                status = owner.phase('run')
                            except Exception:
                                traceback.print_exc()
                                status = 1
                        else:
                            print('Switch owner is already up', file=sys.stderr, flush=True)
                            status = 1
                        _finish(directory, request, status)
        except Exception:
            traceback.print_exc()
            status = 1
        if request is not None and _response(directory, request) is None:
            _finish(directory, request, status)
        return status


def _production_worker(run, initial):
    from console_session import open_eden_owner

    return _worker(run, initial, open_eden_owner)


def _recover(run, directory):
    """Use journaled recovery only with kernel-confirmed exclusive owner access."""
    from console_session import eden_phase

    with _lock(_child(directory, 'owner.lock')) as held:
        if not held:
            raise RuntimeError('the original Switch owner is active; wait for its Down receipt')
        if request := _request(directory):
            if _response(directory, request) is None:
                _finish(directory, request, 1)
            with _pending_file(directory) as path:
                path.unlink()
        return eden_phase('down', run)


def execute(mode, out):
    """Send a fixed phase to the durable local owner of this prepared session."""
    if mode not in MODES:
        raise ValueError('unknown Switch owner phase ' + mode)
    run = Path(out).resolve()
    if not _child(run, 'session.json').is_file():
        raise RuntimeError('prepare the Switch session with new before running ' + mode)
    require_switch_session_targets(_read(_child(run, 'session.json')), run)
    directory = _child(run, 'console-owner')
    directory.mkdir(mode=0o700, exist_ok=True)
    with _lock(_child(directory, 'command.lock')) as held:
        if not held:
            raise RuntimeError('another command is attached to this Switch owner')
        if request := _request(directory):
            pending = _follow(directory, request)
            if pending is None:
                if mode == 'down':
                    return _recover(run, directory)
                raise RuntimeError('the Switch owner stopped before acknowledging its last phase; use down')
            if request['mode'] == 'down':
                # The reply comes after the owner closes; take the lock once to fence release of the process' handle.
                with _lock(_child(directory, 'owner.lock'), wait=True):
                    pass
            with _pending_file(directory) as path:
                path.unlink()
            if request['mode'] == mode:
                return pending

        active = _active(directory)
        if mode == 'down' and not active:
            return _recover(run, directory)
        if mode == 'run' and not active:
            raise RuntimeError('run requires a live Switch owner; use down to recover an interrupted session')
        if mode == 'up' and (active or _child(directory, 'started.json').exists()):
            raise RuntimeError('the Switch owner already used this run; use down or prepare a fresh run')

        log_path = _child(directory, 'owner.log')
        with log_path.open('ab') as log:
            request = {'id': uuid.uuid4().hex, 'mode': mode, 'log_offset': log.tell()}
            with _pending_file(directory) as path:
                _write(path, request)
            child = None
            if mode == 'up':
                child = subprocess.Popen(_worker_args(run, request['id']), stdin=subprocess.DEVNULL,
                                         stdout=log, stderr=subprocess.STDOUT, **host_os.detached())

        status = _follow(directory, request, child)
        if status is None:
            if mode == 'down':
                return _recover(run, directory)
            raise RuntimeError('the Switch owner exited without a phase receipt; use down')
        if mode == 'down':
            with _lock(_child(directory, 'owner.lock'), wait=True):
                pass
        with _pending_file(directory) as path:
            path.unlink()
        return status
