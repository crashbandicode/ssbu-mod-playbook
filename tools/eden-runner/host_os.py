"""Host-specific process, listener and filesystem operations."""

import ctypes
import json
import os
import re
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
