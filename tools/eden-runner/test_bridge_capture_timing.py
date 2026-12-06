"""Timing evidence from the TCP and SD bridge capture paths."""

import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import switch_hw


HELLO = b'[Bridge] hello bridge=test boot=0x1 reconnects=0 frame=0 wall=1\n'
FENCE = b'[Bridge] req providers result=ok count=1 boot=0x1 frame=0 wall=2\n'
STATE_END = b'[Bridge] state end name=ssbu.ui rev=1 crc=00000000 frame=0 wall=3\n'
STATE_REQUEST = b'state ssbu.ui keys=fixture-private'


class BridgeCaptureTimingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_path = Path(tmp.name)
        self.console = self.run_path / 'console.log'
        self.timing = self.run_path / 'bridge.timing.jsonl'
        self.wire = self.run_path / 'bridge.log'
        self.wire.write_bytes(b'pre-existing line\n')

    def read_events(self):
        content = self.timing.read_text(encoding='ascii')
        self.assertNotIn('fixture-private', content)
        return [json.loads(line) for line in content.splitlines()]

    def assert_fence_ranges(self, entries):
        wire = self.wire.read_bytes()
        for name, expected in [('catalog_fence', FENCE), ('state_end', STATE_END)]:
            entry, = (event for event in entries if event['event'] == name)
            self.assertEqual(wire[entry['start']:entry['end']], expected)
            self.assertLessEqual(entry['received_ns'], entry['t_ns'])

    def assert_requests(self, entries, path, transport):
        events = [event for event in entries if event.get('spool_id') == path.name]
        self.assertEqual([(e['event'], e['command'], e['line_index'], e['bytes']) for e in events], [
            ('dequeue', 'providers', 0, len(b'providers\n')),
            ('dequeue', 'state', 2, len(STATE_REQUEST) + 1),
            ('send', 'providers', 0, len(b'providers\n')),
            ('send', 'state', 2, len(STATE_REQUEST) + 1),
        ])
        self.assertTrue(all(e['transport'] == transport for e in events))
        stamps = [e['t_ns'] for e in events]
        self.assertEqual(stamps, sorted(stamps))

    def test_tcp_records_split_fences_and_distinguishes_heartbeat_from_spool(self):
        spool = switch_hw.bridge_v2(self.run_path, 'providers', 'ignored', STATE_REQUEST.decode())
        sent = []
        received = iter((HELLO, None, FENCE[:20], FENCE[20:] + STATE_END, b''))
        closed = []
        now = [1.0]

        class Socket:
            def settimeout(self, _timeout):
                pass

            def sendall(self, request):
                sent.append(request)

            def recv(self, _size):
                data = next(received)
                if data is None:
                    now[0] += 3
                    raise socket.timeout
                return data

            def close(self):
                closed.append(True)

        with patch.object(switch_hw.time, 'monotonic', side_effect=lambda: now[0]):
            switch_hw.capture_bridge(self.run_path, 'fixture', 6970, self.console,
                                     stop=lambda: bool(closed), connect=lambda *_args, **_kw: Socket(), retry_s=0)
        self.assertEqual(sent, [b'backup\nfile settings.json\n', b'providers\n',
                                STATE_REQUEST + b'\n', b'events on\n', b'providers\n'])
        entries = self.read_events()
        self.assert_requests(entries, spool, 'tcp')
        self.assert_fence_ranges(entries)
        beat, = (event for event in entries if event['event'] == 'heartbeat')
        self.assertEqual(beat['bytes'], len(b'providers\n'))
        self.assertNotIn('spool_id', beat)
        self.assertEqual([e['connection'] for e in entries], [1] * len(entries))
        self.assertEqual(entries[-1]['reason'], 'eof')

    def test_file_transport_records_dequeue_before_available_send(self):
        sd = self.run_path / 'sd'
        sd.mkdir()
        stream = sd / 'stream.log'
        stream.write_bytes(HELLO)
        requests = sd / 'requests.txt'
        requests.write_bytes(b'previous batch\n')
        spool = switch_hw.bridge_v2(self.run_path, 'providers', 'ignored', STATE_REQUEST.decode())
        stage = iter(range(4))

        def stop():
            step = next(stage)
            if step == 1:
                self.assertEqual(requests.read_bytes(), b'previous batch\n')
                self.assertFalse(spool.exists())
                self.assertEqual([e['event'] for e in self.read_events() if e.get('spool_id') == spool.name],
                                 ['dequeue', 'dequeue'])
                requests.unlink()
            if step == 2:
                self.assertEqual(requests.read_bytes(),
                                 b'backup\nfile settings.json\nproviders\n' + STATE_REQUEST + b'\nevents on\n')
                with stream.open('ab') as file:
                    file.write(FENCE + STATE_END)
            return step == 3

        switch_hw.capture_bridge_file(self.run_path, sd, self.console, stop=stop, poll_s=0)
        entries = self.read_events()
        self.assert_requests(entries, spool, 'sd')
        self.assert_fence_ranges(entries)
        self.assertEqual({e['connection'] for e in entries if e['event'] == 'send'}, {1})
        self.assertEqual({e['connection'] for e in entries if e['event'] == 'dequeue'}, {0})
        self.assertEqual(len({e['t_ns'] for e in entries if e['event'] == 'send'}), 1)

    def test_timing_sidecar_retains_only_two_bounded_segments(self):
        with patch.object(switch_hw.BridgeTiming, 'SEGMENT_BYTES', 250), \
                switch_hw.BridgeTiming(self.run_path, 'tcp') as timing:
            for seq in range(20):
                timing.event('heartbeat', 123, bytes=10, seq=seq)
        retained = []
        for segment in (self.timing.with_suffix('.jsonl.1'), self.timing):
            self.assertLessEqual(segment.stat().st_size, 250)
            retained.extend(json.loads(line)['seq'] for line in segment.read_text(encoding='ascii').splitlines())
        self.assertGreater(retained[0], 0)
        self.assertEqual(retained, list(range(retained[0], 20)))
