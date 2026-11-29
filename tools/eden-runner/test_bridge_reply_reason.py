"""Bridge timeout diagnosis and callers using real request replay."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import fake_clock
import host_os
import native_picker_io
import routes
import switch_hw
import test_native_picker as recorded


class ReplyReasonTests(unittest.TestCase):
    def setUp(self):
        self.clock = fake_clock.install(self, native_picker_io, routes)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.log = self.folder / 'bridge.log'
        self.log.write_text('old line before the request\n')
        self.spool = self.folder / 'bridge' / 'bridge-v2-1.req'
        self.spool.parent.mkdir()
        self.ctx = SimpleNamespace(instance={'bridge_log': str(self.log)}, check_stop=lambda: None,
                                   runner=SimpleNamespace(), on='sw')
        self.bridge = native_picker_io.BridgePickerIO(self.ctx)
        self.sent = []

    def timeout(self, *, taken=False, lines='', cap=.2, returned_path=True):
        def spool(_ctx, *requests):
            self.sent.append(requests)
            self.spool.write_text('\n'.join(requests))
            if taken:
                self.spool.unlink()
            with self.log.open('a') as stream:
                stream.write(lines)
            return self.spool if returned_path else None

        with patch.object(routes, 'bridge_v2', side_effect=spool):
            with self.assertRaises(RuntimeError) as error:
                self.bridge.read('ssbu.ui', cap)
        message = str(error.exception)
        self.assertTrue(message.startswith('no fenced bridge reply for state ssbu.ui: '), message)
        return message

    def test_request_left_in_the_spool_with_no_capture(self):
        (self.folder / 'capture.json').write_text(json.dumps({'pid': 123456}))
        with patch.object(host_os, 'argv_has', return_value=None):
            message = self.timeout()
        self.assertIn('never taken from the spool', message)
        self.assertIn('no bridge capture is running (pid 123456 has ended)', message)
        self.assertTrue(self.spool.exists())

    def test_request_left_in_the_spool_with_a_live_capture(self):
        (self.folder / 'capture.json').write_text(json.dumps({'pid': 123456}))
        with patch.object(host_os, 'argv_has', return_value=True) as argv_has:
            message = self.timeout()
        self.assertIn('the capture (pid 123456) is running', message)
        argv_has.assert_called_once_with(123456, 'capture-bridge', str(self.folder))

    def test_windows_reports_capture_pid_without_looking_up_the_process(self):
        (self.folder / 'capture.json').write_text(json.dumps({'pid': 123456}))
        with patch.object(host_os, 'WINDOWS', True), \
             patch.object(host_os, 'argv_has', side_effect=AssertionError('unexpected lookup')) as argv_has:
            message = self.timeout()
            self.assertIn('never taken from the spool', message)
            self.assertIn('capture pid 123456 not checked on this host', message)
            (self.folder / 'capture.json').unlink()
            self.assertIn('no capture.json beside the bridge log', self.timeout())
        argv_has.assert_not_called()

    def test_request_left_without_capture_json(self):
        self.assertIn('no capture.json beside the bridge log', self.timeout())

    def test_request_taken_and_nothing_written(self):
        self.assertIn('taken from the spool; no bridge log lines observed in 0.2 s', self.timeout(taken=True))
        self.assertFalse(self.spool.exists())

    def test_file_transport_can_take_a_request_without_sending_it(self):
        sd = self.folder / 'sd'
        sd.mkdir()
        pending = sd / 'requests.txt'
        pending.write_bytes(b'previous batch\n')

        def queue_and_poll(_ctx, *requests):
            path = switch_hw.bridge_v2(self.folder, *requests)
            switch_hw.capture_bridge_file(self.folder, sd, self.folder / 'console.log',
                                          stop=iter([False, True]).__next__, poll_s=0)
            self.assertFalse(path.exists())
            self.assertEqual(pending.read_bytes(), b'previous batch\n')
            self.assertEqual((self.folder / 'bridge.requests.jsonl').read_bytes(), b'')
            return path

        with patch.object(routes, 'bridge_v2', side_effect=queue_and_poll):
            with self.assertRaisesRegex(RuntimeError, 'taken from the spool; no bridge log lines observed'):
                self.bridge.read('ssbu.ui', .2)

    def test_lines_without_a_fence(self):
        message = self.timeout(taken=True, lines='one\ntwo\nthree\n')
        self.assertIn('3 bridge log lines arrived, none a providers fence', message)

    def test_answered_but_unusable(self):
        lines = ('[Bridge] req providers result=ok count=2 boot=0x0000000000000001\n'
                 '[Bridge] state begin name=tile.cursor schema=tile.cursor/1 rev=1 '
                 'boot=0x0000000000000001 lines=0 filtered=1\n'
                 '[Bridge] state end name=tile.cursor rev=1 crc=00000000\n')
        message = self.timeout(taken=True, lines=lines)
        self.assertIn('answered (1 fenced reply), but no usable state', message)

    def test_not_asked_after_the_deadline(self):
        self.assertIn('not asked, the deadline had already passed', self.timeout(cap=0))
        self.assertEqual(self.sent, [])
        self.assertFalse(self.spool.exists())

    def test_capture_lookup_failure_never_hides_the_timeout(self):
        (self.folder / 'capture.json').write_text(json.dumps({'pid': 123456}))
        with patch.object(host_os, 'argv_has', side_effect=OSError('lookup failed')):
            self.assertIn('capture state unknown', self.timeout())

    def test_a_reused_pid_is_not_reported_as_the_capture(self):
        (self.folder / 'capture.json').write_text(json.dumps({'pid': 123456}))
        with patch.object(host_os, 'argv_has', return_value=False):
            self.assertIn("pid 123456 is not this run's capture", self.timeout())

    def test_inaccessible_spool_reports_unknown_not_an_answered_request(self):
        original = Path.stat

        def stat(path, *args, **kwargs):
            if path == self.spool:
                raise PermissionError('spool cannot be inspected')
            return original(path, *args, **kwargs)

        with patch.object(Path, 'stat', autospec=True, side_effect=stat):
            self.assertIn('capture state unknown', self.timeout())

    def test_fakes_without_a_spool_path_still_report_the_answer(self):
        self.assertIn('2 bridge log lines arrived, none a providers fence',
                      self.timeout(lines='one\ntwo\n', returned_path=False))

    def test_multiple_fences_are_counted_in_the_answer(self):
        line = '[Bridge] req providers result=ok count=2 boot=0x0000000000000001\n'
        self.assertIn('answered (3 fenced replies), but no usable state',
                      self.timeout(taken=True, lines=line * 3))

    def test_no_reply_helper(self):
        no_reply = getattr(native_picker_io, 'no_reply', lambda *_: False)
        self.assertTrue(no_reply(RuntimeError('no fenced bridge reply for state ssbu.ui'), 'state ssbu.ui'))
        self.assertTrue(no_reply(RuntimeError('no fenced bridge reply for state ssbu.ui: sent; nothing'),
                                 'state ssbu.ui'))
        self.assertFalse(no_reply(RuntimeError('no fenced bridge reply for state tr.menu: sent'), 'state ssbu.ui'))
        self.assertFalse(no_reply(RuntimeError('some other error'), 'state ssbu.ui'))
        self.assertFalse(no_reply(RuntimeError('no fenced bridge reply for state ssbu.ui_extra'), 'state ssbu.ui'))

    def test_active_ui_wraps_a_suffixed_timeout_after_an_inactive_sample(self):
        until = self.clock.monotonic() + 1
        reads = iter((recorded.loading(1), None))

        def read(*_args):
            sample = next(reads)
            if sample is not None:
                return sample
            self.clock.now = until
            raise RuntimeError('no fenced bridge reply for state ssbu.ui: sent; the bridge wrote nothing in 1.0 s')

        with self.assertRaisesRegex(RuntimeError, 'check: no active ssbu.ui observation before the cap'):
            routes._active_ui(SimpleNamespace(read=read), until, 'check')

    def test_tr_idle_wraps_a_suffixed_wizard_timeout(self):
        menu = SimpleNamespace(values={'notice.header': 'Preview', 'open': '1', 'game.running': '0'})
        ui = SimpleNamespace(values={'input.owner': 'tr.menu'})
        io = Mock()
        with patch.object(routes, 'BridgePickerIO', return_value=io), \
             patch.object(routes, '_tr_current', return_value=menu), \
             patch.object(routes, '_training_ui_pair', return_value=(menu, ui)), \
             patch.object(routes, '_edge_wizard', return_value=True), \
             patch.object(routes, '_try_tr_condition',
                          side_effect=RuntimeError('no fenced bridge reply for state tr.menu: sent; no lines')):
            with self.assertRaisesRegex(RuntimeError, 'expected the wizard page to change after B'):
                routes._tr_idle(self.ctx, 1, {})
        io.finish.assert_called_once()

    def test_wizard_pulse_treats_a_suffixed_timeout_as_no_observation(self):
        menu = object()
        io = Mock()
        io.read.side_effect = RuntimeError('no fenced bridge reply for state tr.menu: answered but unusable')
        with patch.object(routes, '_wizard_body', return_value={'header': 'Preview', 'kind': 'position'}):
            self.assertEqual(routes._wizard_pulse(io, menu, 'Guard the Edge', 'wizard-right-fine',
                                                  self.clock.monotonic() + 1, .2), (menu, False))
        io.finish.assert_called_once()


if __name__ == '__main__':
    unittest.main()
