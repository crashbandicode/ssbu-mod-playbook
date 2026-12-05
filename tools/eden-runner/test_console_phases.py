from contextlib import contextmanager, redirect_stdout, redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import console_phases


@contextmanager
def fake_owner(run):
    def record(value):
        with (run / 'fake-events.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'phase': value, 'pid': os.getpid()}) + '\n')

    stop = threading.Event()

    def watch():
        while not stop.wait(0.03):
            record('watch')

    class Fake:
        def phase(self, mode):
            record(mode)
            print('native ' + mode, flush=True)
            if mode == 'run' and (run / 'hold-run').exists():
                deadline = time.monotonic() + 8
                while not (run / 'release-run').exists() and time.monotonic() < deadline:
                    time.sleep(0.02)
            if mode == 'up' and (run / 'fail-up').exists():
                return 1
            if mode == 'run' and (run / 'fail-run').exists():
                return 3
            return 0

    record('open')
    watcher = threading.Thread(target=watch)
    watcher.start()
    try:
        yield Fake()
    finally:
        stop.set()
        watcher.join()
        record('close')


class ConsolePhasesTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.run = Path(directory.name).resolve()
        self.run.joinpath('session.json').write_text('{}')
        self.children = []
        self.addCleanup(self.stop_children)
        launch = console_phases._worker_args
        code = (
            'import sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); '
            'from console_phases import _worker; from test_console_phases import fake_owner; '
            'raise SystemExit(_worker(Path(sys.argv[2]), sys.argv[3], fake_owner))'
        )

        def args(run, request):
            self.assertTrue(launch(run, request)[-1] == request)
            return [sys.executable, '-I', '-B', '-u', '-c', code, str(Path(__file__).parent), str(run), request]

        original = subprocess.Popen

        def start(*args, **kwargs):
            child = original(*args, **kwargs)
            self.children.append(child)
            return child

        for thing, field, value in ((console_phases, '_worker_args', args),
                                    (console_phases.subprocess, 'Popen', start)):
            patch = mock.patch.object(thing, field, side_effect=value)
            patch.start()
            self.addCleanup(patch.stop)

    def stop_children(self):
        for child in self.children:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=10)

    def events(self):
        file = self.run / 'fake-events.jsonl'
        result = file.read_text().splitlines() if file.exists() else []
        return [json.loads(line) for line in result if line.endswith('}')]

    def execute(self, phase):
        output = io.StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            code = console_phases.execute(phase, self.run)
        return code, output.getvalue().replace(os.linesep, '\n')

    def wait_for(self, condition):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if condition():
                return
            time.sleep(0.02)
        self.fail('worker did not reach expected state')

    def test_separate_phases_keep_one_adapter_and_monitor_until_after_down(self):
        self.assertEqual(self.execute('up'), (0, 'native up\n'))
        first = len(self.events())
        self.wait_for(lambda: len(self.events()) > first)
        self.run.joinpath('fail-run').touch()
        self.assertEqual(self.execute('run'), (3, 'native run\n'))
        self.assertIsNone(self.children[0].poll())
        self.assertEqual(self.execute('down'), (0, 'native down\n'))
        self.assertEqual(self.children[0].wait(timeout=8), 0)
        actions = [v for v in self.events() if v['phase'] != 'watch']
        self.assertEqual([v['phase'] for v in actions], ['open', 'up', 'run', 'down', 'close'])
        worker = json.loads((self.run / 'console-owner' / 'started.json').read_text(encoding='utf-8'))
        self.assertEqual({v['pid'] for v in actions}, {worker['pid']})
        self.assertNotEqual(worker['pid'], os.getpid())
        self.assertEqual(len(self.children), 1)

    def test_dead_worker_never_reopens_run_and_only_down_can_recover(self):
        self.execute('up')
        owner = self.children[0]
        owner.kill()
        owner.wait(timeout=8)
        for phase in ('run', 'up'):
            with self.subTest(phase=phase), self.assertRaisesRegex(RuntimeError, 'owner'):
                self.execute(phase)
        with mock.patch('console_session.eden_phase', return_value=0) as recover:
            self.assertEqual(self.execute('down')[0], 0)
        recover.assert_called_once_with('down', self.run)
        self.assertEqual(len(self.children), 1)

    def test_attached_controller_loss_does_not_repeat_a_live_phase(self):
        self.execute('up')
        self.run.joinpath('hold-run').touch()
        with mock.patch.object(console_phases, '_follow', side_effect=KeyboardInterrupt), \
             self.assertRaises(KeyboardInterrupt):
            self.execute('run')
        self.wait_for(lambda: any(value['phase'] == 'run' for value in self.events()))
        self.run.joinpath('release-run').touch()
        self.assertEqual(self.execute('run'), (0, 'native run\n'))
        self.assertEqual(sum(value['phase'] == 'run' for value in self.events()), 1)
        self.assertEqual(self.execute('down'), (0, 'native down\n'))

    def test_failed_up_returns_only_after_the_worker_closes(self):
        self.run.joinpath('fail-up').touch()
        self.assertEqual(self.execute('up'), (1, 'native up\n'))
        self.assertEqual(self.children[0].wait(timeout=8), 1)
        self.assertEqual([v['phase'] for v in self.events() if v['phase'] != 'watch'],
                         ['open', 'up', 'close'])

    def test_existing_worker_lock_refuses_direct_recovery(self):
        self.execute('up')
        with mock.patch('console_session.eden_phase') as recover, \
             self.assertRaisesRegex(RuntimeError, 'original Switch owner is active'):
            console_phases._recover(self.run, self.run / 'console-owner')
        recover.assert_not_called()
        self.execute('down')

    def test_invalid_mode_has_no_dispatch(self):
        with self.assertRaises(ValueError):
            self.execute('launch')
        self.assertFalse(self.children)
