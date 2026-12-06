import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import console_evidence as evidence


class ConsoleEvidenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.media = self.out / 'capture.mp4'
        self.media.write_bytes(b'capture fixture')
        self.logs = []
        self.attempts = []

    def write(self, name, value):
        (self.out / name).write_text(json.dumps(value) + '\n')

    def stats(self, wall, count, output=0, render=0):
        return {'wall': wall, 'outputSkippedFrames': output, 'outputTotalFrames': count,
                'renderSkippedFrames': render, 'renderTotalFrames': count, 'scene': 'Switch', 'source': 'Dock'}

    def recording(self, attempts=(10,), final=True, counters=True, restart=False):
        self.logs = [{'event': 'start', 'path': str(self.media), 'wall': 9}]
        for idx, start in enumerate(attempts):
            wall, rec = start + .1, (idx * 4 + 1) * 1000
            before = {'obs': self.stats(wall, 600)} if counters else {}
            after = {'obs': self.stats(wall + 2, 718, output=2, render=1)} if counters else {}
            self.logs.append({'event': 'row-start', 'row': 'test', 'attempt_started': start,
                              'rec_ms': rec, 'wall': wall, 'active': True, **before})
            if restart:
                self.logs.append({'event': 'recording-restarted', 'path': str(self.media), 'ok': True})
            self.logs.append({'event': 'row-end', 'row': 'test', 'attempt_started': start,
                              'rec_ms': rec + 2000, 'wall': wall + 2, 'active': True, **after})
        self.logs.append({'event': 'stop', 'path': str(self.media), 'wall': 21, 'finalized': final})
        self.flush()

    def flush(self):
        for name, values in [('recording.jsonl', self.logs), ('attempts.jsonl', self.attempts)]:
            (self.out / name).write_text(''.join(json.dumps(v) + '\n' for v in values))

    def receipt(self, start=10, status='PASS', rec_ms=(1000, 3000), effects=('effect-gate',), **kw):
        rec = {'id': 'test', 'started': start, 'ended': start + 2, 'status': status,
               'gates_status': 'PASS', 'effects_passed': list(effects), 'rec_ms': list(rec_ms), **kw}
        self.write('test.json', rec)
        self.attempts.append({k: rec[k] for k in ['id', 'started', 'ended', 'status']})
        self.flush()
        return rec

    def certify(self, rows=None, **kw):
        rows = [{'id': 'test'}] if rows is None else rows
        integrity = {'readable': True, 'duration_s': 10.0, 'sha256': hashlib.sha256(self.media.read_bytes()).hexdigest()}
        with patch.object(evidence, 'inspect_film', return_value=integrity) as check:
            report = evidence.certify_session(self.out, rows=rows, **kw)
        return report, check

    def test_count_only_native_effects_and_keep_unexercised_and_exclusions(self):
        self.recording()
        self.receipt()
        rows = [{'id': 'test', 'clauses': [{'id': 'got-hit', 'effect': 'effect-gate'},
                                           {'id': 'second-role', 'effect': 'different-gate'}]},
                {'id': 'next'}, {'id': 'local-wireless', 'status': 'NOT PORTED', 'reason': 'no shared second role'},
                {'id': 'external-hardware', 'status': 'EXCLUDED', 'reason': 'requires another console'}]
        report, check = self.certify(rows)
        self.assertEqual(report['totals'], {'PASS': 1, 'PRODUCT FAIL': 0, 'PENDING-SETUP': 2,
                                           'NOT PORTED': 1, 'EXCLUDED': 1})
        self.assertEqual([item['grade'] for item in report['rows'][0]['clauses']], ['PASS', 'PENDING-SETUP'])
        self.assertEqual(report['rows'][0]['grade'], 'PARTIAL')
        self.assertEqual(report['row_totals']['PARTIAL'], 1)
        self.assertEqual(report['row_totals']['PASS'], 0)
        self.assertEqual(report['rows'][0]['attempts'][0]['obs']['delta']['outputSkippedFrames'], 2)
        self.assertEqual(report['rows'][0]['attempts'][0]['obs']['delta']['renderSkippedFrames'], 1)
        check.assert_called_once_with(self.media)
        self.assertIn('requires another console', (self.out / 'CONSOLE-RESULTS.md').read_text())
        self.assertEqual(json.loads((self.out / 'console-evidence.json').read_text()), report)

    def test_no_effect_on_ack_or_unreviewed_visual(self):
        self.recording()
        self.receipt(effects=(), results=[{'play': 'attack'}, {'gate': 'screen', 'effect': False}])
        report, _ = self.certify()
        self.assertEqual(report['rows'][0]['clauses'][0]['grade'], 'PENDING-SETUP')

    def test_retries_keep_provenance_and_do_not_inherit_other_attempt(self):
        self.recording(attempts=(10, 15))
        self.receipt(status='FAILED', effects=())
        self.receipt(start=15, rec_ms=(5000, 7000))
        report, check = self.certify()
        row = report['rows'][0]
        self.assertEqual([a['status'] for a in row['attempts']], ['FAILED', 'PASS'])
        self.assertEqual([a['film']['start_s'] for a in row['attempts']], [1.0, 5.0])
        self.assertEqual(row['clauses'][0]['grade'], 'PASS')
        check.assert_called_once()

    def test_visual_needs_finalized_cut_and_read_hash(self):
        self.recording()
        still = self.out / 'still.png'
        still.write_bytes(b'review still fixture')
        read = {'state': 'read', 'reader': 'reader', 'text': 'Wrong effect seen', 'verdict': 'FAIL',
                'still': str(still), 'still_sha256': hashlib.sha256(still.read_bytes()).hexdigest()}
        self.receipt(status='FAILED', visual_read=read)
        rows = [{'id': 'test', 'outcome': 'visual'}]
        report, _ = self.certify(rows)
        self.assertEqual(report['rows'][0]['clauses'][0]['grade'], 'PRODUCT FAIL')
        self.recording(final=False)
        report, check = self.certify(rows)
        self.assertEqual(report['rows'][0]['clauses'][0]['grade'], 'PENDING-SETUP')
        check.assert_not_called()
        self.recording()
        still.write_bytes(b'replaced still')
        report, _ = self.certify(rows)
        self.assertEqual(report['rows'][0]['clauses'][0]['grade'], 'PENDING-SETUP')

    def test_one_positive_read_does_not_certify_pending_visual_captures(self):
        self.recording()
        still = self.out / "prompt.png"
        still.write_bytes(b"reviewed prompt")
        read = {"state": "read", "reader": "reviewer", "text": "prompt visible", "verdict": "PASS",
                "still": str(still), "still_sha256": hashlib.sha256(still.read_bytes()).hexdigest()}
        self.receipt(status="RAN-UNVERIFIED", visual_read=read,
                     blockers=[{"kind": "visual", "capture": "after-cancel"}])
        report, _ = self.certify([{"id": "test", "outcome": "visual"}])
        self.assertEqual(report["rows"][0]["grade"], "PENDING-SETUP")

    def test_restarted_recording_does_not_bridge_either_attempt_boundary(self):
        self.recording(restart=True)
        self.receipt()
        report, _ = self.certify()
        self.assertFalse(report['rows'][0]['attempts'][0]['film']['certified'])

    def test_ruleset_recovery_warning_survives_unfinalized_physical_movie(self):
        self.recording(final=False)
        warning = "ruleset NOT restored. Restore Stock 3, 7:00, Stage Hazards Off. Press X and Save."
        self.receipt(status="FAILED", effects=(), error=warning)
        report, _ = self.certify()
        row = report["rows"][0]
        self.assertFalse(row["attempts"][0]["film"]["certified"])
        self.assertEqual(row["clauses"][0]["reason"], "certified film for this attempt is missing")
        self.assertEqual(row.get("error"), warning)
        self.assertIn(warning, (self.out / "CONSOLE-RESULTS.md").read_text())

    def test_unfinalized_film_cannot_certify_a_witnessed_native_effect(self):
        self.recording(final=False)
        self.receipt()
        rows = [{"id": "test", "clauses": [{"id": "hit", "effect": "effect-gate"}]}]
        report, _ = self.certify(rows)
        self.assertEqual(report["rows"][0]["grade"], "PENDING-SETUP")

    def test_unavailable_or_reset_counters_stay_explicit(self):
        self.recording(counters=False)
        self.receipt()
        report, _ = self.certify()
        sample = report['rows'][0]['attempts'][0]
        self.assertTrue(sample['film']['certified'])
        self.assertFalse(sample['obs']['verified'])
        obs = {'test': {'10': {'before': self.stats(10.1, 600, output=2),
                               'after': self.stats(12.1, 720, output=0)}}}
        report, _ = self.certify(obs=obs)
        self.assertFalse(report['rows'][0]['attempts'][0]['obs']['verified'])
        self.assertIn('reset', report['rows'][0]['attempts'][0]['obs']['issue'])

    def test_sampled_drop_windows_are_bounded_to_the_attempt(self):
        self.recording()
        self.receipt()
        source = self.out / 'stats.jsonl'
        samples = [self.stats(9.1, 550), self.stats(10.2, 610),
                   self.stats(11.2, 670, output=1, render=6),
                   self.stats(12.2, 730, output=20, render=20)]
        source.write_text(''.join(json.dumps(sample) + '\n' for sample in samples))
        report, _ = self.certify(stats_log=source)
        obs = report['rows'][0]['attempts'][0]['obs']
        self.assertEqual(obs['sampled_1s_windows'], 1)
        self.assertEqual(obs['over_5_skips'], [{'start_wall': 10.2, 'end_wall': 11.2,
                                                'output_skipped': 1, 'render_skipped': 6}])

    def test_visual_crop_limit_and_source_boundary(self):
        self.recording()
        self.receipt()
        crop = {'label': 'effect', 'start_s': .1, 'end_s': .6}
        with self.assertRaisesRegex(ValueError, 'three'):
            self.certify([{'id': 'test', 'visual_crops': [crop] * 4}])
        report, _ = self.certify([{'id': 'test', 'visual_crops': [crop, {'label': 'outside', 'start_s': 1, 'end_s': 3}]}])
        crops = report['rows'][0]['visual_crops']
        self.assertEqual(crops[0]['source_start_s'], 1.1)
        self.assertEqual(crops[0]['source_end_s'], 1.6)
        self.assertIn('issue', crops[1])

    def test_canonical_split_requires_the_exact_closed_original(self):
        self.recording()
        self.receipt()
        self.logs[1]['split'] = {'ok': True, 'file': str(self.media), 'file_rec_ms': 1000, 'late_paths': []}
        self.logs.insert(-1, {'event': 'clip', 'row': 'test', 'rows': ['test'], 'path': str(self.media),
                              'file_rec_ms': 1000, 'finalized': True})
        self.flush()
        report, _ = self.certify()
        self.assertEqual(report['rows'][0]['attempts'][0]['film']['start_s'], 0.0)

    def test_film_integrity_uses_three_decodes_and_rejects_packet_mismatch(self):
        okay = {'codec_name': 'h264', 'width': 1920, 'height': 1080, 'avg_frame_rate': '60/1',
                'nb_read_packets': '180', 'duration': '3.0'}
        command_result = subprocess.CompletedProcess([], 0, b'x' * (60 * 8 * 8 * 3), b'')
        with patch.object(evidence.subprocess, 'check_output', return_value=json.dumps({'streams': [okay]})), \
                patch.object(evidence.subprocess, 'run', return_value=command_result) as decode:
            film = evidence.inspect_film(self.media)
        self.assertTrue(film['readable'])
        self.assertEqual(decode.call_count, 3)
        self.assertEqual([sample['location'] for sample in film['samples']], ['start', 'middle', 'end'])
        with patch.object(evidence.subprocess, 'check_output',
                          return_value=json.dumps({'streams': [{**okay, 'nb_read_packets': '172'}]})):
            self.assertFalse(evidence.inspect_film(self.media)['readable'])


if __name__ == '__main__':
    unittest.main()

