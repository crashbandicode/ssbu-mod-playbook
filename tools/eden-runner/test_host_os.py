import os
import json
import subprocess
import stat
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import host_os


def result(text='', rc=0, error=''):
    return subprocess.CompletedProcess([], rc, stdout=text, stderr=error)


class HostOsTests(unittest.TestCase):
    def test_runs_root_per_os(self):
        self.assertEqual(host_os._runs_root(False), Path('/home/intpa/eden-runs'))
        self.assertEqual(host_os._runs_root(True), Path('C:/home/intpa/eden-runs'))

    def test_windows_processes_parsing(self):
        one = {'ProcessId': 12, 'ParentProcessId': 3, 'Name': 'eden.exe',
               'CommandLine': None, 'ExecutablePath': r'C:\Eden\eden.exe'}
        two = {'ProcessId': 13, 'ParentProcessId': 12, 'Name': 'other.exe',
               'CommandLine': 'other', 'ExecutablePath': None}
        run = mock.Mock(return_value=result(json.dumps(one)))
        self.assertEqual(host_os.windows_processes(run), [{'pid': 12, 'ppid': 3, 'name': 'eden.exe',
                                                            'command': None, 'exe': r'C:\Eden\eden.exe'}])
        run.return_value = result(json.dumps([one, two]))
        self.assertEqual([p['pid'] for p in host_os.windows_processes(run)], [12, 13])
        self.assertEqual(run.call_args.args[0][0], host_os._POWERSHELL)
        self.assertEqual(run.call_args.kwargs['timeout'], 20)
        run.return_value = result(rc=1, error='access failed')
        with self.assertRaisesRegex(OSError, 'access failed'):
            host_os.windows_processes(run)

    def test_windows_interfaces_parsing_and_failures(self):
        interfaces = [
            {'name': 'Wi-Fi', 'up': True, 'loopback': False, 'ipv4': True},
            {'name': 'Loopback Pseudo-Interface 1', 'up': True, 'loopback': True, 'ipv4': True},
            {'name': 'Ethernet 2', 'up': False, 'loopback': False, 'ipv4': False},
        ]
        run = mock.Mock(return_value=result(json.dumps(interfaces)))
        self.assertEqual(host_os.windows_interfaces(run), interfaces)
        self.assertEqual(run.call_count, 1)
        argv = run.call_args.args[0]
        self.assertEqual(argv[:5], [host_os._POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command'])
        self.assertIn('Get-NetAdapter -IncludeHidden', argv[-1])
        self.assertIn('Get-NetIPAddress -AddressFamily IPv4', argv[-1])
        self.assertEqual(run.call_args.kwargs['timeout'], 20)
        run.return_value = result('[]')
        self.assertEqual(host_os.windows_interfaces(run), [])
        for malformed in ('{}', '[{"name":"Wi-Fi","up":1,"loopback":false,"ipv4":true}]', 'not json'):
            run.return_value = result(malformed)
            with self.subTest(malformed=malformed), self.assertRaises(OSError):
                host_os.windows_interfaces(run)
        run.return_value = result(rc=1, error='access failed')
        with self.assertRaisesRegex(OSError, 'access failed'):
            host_os.windows_interfaces(run)

    def test_display_refresh_hz_windows(self):
        run = mock.Mock(return_value=result('[60, 120]'))
        with mock.patch.object(host_os, 'WINDOWS', True):
            self.assertEqual(host_os.display_refresh_hz(run), 120)
            argv = run.call_args.args[0]
            self.assertEqual(argv[:5], [host_os._POWERSHELL, '-NoLogo', '-NoProfile', '-NonInteractive', '-Command'])
            self.assertIn('Get-CimInstance Win32_VideoController', argv[-1])
            self.assertIn('Where-Object CurrentRefreshRate', argv[-1])
            self.assertIn('ForEach-Object CurrentRefreshRate', argv[-1])
            self.assertIn('ConvertTo-Json', argv[-1])
            self.assertEqual(run.call_args.kwargs['timeout'], 20)
            run.return_value = result('120')
            self.assertEqual(host_os.display_refresh_hz(run), 120)
            run.return_value = result('[24, 1000]')
            self.assertEqual(host_os.display_refresh_hz(run), 1000)

    def test_display_refresh_hz_rejects_unreadable_or_invalid_rates(self):
        run = mock.Mock()
        with mock.patch.object(host_os, 'WINDOWS', True):
            for value in ('', '[]', 'null', '0', '23', '1001', '120.0', '"120"', 'true', '[60, null]',
                          '[60, 23]', '[60, 1001]', '[60, "120"]', '{}', 'not json'):
                run.return_value = result(value)
                with self.subTest(value=value), self.assertRaisesRegex(OSError, '^cannot read the display refresh rate:'):
                    host_os.display_refresh_hz(run)
            run.return_value = result(rc=1, error='access failed')
            with self.assertRaisesRegex(OSError, '^cannot read the display refresh rate: .*access failed'):
                host_os.display_refresh_hz(run)
            run.side_effect = subprocess.TimeoutExpired(host_os._POWERSHELL, 20)
            with self.assertRaisesRegex(OSError, '^cannot read the display refresh rate: .*timed out'):
                host_os.display_refresh_hz(run)

    def test_display_refresh_hz_refuses_non_windows(self):
        run = mock.Mock()
        with mock.patch.object(host_os, 'WINDOWS', False), \
                self.assertRaisesRegex(OSError, '^cannot read the display refresh rate:'):
            host_os.display_refresh_hz(run)
        run.assert_not_called()

    def test_eden_pid_requires_exactly_one_process(self):
        run = mock.Mock()
        owned = [{'pid': 12, 'start': '134403090666084862'}]
        with mock.patch.object(host_os, '_run', return_value=json.dumps(owned)) as processes:
            self.assertEqual(host_os.eden_pid(owned, run), 12)
            with self.assertRaisesRegex(RuntimeError, 'does not own'):
                host_os.eden_pid([{'pid': 12, 'start': '134403090666084863'}], run)
            for rows in ([], owned * 2):
                processes.return_value = json.dumps(rows)
                with self.subTest(rows=rows), self.assertRaises(OSError):
                    host_os.eden_pid(owned, run)

    def test_window_front_task_result_and_cleanup(self):
        expected = {'hwnd': 123, 'title': 'Eden', 'rect': [0, 0, 1280, 696],
                    'monitor': [0, 0, 1280, 720], 'work_area': [0, 0, 1280, 696],
                    'covers_monitor': False, 'foreground': True, 'foreground_title': 'Eden'}
        with tempfile.TemporaryDirectory() as folder:
            calls = []
            def start(name, argv, cwd, limit_s, **kwargs):
                calls.append((name, argv, Path(cwd), limit_s))
                (Path(cwd) / f'{name}.task.xml').write_text('task')
                Path(argv[-1]).write_text(json.dumps(expected))
            with mock.patch.object(host_os, 'interactive_task_start', side_effect=start), \
                    mock.patch.object(host_os, 'interactive_task_end') as end:
                self.assertEqual(host_os.window_front(42, folder), expected)
            name, argv, cwd, limit = calls[0]
            self.assertRegex(name, '^EdenFilm-[0-9a-f]{12}$')
            self.assertEqual(Path(argv[0]).name, 'pythonw.exe')
            self.assertEqual(argv[1:3], ['-X', 'utf8'])
            self.assertIn('-B', argv)
            self.assertEqual(argv[-3:-1], ['window-front', '42'])
            self.assertEqual(cwd, Path(folder))
            self.assertGreaterEqual(limit, 30)
            self.assertEqual(end.call_count, 1)
            self.assertEqual(end.call_args.args[0], name)
            self.assertFalse((Path(folder) / f'{name}.task.xml').exists())

    def test_window_front_failure_and_timeout_still_end_task(self):
        for contents in ('{"error":"no visible window"}', None):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as folder:
                names = []
                def start(name, argv, cwd, limit_s, **kwargs):
                    names.append(name)
                    (Path(cwd) / f'{name}.task.xml').write_text('task')
                    if contents is not None:
                        Path(argv[-1]).write_text(contents)
                with mock.patch.object(host_os, 'interactive_task_start', side_effect=start), \
                        mock.patch.object(host_os, 'interactive_task_end') as end:
                    pattern = 'no visible window' if contents else 'timed out'
                    with self.assertRaisesRegex(OSError, f'^cannot bring the Eden window to the front: .*{pattern}'):
                        host_os.window_front(42, folder, timeout=0.01)
                self.assertEqual(end.call_args.args[0], names[0])
                end.assert_called_once()
                self.assertFalse((Path(folder) / f'{names[0]}.task.xml').exists())

    def test_needs_front(self):
        for state, expected in (
                ({'foreground': True, 'covered_by': []}, False),
                ({'foreground': False, 'covered_by': []}, True),
                ({'foreground': True, 'covered_by': [{'title': 'other'}]}, True),
                ({'foreground': True}, True),
                ({'foreground': 1, 'covered_by': []}, True)):
            with self.subTest(state=state):
                self.assertIs(host_os.needs_front(state), expected)

    def test_small_visible_overlay_covers_eden(self):
        toast = {'visible': True, 'minimized': False, 'cloaked': False, 'rect': [100, 100, 300, 150],
                 'title': 'notification', 'class': 'Toast', 'pid': 7, 'topmost': True}
        covering = host_os.covering_windows([0, 0, 1920, 1080], [toast])
        self.assertEqual([window['title'] for window in covering], ['notification'])

    def test_measured_invisible_helper_is_recorded_not_covering(self):
        eden = [0, 0, 1920, 1080]
        helper = {'visible': True, 'minimized': False, 'cloaked': False, 'rect': [0, 0, 22, 22],
                  'title': '', 'class': 'Tao Thread Event Target', 'pid': 9, 'topmost': False,
                  'exe': 'RustDesk.exe', 'layered': True, 'click_through': True}
        covering_keys = ('title', 'class', 'pid', 'rect', 'topmost')
        ignored_keys = (*covering_keys, 'exe')
        ignored = {key: helper[key] for key in ignored_keys}
        with self.subTest(case='measured helper'):
            self.assertEqual(host_os.covering_windows(eden, [helper]), [])
            self.assertEqual(host_os.ignored_windows(eden, [helper]), [ignored])
        for changes in ({'exe': 'other.exe'}, {'exe': None}, {'layered': False},
                        {'click_through': False}, {'class': 'Toast'},
                        {'layered': 1}, {'click_through': 1}):
            with self.subTest(changes=changes):
                window = {**helper, **changes}
                self.assertEqual(host_os.covering_windows(eden, [window]),
                                 [{key: window[key] for key in covering_keys}])
                self.assertEqual(host_os.ignored_windows(eden, [window]), [])
        for changes in ({'rect': [1920, 0, 1942, 22]}, {'cloaked': True},
                        {'visible': False}, {'minimized': True}):
            with self.subTest(changes=changes):
                window = {**helper, **changes}
                self.assertEqual(host_os.covering_windows(eden, [window]), [])
                self.assertEqual(host_os.ignored_windows(eden, [window]), [])
        with self.subTest(case='order and limit'):
            windows = [{**helper, 'pid': index} for index in range(12)]
            self.assertEqual([window['pid'] for window in host_os.ignored_windows(eden, windows)],
                             list(range(10)))

        for process_open, query_ok in ((True, True), (True, False), (False, False)):
            with self.subTest(process_open=process_open, query_ok=query_ok):
                user, kernel, dwm = mock.Mock(), mock.Mock(), mock.Mock()

                def owner(hwnd, pointer):
                    pointer._obj.value = 42 if hwnd == 10 else 9
                    return 1

                def rectangle(hwnd, pointer):
                    rect = pointer._obj
                    rect.left = rect.top = 0
                    rect.right, rect.bottom = (1920, 1080) if hwnd == 10 else (22, 22)
                    return 1

                def monitor(_hwnd, pointer):
                    info = pointer._obj
                    info.rcMonitor.right, info.rcMonitor.bottom = 1920, 1080
                    info.rcWork.right, info.rcWork.bottom = 1920, 1080
                    return 1

                def class_name(_hwnd, buffer, _length):
                    buffer.value = 'Tao Thread Event Target'
                    return len(buffer.value)

                def image_name(_handle, _flags, buffer, _size):
                    if query_ok:
                        buffer.value = r'C:\Program Files\RustDesk\RustDesk.exe'
                    return query_ok

                user.EnumWindows.side_effect = lambda callback, _: callback(10, 0)
                user.GetWindowThreadProcessId.side_effect = owner
                user.GetWindowRect.side_effect = rectangle
                user.GetMonitorInfoW.side_effect = monitor
                user.GetClassNameW.side_effect = class_name
                user.GetWindow.side_effect = lambda hwnd, _direction: 20 if hwnd == 10 else 0
                user.IsWindowVisible.return_value = True
                user.IsIconic.return_value = False
                user.GetForegroundWindow.return_value = 10
                user.GetWindowLongW.return_value = 0x00080020
                dwm.DwmGetWindowAttribute.return_value = 0
                kernel.OpenProcess.return_value = 100 if process_open else 0
                kernel.QueryFullProcessImageNameW.side_effect = image_name
                libraries = {'user32': user, 'kernel32': kernel, 'dwmapi': dwm}
                with mock.patch.object(host_os.ctypes, 'WinDLL',
                                       side_effect=lambda name, **_kwargs: libraries[name], create=True), \
                        mock.patch.object(host_os.ctypes, 'WINFUNCTYPE',
                                          return_value=lambda function: function, create=True):
                    state = host_os._window_state(42, False)
                kernel.OpenProcess.assert_called_once_with(0x1000, False, 9)
                self.assertEqual(kernel.QueryFullProcessImageNameW.call_count, int(process_open))
                self.assertEqual(kernel.CloseHandle.call_count, int(process_open))
                if query_ok:
                    self.assertEqual(state['covered_by'], [])
                    self.assertEqual(state['ignored_above'], [ignored])
                else:
                    self.assertEqual(state['covered_by'], [{key: helper[key] for key in covering_keys}])
                    self.assertEqual(state['ignored_above'], [])

    def test_window_state_task_result_and_errors(self):
        expected = {'foreground': True, 'covered_by': [], 'activated': False}
        for contents in (json.dumps(expected), '{"error":"no visible window"}', None):
            with self.subTest(contents=contents), tempfile.TemporaryDirectory() as folder:
                calls = []
                def start(name, argv, cwd, limit_s, **kwargs):
                    calls.append((name, argv))
                    (Path(cwd) / f'{name}.task.xml').write_text('task')
                    if contents is not None:
                        Path(argv[-1]).write_text(contents)
                with mock.patch.object(host_os, 'interactive_task_start', side_effect=start), \
                        mock.patch.object(host_os, 'interactive_task_end') as end:
                    if contents == json.dumps(expected):
                        self.assertEqual(host_os.window_state(42, folder, timeout=0.01), expected)
                    else:
                        reason = 'no visible window' if contents else 'timed out'
                        with self.assertRaisesRegex(OSError, f'^cannot read the Eden window: .*{reason}'):
                            host_os.window_state(42, folder, timeout=0.01)
                name, argv = calls[0]
                self.assertEqual(argv[-3:-1], ['window-state', '42'])
                end.assert_called_once()
                self.assertEqual(end.call_args.args[0], name)
                self.assertFalse((Path(folder) / f'{name}.task.xml').exists())

    def test_window_state_activates_only_when_needed(self):
        for activate, foregrounds, expected in (
                (True, [10], False), (True, [99, 10], True), (False, [99], False)):
            with self.subTest(activate=activate, foregrounds=foregrounds):
                user = mock.Mock()
                dwm = mock.Mock()
                def owner(hwnd, pointer):
                    pointer._obj.value = 42
                    return 1
                def rect(hwnd, pointer):
                    r = pointer._obj
                    r.left, r.top, r.right, r.bottom = 0, 0, 100, 100
                    return 1
                def monitor(handle, pointer):
                    info = pointer._obj
                    for r in (info.rcMonitor, info.rcWork):
                        r.left, r.top, r.right, r.bottom = 0, 0, 100, 100
                    return 1
                def title(hwnd, buffer, size):
                    buffer.value = 'Eden' if hwnd == 10 else 'other'
                    return len(buffer.value)
                user.GetWindowThreadProcessId.side_effect = owner
                user.GetWindowRect.side_effect = rect
                user.GetMonitorInfoW.side_effect = monitor
                user.GetWindowTextW.side_effect = title
                user.EnumWindows.side_effect = lambda callback, param: callback(10, param)
                user.IsWindowVisible.return_value = 1
                user.MonitorFromWindow.return_value = 1
                user.GetWindow.return_value = 0
                user.GetForegroundWindow.side_effect = foregrounds
                with mock.patch.object(host_os.ctypes, 'WinDLL',
                                       side_effect=lambda name, **kwargs: user if name == 'user32' else dwm,
                                       create=True), \
                        mock.patch.object(host_os.ctypes, 'WINFUNCTYPE',
                                          return_value=lambda func: func, create=True), \
                        mock.patch.object(host_os.threading, 'Event') as event:
                    state = host_os._window_state(42, activate)
                self.assertIs(state['activated'], expected)
                self.assertIs(state['foreground'], foregrounds[-1] == 10)
                self.assertEqual(user.SetForegroundWindow.call_count, int(expected))
                self.assertEqual(user.BringWindowToTop.call_count, int(expected))
                self.assertEqual(user.keybd_event.call_count, 2 * int(expected))
                self.assertEqual(event.return_value.wait.call_count, int(expected))

    def test_covering_windows_overlap_and_flags(self):
        def window(title, rect, **flags):
            return {'title': title, 'class': 'Example', 'pid': 12, 'rect': rect, 'topmost': True,
                    'visible': True, 'minimized': False, 'cloaked': False, **flags}
        windows = [
            window('full', [0, 0, 100, 100]),
            window('less than one percent', [0, 0, 9, 10]),
            window('one percent', [90, 90, 110, 110]),
            window('touching', [100, 0, 120, 100]),
            window('empty', [0, 0, 0, 100]),
            window('hidden', [0, 0, 100, 100], visible=False),
            window('minimized', [0, 0, 100, 100], minimized=True),
            window('cloaked', [0, 0, 100, 100], cloaked=True),
        ]
        self.assertEqual(host_os.covering_windows([0, 0, 100, 100], windows), [
            {'title': 'full', 'class': 'Example', 'pid': 12, 'rect': [0, 0, 100, 100], 'topmost': True},
            {'title': 'less than one percent', 'class': 'Example', 'pid': 12, 'rect': [0, 0, 9, 10],
             'topmost': True},
            {'title': 'one percent', 'class': 'Example', 'pid': 12, 'rect': [90, 90, 110, 110],
             'topmost': True},
        ])
        self.assertEqual(host_os.covering_windows([0, 0, 0, 100], windows), [])

    def test_covering_windows_preserves_z_order_and_caps_at_ten(self):
        windows = [{'title': str(index), 'class': 'Example', 'pid': index, 'rect': [-10, -10, 10, 10],
                    'topmost': index % 2 == 0, 'visible': True, 'minimized': False, 'cloaked': False}
                   for index in range(12)]
        result = host_os.covering_windows([-10, -10, 10, 10], windows)
        self.assertEqual([item['title'] for item in result], [str(index) for index in range(10)])
        self.assertEqual(result[0]['topmost'], True)
        self.assertEqual(result[1]['topmost'], False)

    def test_windows_remove_file_flags_and_failures(self):
        kernel = mock.Mock()
        kernel.CreateFileW.return_value = 123
        kernel.SetFileInformationByHandle.return_value = True
        kernel.CloseHandle.return_value = True
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os.ctypes, 'WinDLL', return_value=kernel, create=True), \
                mock.patch.object(host_os.ctypes, 'get_last_error', return_value=5, create=True), \
                mock.patch.object(host_os.ctypes, 'WinError', side_effect=lambda code: OSError(code, 'denied'),
                                  create=True):
            host_os.remove_file('test-file')
            self.assertEqual(kernel.CreateFileW.call_args.args,
                             ('test-file', 0x10000, 7, None, 3, 0x02200000, None))
            args = kernel.SetFileInformationByHandle.call_args.args
            self.assertEqual((args[0], args[1], args[2]._obj.value), (123, 21, 0x13))
            kernel.CloseHandle.assert_called_once_with(123)
            kernel.CreateFileW.return_value = host_os.ctypes.c_void_p(-1).value
            with self.assertRaisesRegex(OSError, 'denied'):
                host_os.remove_file('test-file')
            self.assertEqual(kernel.CloseHandle.call_count, 1)
            kernel.CreateFileW.return_value = 123
            kernel.SetFileInformationByHandle.return_value = False
            with self.assertRaisesRegex(OSError, 'denied'):
                host_os.remove_file('test-file')
            self.assertEqual(kernel.CloseHandle.call_count, 2)
            kernel.SetFileInformationByHandle.return_value = True
            kernel.CloseHandle.return_value = False
            with self.assertRaisesRegex(OSError, 'denied'):
                host_os.remove_file('test-file')

    @unittest.skipUnless(os.name == 'nt', 'Windows hard-link attributes')
    def test_remove_readonly_hardlink_preserves_other_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / 'first'
            other = Path(tmp) / 'other'
            first.write_bytes(b'unchanged')
            os.link(first, other)
            first.chmod(stat.S_IREAD)
            other.chmod(stat.S_IREAD)
            try:
                host_os.remove_file(first)
                self.assertFalse(first.exists())
                self.assertEqual(other.read_bytes(), b'unchanged')
                self.assertFalse(other.stat().st_mode & stat.S_IWRITE)
                with self.assertRaises(PermissionError):
                    with other.open('r+b'):
                        pass
            finally:
                other.chmod(stat.S_IREAD | stat.S_IWRITE)

    def test_linux_listeners_parse_ss(self):
        run = mock.Mock(return_value=result(
            'LISTEN 0 4096 0.0.0.0:7041 0.0.0.0:* users:(("eden",pid=4242,fd=99),("x",pid=42,fd=1))\n'
            'LISTEN 0 4096 [::]:7041 [::]:*\n'))
        with mock.patch.object(host_os, 'WINDOWS', False):
            rows = host_os.tcp_listeners(7041, run)
        self.assertEqual([r['pid'] for r in rows], [4242, 42, None])
        self.assertEqual(run.call_args.args[0], ['ss', '-H', '-ltnp', 'sport = :7041'])

    def test_windows_listeners_parse_netstat(self):
        text = '''Active Connections
  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:22             0.0.0.0:0              LISTENING       5512
  TCP    0.0.0.0:7041           0.0.0.0:0              LISTENING       4242
  TCP    127.0.0.1:7041         127.0.0.1:51123        ESTABLISHED     4242
  TCP    127.0.0.1:51123        127.0.0.1:7041         ESTABLISHED     777
  TCP    [::]:7041              [::]:0                 LISTENING       4242
  TCP    0.0.0.0:17041          0.0.0.0:0              LISTENING       9
'''
        run = mock.Mock(return_value=result(text))
        with mock.patch.object(host_os, 'WINDOWS', True):
            rows = host_os.tcp_listeners(7041, run)
        self.assertEqual([r['pid'] for r in rows], [4242, 4242])
        self.assertEqual(run.call_args.args[0], ['netstat', '-ano', '-p', 'TCP'])

    def test_listener_errors(self):
        with mock.patch.object(host_os, 'WINDOWS', False):
            with self.assertRaisesRegex(RuntimeError, 'ss is not available'):
                host_os.tcp_listeners(1, mock.Mock(side_effect=FileNotFoundError()))
            with self.assertRaisesRegex(RuntimeError, 'ss failed: bad'):
                host_os.tcp_listeners(1, mock.Mock(return_value=result(rc=1, error='bad')))

    def test_command_timeout(self):
        run = mock.Mock(side_effect=subprocess.TimeoutExpired('ss', 20))
        with mock.patch.object(host_os, 'WINDOWS', False):
            with self.assertRaisesRegex(RuntimeError, '^ss failed: timed out$'):
                host_os.tcp_listeners(7041, run)
        self.assertEqual(run.call_args.kwargs['timeout'], 20)

    def test_detached_per_os(self):
        with mock.patch.object(host_os, 'WINDOWS', False):
            self.assertEqual(host_os.detached(), {'start_new_session': True})
        with mock.patch.object(host_os, 'WINDOWS', True):
            self.assertEqual(host_os.detached(), {'creationflags': 0x1000208})

    def test_python_flags_per_os(self):
        with mock.patch.object(host_os, 'WINDOWS', False):
            self.assertEqual(host_os.python_flags(), [])
        with mock.patch.object(host_os, 'WINDOWS', True):
            self.assertEqual(host_os.python_flags(), ['-X', 'utf8'])

    @unittest.skipIf(os.name == 'nt', 'Linux /proc only')
    def test_argv_has_linux_own_process(self):
        self.assertTrue(host_os.argv_has(os.getpid(), sys.executable))
        self.assertFalse(host_os.argv_has(os.getpid(), 'not-a-command-argument'))

    def test_argv_has_windows(self):
        run = mock.Mock(return_value=result('"C:\\Python 312\\pythonw.exe" -I capture-bridge C:\\runs\\one'))
        with mock.patch.object(host_os, 'WINDOWS', True):
            self.assertTrue(host_os.argv_has(42, 'capture-bridge', 'C:\\runs\\one', run=run))
            self.assertFalse(host_os.argv_has(42, 'wrong', run=run))
            run.return_value = result()
            self.assertIsNone(host_os.argv_has(42, 'anything', run=run))
        self.assertIn("ProcessId=42", run.call_args.args[0][-1])
        self.assertEqual(run.call_args.args[0][0], host_os._POWERSHELL)

    def test_interactive_task_xml(self):
        calls = []
        def run(argv, **kwargs):
            calls.append(argv)
            return result('"DOMAIN\\user","S-1-5-21-123"\n' if argv[0] == 'whoami' else '')
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(host_os, 'WINDOWS', True):
            name = 'EdenFilm-012345abcdef'
            argv = ['C:\\Program Files\\Python\\pythonw.exe', 'space here', 'a&b']
            path = host_os.interactive_task_start(name, argv, tmp, 63, run)
            root = ET.parse(path).getroot()
            ns = {'t': 'http://schemas.microsoft.com/windows/2004/02/mit/task'}
            self.assertEqual(root.findtext('.//t:UserId', namespaces=ns), 'S-1-5-21-123')
            self.assertEqual(root.findtext('.//t:LogonType', namespaces=ns), 'InteractiveToken')
            self.assertEqual(root.findtext('.//t:Command', namespaces=ns), argv[0])
            self.assertEqual(root.findtext('.//t:Arguments', namespaces=ns), subprocess.list2cmdline(argv[1:]))
            self.assertEqual(root.findtext('.//t:WorkingDirectory', namespaces=ns), tmp)
            self.assertEqual(root.findtext('.//t:ExecutionTimeLimit', namespaces=ns), 'PT63S')
            self.assertEqual([c[1] for c in calls[1:]], ['/create', '/run'])
            with self.assertRaises(ValueError):
                host_os.interactive_task_start('bad', argv, tmp, 63, run)
            bad = mock.Mock(return_value=result('"user","bad"\n'))
            with self.assertRaisesRegex(RuntimeError, 'SID'):
                host_os.interactive_task_start(name, argv, tmp, 63, bad)
            self.assertEqual(bad.call_count, 1)

    def test_interactive_task_failure_cleans_up(self):
        calls = []
        def run(argv, **kwargs):
            calls.append(argv)
            if argv[0] == 'whoami':
                return result('"user","S-1-5-21-123"')
            return result(rc=1, error='run failed') if argv[1] == '/run' else result()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(host_os, 'WINDOWS', True):
            with self.assertRaisesRegex(RuntimeError, 'run failed'):
                host_os.interactive_task_start('EdenFilm-012345abcdef', ['pythonw'], tmp, 63, run)
        self.assertEqual([c[1] for c in calls[1:]], ['/create', '/run', '/end', '/delete'])


if __name__ == '__main__':
    unittest.main()
