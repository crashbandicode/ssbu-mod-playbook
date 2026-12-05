import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import console_rig as rig


class RigAdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        (self.out / 'movies').mkdir()
        self.timeline = []
        self.config = {'owner': 'test-owner', 'device': '/dev/tty-test', 'log_host': 'console:6969',
                       'bridge_host': 'console:6970', 'firmware': 'switch-pad/test', 'mode': 'pro',
                       'tr_version': 'test-build', 'guard_mask': 1, 'pins': self.out / 'pins.json',
                       'parity_session': {'layout_inventory': {}, 'save_inventory': {}},
                       'navigation_profile': self.out / 'navigation.json',
                       'obs': {'scene': 'switch', 'source': 'native-input', 'directory': self.out / 'movies'}}
        self.config['dbi_pad_authorization'] = {'session': str(self.out), 'operator': 'test operator',
                                                 'authorized_at': '2026-12-05T12:00:00Z',
                                                 'verbatim': 'Use the DBI pad route in this fixture.'}
        self.claim_file = self.out / 'claim.json'
        self.service_up = False
        self.service_invocation = 'fake-invocation'
        self.free_space = 100_000_000_000
        self.commands = []
        self.engine = self.FakeObs(self.out / 'movies', self.timeline)
        self.pad = self.FakePad(self.timeline)
        self.patch('console_rig.console_navigation.validate_profile', return_value={})
        self.patch('console_rig.switch_hw.claim_rig', side_effect=self.claim)
        self.patch('console_rig.switch_hw.require_claim', side_effect=self.require)
        self.patch('console_rig.switch_hw._client', return_value=self.pad)
        self.patch('console_rig.switch_hw.up', side_effect=self.up)
        self.patch('console_rig.switch_hw.down', side_effect=self.down)
        self.patch('console_rig._open_obs', return_value=self.engine)
        self.patch('console_rig._unit_status', side_effect=self.service)
        self.patch('console_rig._user_command', side_effect=self.command)
        self.patch('console_rig.host_os.argv_has', return_value=True)
        self.patch('console_rig.shutil.disk_usage', side_effect=self.space)
        self.patch('console_rig.console_navigation.Navigator', side_effect=self.navigator)
        self.a = rig.RigAdapter(self.config, self.out)
        self.addCleanup(self.a.close)

    def windows_config(self):
        import hashlib

        image = self.out / 'obs64.exe'
        image.write_bytes(b'known desktop programme')
        config = dict(self.config, device='COM12')
        config['obs'] = {**config['obs'], 'executable': {
            'path': str(image), 'sha256': hashlib.sha256(image.read_bytes()).hexdigest()}}
        return config

    def test_windows_dry_run_uses_only_local_config_and_reports_invalid_device(self):
        config = self.windows_config()
        with patch.object(rig.host_os, 'WINDOWS', True):
            rig.validate_platform(config)
            with self.assertRaisesRegex(ValueError, 'COM'):
                rig.validate_platform(dict(config, device='/dev/ttyACM0'))
            config['obs']['executable']['sha256'] = 'f' * 64
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                rig.validate_platform(config)
        self.assertEqual(self.timeline, [])
        self.assertEqual(self.commands, [])

    def test_windows_listener_matches_executable_and_birth(self):
        cfg = self.windows_config()['obs']
        process = {'pid': 802, 'exe': cfg['executable']['path'], 'created': 'owned birth'}
        listener = {'pid': 802}
        with (patch.object(rig.host_os, 'tcp_listeners', return_value=[listener]) as port,
              patch.object(rig.host_os, 'windows_processes', return_value=[process]) as get):
            self.assertEqual(rig._windows_obs_identity(cfg),
                             {'pid': 802, 'image': process['exe'], 'port': 4455, 'created': 'owned birth'})
            port.assert_called_with(4455)
            get.assert_called_once_with(include_birth=True)
            get.return_value = [{**process, 'exe': str(self.out / 'unrelated.exe')}]
            with self.assertRaisesRegex(RuntimeError, 'executable'):
                rig._windows_obs_identity(cfg)
            port.return_value = [listener, {'pid': 803}]
            with self.assertRaisesRegex(RuntimeError, 'idle OBS'):
                rig._windows_obs_identity(cfg)

    def test_windows_recovers_and_retires_skyline_by_exact_saved_command(self):
        config = self.windows_config()
        with patch.object(rig.host_os, 'WINDOWS', True):
            adapter = rig.RigAdapter(config, self.out)
            self.addCleanup(adapter.close)
            adapter.claim()
            adapter.boot_log.write_bytes(b'fixture log\n')
            command = [sys.executable, '-I', '-B', str(Path(rig.switch_hw.__file__).resolve()), 'capture-log',
                       str(adapter.boot_log), '--log-host', config['log_host']]
            adapter._boot()['logger_command'] = command
            with (patch.object(rig.switch_hw, 'windows_capture_pids', return_value=[123]) as pids,
                  patch.object(rig.switch_hw, 'stop_windows_capture') as stop,
                  patch.object(rig.subprocess, 'Popen') as launch, patch.object(rig.os, 'kill') as signal):
                adapter._start_skyline()
                pids.assert_called_once_with(command)
                self.assertEqual(adapter._boot()['logger'], 123)
                self.assertTrue(adapter._stop_skyline()['clean'])
                self.assertNotIn('logger_command', adapter._boot())
                stop.assert_called_once_with(adapter.boot_log.with_suffix('.stop'), command)
                launch.assert_not_called()
                signal.assert_not_called()

    def test_windows_owns_recording_but_leaves_pinned_obs_process_running(self):
        config = self.windows_config()
        identity = {'pid': 802, 'created': '2026-12-05T17:11:00Z', 'port': 4455,
                    'image': config['obs']['executable']['path']}
        self.engine.capture_kind = 'dshow_input'
        with (patch.object(rig.host_os, 'WINDOWS', True),
              patch('console_rig._windows_obs_identity', return_value=identity) as read_owner):
            adapter = rig.RigAdapter(config, self.out)
            self.addCleanup(adapter.close)
            adapter.claim()
            started = adapter.start_obs()
            self.assertTrue(self.engine.active)
            ended = adapter.stop_obs()
            self.assertEqual(ended['path'], started['path'])
            self.assertTrue(ended['finalized'])
            self.assertFalse(self.engine.active)
            self.assertTrue(adapter.state['obs_service']['stopped'])
            self.assertEqual(adapter.state['obs_service']['identity'], identity)
            self.assertGreaterEqual(read_owner.call_count, 2)
        self.assertEqual(self.commands, [], 'do not run systemctl or signal the external OBS')

    def test_windows_changed_obs_birth_refuses_before_recording_stop(self):
        config = self.windows_config()
        identity = {'pid': 802, 'created': 'original', 'port': 4455,
                    'image': config['obs']['executable']['path']}
        self.engine.capture_kind = 'dshow_input'
        with (patch.object(rig.host_os, 'WINDOWS', True),
              patch('console_rig._windows_obs_identity', return_value=identity) as read_owner):
            adapter = rig.RigAdapter(config, self.out)
            self.addCleanup(adapter.close)
            adapter.claim()
            adapter.start_obs()
            read_owner.return_value = {**identity, 'created': 'reused PID'}
            with self.assertRaisesRegex(RuntimeError, 'ownership'):
                adapter.stop_obs()
            self.assertTrue(self.engine.active)
        self.assertEqual(self.commands, [])

    def patch(self, target, **kw):
        p = patch(target, **kw)
        with self.subTest(dependency=target):
            value = p.start()
        self.addCleanup(p.stop)
        return value

    def space(self, directory):
        self.assertEqual(directory, self.out / 'movies')
        return SimpleNamespace(free=self.free_space)

    def service(self, unit):
        if not self.service_up:
            return {'LoadState': 'not-found'}
        return {'LoadState': 'loaded', 'ActiveState': 'active', 'Transient': 'yes', 'MainPID': '421',
                'InvocationID': self.service_invocation, 'CPUWeight': '10000'}

    def command(self, *argv):
        self.commands.append(argv)
        if argv[0].endswith('pgrep'):
            return SimpleNamespace(returncode=1)
        if argv[0].endswith('systemd-run'):
            self.assertIn('--property=CPUWeight=10000', argv)
            self.assertEqual(argv[-1:], ('/usr/bin/obs',))
            self.timeline.append('unit start')
            self.service_up = True
        elif argv[0].endswith('systemctl') and 'stop' in argv:
            self.timeline.append('unit stop')
            self.service_up = False
        else:
            raise AssertionError(argv)
        return SimpleNamespace(returncode=0)

    def claim(self, run, device, owner):
        self.timeline.append('claim')
        if self.claim_file.exists():
            raise RuntimeError('foreign claim')
        self.claim_file.write_text(json.dumps({'run': str(run), 'owner': owner, 'device': device, 'since': 'test'}))
        return {'claim': str(self.claim_file), 'claim_since': 'test', 'owner': owner, 'device': device}

    def require(self, run, claim):
        actual = json.loads(self.claim_file.read_text())
        if (actual['run'], actual['owner'], actual['device'], actual['since']) != (
                claim['session_root'], claim['owner'], claim['device'], claim['claim_since']):
            raise RuntimeError('changed claim')
        return self.claim_file, actual

    def up(self, run, *args, **kw):
        self.timeline.append('up')
        self.assertTrue(self.engine.active)
        self.assertEqual(kw['session_claim']['claim'], str(self.claim_file))
        self.assertFalse(kw['own_bridge_backup'])
        self.assertEqual(kw['session_claim']['session_root'], str(self.a.root))
        expected = run / 'skyline.log'
        self.assertEqual(Path(kw['log_file']), expected)
        self.assertEqual(kw['boot_log_start'], 0)
        boot = '7' if run == self.a.root else '8'
        (run / 'journal.json').write_text(json.dumps({'fixture_state': 'read_only', 'physical_identity': {'boot': boot}}))
        (run / 'instances.json').write_text(json.dumps({'sw': {'socket': 'usb:///dev/tty-test'}}))

    def down(self, run):
        self.timeline.append('down')
        file = run / 'journal.json'
        current = json.loads(file.read_text())
        current['down_result'] = {'reset': True, 'released': False, 'bridge_restore': {'state': 'read_only', 'sent': False}}
        file.write_text(json.dumps(current))

    def navigator(self, client, profile, out):
        test = self
        class Nav:
            def route(self, name, *, context=None):
                test.timeline.append(name)
                state = {'home-dbi-sd-ftp': 'ftp-active', 'dbi-exit-launch-game': 'smash-title',
                         'game-home-close-dbi-sd-ftp': 'ftp-active', 'dbi-exit-home': 'home-album'}[name]
                return {'state': state, 'receipt': 'local'}
        return Nav()

    class FakePad:
        def __init__(self, timeline):
            self.timeline = timeline

        def request(self, method, params=None):
            self.timeline.append(method)
            values = {'backend': 'usb', 'state': 'reachable', 'fw': 'switch-pad/test', 'mode': 'pro',
                      'usb_mounted': '1'}
            return {'ok': True, 'result': values if method == 'status' else {}}

        def close(self):
            pass

    class FakeObs:
        def __init__(self, root, timeline):
            self.root, self.timeline = root, timeline
            self.client = self
            self.current_file, self.active = None, False
            self.serial = 0
            self.source, self.scene = 'native-input', 'switch'
            self.events = []

        def new_file(self):
            self.serial += 1
            target = self.root / f'rec-{self.serial}.mp4'
            target.write_bytes(bytes(range(self.serial)))
            self.current_file = str(target)

        def newest_output(self):
            files = sorted(self.root.glob('rec-*.mp4'))
            return files[-1] if files else None

        def pump(self, timeout):
            pass

        def take_events(self, kind):
            selected = [event for event in self.events if event['type'] == kind]
            self.events = [event for event in self.events if event['type'] != kind]
            return selected

        def request(self, method, params=None):
            return {'GetRecordStatus': {'outputActive': self.active, 'outputDuration': self.serial * 1000},
                    'GetRecordDirectory': {'recordDirectory': str(self.root)},
                    'GetCurrentProgramScene': {'currentProgramSceneName': self.scene},
                    'GetSceneItemList': {'sceneItems': [{'sourceName': self.source, 'sceneItemEnabled': True,
                                                        'inputKind': getattr(self, 'capture_kind', 'v4l2_input')}]},
                    'GetInputList': {'inputs': [{'inputName': self.source,
                                                 'inputKind': getattr(self, 'capture_kind', 'v4l2_input')}]},
                    'GetStats': {'outputSkippedFrames': 1, 'renderSkippedFrames': 1,
                                 'outputTotalFrames': 10, 'renderTotalFrames': 11}}[method]

        def handle(self, method, params):
            if method == 'recording.session_start':
                self.timeline.append('OBS start')
                self.active = True
                self.new_file()
                self.events.append({'type': 'RecordStateChanged', 'wall': rig.time.time(),
                                    'data': {'outputState': 'OBS_WEBSOCKET_OUTPUT_STARTING'}})
                return {'path': self.current_file, 'started_wall': rig.time.time(), 'already_active': False}
            if method == 'recording.session_mark':
                return {'rec_ms': self.serial * 1000, 'active': True, 'wall': rig.time.time()}
            if method == 'recording.session_split':
                old = self.current_file
                self.new_file()
                return {'active': True, 'split_ok': True, 'new_path': self.current_file, 'prev_path': old,
                        'wall': rig.time.time(), 'file_wall': rig.time.time(), 'file_rec_ms': 1000 * self.serial,
                        'closed': [{'path': old, 'finalized': True}], 'late_paths': []}
            if method == 'recording.session_stop':
                self.active = False
                self.timeline.append('OBS stop')
                return {'was_active': True, 'finalized': True, 'path': self.current_file,
                        'stopped_wall': rig.time.time(), 'late_paths': []}
            raise AssertionError(method)

        def close(self):
            pass

    def test_terminal_release_preserves_claim_until_verified_shutdown_and_checkout(self):
        self.a.claim()
        self.a.start_obs()
        self.a.open_dbi()
        with patch.object(self.a, '_start_skyline', side_effect=lambda: self.timeline.append('Skyline starts')), \
                patch.object(self.a, '_stop_skyline', return_value={'clean': True}):
            self.a.launch()
            self.a.admit(card_receipt=self.out / 'card.json')
            self.a.down()
            self.assertTrue(self.claim_file.is_file())
            self.a.close_to_dbi()
        self.a.finish_home()
        self.a.stop_obs()
        with self.assertRaisesRegex(RuntimeError, 'checkout'):
            self.a.release({'verified': False})
        self.assertTrue(self.claim_file.is_file())
        with self.assertRaisesRegex(RuntimeError, 'session-owned plugins'):
            self.a.release({'verified': True})
        plugins = self.out / 'bridge-remove' / 'journal.json'
        fixtures = self.out / 'data' / 'restore.json'
        plugins.parent.mkdir()
        fixtures.parent.mkdir()
        plugins.write_text(json.dumps([{'mode': 'remove'}, {'phase': 'verified'}]))
        fixtures.write_text(json.dumps([{'operation': 'restored'}]))
        checkout = {'verified': True, 'plugins': plugins, 'fixtures': fixtures}
        with self.assertRaisesRegex(RuntimeError, 'no terminal verification'):
            self.a.release(checkout)
        self.assertTrue(self.claim_file.is_file())
        fixtures.write_text(json.dumps([{'operation': 'verified'}]))
        self.a.release(checkout)
        self.assertFalse(self.claim_file.exists())
        self.assertLess(self.timeline.index('Skyline starts'), self.timeline.index('dbi-exit-launch-game'))
        self.assertLess(self.timeline.index('down'), self.timeline.index('game-home-close-dbi-sd-ftp'))
        self.assertLess(self.timeline.index('dbi-exit-home'), self.timeline.index('OBS stop'))
        self.assertLess(self.timeline.index('OBS stop'), self.timeline.index('unit stop'))
        self.assertGreaterEqual(len((self.a.root / 'obs-stats.jsonl').read_text().splitlines()), 1)

    def test_existing_output_is_foreign_before_start(self):
        self.a.claim()
        self.engine.active = True
        with self.assertRaisesRegex(RuntimeError, 'already recording'):
            self.a.start_obs()
        self.assertNotIn('OBS start', self.timeline)
        self.assertNotIn('OBS stop', self.timeline)

    def test_runner_marks_stats_and_closes_its_file_without_stopping_owned_obs(self):
        self.a.claim()
        started = self.a.start_obs()
        c = self.a.runner_client('usb:///dev/tty-test')
        first = c.request('recording.session_start')['result']
        self.assertEqual(first['path'], started['path'])
        before = c.request('recording.session_split', {'label': 'qa:row-start'})['result']
        self.assertLessEqual(before['obs']['wall'], before['wall'])
        after = c.request('recording.session_mark', {'label': 'qa:row-end'})['result']
        self.assertGreaterEqual(after['obs']['wall'], after['wall'])
        self.assertEqual(after['obs']['source'], 'native-input')
        row_end = c.request('recording.session_stop')['result']
        self.assertTrue(row_end['finalized'])
        self.assertEqual(row_end['path'], before['new_path'])
        self.assertTrue(self.engine.active)
        self.assertNotIn('OBS stop', self.timeline)
        c.close()
        self.assertIsNone(self.a._pad)
        self.assertIsNot(c, self.a.runner_client('usb:///dev/tty-test'))

    def test_cold_restart_preserves_a_single_claim_and_observes_new_boot(self):
        self.a.claim()
        self.a.start_obs()
        with patch.object(self.a, '_start_skyline', side_effect=lambda: self.timeline.append('Skyline starts')), \
                patch.object(self.a, '_stop_skyline', return_value={'clean': True}):
            self.a.launch()
            first = self.a.admit(card_receipt=self.out / 'card.json')
            second = self.a.cold_restart(card_receipt=self.out / 'card.json')
        self.assertNotEqual(first['boot'], second['boot'])
        self.assertEqual(self.a.run, self.a.root / 'boot-2')
        self.assertEqual(self.timeline.count('claim'), 1)
        self.assertEqual(self.timeline.count('OBS start'), 1)
        self.assertEqual(self.timeline.count('up'), 2)
        self.assertEqual(self.timeline.count('game-home-close-dbi-sd-ftp'), 1)
        self.assertTrue((self.a.root / 'journal.json').is_file())
        self.assertTrue(self.claim_file.is_file())

    def test_baseline_failure_returns_only_acquired_resources(self):
        import console_session
        self.config['pins'].write_text('{"plugins": {}}')
        session = console_session.Console({'rig': self.config}, self.out, self.a)
        with patch.object(session, 'checkout', side_effect=RuntimeError('baseline read failed')), \
             patch.object(session, 'transaction') as write:
            with self.assertRaisesRegex(RuntimeError, 'baseline read failed'):
                session.run()
        write.assert_not_called()
        self.assertFalse(self.claim_file.exists())
        self.assertFalse(self.service_up)
        self.assertTrue(self.a.state['obs']['finalized'])
        self.assertEqual(self.a.state['checkout']['phase'], 'before-install')
        self.assertFalse((self.out / 'data/restore.json').exists())

    def test_resume_before_baseline_releases_the_original_claim_only(self):
        import console_session
        self.config['pins'].write_text('{"plugins": {}}')
        session = console_session.Console({'rig': self.config}, self.out, self.a)
        session.stage('claimed', self.a.claim)
        session.stage('recording', self.a.start_obs)
        session.stage('sd-only', self.a.open_dbi)
        session.mark('baseline', 'started')
        self.a.close()
        reopen = rig.RigAdapter(self.config, self.out)
        self.addCleanup(reopen.close)
        resume = console_session.Console({'rig': self.config}, self.out, reopen)
        with patch.object(resume, 'sd') as ftp:
            resume.recover()
        ftp.assert_not_called()
        self.assertTrue(resume.done('released'))
        self.assertFalse(self.claim_file.exists())
        self.assertEqual(reopen.state['checkout'], {'phase': 'before-install', 'card_writes': False})

    def test_preflight_recording_space_failure_releases_claim_without_pad(self):
        import console_session
        self.config['pins'].write_text('{"plugins": {}}')
        self.free_space = 10
        session = console_session.Console({'rig': self.config}, self.out, self.a)
        with self.assertRaisesRegex(RuntimeError, '60 GB'):
            session.run()
        self.assertFalse(self.claim_file.exists())
        self.assertEqual(self.timeline, ['claim'])

    def assert_second_title_abort_restores(self, *, standalone):
        from contextlib import nullcontext
        import console_fixtures
        import console_session
        from eden_checkout import ProfileFiles

        root = self.out / 'campaign'
        self.config['dbi_pad_authorization']['session'] = str(root)
        self.a.root = self.a.run = root / 'rig'
        self.a.root.mkdir(parents=True)
        self.a.path = self.a.root / 'session-state.json'
        self.config['pins'].write_text('{"plugins": {}}')
        session = console_session.Console({'rig': self.config}, root, self.a)
        disk_root = self.out / 'sd'
        disk_root.mkdir()
        (disk_root / 'settings.json').write_bytes(b'original settings')
        (disk_root / 'saves').mkdir()
        disk = ProfileFiles(disk_root)

        self.a.claim()
        self.a.start_obs()
        self.a.open_dbi()
        original = console_fixtures.checkout(disk, session.baseline)
        for name in ('sd-only', 'baseline', 'bridge-added', 'launched'):
            session.mark(name, 'verified')
        with patch.object(self.a, '_start_skyline'), patch.object(self.a, '_stop_skyline',
                                                                  return_value={'clean': True}):
            self.a.launch()
            self.a.admit(card_receipt=self.out / 'card.json')
            session.mark('admitted', 'verified')
            bound_save = 'saves/setter.json'
            (self.a.run / 'parity-file-intents.json').write_text(json.dumps(
                {bound_save: {'row': 'first-title-setter', 'was_absent': True}}))
            (disk_root / bound_save).write_bytes(b'first-title owned save')
            with patch.object(self.a, 'admit', side_effect=TimeoutError('abort before opening chord')):
                with self.assertRaisesRegex(TimeoutError, 'before opening chord'):
                    session.stage('cold-reader', self.a.cold_restart)
            self.assertEqual(self.a.run, self.a.root / 'boot-2')
            self.assertFalse((self.a.run / 'journal.json').exists())
            self.assertEqual(self.timeline.count('down'), 1)
            (disk_root / 'events.log').write_bytes(b'second-title startup without admission')
            (disk_root / 'settings.json').write_bytes(b'setter changes')
            if standalone:
                # Failed cold_chord can leave a session-owned partial Up journal
                # before a physical identity or a capture process is established.
                (self.a.run / 'journal.json').write_text(json.dumps(
                    {**self.a.state['claim'], 'session_managed': True}))
                self.a.close()
                rig_for_checkout = rig.RigAdapter(self.config, root)
                self.addCleanup(rig_for_checkout.close)
                session = console_session.Console({'rig': self.config}, root, rig_for_checkout)
                operation = session.recover
            else:
                rig_for_checkout = self.a
                operation = session.cleanup

            def remove(mode):
                self.assertEqual(mode, 'remove')
                path = root / 'bridge-remove'
                path.mkdir()
                (path / 'journal.json').write_text('[{"mode":"remove"},{"phase":"verified"}]')

            with patch.object(session, 'sd', return_value=nullcontext(disk)), \
                    patch.object(session, 'transaction', side_effect=remove), \
                    patch.object(rig_for_checkout, '_stop_skyline', return_value={'clean': True}):
                operation()

        self.assertEqual(self.timeline.count('down'), 1, 'only the admitted setter uses bridge Down')
        self.assertEqual(self.timeline.count('game-home-close-dbi-sd-ftp'), 2)
        self.assertEqual(console_fixtures.inventory(disk), original)
        self.assertEqual((session.baseline / 'terminal-removed/events.log').read_bytes(),
                         b'second-title startup without admission')
        self.assertEqual((session.baseline / 'terminal-removed' / bound_save).read_bytes(),
                         b'first-title owned save')
        self.assertFalse(self.claim_file.exists())
        self.assertTrue(session.done('released'))

    def test_live_cleanup_after_first_admission_and_second_title_abort(self):
        self.assert_second_title_abort_restores(standalone=False)

    def test_standalone_resume_after_first_admission_and_second_title_abort(self):
        self.assert_second_title_abort_restores(standalone=True)

    def assert_outer_close_interruption(self, *, already_in_ftp, witnessed=True):
        from console_session import Console

        config = dict(self.config)
        config.pop('dbi_pad_authorization')
        adapter = rig.RigAdapter(config, self.out)
        self.addCleanup(adapter.close)
        self.config['pins'].write_text('{"plugins": {}}')
        session = Console({'rig': config}, self.out, adapter)
        session.mark('game-closed-sd-only', 'started')
        adapter.claim()
        boot = adapter._boot()
        boot['launch'] = {'state': 'smash-title'}
        if witnessed:
            boot['close_game'] = {'route': 'close-game-to-home', 'state': 'home-smash', 'receipt': 'existing'}
        if already_in_ftp:
            boot['close_to_dbi'] = {'route': 'operator-expose-sd', 'state': 'ftp-active', 'receipt': 'existing'}
        adapter._save()

        def observe(operation, route):
            self.assertIn(route, ('observe-active-ftp', 'operator-expose-sd'))
            self.timeline.append(route)
            result = {'route': route, 'state': 'ftp-active'}
            boot[operation] = result
            return result

        with (patch.object(adapter, '_navigate', side_effect=observe) as navigate,
              patch.object(adapter, '_stop_skyline', return_value={'clean': True}),
              patch.object(session, 'restore') as restore,
              patch.object(session, 'finish_checkout')):
            if not witnessed:
                with self.assertRaisesRegex(RuntimeError, 'interrupted'):
                    session.cleanup()
                navigate.assert_not_called()
                restore.assert_not_called()
                return
            session.cleanup()
            restore.assert_called_once()
        self.assertTrue(session.done('game-closed-sd-only'))
        expected = 'observe-active-ftp' if already_in_ftp else 'operator-expose-sd'
        self.assertEqual([name for name in self.timeline if name == expected], [expected])
        self.assertNotIn('close-game-to-home', self.timeline)

    def test_restore_resumes_after_durable_close_and_ftp_before_outer_mark(self):
        self.assert_outer_close_interruption(already_in_ftp=True)

    def test_restore_resumes_after_durable_close_before_operator_ftp(self):
        self.assert_outer_close_interruption(already_in_ftp=False)

    def test_restore_never_replays_unwitnessed_interrupted_close(self):
        self.assert_outer_close_interruption(already_in_ftp=False, witnessed=False)

    def test_restore_reopens_claim_exact_recorder_and_interrupted_packet(self):
        with self.assertRaisesRegex(RuntimeError, 'no persisted console claim'):
            self.a.claim(existing=True)
        self.a.claim()
        self.a.start_obs()
        with patch.object(self.a, '_start_skyline'):
            self.a.launch()
        self.a.admit(card_receipt=self.out / 'card.json')
        c = self.a.runner_client('usb:///dev/tty-test')
        c.request('recording.session_start')
        opened = c.request('recording.session_split', {'label': 'interrupted:row-start'})['result']['new_path']
        self.a.close()
        self.engine.current_file = None
        b = rig.RigAdapter(self.config, self.out)
        self.addCleanup(b.close)
        b.claim(existing=True)
        b.down()
        self.assertEqual(b._boot()['interrupted_recording']['path'], opened)
        self.assertEqual(self.timeline.count('claim'), 1)
        self.assertEqual(self.timeline.count('down'), 1)
        self.assertNotIn('OBS stop', self.timeline)
        self.assertTrue(self.engine.active)
        self.assertTrue(self.claim_file.is_file())

    def test_restore_refuses_mismatched_config_and_foreign_file(self):
        self.a.claim()
        self.a.start_obs()
        self.a.close()
        wrong = rig.RigAdapter({**self.config, 'device': '/dev/other'}, self.out)
        with self.assertRaisesRegex(RuntimeError, 'private console configuration'):
            wrong.claim(existing=True)
        b = rig.RigAdapter(self.config, self.out)
        self.addCleanup(b.close)
        b.claim(existing=True)
        self.engine.new_file()
        self.engine.current_file = None
        with self.assertRaisesRegex(RuntimeError, 'rebind'):
            b.stop_obs()
        self.assertNotIn('OBS stop', self.timeline)

    def test_existing_unit_is_refused_and_only_own_invocation_can_stop(self):
        self.a.claim()
        self.service_up = True
        with self.assertRaisesRegex(RuntimeError, 'without a session receipt'):
            self.a.start_obs()
        self.assertFalse(self.commands)
        self.service_up = False
        self.a.start_obs()
        self.service_invocation = 'replacement'
        with self.assertRaisesRegex(RuntimeError, 'session ownership'):
            self.a._stop_service()
        self.assertNotIn('unit stop', self.timeline)

    def test_owned_disk_monitor_stops_exact_recording_before_further_input(self):
        self.a.claim()
        original = self.a.start_obs()['path']
        self.free_space = rig.MIN_RECORDING_FREE - 1
        self.a._watch_thread.join(timeout=3)
        self.assertFalse(self.a._watch_thread.is_alive())
        samples = [json.loads(line) for line in (self.a.root / 'obs-stats.jsonl').read_text().splitlines()]
        self.assertGreaterEqual(len(samples), 2)
        self.assertEqual(samples[-1]['free_bytes'], self.free_space)
        self.assertGreaterEqual(samples[-1]['wall'] - samples[0]['wall'], .8)
        self.assertEqual(self.a.state['recording_fault']['stop']['path'], original)
        self.assertTrue(self.a.state['obs']['finalized'])
        self.assertFalse(self.engine.active)
        c = self.a.runner_client('usb:///dev/tty-test')
        with self.assertRaisesRegex(RuntimeError, 'below 60 GB'):
            c.request('input.button', {'button': 'a'})
        self.assertNotIn('input.button', self.timeline)
        self.assertNotIn('unit stop', self.timeline)
        self.assertTrue(self.claim_file.is_file())

    def test_below_floor_refuses_before_starting_service_or_recording(self):
        self.a.claim()
        self.free_space = rig.MIN_RECORDING_FREE - 1
        with self.assertRaisesRegex(RuntimeError, 'at least 60 GB'):
            self.a.start_obs()
        self.assertFalse(self.commands)
        self.assertNotIn('OBS start', self.timeline)

    def test_unexpected_screen_evidence_stops_any_later_pad_request(self):
        self.a.claim()
        self.a.start_obs()
        with patch('console_rig.console_navigation.Navigator') as mock_nav:
            mock_nav.return_value.route.side_effect = rig.console_navigation.NavigationBlocked(
                'native screen mismatch', {'still': '/private/still.png'})
            with self.assertRaises(rig.console_navigation.NavigationBlocked):
                self.a.open_dbi()
        self.assertEqual(self.a.state['navigation_stop']['still'], '/private/still.png')
        c = self.a.runner_client('usb:///dev/tty-test')
        with self.assertRaisesRegex(RuntimeError, 'operator handback'):
            c.request('input.button', {'button': 'a'})
        self.assertNotIn('input.button', self.timeline)

    def test_changed_obs_program_refuses_stop(self):
        self.a.claim()
        self.a.start_obs()
        self.engine.scene = 'another'
        with self.assertRaisesRegex(RuntimeError, 'program'):
            self.a.stop_obs()
        self.assertTrue(self.engine.active)


class RealClaimFenceTests(unittest.TestCase):
    def test_exact_root_child_and_wrong_identity_before_pad_or_directory_creation(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name).resolve()
            session = root / 'session'
            session.mkdir()
            child = session / 'boot-2'
            child.mkdir()
            file = root / 'claim.json'
            identity = {'run': str(session), 'owner': 'owner', 'device': '/dev/pad', 'since': 'stamp'}
            file.write_text(json.dumps(identity))
            journal = {'session_root': str(session), 'claim': str(file), 'claim_since': 'stamp',
                       'owner': 'owner', 'device': '/dev/pad'}
            linked = session / 'boot-3'
            linked.symlink_to(child, target_is_directory=True)
            root_link = root / 'alias'
            root_link.symlink_to(session, target_is_directory=True)
            copy = root / 'claim-copy.json'
            copy.write_text(json.dumps(identity))
            with patch.object(rig.switch_hw, 'CLAIM', file):
                for allowed in (session, child):
                    self.assertEqual(rig.switch_hw.require_claim(allowed, journal), (file, identity))
                for invalid, candidate in (
                    (root / 'sibling', journal), (child / 'boot-5', journal), (linked, journal),
                    (root_link, {**journal, 'session_root': str(root_link)}),
                    (root / 'foreign' / 'boot-2', {**journal, 'session_root': str(root / 'foreign')}),
                    (child, {**journal, 'device': '/dev/wrong'}), (child, {**journal, 'owner': 'other'}),
                    (child, {**journal, 'claim': str(copy)}), (child, {**journal, 'claim_since': 'old'}),
                ):
                    with self.subTest(invalid=invalid, candidate=candidate), self.assertRaises(RuntimeError):
                        rig.switch_hw.require_claim(invalid, candidate)
                for actual_device, actual_owner in (('/dev/wrong', 'owner'), ('/dev/pad', 'other')):
                    unused = session / 'boot-4'
                    with patch.object(rig.switch_hw, '_client') as pad, self.assertRaisesRegex(
                            RuntimeError, 'claim differs'):
                        rig.switch_hw.up(unused, actual_device, 'host:6969', actual_owner, session_claim=journal)
                    self.assertFalse(unused.exists())
                    pad.assert_not_called()
                (child / 'journal.json').write_text(json.dumps(journal))
                with patch.object(rig.switch_hw, '_client') as pad, self.assertRaisesRegex(
                        RuntimeError, 'outside its owned session'):
                    rig.switch_hw.down(linked)
                pad.assert_not_called()


if __name__ == '__main__':
    unittest.main()

