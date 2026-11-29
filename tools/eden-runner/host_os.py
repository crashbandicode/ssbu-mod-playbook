"""Host-specific process, listener and interactive-task operations."""

import csv
import ctypes
import io
import json
import os
import re
import stat
import subprocess
import sys
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path, PureWindowsPath
from xml.sax.saxutils import escape

WINDOWS = os.name == 'nt'
# The Ally, 2026-11-28: measured to draw nothing (layered, no layered attributes, screen pixels unchanged).
# Skip only matching class and process image when the window is both layered and click-through.
INVISIBLE_HELPER_WINDOWS = (('Tao Thread Event Target', 'rustdesk.exe'),)


def _runs_root(windows):
    return Path('C:/home/intpa/eden-runs' if windows else '/home/intpa/eden-runs')


RUNS_ROOT = _runs_root(WINDOWS)
_TASK_NAME = re.compile(r'Eden[A-Za-z]+-[0-9a-f]{12}')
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


def windows_processes(run=subprocess.run):
    command = ('Get-CimInstance Win32_Process | '
               'Select-Object ProcessId,ParentProcessId,Name,CommandLine,ExecutablePath | '
               'ConvertTo-Json -Compress')
    try:
        text = _run([_POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', command], run)
        values = json.loads(text)
        if isinstance(values, dict):
            values = [values]
        if not isinstance(values, list):
            raise ValueError('expected process list')
        return [{'pid': int(p['ProcessId']), 'ppid': int(p['ParentProcessId']), 'name': p['Name'],
                 'command': p['CommandLine'], 'exe': p['ExecutablePath']} for p in values]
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


def display_refresh_hz(run=subprocess.run):
    if not WINDOWS:
        raise OSError('cannot read the display refresh rate: not a Windows host')
    command = ('$ErrorActionPreference="Stop"; Get-CimInstance Win32_VideoController | '
               'Where-Object CurrentRefreshRate | ForEach-Object CurrentRefreshRate | ConvertTo-Json -Compress')
    try:
        text = _run([_POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', command], run)
        values = json.loads(text)
        if not isinstance(values, list):
            values = [values]
        if not values or any(type(value) is not int or not 24 <= value <= 1000 for value in values):
            raise ValueError('expected refresh rates from 24 to 1000 Hz')
        return max(values)
    except (RuntimeError, ValueError, TypeError) as exc:
        raise OSError(f'cannot read the display refresh rate: {exc}') from exc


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


def _task_name(name):
    if not _TASK_NAME.fullmatch(name):
        raise ValueError(f'invalid task name: {name}')


def interactive_task_start(name, argv, cwd, limit_s, run=subprocess.run):
    if not WINDOWS:
        raise RuntimeError('interactive tasks require Windows')
    _task_name(name)
    text = _run(['whoami', '/user', '/fo', 'csv', '/nh'], run)
    try:
        sid = next(csv.reader(io.StringIO(text)))[1]
    except (StopIteration, IndexError, csv.Error) as error:
        raise RuntimeError('cannot read current user SID') from error
    if not re.fullmatch(r'S-\d-(?:\d+-)*\d+', sid):
        raise RuntimeError('invalid current user SID')
    xml = ('<?xml version="1.0" encoding="UTF-16"?><Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
           '<Triggers><TimeTrigger><StartBoundary>2099-01-01T00:00:00</StartBoundary><Enabled>false</Enabled></TimeTrigger></Triggers>'
           '<Principals><Principal id="Author"><UserId>' + escape(sid) +
           '</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>'
           '<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy><DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>'
           '<StopIfGoingOnBatteries>false</StopIfGoingOnBatteries><ExecutionTimeLimit>PT' + str(int(limit_s)) +
           'S</ExecutionTimeLimit></Settings><Actions Context="Author"><Exec><Command>' + escape(str(argv[0])) +
           '</Command><Arguments>' + escape(subprocess.list2cmdline([str(a) for a in argv[1:]])) +
           '</Arguments><WorkingDirectory>' + escape(str(cwd)) + '</WorkingDirectory></Exec></Actions></Task>')
    path = Path(cwd) / f'{name}.task.xml'
    path.write_text(xml, encoding='utf-16')
    _run(['schtasks.exe', '/create', '/f', '/tn', name, '/xml', str(path)], run)
    try:
        _run(['schtasks.exe', '/run', '/tn', name], run)
    except Exception:
        interactive_task_end(name, run=run)
        raise
    return path


def interactive_task_running(name, run=subprocess.run):
    _task_name(name)
    return 'Running' in _run(['schtasks.exe', '/query', '/tn', name, '/fo', 'LIST'], run)


def interactive_task_end(name, run=subprocess.run):
    try:
        _task_name(name)
        for args in (['/end', '/tn', name], ['/delete', '/f', '/tn', name]):
            try:
                _run(['schtasks.exe', *args], run)
            except Exception:
                pass
    except Exception:
        pass


def eden_pid(owned, run=subprocess.run):
    command = ('@(Get-Process -Name eden -ErrorAction SilentlyContinue | ForEach-Object {'
               '@{pid=$_.Id;start=$_.StartTime.ToFileTimeUtc().ToString()}}) | '
               'ConvertTo-Json -AsArray -Compress')
    text = _run([_POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command', command], run)
    live = json.loads(text) if text.strip() else []
    if not isinstance(live, list) or len(live) != 1:
        raise OSError('expected one live eden.exe process')
    pid, start = live[0]['pid'], live[0]['start']
    if (type(pid) is not int or not isinstance(start, str) or not start.isdecimal()
            or not any(isinstance(row, dict) and row.get('pid') == pid and row.get('start') == start
                       for row in owned)):
        raise RuntimeError('film: the run does not own the live Eden process')
    return pid


def window_front(pid, folder, run=subprocess.run, timeout=30):
    return _window_task(pid, folder, 'window-front', 'cannot bring the Eden window to the front', run, timeout)


def window_state(pid, folder, run=subprocess.run, timeout=30):
    return _window_task(pid, folder, 'window-state', 'cannot read the Eden window', run, timeout)


def _window_task(pid, folder, command, error_prefix, run, timeout):
    folder = Path(folder).absolute()
    name = 'EdenFilm-' + uuid.uuid4().hex[:12]
    output = folder / f'{name}.window.json'
    xml = folder / f'{name}.task.xml'
    try:
        interactive_task_start(
            name, [str(Path(sys.executable).with_name('pythonw.exe')), '-X', 'utf8', '-B',
                   str(Path(__file__).resolve()), command, str(pid), str(output)],
            cwd=folder, limit_s=timeout + 60, run=run)
        deadline = time.monotonic() + timeout
        wait = threading.Event()
        while not output.is_file():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ValueError('timed out waiting for window result')
            wait.wait(min(0.2, remaining))
        result = json.loads(output.read_text(encoding='utf-8'))
        if not isinstance(result, dict):
            raise ValueError('invalid window result')
        if 'error' in result:
            raise ValueError(result['error'])
        return result
    except (OSError, ValueError, RuntimeError) as exc:
        raise OSError(f'{error_prefix}: {exc}') from exc
    finally:
        interactive_task_end(name, run=run)
        xml.unlink(missing_ok=True)
        output.unlink(missing_ok=True)


def invisible_helper(window):
    return ((window.get('class'), str(window.get('exe') or '').casefold()) in INVISIBLE_HELPER_WINDOWS
            and window.get('layered') is True and window.get('click_through') is True)


def _overlapping_windows(eden_rect, windows_above):
    left, top, right, bottom = eden_rect
    area = max(0, right - left) * max(0, bottom - top)
    if not area:
        return
    for window in windows_above:
        if not window['visible'] or window['minimized'] or window['cloaked']:
            continue
        x1, y1, x2, y2 = window['rect']
        if x2 <= x1 or y2 <= y1:
            continue
        overlap = max(0, min(right, x2) - max(left, x1)) * max(0, min(bottom, y2) - max(top, y1))
        if not overlap:
            continue
        yield window


def covering_windows(eden_rect, windows_above):
    result = []
    for window in _overlapping_windows(eden_rect, windows_above):
        if invisible_helper(window):
            continue
        result.append({key: window[key] for key in ('title', 'class', 'pid', 'rect', 'topmost')})
        if len(result) == 10:
            break
    return result


def ignored_windows(eden_rect, windows_above):
    result = []
    for window in _overlapping_windows(eden_rect, windows_above):
        if not invisible_helper(window):
            continue
        result.append({key: window[key] for key in ('title', 'class', 'pid', 'rect', 'topmost', 'exe')})
        if len(result) == 10:
            break
    return result


def needs_front(state):
    return not (state.get('foreground') is True and state.get('covered_by') == [])


def _window_state(pid, activate):
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetClassNameW.argtypes = [wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    enum_callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class MonitorInfo(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT),
                    ('rcWork', wintypes.RECT), ('dwFlags', wintypes.DWORD)]

    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    try:
        dwm = ctypes.WinDLL('dwmapi', use_last_error=True)
        dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmGetWindowAttribute.restype = ctypes.c_long
    except OSError:
        dwm = None
    found = []

    @enum_callback
    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            rect = wintypes.RECT()
            if user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                found.append(((rect.right - rect.left) * (rect.bottom - rect.top), int(hwnd)))
        return True

    user32.EnumWindows(each, 0)
    if not found:
        return {'error': 'no visible window'}
    hwnd = max(found)[1]

    def read():
        rect = wintypes.RECT()
        if (not user32.GetWindowRect(hwnd, ctypes.byref(rect))
                or rect.right <= rect.left or rect.bottom <= rect.top):
            raise OSError('cannot read the window rectangle')
        info = MonitorInfo()
        info.cbSize = ctypes.sizeof(MonitorInfo)
        if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):
            raise OSError('cannot read the window monitor')
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, len(title))
        foreground = user32.GetForegroundWindow()
        foreground_title = ctypes.create_unicode_buffer(256)
        if foreground:
            user32.GetWindowTextW(foreground, foreground_title, len(foreground_title))
        r, m, w = rect, info.rcMonitor, info.rcWork
        eden_rect = [r.left, r.top, r.right, r.bottom]
        windows_above = []
        seen = {hwnd}
        above = user32.GetWindow(hwnd, 3)
        while above:
            if above in seen:
                raise OSError('cannot inspect window z-order')
            seen.add(above)
            above_rect = wintypes.RECT()
            user32.GetWindowRect(above, ctypes.byref(above_rect))
            above_title = ctypes.create_unicode_buffer(256)
            above_class = ctypes.create_unicode_buffer(256)
            user32.GetWindowTextW(above, above_title, len(above_title))
            user32.GetClassNameW(above, above_class, len(above_class))
            owner = wintypes.DWORD()
            user32.GetWindowThreadProcessId(above, ctypes.byref(owner))
            exe = None
            process = kernel32.OpenProcess(0x1000, False, owner.value)
            if process:
                try:
                    length = wintypes.DWORD(32768)
                    image = ctypes.create_unicode_buffer(length.value)
                    if kernel32.QueryFullProcessImageNameW(process, 0, image, ctypes.byref(length)):
                        exe = PureWindowsPath(image.value).name
                finally:
                    kernel32.CloseHandle(process)
            exstyle = user32.GetWindowLongW(above, -20)
            cloaked = wintypes.DWORD()
            cloaked_ok = dwm is not None and dwm.DwmGetWindowAttribute(
                above, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0
            windows_above.append({
                'title': above_title.value, 'class': above_class.value, 'pid': owner.value,
                'rect': [above_rect.left, above_rect.top, above_rect.right, above_rect.bottom],
                'topmost': bool(exstyle & 0x8), 'exe': exe,
                'layered': bool(exstyle & 0x00080000), 'click_through': bool(exstyle & 0x20),
                'visible': bool(user32.IsWindowVisible(above)), 'minimized': bool(user32.IsIconic(above)),
                'cloaked': bool(cloaked_ok and cloaked.value),
            })
            above = user32.GetWindow(above, 3)
        windows_above.reverse()
        return {'hwnd': hwnd, 'title': title.value, 'rect': [r.left, r.top, r.right, r.bottom],
                'monitor': [m.left, m.top, m.right, m.bottom], 'work_area': [w.left, w.top, w.right, w.bottom],
                'covers_monitor': r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom,
                'foreground': foreground == hwnd, 'foreground_title': foreground_title.value,
                'covered_by': covering_windows(eden_rect, windows_above),
                'ignored_above': ignored_windows(eden_rect, windows_above)}

    state = read()
    activated = activate and needs_front(state)
    if activated:
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(hwnd)
        user32.BringWindowToTop(hwnd)
        threading.Event().wait(0.5)
        state = read()
    state['activated'] = activated
    return state


if __name__ == '__main__':
    if not WINDOWS or len(sys.argv) != 4 or sys.argv[1] not in ('window-front', 'window-state'):
        sys.exit(2)
    try:
        result = _window_state(int(sys.argv[2]), sys.argv[1] == 'window-front')
    except (OSError, ValueError) as exc:
        result = {'error': str(exc)}
    path = Path(sys.argv[3])
    temporary = path.with_name(path.name + '.tmp')
    temporary.write_text(json.dumps(result) + '\n', encoding='utf-8')
    os.replace(temporary, path)
