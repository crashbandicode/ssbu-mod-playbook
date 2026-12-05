"""Canonical row receipts for film-backed human grades."""
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import console_evidence
import runner


class FilmReadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.manifest = self.base / 'rows.json'
        self.out = self.base / 'out'
        self.row_dir = self.out / 'clip-row'
        self.row_dir.mkdir(parents=True)
        self.film = self.row_dir / 'native-1080p-capture.mp4'
        self.film.write_bytes(b'closed original media')
        self.sha = runner.digest(self.film)
        self.path = self.out / 'clip-row.json'
        self.plan = {'rows': [{'id': 'clip-row'}]}
        self.manifest.write_text(json.dumps(self.plan))
        self.receipt = {
            'id': 'clip-row', 'status': 'RAN-UNVERIFIED', 'status_reason': 'visual read pending',
            'gates_status': 'PASS', 'started': 10.0, 'ended': 13.0,
            'manifest_sha256': runner.digest(self.manifest), 'plan_identity': runner.plan_identity(self.plan),
            'instances_sha256': 'a' * 64,
            'blockers': [{'kind': 'visual', 'text': 'read the effect'}],
            'results': [{'on': 'a', 'run': 'rows.py:run', 'film': {'source': str(self.film),
                         'sha256': self.sha, 'duration_s': 3.0, 'backend': 'native'}}],
        }
        self.journal = self.out / 'attempts.jsonl'
        self.raw = self.write_attempt()

    def write_attempt(self, start=10.0):
        data = (json.dumps({'id': 'clip-row', 'started': start, 'status': 'RAN-UNVERIFIED',
                            'manifest_sha256': runner.digest(self.manifest)}) + '\n').encode()
        self.journal.write_bytes(data)
        return data

    def run_grade(self, *times, verdict='PASS'):
        args = ['record-read', str(self.manifest), '--out', str(self.out), '--rows', 'clip-row',
                '--reader', 'Reviewer Name', '--verdict', verdict, '--text', 'The pop-up opened.',
                '--film', str(self.film)]
        for time in times:
            args.extend(('--at', str(time)))
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as stderr:
            code = runner.main(args)
        return code, stderr.getvalue()

    def save(self):
        self.path.write_text(json.dumps(self.receipt))
        return self.path.read_bytes()

    def test_original_grade_uses_the_public_cli_and_preserves_raw_status(self):
        self.save()
        code, error = self.run_grade(0, 1.4)
        self.assertEqual(code, 0, error)
        new = json.loads(self.path.read_text())
        self.assertEqual(new['status'], 'PASS')
        self.assertEqual(new['raw_status'], 'RAN-UNVERIFIED')
        self.assertEqual(new['visual_read']['film'], self.film.name)
        self.assertEqual(new['visual_read']['film_sha256'], self.sha)
        self.assertEqual(new['visual_read']['at_s'], [0, 1.4])
        self.assertEqual(new['visual_read']['reader'], 'Reviewer Name')
        self.assertEqual(new['visual_read']['text'], 'The pop-up opened.')
        self.assertEqual(self.journal.read_bytes(), self.raw)

    def test_read_failure_is_a_human_grade(self):
        self.save()
        self.assertEqual(self.run_grade(1, verdict='FAIL')[0], 0)
        value = json.loads(self.path.read_text())
        self.assertEqual((value['raw_status'], value['status'], value['visual_read']['verdict']),
                         ('RAN-UNVERIFIED', 'FAILED', 'FAIL'))

    def test_refusals_leave_the_exact_receipt_unchanged(self):
        for times in [(-.1,), (3,), ('nan',), ('inf',), (0, 1, 1.5, 2)]:
            with self.subTest(times=times):
                before = self.save()
                self.assertEqual(self.run_grade(*times)[0], 1)
                self.assertEqual(self.path.read_bytes(), before)
        self.receipt['gates_status'] = self.receipt['status'] = 'FAILED'
        before = self.save()
        self.film.unlink()
        code, error = self.run_grade(1)
        self.assertEqual(code, 1, error)
        self.assertIn('not a pending visual read', error)
        self.assertEqual(self.path.read_bytes(), before)

    def test_rejects_replaced_unregistered_and_foreign_media(self):
        before = self.save()
        self.film.write_bytes(b'other bytes')
        self.assertEqual(self.run_grade(1)[0], 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.film.write_bytes(b'closed original media')
        self.receipt['results'][0].pop('film')
        before = self.save()
        self.assertEqual(self.run_grade(1)[0], 1)
        self.assertEqual(self.path.read_bytes(), before)
        self.receipt['results'][0]['value'] = {'capture': {'backend': 'native', 'source': str(self.film)}}
        before = self.save()
        code, error = self.run_grade(1)
        self.assertEqual(code, 1, error)
        self.assertIn('no original film SHA256', error)
        self.assertEqual(self.path.read_bytes(), before)
        self.receipt['results'][0].pop('value')
        self.receipt['results'][0]['film'] = {'source': str(self.out / 'other-row' / self.film.name),
                                             'sha256': self.sha, 'duration_s': 3, 'backend': 'native'}
        before = self.save()
        self.assertEqual(self.run_grade(1)[0], 1)
        self.assertEqual(self.path.read_bytes(), before)

    def test_refuses_previous_attempt_and_named_capture(self):
        original = self.save()
        self.write_attempt(start=11.0)
        code, error = self.run_grade(1)
        self.assertEqual(code, 1, error)
        self.assertIn('current raw row attempt', error)
        self.assertEqual(self.path.read_bytes(), original)
        self.write_attempt()
        self.receipt['blockers'][0]['capture'] = 'specified-still'
        original = self.save()
        code, error = self.run_grade(1)
        self.assertEqual(code, 1, error)
        self.assertIn('declared still', error)
        self.assertEqual(self.path.read_bytes(), original)

    def test_native_hook_registers_the_original_file(self):
        target = SimpleNamespace(base=self.base, row_dir=self.row_dir, instances={'a': {}},
                                 session_attempt_started=self.film.stat().st_mtime - 1,
                                 unverified_hooks=[], empty_effect_hooks=[], effects_passed=[])
        value = {'capture': {'backend': 'native', 'source': str(self.film), 'capture_status': 0,
                             'film_probe': {'duration': '3.000000', 'size': self.film.stat().st_size}}}
        with patch.object(runner, 'load_step', return_value=lambda ctx: value):
            result = runner.Runner._step_run(target, 'a', {'run': 'rows.py:run'})
            self.assertEqual(result['film'], self.receipt['results'][0]['film'])
            value['capture']['capture_status'] = 1
            result = runner.Runner._step_run(target, 'a', {'run': 'rows.py:run'})
            self.assertNotIn('film', result)
            value['capture']['capture_status'] = 0
            target.session_attempt_started = self.film.stat().st_mtime + 1
            self.assertNotIn('film', runner.Runner._step_run(target, 'a', {'run': 'rows.py:run'}))

    def test_obs_finalization_registers_the_same_original_in_receipt_and_log(self):
        original = self.base / 'owned.mp4'
        original.write_bytes(self.film.read_bytes())
        self.save()
        events = []
        target = SimpleNamespace(out=self.out, _session_log=events.append,
                                 index_evidence=lambda *args: None, queue_judge=lambda *args: None)
        record = runner.Runner._clip_record(target, {'row': 'clip-row', 'rows': ['clip-row'],
                                                     'file_rec_ms': 720}, original, True)
        receipt = json.loads(self.path.read_text())
        self.assertEqual(receipt['clip_sha256'], self.sha)
        self.assertEqual(record['sha256'], receipt['clip_sha256'])
        self.assertEqual(events, [record])

    def test_obs_grade_requires_the_original_attempt_split_span(self):
        self.plan['session_recording'] = {'per_row_files': True}
        self.manifest.write_text(json.dumps(self.plan))
        self.receipt['manifest_sha256'] = runner.digest(self.manifest)
        self.write_attempt()
        path = '/private/2026-12-04 19-30-13.mp4'
        self.receipt.update(results=[], clip=str(self.film), clip_source=path, clip_sha256=self.sha,
                            clip_rec_ms_base=506916, clip_finalized=True, rec_ms=[506916, 508616])
        records = [
            {'event': 'start', 'path': '/private/intro.mp4'},
            {'event': 'row-start', 'row': 'clip-row', 'attempt_started': 10.0, 'wall': 10.3,
             'rec_ms': 506916, 'active': True,
             'split': {'ok': True, 'file': path, 'file_rec_ms': 506916}},
            {'event': 'row-end', 'row': 'clip-row', 'attempt_started': 10.0, 'wall': 12.8,
             'rec_ms': 508616, 'active': True},
            {'event': 'clip', 'row': 'clip-row', 'path': path, 'clip': str(self.film), 'rows': ['clip-row'],
             'file_rec_ms': 506916, 'finalized': True, 'sha256': self.sha},
        ]
        journal = self.out / 'recording.jsonl'
        def write_records():
            journal.write_text(''.join(json.dumps(r) + '\n' for r in records))
        write_records()
        original = self.save()
        with patch.object(console_evidence, 'inspect_film', return_value={
                'readable': True, 'sha256': self.sha, 'duration_s': 3}):
            self.assertEqual(self.run_grade(1.71)[0], 1)
            self.assertEqual(self.path.read_bytes(), original)
            with patch.object(console_evidence, 'inspect_film', return_value={
                    'readable': True, 'sha256': self.sha, 'duration_s': .9}):
                self.assertEqual(self.run_grade(.1)[0], 1)
                self.assertEqual(self.path.read_bytes(), original)
            records.extend([dict(records[-1]), dict(records[-1])])
            write_records()
            self.assertEqual(self.run_grade(1)[0], 1)
            self.assertEqual(self.path.read_bytes(), original)
            del records[-2:]
            records[2]['attempt_started'] = 9.0
            write_records()
            self.assertEqual(self.run_grade(1)[0], 1)
            self.assertEqual(self.path.read_bytes(), original)
            records[2]['attempt_started'] = 10.0
            write_records()
            code, error = self.run_grade(1)
        self.assertEqual(code, 0, error)
        actual = json.loads(self.path.read_text())
        self.assertEqual(actual['visual_read']['media_backend'], 'obs')
        sample = {'obs': {'verified': True}, 'film': {'certified': True, 'sha256': self.sha,
                                                       'start_s': 0.0, 'end_s': 1.7}}
        self.assertEqual(console_evidence._visual_grade(self.out, actual, sample),
                         ('PASS', 'The pop-up opened.'))
        sample['obs']['verified'] = False
        self.assertIsNone(console_evidence._visual_grade(self.out, actual, sample)[0])


if __name__ == '__main__':
    unittest.main()
