"""Exercise predicate expiry and a late qualifying reply through the real fenced reader."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fake_clock
import native_picker_io
import routes
from test_state_gate import block


class ProviderWaitTests(unittest.TestCase):
    def setUp(self):
        self.clock = fake_clock.install(self, routes, native_picker_io)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.log = self.folder / 'bridge.log'
        self.log.touch()
        self.spool = self.folder / 'bridge'
        self.spool.mkdir()
        ctx = SimpleNamespace(instance={'bridge_log': str(self.log)}, runner=SimpleNamespace(),
                              on='offline', check_stop=lambda: None)
        self.io = native_picker_io.BridgePickerIO(ctx)
        self.addCleanup(self.io.cursor.close)
        self.until = self.clock.monotonic() + .41
        self.publications = []

    def publish(self, match_last):
        def send(ctx, *requests):
            self.assertEqual(requests, ('providers', 'state tr.menu'))
            number = len(self.publications) + 1
            path = self.spool / f'bridge-v2-{number}.req'
            self.publications.append(self.clock.monotonic())
            event = {'event': 'send', 'command': 'state', 'transport': 'sd',
                     't_ns': self.clock.monotonic_ns(), 'spool_id': path.name}
            with (self.folder / 'bridge.timing.jsonl').open('a') as stream:
                stream.write(json.dumps(event) + '\n')
            if number <= 2 or match_last:
                self.clock.spend(.2 if number <= 2 else .005)
                opened = int(number == 3 and match_last)
                with self.log.open('a') as stream:
                    stream.write('[Bridge] req providers result=ok count=1 boot=0x00000000000000ab\n')
                    stream.write(block(7 + opened, ['scene=training', 'keyboard=0', f'open={opened}',
                                                    'focus=player_character']))
            return path
        return patch.object(routes, 'bridge_v2', side_effect=send)

    def test_never_matching_predicate_keeps_last_complete_menu_and_final_poll_budget(self):
        with self.publish(False), self.assertRaises(RuntimeError) as caught:
            routes._wait_tr_menu(self.io, self.until, opened=True)
        message = str(caught.exception)
        self.assertIn("'open': '1'", message)
        self.assertIn('2 complete replies', message)
        self.assertIn("'open': '0'", message)
        self.assertIn('player_character', message)
        self.assertIn('10.000 ms remaining', message)
        self.assertIn('sd send at', message)
        self.assertEqual(len(self.publications), 3)
        record = json.loads((self.folder / 'provider-waits.jsonl').read_text())
        poll = record['final_poll']
        self.assertEqual(record['complete_replies'], 2)
        self.assertEqual(record['last_complete']['rev'], 7)
        start, end = record['last_complete']['bridge_log_byte_range']
        complete = self.log.read_bytes()[start:end]
        self.assertIn(b'[Bridge] req providers result=ok', complete)
        self.assertIn(b'[Bridge] state end name=tr.menu rev=7', complete)
        self.assertEqual(poll['spool_id'], 'bridge-v2-3.req')
        self.assertEqual(poll['remaining_ns'], 10_000_000)
        self.assertEqual(poll['reads'][-1]['end'], self.log.stat().st_size)
        self.assertEqual(poll['reads'][-1]['pending_bytes'], 0)
        self.assertEqual(record['capture_events'][-1]['event'], 'send')

    def test_matching_state_in_last_partial_window_still_qualifies(self):
        with self.publish(True):
            result = routes._wait_tr_menu(self.io, self.until, opened=True)
        self.assertEqual(result.values['open'], '1')
        self.assertEqual(len(self.publications), 3)
        self.assertFalse((self.folder / 'provider-waits.jsonl').exists())

    def test_shorter_transport_read_preserves_its_own_failure(self):
        with self.assertRaisesRegex(RuntimeError, '^no fenced bridge reply for state tr.menu'):
            with native_picker_io.ProviderWait(self.io, 'tr.menu', self.until, {'open': '1'}) as wait:
                wait.read(.1)
        self.assertFalse((self.folder / 'provider-waits.jsonl').exists())
