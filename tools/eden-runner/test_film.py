import io
import json
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr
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

    def test_take_refuses_a_run_it_does_not_own(self):
        ctx = self.context()
        (self.root / 'state' / 'run-offline' / 'run.json').write_text('{"owned_pids":[]}')
        with self.assertRaisesRegex(RuntimeError, 'capture requires the owned run'):
            with film.take(ctx, 'refused', 3):
                pass

    def test_take_and_record_refuse_desktop_without_side_effects(self):
        ctx = self.context()
        ctx.call = mock.Mock(return_value={'format': 'mp4'})
        movies = {ctx.row_dir / f'clip-1080p-capture.{ext}': ext.encode() for ext in ('mp4', 'mkv')}
        for path, content in movies.items():
            path.write_bytes(content)
        message = ("film: Eden takes must use Eden's built-in MP4 recorder. "
                   "Choose a host whose Eden has that recorder and runs at pace; never change the recorder.")
        started = mock.Mock()
        for windows in (False, True):
            for capture in (film.take, film.record):
                with self.subTest(windows=windows, capture=capture.__name__), \
                        mock.patch.object(host_os, 'WINDOWS', windows), \
                        mock.patch.object(film.subprocess, 'Popen') as process, \
                        mock.patch.object(film, 'ffmpeg_path') as ffmpeg, \
                        mock.patch.object(routes, 'play') as play:
                    with self.assertRaisesRegex(ValueError, '^' + re.escape(message) + '$'):
                        if capture is film.take:
                            with film.take(ctx, 'clip', 3, backend='desktop', on_started=started):
                                self.fail('desktop take entered the row body')
                        else:
                            film.record(ctx, 'clip', 3, play='do-not-play', backend='desktop')
                for effect in (ctx.call, started, process, ffmpeg, play):
                    effect.assert_not_called()
                self.assertEqual(set(ctx.row_dir.iterdir()), set(movies))
                for path, content in movies.items():
                    self.assertEqual(path.read_bytes(), content)

    def test_cli_rejects_removed_capture_commands_without_side_effects(self):
        out = self.root / 'out'
        spec_path = self.root / 'spec.json'
        spec = {'command': ['ffmpeg'], 'status': str(self.root / 'status.json'),
                'stop': str(self.root / 'stop'), 'log': str(self.root / 'capture.log')}
        spec_path.write_text(json.dumps(spec))
        for windows in (False, True):
            for args in (['smoke', '--backend', 'desktop', '--out', str(out)],
                         ['_record', str(spec_path)]):
                with self.subTest(windows=windows, command=args[0]), \
                        mock.patch.object(host_os, 'WINDOWS', windows), \
                        mock.patch.object(film.subprocess, 'Popen') as process, \
                        mock.patch.object(film, 'ffmpeg_path') as ffmpeg, \
                        redirect_stderr(io.StringIO()) as stderr:
                    with self.assertRaises(SystemExit) as rejected:
                        film.main(args)
                    self.assertEqual(rejected.exception.code, 2)
                    self.assertIn(args[0], stderr.getvalue())
                    self.assertIn("built-in MP4 recorder", stderr.getvalue())
                    self.assertIn("film:record", stderr.getvalue())
                for effect in (process, ffmpeg):
                    effect.assert_not_called()
                self.assertEqual(list(self.root.iterdir()), [spec_path])
                self.assertEqual(json.loads(spec_path.read_text()), spec)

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

    def test_release_fps_sample_without_emulation_speed(self):
        ctx, eden = self.eden_context()
        original = ctx.call
        def call(method, params):
            if method == "status":
                return {"game_fps": 51.5, "system_fps": 60.0, "stats_age_ms": 3}
            return original(method, params)
        ctx.call = call
        with film.take(ctx, "clip", 0.3, before=0, after=0, sample_game=True) as cue:
            cue("change")
        sample = self.receipt(ctx)["cues_after_first_bytes"][1]
        self.assertEqual((sample["game_fps"], sample["system_fps"], sample["stats_age_ms"]),
                         (51.5, 60.0, 3))
        self.assertIsNone(sample["emulation_speed"])

    def test_sampled_native_cues_keep_speed_fps_and_utc(self):
        ctx, eden = self.eden_context()
        original = ctx.call
        rates = iter((59.5, 48.25, 58.0))
        def call(method, params):
            if method == 'status':
                return {'game_fps': next(rates), 'emulation_speed': 0.82,
                        'stats_age_ms': 43, 'frame_time_ms': 19.5}
            return original(method, params)
        ctx.call = call
        with film.take(ctx, 'clip', 0.3, before=0, after=0, sample_game=True) as cue:
            cue('applied costume')
        cues = self.receipt(ctx)['cues_after_first_bytes']
        self.assertEqual([c['label'] for c in cues], ['take-start', 'applied costume', 'take-end'])
        self.assertEqual([c['game_fps'] for c in cues], [59.5, 48.25, 58.0])
        self.assertEqual(cues[1]['emulation_speed'], .82)
        self.assertEqual(cues[1]['stats_age_ms'], 43)
        self.assertEqual(cues[1]['frame_time_ms'], 19.5)
        self.assertLessEqual(cues[0]['utc_ns'], cues[1]['utc_ns'])
        self.assertGreater(cues[0]['utc_ns'], 0)
        self.assertEqual(len(self.methods(eden, 'recording.start')), 1)

    def test_native_default_flow_and_receipt(self):
        ctx, eden = self.eden_context(zero_polls=2)
        with film.take(ctx, 'clip', 0.3, before=0, after=0) as cue:
            cue('one')
            cue('two')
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

    def test_failed_probe_retains_receipt_and_fails_completed_take(self):
        ctx, _ = self.eden_context()
        with mock.patch.object(film, 'film_probe', side_effect=ValueError('no video frames')):
            with self.assertRaisesRegex(RuntimeError, 'no video frames'):
                with film.take(ctx, 'clip', 0.3, before=0, after=0):
                    pass
        self.assertEqual(self.receipt(ctx)['film_probe_error'], 'no video frames')

    def test_native_removes_stale_output_before_start(self):
        ctx, eden = self.eden_context()
        output = ctx.row_dir / 'clip-1080p-capture.mp4'
        output.write_bytes(b'stale')
        with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
            pass
        self.assertEqual(len(self.methods(eden, 'recording.start')), 1)
        self.assertFalse(output.exists())

    def test_native_windows_records_through_eden(self):
        ctx, eden = self.eden_context()
        with mock.patch.object(host_os, 'WINDOWS', True):
            with film.take(ctx, 'clip', 0.3, before=0, after=0, backend='native'):
                pass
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

    def test_expected_native_cap_keeps_the_completed_observation(self):
        ctx = self.context()
        for allow, elapsed, accepted in ((True, 300, True), (True, 299, False), (False, 300, False)):
            with self.subTest(allow=allow, elapsed=elapsed), mock.patch.object(
                    film, "film_probe", return_value={"duration": ".3"}):
                eden = FakeEden(finish_after=2, final_overrides={"elapsed_ms": elapsed})
                ctx.call = eden.call
                if accepted:
                    with film.take(ctx, "clip", .3, before=0, after=0, stop_after_body=True,
                                   end_at_cap=allow) as cue:
                        self.assertGreater(cue.remaining(), 0)
                else:
                    with self.assertRaisesRegex(RuntimeError, "ended before the rehearsal body"):
                        with film.take(ctx, "clip", .3, before=0, after=0, stop_after_body=True, end_at_cap=allow):
                            pass
                self.assertEqual(self.receipt(ctx)["recorder"]["elapsed_ms"], elapsed)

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
        message = ('film: this Eden has no native MP4 recorder. '
                   'Choose a host whose Eden has that recorder and runs at pace; never change the recorder.')
        for windows in (False, True):
            for backend in (None, 'native'):
                with self.subTest(windows=windows, backend=backend), \
                        mock.patch.object(host_os, 'WINDOWS', windows), \
                        mock.patch.object(film, 'ffmpeg_path') as ffmpeg, \
                        mock.patch.object(film, 'NativeRecorder') as recorder:
                    ctx.call = mock.Mock(return_value={'state': 'idle'})
                    with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
                        with film.take(ctx, 'clip', 0.3, before=0, after=0, backend=backend):
                            self.fail('body entered')
                    ctx.call.assert_called_once_with('recording.status', {})
                    ffmpeg.assert_not_called()
                    recorder.assert_not_called()
                    self.assertFalse(list(ctx.row_dir.iterdir()))

        ctx.call = mock.Mock()
        with self.assertRaisesRegex(ValueError, '^film: backend must be native$'):
            with film.take(ctx, 'clip', 0.3, backend='bogus'):
                self.fail('unknown backend entered the body')
        ctx.call.assert_not_called()

    def test_record_default_refuses_old_eden(self):
        ctx = self.context()
        message = ('film: this Eden has no native MP4 recorder. '
                   'Choose a host whose Eden has that recorder and runs at pace; never change the recorder.')
        for windows in (False, True):
            with self.subTest(windows=windows), mock.patch.object(host_os, 'WINDOWS', windows), \
                    mock.patch.object(film, 'ffmpeg_path') as ffmpeg, \
                    mock.patch.object(film, 'NativeRecorder') as recorder, \
                    mock.patch.object(routes, 'play') as play:
                ctx.call = mock.Mock(return_value={'state': 'idle'})
                with self.assertRaisesRegex(RuntimeError, '^' + re.escape(message) + '$'):
                    film.record(ctx, 'clip', 3, play='do-not-play')
                ctx.call.assert_called_once_with('recording.status', {})
                for effect in (ffmpeg, recorder, play):
                    effect.assert_not_called()
                self.assertFalse(list(ctx.row_dir.iterdir()))

    def test_record_passes_backend_to_take(self):
        ctx = self.context()
        (ctx.row_dir / 'clip-take.json').write_text(json.dumps({'film_probe': {'width': 1920, 'height': 1080}}))
        manager = mock.MagicMock()
        with mock.patch.object(film, 'take', return_value=manager) as take:
            film.record(ctx, 'clip', 3, backend='native')
        take.assert_called_once_with(ctx, 'clip', 3, backend='native')


if __name__ == '__main__':
    unittest.main()
