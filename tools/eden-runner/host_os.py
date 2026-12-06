"""Host-specific process, listener and filesystem operations."""

import ctypes
import json
import os
import re
import signal
import select
from contextlib import contextmanager
import stat
import subprocess
import time
from ctypes import wintypes
from pathlib import Path

WINDOWS = os.name == 'nt'


def _runs_root(windows):
    return Path('C:/home/intpa/eden-runs' if windows else '/home/intpa/eden-runs')


RUNS_ROOT = _runs_root(WINDOWS)
_POWERSHELL = r'C:\Program Files\PowerShell\7\pwsh.exe'


def _run(argv, run):
    try:
        result = run(argv, capture_output=True, text=True, timeout=20)
    except FileNotFoundError as error:
        raise RuntimeError(f'{argv[0]} is not available') from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'{argv[0]} failed: timed out') from error
    except OSError as error:
        raise RuntimeError(f'{argv[0]} failed: {error}') from error
    if result.returncode:
        raise RuntimeError(f'{argv[0]} failed: {result.stderr or result.stdout}')
    return result.stdout


def tcp_listeners(port, run=subprocess.run):
    if WINDOWS:
        text = _run(['netstat', '-ano', '-p', 'TCP'], run)
        rows = []
        for line in text.splitlines():
            fields = line.split()
            if (len(fields) >= 5 and fields[0].upper() == 'TCP'
                    and fields[1].endswith(f':{port}')
                    and fields[2] in ('0.0.0.0:0', '[::]:0')):
                try:
                    pid = int(fields[-1])
                except ValueError:
                    continue
                rows.append({'pid': pid, 'line': line})
        return rows
    text = _run(['ss', '-H', '-ltnp', f'sport = :{port}'], run)
    rows = []
    for line in text.splitlines():
        pids = re.findall(r'pid=(\d+)', line)
        rows.extend({'pid': int(pid), 'line': line} for pid in pids)
        if not pids:
            rows.append({'pid': None, 'line': line})
    return rows


def capture_owner(control_log, instance):
    """Return the Linux lifecycle's authority for this seat. Standalone instances have no claim."""
    if WINDOWS or not control_log:
        return None
    directory = Path(control_log).resolve().parent
    journal_path = directory.parent / 'lifecycle.json'
    metadata_path = directory / 'run.json'
    metadata = json.loads(metadata_path.read_text()) if metadata_path.is_file() else {}
    if not journal_path.is_file() and 'unit' not in metadata:
        return None
    journal = json.loads(journal_path.read_text())
    token = journal.get('token')
    if not re.fullmatch('[0-9a-f]{32}', str(token)) or not re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,20}', instance):
        raise RuntimeError('Invalid Linux capture journal identity')
    unit = f'eden-life-{token}-{instance}.service'
    items = [item for item in journal['instances'] if item['key'] == instance]
    if (len(items) != 1 or not items[0]['launch_intent'] or Path(items[0]['run']).resolve() != directory
            or items[0]['unit'] != unit or metadata.get('unit') != unit or metadata.get('token') != token):
        raise RuntimeError('Linux guest journal does not match this capture instance')
    owners = [entry for entry in items[0]['owned_pids'] if entry in metadata['owned_pids']]
    return {'guest_unit': unit, 'capture_unit': f'eden-bridge-{token}-{instance}.service',
            'run_token': token, 'owners': owners}


def _capture_systemd(argv):
    result = subprocess.run(argv, timeout=20, capture_output=True, text=True)
    fields = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    if result.returncode and not (argv[:3] == ['systemctl', '--user', 'show'] and fields.get('LoadState') == 'not-found'):
        raise RuntimeError(f'{argv[0]}: {result.stderr.strip() or result.stdout.strip()}')
    return fields


def _capture_unit(unit):
    return _capture_systemd(['systemctl', '--user', 'show', '--property=LoadState,ActiveState,MainPID,Requisite,After', unit])


def _linux_birth(pid):
    try:
        fields = Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()
        if fields[0] != 'Z':
            return {'pid': pid, 'start': fields[19], 'boot': Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
    except (FileNotFoundError, ProcessLookupError):
        pass
    return None


def _linux_argv(pid):
    return [os.fsdecode(part) for part in Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0') if part]


@contextmanager
def capture_guest_exited(identity):
    """Pin the original Linux process once, before the adapter can read or submit a request."""
    if identity is None:
        yield lambda: False
        return
    pid, start, boot = identity
    fd = os.pidfd_open(int(pid))
    try:
        if _linux_birth(int(pid)) != {'pid': int(pid), 'start': start, 'boot': boot}:
            raise RuntimeError('Capture guest was replaced before the reader started')
        poll = select.poll()
        poll.register(fd, select.POLLIN)
        yield lambda: bool(poll.poll(0))
    finally:
        os.close(fd)


def claimed_reader(owner, argv, directory, locked):
    """A transient service follows its live guest, even when the row service exits or its receipt write is interrupted."""
    guest, unit = owner['guest_unit'], owner['capture_unit']
    current = _capture_unit(guest)
    main = int(current.get('MainPID') or 0)
    birth = _linux_birth(main) if main else None
    if current.get('ActiveState') != 'active' or birth not in owner['owners'] or not birth:
        raise RuntimeError('Linux capture guest leader does not match the claimed live process')
    argv = [*argv, '--linux-guest', str(main), birth['start'], birth['boot']]
    state = _capture_unit(unit)
    if state.get('LoadState') == 'not-found':
        if locked:
            raise RuntimeError('Bridge lock held without its claimed reader service')
        _capture_systemd(['systemd-run', '--user', '--quiet', '--collect', '--service-type=exec',
                          '--expand-environment=no', '--unit=' + unit, '--property=Requisite=' + guest,
                          '--property=After=' + guest, '--property=StandardOutput=null',
                          '--property=StandardError=append:' + str(directory / 'capture.stderr.log').replace('%', '%%'),
                          '--', *argv])
        state = _capture_unit(unit)
    pid = int(state.get('MainPID') or 0)
    if (state.get('ActiveState') != 'active' or not pid or state.get('Requisite', '').split() != [guest]
            or guest not in state.get('After', '').split() or _linux_argv(pid) != argv):
        raise RuntimeError('Existing Linux bridge reader has a different guest, process or transport')
    latest = _capture_unit(guest)
    if latest.get('ActiveState') != 'active' or int(latest.get('MainPID') or 0) != main or _linux_birth(main) != birth:
        raise RuntimeError('Linux guest changed while starting its bridge reader')
    return {'pid': pid, 'capture_unit': unit, 'guest_unit': guest, 'run_token': owner['run_token'],
            'guest_identity': birth}


def stop_claimed_reader(owner, receipt, directory):
    """Signal only this unit's verified process; even PID reuse between checking and signalling cannot redirect it."""
    if not owner or any(owner[key] != receipt.get(key) for key in ('capture_unit', 'guest_unit', 'run_token')):
        raise RuntimeError('Bridge reader receipt does not match the lifecycle journal')
    state = _capture_unit(owner['capture_unit'])
    pid = int(state.get('MainPID') or 0)
    if not pid:
        return {'pid': receipt['pid'], 'stopped': False, 'why': 'not running'}
    if pid != receipt['pid']:
        raise RuntimeError('Bridge reader PID no longer matches its receipt')
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return {'pid': pid, 'stopped': False, 'why': 'not running'}
    try:
        argv = _linux_argv(pid)
        if (state.get('Requisite', '').split() != [owner['guest_unit']]
                or owner['guest_unit'] not in state.get('After', '').split()
                or ['capture-bridge', str(directory)] not in map(list, zip(argv, argv[1:]))
                or argv[-4:] != ['--linux-guest', str(receipt['guest_identity']['pid']),
                                 receipt['guest_identity']['start'], receipt['guest_identity']['boot']]
                or receipt['guest_identity'] not in owner['owners']
                or int(_capture_unit(owner['capture_unit']).get('MainPID') or 0) != pid):
            raise RuntimeError('Refusing to stop a different bridge reader')
        signal.pidfd_send_signal(fd, signal.SIGTERM)
    except (FileNotFoundError, ProcessLookupError):
        return {'pid': pid, 'stopped': False, 'why': 'not running'}
    finally:
        os.close(fd)
    return {'pid': pid, 'stopped': True}


def detached():
    return {'creationflags': 0x8 | 0x200 | 0x01000000} if WINDOWS else {'start_new_session': True}


def python_flags():
    return ['-X', 'utf8'] if WINDOWS else []


def argv_has(pid, *needles, run=subprocess.run):
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return None
    if WINDOWS:
        command = f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"
        text = _run([_POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', command], run).strip()
        return all(needle in text for needle in needles) if text else None
    try:
        parts = Path(f'/proc/{int(pid)}/cmdline').read_bytes().split(b'\0')
    except OSError:
        return None
    return all(os.fsencode(needle) in parts for needle in needles)


def windows_processes(run=subprocess.run, *, include_birth=False):
    birth = ',CreationDate' if include_birth else ''
    command = ('Get-CimInstance Win32_Process | '
               f'Select-Object ProcessId,ParentProcessId,Name,CommandLine,ExecutablePath{birth} | '
               'ConvertTo-Json -Compress')
    try:
        text = _run([_POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', command], run)
        values = json.loads(text)
        if isinstance(values, dict):
            values = [values]
        if not isinstance(values, list):
            raise ValueError('expected process list')
        return [{'pid': int(p['ProcessId']), 'ppid': int(p['ParentProcessId']), 'name': p['Name'],
                 'command': p['CommandLine'], 'exe': p['ExecutablePath'],
                 **({'created': p['CreationDate']} if include_birth else {})} for p in values]
    except (RuntimeError, ValueError, TypeError, KeyError) as exc:
        raise OSError(f'cannot read Windows processes: {exc}') from exc


def process_commands(proc=Path('/proc')):
    if WINDOWS:
        return [(item['pid'], item['command'] or '') for item in windows_processes()]
    result = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            command = (entry / 'cmdline').read_bytes()
        except OSError:
            continue  # gone meanwhile, or not ours to read: one such process must not hide the others
        result.append((int(entry.name), [os.fsdecode(part) for part in command.split(b'\0') if part]))
    return result


def windows_busy_path(root):
    """Command lines do not include every open file or current directory. Probe sharing without changing the tree."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    until = time.monotonic() + 20
    pending = [Path(root)]
    while pending:
        path = pending.pop()
        if time.monotonic() >= until:
            raise OSError(f'open-file check did not finish under {root}')
        info = path.lstat()
        # A Windows current-directory handle denies DELETE sharing but need not request read-data access.
        # Request access without changing anything: no delete-on-close and no disposition calls.
        access = 0x10001 if stat.S_ISDIR(info.st_mode) else 1
        handle = kernel.CreateFileW(str(path), access, 0, None, 3, 0x00200000 | 0x02000000, None)
        if handle == ctypes.c_void_p(-1).value:
            code = ctypes.get_last_error()
            if code == 32:  # ERROR_SHARING_VIOLATION
                return path
            raise ctypes.WinError(code)
        if not kernel.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())
        if stat.S_ISDIR(info.st_mode) and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            pending.extend(path.iterdir())
    return None


def windows_interfaces(run=subprocess.run):
    command = ('$ErrorActionPreference="Stop"; $ips=@(Get-NetIPAddress -AddressFamily IPv4); '
               '$rows=@(Get-NetAdapter -IncludeHidden | ForEach-Object { '
               '$adapter=$_; $name=[string]$adapter.InterfaceAlias; '
               '[pscustomobject]@{name=$name; up=($adapter.Status -eq "Up"); '
               'loopback=$name.StartsWith("Loopback",[StringComparison]::OrdinalIgnoreCase); '
               'ipv4=[bool]@($ips | Where-Object { $_.InterfaceIndex -eq $adapter.InterfaceIndex }).Count} }); '
               'ConvertTo-Json -InputObject $rows -Compress')
    try:
        text = _run([_POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', command], run)
        rows = json.loads(text)
        if not isinstance(rows, list) or any(
                not isinstance(row, dict) or not isinstance(row.get('name'), str) or not row['name']
                or any(type(row.get(key)) is not bool for key in ('up', 'loopback', 'ipv4')) for row in rows):
            raise ValueError('expected an interface list with a name and boolean flags')
        return [{key: row[key] for key in ('name', 'up', 'loopback', 'ipv4')} for row in rows]
    except (RuntimeError, ValueError, TypeError, KeyError) as exc:
        raise OSError(f'cannot read Windows interfaces: {exc}') from exc


def remove_file(path):
    if not WINDOWS:
        os.unlink(path)
        return
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                                   wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.SetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    kernel.SetFileInformationByHandle.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    handle = kernel.CreateFileW(str(path), 0x10000, 0x1 | 0x2 | 0x4, None, 3, 0x00200000 | 0x02000000, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        flags = wintypes.DWORD(0x1 | 0x2 | 0x10)
        if not kernel.SetFileInformationByHandle(handle, 21, ctypes.byref(flags), ctypes.sizeof(flags)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        if not kernel.CloseHandle(handle):
            raise ctypes.WinError(ctypes.get_last_error())
