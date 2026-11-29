import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import film
import host_os
import routes
import runner


class FakeEden:
    def __init__(self, zero_polls=0, finish_after=3, source=(1920, 1080),
                 final_source=None, final_state='finished', error=None, final_overrides=None):
        self.calls = []
        self.zero_polls = zero_polls
        self.finish_after = finish_after
        self.source = source
        self.final_source = final_source if final_source is not None else source
        self.final_state = final_state
        self.error = error
        self.final_overrides = final_overrides or {}
        self.state = 'idle'
        self.polls = 0
        self.params = {}

    def status(self):
        source = self.final_source if self.state in ('finished', 'error') else (
            self.source if self.polls > self.zero_polls else (0, 0))
        status = {'state': self.state, 'path': self.params.get('path', ''), 'frames': 1,
                  'dropped_frames': 0, 'elapsed_ms': 100, 'duration_ms': self.params.get('duration_ms', 0),
                  'fps': self.params.get('fps', 60), 'width': 1920, 'height': 1080,
                  'source_width': source[0], 'source_height': source[1],
                  'format': 'mp4', 'encoder': 'libx264',
                  'error': self.error if self.state == 'error' else ''}
        if self.state in ('finished', 'error'):
            for key, value in self.final_overrides.items():
                if value is ...:
                    status.pop(key, None)
                else:
                    status[key] = value
        return status

    def call(self, method, params):
        self.calls.append((method, params))
        if method == 'recording.start':
            if Path(params['path']).exists():
                raise RuntimeError('output already exists')
            self.params = params
            self.state = 'recording'
            self.polls = 0
        elif method == 'recording.stop':
            self.state = self.final_state
        elif method == 'recording.status':
            if self.state == 'recording':
                self.polls += 1
                if self.polls - self.zero_polls >= self.finish_after:
                    self.state = self.final_state
        else:
            raise AssertionError(method)
        return self.status()


class FilmTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_capture_command_linux(self):
        self.assertEqual(film.capture_command('ffmpeg', 'a.mkv', 3, 60, ':23', False),
                         ['ffmpeg', '-hide_banner', '-loglevel', 'warning', '-y', '-f', 'x11grab',
                          '-framerate', '60', '-video_size', '1920x1080', '-draw_mouse', '0', '-i',
                          ':23+0,0', '-t', '3', '-an', '-c:v', 'mjpeg', '-q:v', '3', '-pix_fmt',
                          'yuvj420p', 'a.mkv'])
        for value in (None, ':x', ':1+2,3'):
            with self.assertRaises(ValueError):
                film.capture_command('ffmpeg', 'a.mkv', 3, display=value, windows=False)

    def test_capture_command_windows(self):
        self.assertEqual(film.capture_command('ffmpeg', 'a.mkv', 3, 60, None, True, refresh_hz=120),
                         ['ffmpeg', '-hide_banner', '-loglevel', 'warning', '-y', '-f', 'lavfi', '-i',
                          'ddagrab=framerate=120:dup_frames=0:draw_mouse=0,hwdownload,format=bgra',
                          '-t', '3', '-an', '-fps_mode', 'cfr', '-r', '60',
                          '-c:v', 'mjpeg', '-q:v', '3', '-pix_fmt', 'yuvj420p', 'a.mkv'])
        with self.assertRaises(ValueError):
            film.capture_command('ffmpeg', 'a.mkv', 3, display=':1', windows=True, refresh_hz=120)

    def test_capture_command_windows_panel_rates(self):
        for refresh, capture in ((48, 60), (60, 60), (144, 144)):
            with self.subTest(refresh=refresh):
                command = film.capture_command('ffmpeg', 'a.mkv', 3, windows=True, refresh_hz=refresh)
                self.assertIn(f'ddagrab=framerate={capture}:dup_frames=0:draw_mouse=0,hwdownload,format=bgra',
                              command)
                self.assertEqual(command[command.index('-an') + 1:command.index('-c:v')],
                                 ['-fps_mode', 'cfr', '-r', '60'])

    def test_capture_command_windows_requires_integer_refresh(self):
        for refresh in (None, 0, -1, 60.0, '120', True):
            with self.subTest(refresh=refresh), \
                    self.assertRaisesRegex(ValueError, '^Windows capture needs the display refresh rate$'):
                film.capture_command('ffmpeg', 'a.mkv', 3, windows=True, refresh_hz=refresh)

    def test_capture_command_linux_ignores_refresh(self):
        expected = film.capture_command('ffmpeg', 'a.mkv', 3, 60, ':23', False)
        self.assertEqual(film.capture_command('ffmpeg', 'a.mkv', 3, 60, ':23', False, refresh_hz=144), expected)

    def test_probe_parses_framemd5(self):
        path = self.root / 'film.mkv'
        path.write_bytes(b'abc')
        header = '#tb 0: 1/60\n#dimensions 0: 1920x1080\n'
        hashes = [str(i if i < 60 or i >= 120 else 60 + (i - 60) // 2) for i in range(150)]
        text = header + ''.join(f'0, {i}, {i}, 1, 100, {value}\n' for i, value in enumerate(hashes))
        with mock.patch.object(film.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, text, '')):
            result = film.film_probe(path, 'ffmpeg')
        self.assertEqual((result['frames'], result['duration'], result['captured_fps']), (150, '2.500000', 60.0))
        self.assertEqual(result['distinct_per_second'], [60, 30, 30])
        self.assertEqual((result['distinct_fps_min'], result['distinct_fps_median']), (30, 45))
        self.assertEqual((result['width'], result['height'], result['size']), (1920, 1080, '3'))
        text = '#tb 0: 1/1000\n#dimensions 0: 320x180\n' + ''.join(
            f'0, {i * 20}, {i * 20}, 20, 1, {i}\n' for i in range(75))
        with mock.patch.object(film.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, text, '')):
            result = film.film_probe(path, 'ffmpeg')
        self.assertEqual((result['duration'], result['captured_fps'], result['distinct_per_second']),
                         ('1.500000', 50.0, [50, 25]))
        self.assertEqual((result['distinct_fps_min'], result['distinct_fps_median']), (50, 50))

    def test_probe_failure_and_no_frames(self):
        path = self.root / 'film.mkv'
        path.write_bytes(b'x')
        with mock.patch.object(film.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1, '', 'bad film')):
            with self.assertRaisesRegex(RuntimeError, 'bad film'):
                film.film_probe(path, 'ffmpeg')
        with mock.patch.object(film.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, '#tb 0: 1/60\n', '')):
            with self.assertRaisesRegex(RuntimeError, 'no frames'):
                film.film_probe(path, 'ffmpeg')

    def test_probe_real_film(self):
        try:
            ffmpeg = film.ffmpeg_path()
        except RuntimeError as exc:
            self.skipTest(str(exc))
        path = self.root / 'test.mkv'
        subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-y', '-f', 'lavfi',
                        '-i', 'testsrc=size=320x180:rate=60', '-t', '2', '-c:v', 'mjpeg',
                        '-threads', '1', '-pix_fmt', 'yuvj420p', str(path)], check=True, timeout=60)
        result = film.film_probe(path, ffmpeg)
        self.assertEqual((result['frames'], result['width'], result['height']), (120, 320, 180))
        self.assertEqual(result['distinct_per_second'], [60, 60])

    def context(self):
        out = self.root / 'out'
        row = out / 'row'
        row.mkdir(parents=True)
        state = self.root / 'state' / 'run-offline'
        state.mkdir(parents=True)
        (state / 'run.json').write_text(json.dumps({'owned_pids': [{'pid': 42, 'start': '1234'}]}))
        (self.root / 'config.json').write_text(json.dumps({'instances': [{'key': 'offline', 'display': ':123'}]}))
        return SimpleNamespace(row_dir=row, on='offline', runner=SimpleNamespace(out=out),
                               check_stop=lambda: None, call=lambda method, params: {'state': 'idle'})

    def fake_ffmpeg(self, fails=False):
        path = self.root / 'ffmpeg'
        if fails:
            text = '#!/usr/bin/python3\nimport sys\nsys.exit(1)\n'
        else:
            text = '''#!/usr/bin/python3
import select, sys, time
from pathlib import Path
Path(sys.argv[-1]).write_bytes(b'film')
end = time.monotonic() + float(sys.argv[sys.argv.index('-t') + 1])
while time.monotonic() < end:
    ready, _, _ = select.select([sys.stdin], [], [], min(0.05, end - time.monotonic()))
    if ready and sys.stdin.read(1) == 'q':
        break
'''
        path.write_text(text)
        path.chmod(0o755)
        return path

    @unittest.skipIf(os.name == 'nt', 'POSIX fake ffmpeg executable')
    def test_take_flow_with_a_fake_ffmpeg(self):
        ctx = self.context()
        fake = self.fake_ffmpeg()
        probe = {'duration': '0.300000', 'width': 1920, 'height': 1080}
        with mock.patch.dict(os.environ, {'EDEN_FFMPEG': str(fake)}), \
                mock.patch.object(host_os, 'window_front', create=True) as front, \
                mock.patch.object(film, 'film_probe', return_value=probe):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='desktop') as cue:
                cue('one')
                cue('two')
        front.assert_not_called()
        receipt = json.loads((ctx.row_dir / 'clip-take.json').read_text())
        self.assertEqual(set(receipt), {'display', 'size', 'fps', 'source', 'cues_after_first_bytes',
                                       'capture_status', 'cap_s', 'backend', 'host_os', 'recorder',
                                       'film_probe', 'length_vs_cap', 'capture_hz', 'window', 'window_end'})
        self.assertIsNone(receipt['capture_hz'])
        self.assertIsNone(receipt['window'])
        self.assertEqual((receipt['display'], receipt['size'], receipt['fps'], receipt['capture_status']),
                         (':123', [1920, 1080], 60, 0))
        self.assertEqual([c['label'] for c in receipt['cues_after_first_bytes']], ['one', 'two'])
        self.assertEqual(receipt['source'], str(ctx.row_dir / 'clip-1080p-capture.mkv'))
        self.assertTrue((ctx.row_dir / 'clip-1080p-capture.log').is_file())
        self.assertEqual(receipt['length_vs_cap'], 1)

    @unittest.skipIf(os.name == 'nt', 'POSIX fake ffmpeg executable')
    def test_take_stop_after_body_ends_the_film_early(self):
        ctx = self.context()
        fake = self.fake_ffmpeg()
        start = time.monotonic()
        with mock.patch.dict(os.environ, {'EDEN_FFMPEG': str(fake)}), \
                mock.patch.object(film, 'film_probe', return_value={'duration': '1', 'width': 1920, 'height': 1080}):
            with film.take(ctx, 'early', 30, before=0, after=0, stop_after_body=True, backend='desktop'):
                pass
        receipt = json.loads((ctx.row_dir / 'early-take.json').read_text())
        self.assertTrue(receipt['recorder']['stopped_early'])
        self.assertEqual(receipt['capture_status'], 0)
        self.assertLess(time.monotonic() - start, 5)

    def test_take_refuses_a_run_it_does_not_own(self):
        ctx = self.context()
        (self.root / 'state' / 'run-offline' / 'run.json').write_text('{"owned_pids":[]}')
        with self.assertRaisesRegex(RuntimeError, 'capture requires the owned run'):
            with film.take(ctx, 'refused', 3):
                pass

    def test_take_refuses_missing_display(self):
        ctx = self.context()
        with mock.patch.object(host_os, 'WINDOWS', False):
            for instances in ([], [{'key': 'offline'}]):
                (self.root / 'config.json').write_text(json.dumps({'instances': instances}))
                with self.assertRaisesRegex(RuntimeError, '^capture requires the instance display in config.json$'):
                    with film.take(ctx, 'refused', 3, backend='desktop'):
                        pass

    @unittest.skipIf(os.name == 'nt', 'POSIX fake ffmpeg executable')
    def test_take_reports_a_recorder_that_never_starts(self):
        ctx = self.context()
        with mock.patch.dict(os.environ, {'EDEN_FFMPEG': str(self.fake_ffmpeg(fails=True))}):
            with self.assertRaisesRegex(RuntimeError, '1080p capture did not start'):
                with film.take(ctx, 'bad', 3, before=0, after=0, backend='desktop'):
                    pass

    def test_windows_recorder_goes_through_the_interactive_task(self):
        output = self.root / 'film.mkv'
        calls = []
        class FakeProcess:
            pid = 42
            def poll(self):
                return 0
            def wait(self, timeout=None):
                return 0
        def popen(command, **kwargs):
            Path(command[-1]).write_bytes(b'film')
            return FakeProcess()
        def start(name, argv, cwd, limit_s):
            calls.append((name, argv, cwd, limit_s))
            xml = Path(cwd) / f'{name}.task.xml'
            xml.write_text('task')
            thread = threading.Thread(target=film._record, args=(argv[-1],))
            thread.start()
            thread.join()
            return xml
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'display_refresh_hz', return_value=120, create=True) as refresh, \
                mock.patch.object(host_os, 'interactive_task_start', side_effect=start), \
                mock.patch.object(host_os, 'interactive_task_running'), \
                mock.patch.object(host_os, 'interactive_task_end') as end, \
                mock.patch.object(film.subprocess, 'Popen', side_effect=popen):
            recorder = film.Recorder(output, 3, ffmpeg='ffmpeg')
            recorder.start()
            status = recorder.finish(5)
        refresh.assert_called_once_with()
        self.assertEqual(recorder.refresh_hz, 120)
        self.assertEqual(recorder.capture_hz, 120)
        spec = json.loads(recorder.spec.read_text())
        self.assertEqual(spec['capture_hz'], 120)
        self.assertIn('ddagrab=framerate=120:dup_frames=0:draw_mouse=0,hwdownload,format=bgra',
                      spec['command'])
        name, argv, cwd, limit = calls[0]
        self.assertRegex(name, r'^EdenFilm-[0-9a-f]{12}$')
        self.assertEqual(Path(argv[0]).name, 'pythonw.exe')
        self.assertEqual(argv[1:3], ['-X', 'utf8'])
        self.assertEqual((cwd, limit, status['returncode']), (self.root, 63, 0))
        end.assert_called_once_with(name)
        self.assertFalse((self.root / f'{name}.task.xml').exists())

    def test_windows_relative_smoke_output_is_readable_from_task_cwd(self):
        out = self.root / 'takes'
        out.mkdir()
        def start(name, argv, cwd, limit_s):
            with chdir(cwd):
                spec = json.loads(Path(argv[-1]).read_text())
                self.assertEqual(Path(spec['command'][-1]).resolve(), out / 'clip.mkv')
                Path(spec['command'][-1]).write_bytes(b'movie')
                Path(spec['status']).write_text('{"returncode": 0}')
        with chdir(self.root), mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'display_refresh_hz', return_value=120, create=True), \
                mock.patch.object(host_os, 'interactive_task_start', side_effect=start), \
                mock.patch.object(host_os, 'interactive_task_end'):
            rec = film.Recorder('takes/clip.mkv', 3, ffmpeg='ffmpeg')
            rec.start()
            self.assertEqual(rec.finish(1)['returncode'], 0)

    def test_windows_recorder_refuses_unknown_refresh(self):
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'display_refresh_hz', side_effect=OSError('no refresh'), create=True):
            with self.assertRaisesRegex(OSError, 'no refresh'):
                film.Recorder(self.root / 'film.mkv', 3, ffmpeg='ffmpeg')

    def test_take_receipt_includes_windows_capture_rate(self):
        ctx = self.context()
        recorder = mock.Mock()
        recorder.backend = 'ddagrab'
        recorder.capture_hz = 120
        recorder.finish.return_value = {'returncode': 0}
        probe = {'duration': '3', 'width': 1920, 'height': 1080}
        window = {'foreground': True, 'foreground_title': 'Eden', 'covers_monitor': True,
                  'rect': [0, 0, 1920, 1080], 'monitor': [0, 0, 1920, 1080], 'covered_by': []}
        window_end = {**window, 'activated': False}
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'eden_pid', return_value=42, create=True) as eden_pid, \
                mock.patch.object(host_os, 'window_front', return_value=window, create=True) as front, \
                mock.patch.object(host_os, 'window_state', return_value=window_end) as end, \
                mock.patch.object(film, 'Recorder', return_value=recorder), \
                mock.patch.object(film, 'film_probe', return_value=probe), \
                mock.patch.object(film.time, 'sleep'):
            with film.take(ctx, 'clip', 3, before=0, after=0, backend='desktop'):
                pass
        receipt = json.loads((ctx.row_dir / 'clip-take.json').read_text())
        self.assertEqual((receipt['host_os'], receipt['backend'], receipt['capture_hz']),
                         ('windows', 'ddagrab', 120))
        self.assertEqual(receipt['window'], window)
        self.assertEqual(receipt['window_end'], window_end)
        eden_pid.assert_called_once_with([{'pid': 42, 'start': '1234'}])
        front.assert_called_once_with(42, ctx.row_dir)
        end.assert_called_once_with(42, ctx.row_dir)
        recorder.start.assert_called_once_with()

    def test_take_never_fronts_a_foreign_eden(self):
        ctx = self.context()
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, '_run', return_value='[{"pid":123,"start":"1234"}]'), \
                mock.patch.object(host_os, 'window_front') as front, \
                mock.patch.object(film, 'Recorder') as recorder:
            with self.assertRaisesRegex(RuntimeError, 'does not own'):
                with film.take(ctx, 'foreign', 3, backend='desktop'):
                    self.fail('foreign Eden accepted')
            front.assert_not_called()
            recorder.return_value.start.assert_not_called()

    def test_take_checks_the_window_when_recording_ends(self):
        ctx = self.context()
        good = {'foreground': True, 'foreground_title': 'Eden', 'covers_monitor': True,
                'rect': [0, 0, 1920, 1080], 'monitor': [0, 0, 1920, 1080], 'covered_by': []}
        covered = {'title': 'Armoury Crate SE', 'class': 'ApplicationFrameWindow'}
        cases = (
            (OSError('boom'), 'film: the window check after the take failed: boom'),
            ({**good, 'foreground': False, 'foreground_title': 'Armoury Crate SE'},
             'film: the Eden window was no longer in front when the take ended: Armoury Crate SE is'),
            ({**good, 'covers_monitor': False, 'rect': [0, 0, 1920, 1044]},
             'film: the Eden window [0, 0, 1920, 1044] no longer covered its monitor [0, 0, 1920, 1080] '
             'when the take ended'),
            ({key: value for key, value in good.items() if key != 'covered_by'},
             'film: the window check after the take did not report what covers Eden'),
            ({**good, 'covered_by': [covered]},
             'film: another window was drawn over Eden when the take ended: Armoury Crate SE '
             '(ApplicationFrameWindow)'),
        )
        for index, (window_end, message) in enumerate(cases):
            with self.subTest(window_end=window_end):
                recorder = mock.Mock(backend='ddagrab', capture_hz=120)
                recorder.finish.return_value = {'returncode': 0}
                result = {'side_effect': window_end} if isinstance(window_end, OSError) else {'return_value': window_end}
                with mock.patch.object(host_os, 'WINDOWS', True), \
                        mock.patch.object(host_os, 'eden_pid', return_value=42), \
                        mock.patch.object(host_os, 'window_front', return_value=good), \
                        mock.patch.object(host_os, 'window_state', **result) as end, \
                        mock.patch.object(film, 'Recorder', return_value=recorder), \
                        mock.patch.object(film, 'film_probe', return_value={'duration': '3'}), \
                        mock.patch.object(film.time, 'sleep'):
                    with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
                        with film.take(ctx, f'clip-{index}', 3, before=0, after=0, backend='desktop'):
                            pass
                recorder.finish.assert_called_once()
                end.assert_called_once_with(42, ctx.row_dir)
                receipt = json.loads((ctx.row_dir / f'clip-{index}-take.json').read_text())
                self.assertEqual(receipt['window_end'], None if isinstance(window_end, OSError) else window_end)
                if isinstance(window_end, OSError):
                    self.assertEqual(receipt['window_end_error'], 'boom')
                else:
                    self.assertNotIn('window_end_error', receipt)

    def test_take_body_exception_wins_over_bad_end_window(self):
        ctx = self.context()
        good = {'foreground': True, 'covers_monitor': True, 'covered_by': []}
        bad = {**good, 'foreground': False, 'foreground_title': 'other'}
        recorder = mock.Mock(backend='ddagrab', capture_hz=120)
        recorder.finish.return_value = {'returncode': 0}
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'eden_pid', return_value=42), \
                mock.patch.object(host_os, 'window_front', return_value=good), \
                mock.patch.object(host_os, 'window_state', return_value=bad) as end, \
                mock.patch.object(film, 'Recorder', return_value=recorder), \
                mock.patch.object(film, 'film_probe', return_value={'duration': '3'}), \
                mock.patch.object(film.time, 'sleep'):
            with self.assertRaisesRegex(ValueError, '^body$'):
                with film.take(ctx, 'clip', 3, before=0, after=0, backend='desktop'):
                    raise ValueError('body')
        recorder.finish.assert_called_once()
        end.assert_called_once_with(42, ctx.row_dir)
        self.assertEqual(json.loads((ctx.row_dir / 'clip-take.json').read_text())['window_end'], bad)

    def test_take_linux_receipt_has_no_end_window(self):
        ctx = self.context()
        recorder = mock.Mock(backend='x11grab', capture_hz=None)
        recorder.finish.return_value = {'returncode': 0}
        with mock.patch.object(host_os, 'WINDOWS', False), \
                mock.patch.object(host_os, 'window_state') as end, \
                mock.patch.object(film, 'Recorder', return_value=recorder), \
                mock.patch.object(film, 'film_probe', return_value={'duration': '3'}), \
                mock.patch.object(film.time, 'sleep'):
            with film.take(ctx, 'clip', 3, before=0, after=0, backend='desktop'):
                pass
        end.assert_not_called()
        self.assertIsNone(json.loads((ctx.row_dir / 'clip-take.json').read_text())['window_end'])

    def test_take_refuses_when_eden_is_not_foreground(self):
        ctx = self.context()
        window = {'foreground': False, 'foreground_title': 'Armoury Crate SE', 'covers_monitor': False}
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'eden_pid', return_value=42, create=True), \
                mock.patch.object(host_os, 'window_front', return_value=window, create=True), \
                mock.patch.object(film, 'Recorder') as recorder:
            with self.assertRaisesRegex(RuntimeError,
                                        '^film: the Eden window is not in front: Armoury Crate SE is$'):
                with film.take(ctx, 'clip', 3, before=0, after=0, backend='desktop'):
                    pass
        recorder.return_value.start.assert_not_called()

    def test_take_refuses_when_eden_does_not_cover_the_monitor(self):
        ctx = self.context()
        window = {'foreground': True, 'foreground_title': 'Eden', 'covers_monitor': False,
                  'rect': [0, 0, 1920, 1044], 'monitor': [0, 0, 1920, 1080], 'covered_by': []}
        recorder = mock.Mock()
        recorder.backend = 'ddagrab'
        recorder.capture_hz = 120
        recorder.finish.return_value = {'returncode': 0}
        probe = {'duration': '3', 'width': 1920, 'height': 1080}
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'eden_pid', return_value=42), \
                mock.patch.object(host_os, 'window_front', return_value=window), \
                mock.patch.object(film, 'Recorder', return_value=recorder), \
                mock.patch.object(film, 'film_probe', return_value=probe), \
                mock.patch.object(film.time, 'sleep'):
            with self.assertRaisesRegex(
                    RuntimeError, r'^film: the Eden window \[0, 0, 1920, 1044\] '
                                  r'does not cover its monitor \[0, 0, 1920, 1080\]$'):
                with film.take(ctx, 'clip', 3, before=0, after=0, backend='desktop'):
                    pass
            recorder.start.assert_not_called()
            for value in ('missing', None, 1, 'true'):
                with self.subTest(covers_monitor=value):
                    window.pop('covers_monitor', None)
                    if value != 'missing':
                        window['covers_monitor'] = value
                    with self.assertRaisesRegex(
                            RuntimeError, '^film: the window check did not report whether Eden covers its monitor$'):
                        with film.take(ctx, 'clip', 3, before=0, after=0, backend='desktop'):
                            pass
                    recorder.start.assert_not_called()

    def test_take_refuses_a_covering_window_or_missing_check(self):
        ctx = self.context()
        for covered, message in (
                ([{'title': 'Armoury Crate SE', 'class': 'ApplicationFrameWindow',
                   'pid': 45, 'rect': [0, 0, 1280, 720], 'topmost': True}],
                 'film: another window is drawn over Eden: Armoury Crate SE \\(ApplicationFrameWindow\\)'),
                (None, 'film: the window check did not report what covers Eden')):
            with self.subTest(covered=covered):
                window = {'foreground': True, 'foreground_title': 'Eden', 'covers_monitor': True}
                if covered is not None:
                    window['covered_by'] = covered
                with mock.patch.object(host_os, 'WINDOWS', True), \
                        mock.patch.object(host_os, 'eden_pid', return_value=42), \
                        mock.patch.object(host_os, 'window_front', return_value=window), \
                        mock.patch.object(film, 'Recorder') as recorder:
                    with self.assertRaisesRegex(RuntimeError, '^' + message + '$'):
                        with film.take(ctx, 'clip', 3, before=0, after=0, backend='desktop'):
                            pass
                recorder.return_value.start.assert_not_called()

    def test_smoke_output_includes_capture_rate(self):
        for capture in (None, 120):
            with self.subTest(capture=capture):
                recorder = mock.Mock()
                recorder.backend = 'ddagrab' if capture else 'x11grab'
                recorder.capture_hz = capture
                recorder.finish.return_value = {'returncode': 0}
                probe = {'width': 1920, 'height': 1080}
                output = io.StringIO()
                with mock.patch.object(film, 'Recorder', return_value=recorder), \
                        mock.patch.object(film, 'film_probe', return_value=probe), \
                        redirect_stdout(output):
                    self.assertEqual(film.main(['smoke', '--backend', 'desktop', '--out', str(self.root)]), 0)
                self.assertEqual(json.loads(output.getvalue())['capture_hz'], capture)

    def test_fullscreen_hook(self):
        class Ctx:
            def __init__(self, checked=False):
                self.checked = checked
                self.calls = []
            def call(self, method, params):
                self.calls.append((method, params))
                if method == 'ui.tree':
                    return [{'name': 'action_Fullscreen', 'properties': {'checked': {'value': self.checked}}}]
                self.checked = True
        with mock.patch.object(film.time, 'sleep') as sleep:
            ctx = Ctx()
            self.assertEqual(film.fullscreen(ctx), {'fullscreen': True, 'was': False, 'settled_s': 3.0})
            self.assertEqual(ctx.calls, [('ui.tree', {'target': 'action_Fullscreen'}),
                                         ('ui.trigger', {'target': 'action_Fullscreen'}),
                                         ('ui.tree', {'target': 'action_Fullscreen'})])
            sleep.assert_called_once_with(3.0)
            sleep.reset_mock()
            ctx.calls.clear()
            self.assertEqual(film.fullscreen(ctx), {'fullscreen': True, 'was': True, 'settled_s': 0})
            self.assertEqual(ctx.calls, [('ui.tree', {'target': 'action_Fullscreen'}),
                                         ('ui.tree', {'target': 'action_Fullscreen'})])
            sleep.assert_not_called()
            missing = SimpleNamespace(call=lambda method, params: [])
            with self.assertRaisesRegex(RuntimeError, '^fullscreen action is not readable$'):
                film.fullscreen(missing)
            sleep.assert_not_called()
            stuck = SimpleNamespace(call=lambda method, params: [{'properties': {'checked': {'value': False}}}])
            with self.assertRaisesRegex(RuntimeError, '^fullscreen did not stay on$'):
                film.fullscreen(stuck)
            sleep.assert_not_called()

    def test_shared_hook_registration(self):
        self.assertIn('film', runner.SHARED_HOOKS)
        self.assertEqual(runner.load_step(self.root, 'film:record').__name__, 'record')


class NativeFilmTests(unittest.TestCase):
    context = FilmTests.context

    def setUp(self):
        FilmTests.setUp(self)
        self.enterContext(mock.patch.object(host_os, 'WINDOWS', False))
        self.enterContext(mock.patch.object(film.time, 'sleep'))
        self.enterContext(mock.patch.object(
            film, 'film_probe', return_value={'duration': '0.300000', 'width': 1920, 'height': 1080}))

    def eden_context(self, **kwargs):
        ctx = self.context()
        eden = FakeEden(**kwargs)
        ctx.call = eden.call
        return ctx, eden

    def receipt(self, ctx):
        return json.loads((ctx.row_dir / 'clip-take.json').read_text())

    def methods(self, eden, method):
        return [params for name, params in eden.calls if name == method]

    def test_smoke_without_desktop_opt_in_never_opens_recorder(self):
        with mock.patch.object(film, 'Recorder', side_effect=AssertionError('desktop capture opened')) as desktop, \
                redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                film.main(['smoke', '--out', str(self.root)])
            desktop.assert_not_called()

    def test_wrong_aspect_refused_before_legacy_take_body(self):
        # At 21:9 Eden derives an even output height of 822 from the requested width.
        ctx, eden = self.eden_context(source=(1920, 822))
        ctx.call = lambda method, params: {**eden.call(method, params), 'height': 822}
        with self.assertRaisesRegex(RuntimeError, '1920x1080'):
            with film.take(ctx, 'clip', 3, before=0, after=0):
                self.fail('non-1080p take entered the row body')
        self.assertEqual(self.methods(eden, 'recording.stop'), [{}])

    def test_stop_marker_after_start_releases_native_recorder(self):
        ctx, eden = self.eden_context()
        live = object.__new__(runner.Runner)
        live.out = ctx.runner.out
        live.pace = {'first_row_done': True}
        live._gate_context = threading.local()
        live.log = lambda record: None

        def request(method, params):
            result = eden.call(method, params)
            if method == 'recording.start':
                (live.out / 'STOP').write_text('operator stop')
            return {'ok': True, 'result': result}

        live.clients = {ctx.on: SimpleNamespace(request=request)}
        ctx.call = lambda method, params: live.call(ctx.on, method, params)
        with self.assertRaisesRegex(runner.StopRun, 'operator stop'):
            with film.take(ctx, 'clip', 3, before=0, after=0):
                self.fail('body entered after STOP')
        self.assertEqual(self.methods(eden, 'recording.stop'), [{}])
        self.assertNotEqual(eden.state, 'recording')

    def test_native_default_flow_and_receipt(self):
        ctx, eden = self.eden_context(zero_polls=2)
        with mock.patch.object(film, 'Recorder') as desktop:
            desktop.return_value.finish.return_value = {'returncode': 0}
            with film.take(ctx, 'clip', 0.3, before=0, after=0) as cue:
                cue('one')
                cue('two')
        desktop.assert_not_called()
        self.assertEqual(self.methods(eden, 'recording.start'), [{
            'path': str(ctx.row_dir / 'clip-1080p-capture.mp4'), 'format': 'mp4',
            'fps': 60, 'width': 1920, 'duration_ms': 300}])
        receipt = self.receipt(ctx)
        self.assertEqual(set(receipt), {'display', 'size', 'fps', 'source', 'cues_after_first_bytes',
                                       'capture_status', 'cap_s', 'backend', 'host_os', 'recorder',
                                       'film_probe', 'length_vs_cap', 'capture_hz', 'window', 'window_end'})
        self.assertEqual(receipt['backend'], 'native')
        self.assertEqual(receipt['source'], str(ctx.row_dir / 'clip-1080p-capture.mp4'))
        self.assertEqual(receipt['capture_status'], 0)
        self.assertEqual(receipt['recorder']['state'], 'finished')
        self.assertEqual(receipt['display'], ':123')
        self.assertEqual((receipt['capture_hz'], receipt['window'], receipt['window_end']), (None, None, None))
        self.assertEqual([cue['label'] for cue in receipt['cues_after_first_bytes']], ['one', 'two'])
        self.assertEqual(receipt['length_vs_cap'], 1)

    def test_native_removes_stale_output_before_start(self):
        ctx, eden = self.eden_context()
        output = ctx.row_dir / 'clip-1080p-capture.mp4'
        output.write_bytes(b'stale')
        with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
            pass
        self.assertEqual(len(self.methods(eden, 'recording.start')), 1)
        self.assertFalse(output.exists())

    def test_native_windows_does_not_query_desktop(self):
        ctx, eden = self.eden_context()
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'eden_pid') as pid, \
                mock.patch.object(host_os, 'window_front') as front, \
                mock.patch.object(host_os, 'window_state') as state, \
                mock.patch.object(host_os, 'display_refresh_hz') as refresh:
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                pass
        for check in (pid, front, state, refresh):
            check.assert_not_called()
        self.assertEqual(self.receipt(ctx)['host_os'], 'windows')
        self.assertEqual(len(self.methods(eden, 'recording.start')), 1)

    def test_native_linux_without_display(self):
        ctx, eden = self.eden_context()
        (self.root / 'config.json').write_text(json.dumps({'instances': [{'key': 'offline'}]}))
        with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
            pass
        self.assertIsNone(self.receipt(ctx)['display'])
        self.assertEqual(len(self.methods(eden, 'recording.start')), 1)

    def test_native_refuses_enlarged_first_picture(self):
        ctx, eden = self.eden_context(source=(1280, 720))
        message = 'film: Eden drew the game at 1280x720, under the 1920x1080 film: an enlarged copy'
        with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                self.fail('body entered')
        self.assertEqual(self.methods(eden, 'recording.stop'), [{}])

    def test_native_refuses_picture_that_shrank_at_end(self):
        ctx, eden = self.eden_context(final_source=(1280, 720))
        message = 'film: Eden drew the game at 1280x720, under the 1920x1080 film: an enlarged copy'
        body = []
        with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                body.append(True)
        self.assertEqual(body, [True])
        self.assertEqual(self.receipt(ctx)['recorder']['source_width'], 1280)

    def test_native_refuses_missing_or_noninteger_final_width(self):
        ctx = self.context()
        for value in (..., '1920'):
            with self.subTest(value=value):
                eden = FakeEden(final_overrides={'source_width': value})
                ctx.call = eden.call
                rendered = None if value is ... else value
                message = f'film: Eden drew the game at {rendered}x1080, under the 1920x1080 film: an enlarged copy'
                with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
                    with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                        pass
                self.assertEqual(self.receipt(ctx)['recorder'].get('source_width'), rendered)

    def test_native_eden_error_is_recorded_and_reported(self):
        ctx, eden = self.eden_context(final_state='error', error='disk full')
        with self.assertRaisesRegex(RuntimeError, '^1080p capture failed: disk full$'):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                pass
        self.assertEqual(self.receipt(ctx)['capture_status'], 1)
        self.assertEqual(self.receipt(ctx)['recorder']['error'], 'disk full')

    def test_native_no_first_picture_stops(self):
        ctx, eden = self.eden_context(zero_polls=10000)
        ticks = iter(i * 0.05 for i in range(100))
        with mock.patch.object(film, 'NATIVE_START_S', 0.15, create=True), \
                mock.patch.object(film.time, 'monotonic', side_effect=lambda: next(ticks)):
            with self.assertRaisesRegex(RuntimeError, '^1080p capture did not start: '):
                with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                    self.fail('body entered')
        self.assertEqual(self.methods(eden, 'recording.stop'), [{}])

    def test_native_ended_before_first_picture_stops(self):
        ctx, eden = self.eden_context(finish_after=1)
        with self.assertRaisesRegex(RuntimeError, '^1080p capture did not start: '):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                self.fail('body entered')
        self.assertEqual(self.methods(eden, 'recording.stop'), [{}])

    def test_native_finish_timeout_stops(self):
        ctx, eden = self.eden_context(finish_after=10000)
        output = ctx.row_dir / 'clip-1080p-capture.mp4'
        ticks = iter(i * 0.05 for i in range(100))
        with mock.patch.object(film.time, 'monotonic', side_effect=lambda: next(ticks)):
            recorder = film.NativeRecorder(ctx, output, 1).start()
            with self.assertRaisesRegex(RuntimeError, '^' + re.escape(
                    f'1080p capture exceeded its limit: {output}') + '$'):
                recorder.finish(0.15)
        self.assertEqual(self.methods(eden, 'recording.stop'), [{}])

    def test_native_cue_time_counts_from_start_not_first_picture(self):
        ctx, eden = self.eden_context(zero_polls=2)
        ticks = iter((100, 100.1, 100.2, 100.3, 101.4, 101.5, 101.6, 101.7))
        with mock.patch.object(film.time, 'monotonic', side_effect=lambda: next(ticks)):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native') as cue:
                cue('action')
        self.assertEqual(self.receipt(ctx)['cues_after_first_bytes'], [{'label': 'action', 'seconds': 1.4}])

    def test_enlarged_rejects_missing_or_noninteger_dimensions(self):
        good = {'source_width': 1920, 'source_height': 1080, 'width': 1920, 'height': 1080}
        self.assertIsNone(film._enlarged(good))
        for field in good:
            for value in (None, '1920', True):
                with self.subTest(field=field, value=value):
                    self.assertIsNotNone(film._enlarged({**good, field: value}))

    def test_native_stop_after_body_is_synchronous(self):
        ctx, eden = self.eden_context(finish_after=100)
        with film.take(ctx, 'clip', 30, before=0, after=0, stop_after_body=True, backend='native'):
            self.assertEqual(self.methods(eden, 'recording.stop'), [])
        self.assertEqual(self.methods(eden, 'recording.stop'), [{}])
        self.assertEqual(self.receipt(ctx)['recorder']['state'], 'finished')

    def test_native_body_exception_wins_over_shrunken_picture(self):
        ctx, eden = self.eden_context(final_source=(1280, 720))
        with self.assertRaisesRegex(ValueError, '^body$'):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                raise ValueError('body')
        self.assertEqual(self.receipt(ctx)['recorder']['source_width'], 1280)

    def test_native_body_exception_wins_over_recording_error(self):
        ctx, eden = self.eden_context(final_state='error', error='disk full')
        with self.assertRaisesRegex(ValueError, '^body$'):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                raise ValueError('body')
        self.assertEqual(self.receipt(ctx)['capture_status'], 1)

    def test_backend_selection_and_validation(self):
        ctx = self.context()
        recorder = mock.Mock(backend='x11grab', capture_hz=None)
        recorder.finish.return_value = {'returncode': 0}
        old = mock.Mock(return_value={'state': 'idle'})
        ctx.call = old
        message = ('film: this Eden has no native MP4 recorder; '
                   'for desktop capture pass "backend": "desktop"')
        with mock.patch.object(film, 'Recorder', return_value=recorder) as desktop:
            for backend in (None, 'native'):
                with self.subTest(backend=backend):
                    old.reset_mock()
                    desktop.reset_mock()
                    with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
                        with film.take(ctx, 'clip', 0.3, before=0, after=0, backend=backend):
                            self.fail('body entered')
                    desktop.assert_not_called()
                    old.assert_called_once_with('recording.status', {})
        eden = FakeEden()
        ctx.call = eden.call
        recorder.backend = 'ddagrab'
        good = {'foreground': True, 'covers_monitor': True, 'covered_by': []}
        with mock.patch.object(host_os, 'WINDOWS', True), \
                mock.patch.object(host_os, 'eden_pid', return_value=42), \
                mock.patch.object(host_os, 'window_front', return_value=good) as front, \
                mock.patch.object(host_os, 'window_state', return_value=good), \
                mock.patch.object(film, 'Recorder', return_value=recorder) as desktop:
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='desktop'):
                pass
        desktop.assert_called_once()
        front.assert_called_once()
        self.assertEqual(eden.calls, [])
        with self.assertRaisesRegex(ValueError, '^film: backend must be native or desktop$'):
            with film.take(ctx, 'clip', 0.3, backend='bogus'):
                pass

    def test_record_default_refuses_old_eden(self):
        ctx = self.context()
        old = mock.Mock(return_value={'state': 'idle'})
        ctx.call = old
        recorder = mock.Mock(backend='x11grab', capture_hz=None)
        recorder.finish.return_value = {'returncode': 0}
        message = ('film: this Eden has no native MP4 recorder; '
                   'for desktop capture pass "backend": "desktop"')
        with mock.patch.object(film, 'Recorder', return_value=recorder) as desktop:
            with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
                film.record(ctx, 'clip', 3)
            desktop.assert_not_called()
        old.assert_called_once_with('recording.status', {})

    def test_record_passes_backend_to_take(self):
        ctx = self.context()
        (ctx.row_dir / 'clip-take.json').write_text(json.dumps({'film_probe': {'width': 1920, 'height': 1080}}))
        manager = mock.MagicMock()
        with mock.patch.object(film, 'take', return_value=manager) as take:
            film.record(ctx, 'clip', 3, backend='desktop')
        take.assert_called_once_with(ctx, 'clip', 3, backend='desktop')


if __name__ == '__main__':
    unittest.main()
