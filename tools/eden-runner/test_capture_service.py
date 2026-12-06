"""Claimed Linux bridge capture ownership at the route and service boundaries."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import host_os


@unittest.skipUnless(sys.platform.startswith('linux'), 'Linux service and pidfd ownership')
class CaptureServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root / 'state' / 'run-offline'
        self.run.mkdir(parents=True)
        self.capture = self.root / 'row out' / 'bridge-run-offline'
        self.capture.mkdir(parents=True)
        self.argv = ['/usr/bin/python3', '-I', '/work/switch_hw.py', 'capture-bridge',
                     str(self.capture), '--bridge-files', str(self.root / 'files')]
        self.key = 'offline'
        self.token = 'a' * 32
        self.unit = f'eden-life-{self.token}-offline.service'
        self.reader = f'eden-bridge-{self.token}-offline.service'
        self.identity = {'pid': 450, 'boot': 'boot-one', 'start': '580'}
        self.record = {'unit': self.unit, 'token': self.token, 'owned_pids': [self.identity]}
        self.item = {'key': 'offline', 'unit': self.unit, 'run': str(self.run),
                     'launch_intent': True, 'owned_pids': [self.identity]}
        self.write_records()
        self.units = {self.unit: {'ActiveState': 'active', 'MainPID': '450'}}
        self.commands = []
        self.actual_argv = self.argv + ['--linux-guest', '450', '580', 'boot-one']

    def write_records(self):
        (self.run / 'run.json').write_text(json.dumps(self.record))
        (self.run.parent / 'lifecycle.json').write_text(json.dumps(
            {'claimed': True, 'released': False, 'phase': 'up', 'token': self.token, 'instances': [self.item]}))

    def manager(self, argv):
        self.commands.append(argv)
        if argv[0] == 'systemctl':
            return self.units.get(argv[-1], {'LoadState': 'not-found', 'MainPID': '0'})
        self.units[self.reader] = {'ActiveState': 'active', 'MainPID': '451',
                                   'Requisite': self.unit, 'After': self.unit}
        return {}

    def capture_owner(self):
        return host_os.capture_owner(self.run / 'control.jsonl', self.key)

    def exercise(self, locked=False):
        with patch.object(host_os, '_reader_has_lock', return_value=True), \
             patch.object(host_os, '_capture_systemd', side_effect=self.manager), \
             patch.object(host_os, '_linux_birth', return_value=self.identity), \
             patch.object(host_os, '_linux_argv', side_effect=lambda pid: self.actual_argv):
            owner = self.capture_owner()
            return host_os.claimed_reader(owner, self.argv, self.capture, locked)

    def test_preclaim_released_and_stopping_guest_cannot_admit_input(self):
        for claimed, released, phase in [(False, False, 'claim-intent'), (True, True, 'down'),
                                         (True, False, 'stopping')]:
            with self.subTest(phase=phase):
                journal = self.run.parent / 'lifecycle.json'
                data = json.loads(journal.read_text())
                data.update(claimed=claimed, released=released, phase=phase)
                journal.write_text(json.dumps(data))
                with self.assertRaisesRegex(RuntimeError, 'active lifecycle claim'):
                    self.exercise()
                self.assertEqual(self.commands, [])

    def test_both_transports_start_separate_service_bound_to_guest(self):
        for source in (['--bridge-files', str(self.root / 'files')],
                       ['--bridge-host', '127.0.0.1:6767', '--owner-pid', '450', '--run-token', self.token]):
            self.units.pop(self.reader, None)
            self.argv[5:] = source
            self.actual_argv = self.argv + ['--linux-guest', '450', '580', 'boot-one']
            result = self.exercise()
            self.assertEqual((result['pid'], result['capture_unit'], result['guest_unit'], result['run_token']),
                             (451, self.reader, self.unit, self.token))
            command = next(v for v in reversed(self.commands) if v[0] == 'systemd-run')
            self.assertIn('--property=Requisite=' + self.unit, command)
            self.assertIn('--property=After=' + self.unit, command)
            self.assertEqual(command[command.index('--') + 1:], self.actual_argv)

    def test_recover_matching_service_after_receipt_loss_without_another_spawn(self):
        first = self.exercise()
        self.assertFalse(first['reused'])
        for locked in (False, True):
            self.assertEqual(self.exercise(locked), dict(first, reused=True))
        self.assertEqual(sum(v[0] == 'systemd-run' for v in self.commands), 1)

    def test_refuse_foreign_or_missing_reader_even_when_lock_is_held(self):
        with self.assertRaisesRegex(RuntimeError, 'lock'):
            self.exercise(True)
        self.exercise()
        for changed in ('argv', 'dependency'):
            with self.subTest(changed=changed):
                self.actual_argv = self.argv[:-1] if changed == 'argv' else self.argv + ['--linux-guest', '450', '580', 'boot-one']
                self.units[self.reader]['Requisite'] = self.unit if changed == 'argv' else 'other.service'
                with self.assertRaisesRegex(RuntimeError, 'reader'):
                    self.exercise()
        self.assertFalse(any('stop' in v for v in self.commands))

    def test_refuse_stale_guest_or_other_instance_without_spawning(self):
        self.identity = dict(self.identity, start='999')
        with self.assertRaisesRegex(RuntimeError, 'guest'):
            self.exercise()
        self.record.update(token='b' * 32)
        self.write_records()
        with self.assertRaisesRegex(RuntimeError, 'journal'):
            self.exercise()
        self.assertFalse(any(v[0] == 'systemd-run' for v in self.commands))

    def test_guest_restart_after_service_dispatch_is_not_accepted(self):
        manager = self.manager
        def change_leader(command):
            reply = manager(command)
            if command[0] == 'systemd-run':
                self.units[self.unit]['MainPID'] = '999'
            return reply
        with patch.object(self, 'manager', side_effect=change_leader):
            with self.assertRaisesRegex(RuntimeError, 'guest'):
                self.exercise()

    def test_real_pidfd_detects_exit_and_refuses_different_birth(self):
        import sys
        child = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(30)'])
        try:
            actual = host_os._linux_birth(child.pid)
            with self.assertRaisesRegex(RuntimeError, 'replaced'):
                with host_os.capture_guest_exited((child.pid, 'other', actual['boot'])):
                    self.fail('unrelated guest accepted')
            with host_os.capture_guest_exited((child.pid, actual['start'], actual['boot'])) as dead:
                self.assertFalse(dead())
                child.terminate()
                child.wait(3)
                self.assertTrue(dead())
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()

    def test_terminal_refuses_foreign_receipt_or_recycled_process_before_signal(self):
        info = self.exercise()
        owner = self.capture_owner()
        with patch.object(host_os.signal, 'pidfd_send_signal') as send, \
             patch.object(host_os, '_capture_systemd', side_effect=self.manager):
            with self.assertRaisesRegex(RuntimeError, 'journal'):
                host_os.stop_claimed_reader(owner, dict(info, run_token='b' * 32), self.capture)
            self.units[self.reader]['MainPID'] = '999'
            with self.assertRaisesRegex(RuntimeError, 'PID'):
                host_os.stop_claimed_reader(owner, info, self.capture)
            send.assert_not_called()

    def test_only_the_reader_holding_this_spool_lock_is_ready(self):
        import fcntl
        import os
        path = self.capture / 'bridge.lock'
        other = self.root / 'other.lock'
        other.touch()
        with path.open('a+b') as handle:
            self.assertFalse(host_os._reader_has_lock(os.getpid(), path))
            fcntl.flock(handle, fcntl.LOCK_EX)
            self.assertTrue(host_os._reader_has_lock(os.getpid(), path))
            self.assertFalse(host_os._reader_has_lock(os.getppid(), path))
            self.assertFalse(host_os._reader_has_lock(os.getpid(), other))
        self.assertFalse(host_os._reader_has_lock(os.getpid(), path))

    def test_stop_compares_the_full_transport_command_before_signalling(self):
        import os
        info = dict(self.exercise(), transport='file')
        owner = dict(self.capture_owner(), profile=str(self.root / 'profile'))
        expected = host_os._receipt_command(owner, info, self.capture)
        changed = list(expected)
        changed[changed.index('--bridge-files') + 1] = str(self.root / 'other-profile')
        with (patch.object(host_os, '_capture_systemd', side_effect=self.manager),
              patch.object(host_os, '_linux_argv', return_value=changed),
              patch.object(host_os.os, 'pidfd_open', return_value=os.open(os.devnull, os.O_RDONLY)),
              patch.object(host_os.signal, 'pidfd_send_signal') as send):
            with self.assertRaisesRegex(RuntimeError, 'different bridge reader'):
                host_os.stop_claimed_reader(owner, info, self.capture)
        send.assert_not_called()

    def test_windows_and_non_lifecycle_instances_use_existing_launcher(self):
        with patch.object(host_os, 'WINDOWS', True):
            self.assertIsNone(self.capture_owner())
        (self.run.parent / 'lifecycle.json').unlink()
        (self.run / 'run.json').write_text('{}')
        self.assertIsNone(self.capture_owner())


if __name__ == '__main__':
    unittest.main()
