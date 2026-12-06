"""Canonical row receipts for film-backed human grades."""
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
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

    def named_films(self, *, duplicate=False, missing=False):
        first, second = 'p1-lost-stock', 'cpu-lost-stock'
        self.plan['rows'][0].update(outcome='visual', visual_film_cues=[first, second])
        self.manifest.write_text(json.dumps(self.plan))
        self.receipt['manifest_sha256'] = runner.digest(self.manifest)
        self.raw = self.write_attempt()
        self.receipt['blockers'] = [{'kind': 'visual', 'film_cue': cue, 'text': cue}
                                    for cue in (first, second)]
        takes = {first: 'ordinary-smash-guard-2-and-ko', second: 'ordinary-smash-bout-2'}
        movies = {}
        for cue, at in ((first, 1.0), (second, 2.0)):
            take = takes[cue]
            movie = self.row_dir / f'{take}-1080p-capture.mp4'
            movies[cue] = movie
            if missing and cue == second:
                continue
            movie.write_bytes(b'one original' if duplicate else cue.encode())
            (self.row_dir / f'{take}-take.json').write_text(json.dumps({
                'source': str(movie), 'backend': 'native', 'capture_status': 0,
                'film_probe': {'duration': '3.0', 'size': movie.stat().st_size},
                'cues_after_first_bytes': [{'label': cue, 'seconds': at}],
            }))
        target = SimpleNamespace(base=self.base, row_dir=self.row_dir, current_row=self.plan['rows'][0], instances={'a': {}},
                                 session_attempt_started=10.0, unverified_hooks=[], empty_effect_hooks=[],
                                 effects_passed=[])
        with patch.object(runner, 'load_step', return_value=lambda ctx: {'visual_film_takes': takes}):
            result = runner.Runner._step_run(target, 'a', {'run': 'rows.py:run'})
        self.receipt['results'] = [result]
        return movies

    def test_named_film_cues_each_register_and_clear_their_own_still(self):
        movies = self.named_films()
        self.save()
        decode = patch('film.extract_still', side_effect=self.cue_pngs())
        with decode as extract:
            self.film = movies['p1-lost-stock']
            code, error = self.run_grade(1)
            self.assertEqual(code, 0, error)
            halfway = json.loads(self.path.read_text())
            self.assertEqual(halfway['status'], 'RAN-UNVERIFIED')
            self.assertEqual([blocker['film_cue'] for blocker in halfway['blockers']], ['cpu-lost-stock'])
            self.assertEqual(self.run_grade(1)[0], 1)
            self.film = movies['cpu-lost-stock']
            self.assertEqual(self.run_grade(1)[0], 1)
            first_still = Path(halfway['visual_read']['still'])
            saved = first_still.read_bytes()
            first_still.unlink()
            code, error = self.run_grade(2)
            self.assertEqual(code, 1)
            self.assertIn('earlier film cue has lost', error)
            self.assertEqual(json.loads(self.path.read_text()), halfway)
            first_still.write_bytes(saved)
            code, error = self.run_grade(2)
            self.assertEqual(code, 0, error)
        self.assertEqual(extract.call_count, 2)
        actual = json.loads(self.path.read_text())
        self.assertEqual(actual['status'], 'PASS')
        self.assertEqual(actual['raw_status'], 'RAN-UNVERIFIED')
        reads = [read for read in actual['visual_reads'] + [actual['visual_read']] if read['state'] == 'read']
        self.assertEqual([read['film_cue'] for read in reads], list(movies))
        for read, movie in zip(reads, movies.values()):
            self.assertEqual(read['film'], movie.name)
            self.assertEqual(read['film_sha256'], runner.digest(movie))
            self.assertEqual(read['still_sha256'], runner.digest(Path(read['still'])))
        self.assertEqual(self.journal.read_bytes(), self.raw)

    @staticmethod
    def cue_pngs():
        from PIL import Image

        frames = []
        for color in ((20, 40, 90), (111, 44, 123)):
            png = BytesIO()
            image = Image.new('RGB', (8, 5), (210, 111, 42))
            image.putpixel((0, 0), color)
            image.save(png, format='PNG')
            frames.append(png.getvalue())
        return frames

    def test_named_film_cues_refuse_missing_duplicate_and_unusable_views(self):
        from PIL import Image

        covered = BytesIO()
        Image.new('RGB', (5, 4), (0, 0, 0)).save(covered, format='PNG')
        for fixture in ('missing', 'duplicate', 'unusable', 'obscured'):
            with self.subTest(fixture=fixture):
                movies = self.named_films(duplicate=fixture == 'duplicate', missing=fixture == 'missing')
                before = self.save()
                self.film = movies['cpu-lost-stock' if fixture == 'missing' else 'p1-lost-stock']
                still = covered.getvalue() if fixture == 'obscured' else b'unreadable cue'
                with patch('film.extract_still', return_value=still):
                    code, error = self.run_grade(2 if fixture == 'missing' else 1)
                    self.assertEqual(code, 1)
                    self.assertIn({'missing': 'registered film cue', 'duplicate': 'its own original movie',
                                   'unusable': 'not usable evidence', 'obscured': 'no visible picture'}[fixture],
                                  error)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(list(self.row_dir.glob('*.png')), [])

    def named_obs(self, *, second=(507400, 507500, 507600), missing_loss=False):
        names = ['p1-lost-stock', 'cpu-lost-stock']
        row = self.plan['rows'][0]
        row.update(outcome='visual', visual_film_cues=names)
        self.plan['session_recording'] = {'per_row_files': True}
        self.manifest.write_text(json.dumps(self.plan))
        self.receipt['manifest_sha256'] = runner.digest(self.manifest)
        self.raw = self.write_attempt()
        source, base, end = '/private/stock.mp4', 507000, 509000
        self.receipt.update(clip=str(self.film), clip_source=source, clip_sha256=self.sha, clip_rec_ms_base=base,
                            clip_finalized=True, rec_ms=[base, end])
        self.receipt['blockers'] = [{'kind': 'visual', 'film_cue': cue, 'text': cue} for cue in names]
        takes = {}
        for index, (name, span) in enumerate(zip(names, ((507100, 507200, 507300), second)), start=1):
            take = f'ordinary-smash-bout-{index}'
            takes[name] = take
            marks = [{'label': label, 'rec_ms': at} for label, at in zip(('take-start', name, 'take-end'), span)]
            if missing_loss and index == 2:
                del marks[1]
            (self.row_dir / f'{take}-take.json').write_text(json.dumps({
                'backend': 'obs', 'source': source, 'session_row': row['id'], 'pending_finalization': True,
                'started_ms': span[0], 'ended_ms': span[2], 'marks': marks,
            }))
        cues = runner._register_film_cues(names, takes, self.row_dir, 10.0)
        self.receipt['results'] = [{'film_cues': cues}]
        records = [
            {'event': 'start', 'path': '/private/intro.mp4'},
            {'event': 'row-start', 'row': row['id'], 'attempt_started': 10., 'wall': 10.1,
             'rec_ms': base, 'active': True, 'split': {'ok': True, 'file': source, 'file_rec_ms': base}},
            {'event': 'row-end', 'row': row['id'], 'attempt_started': 10., 'wall': 12.8,
             'rec_ms': end, 'active': True},
            {'event': 'clip', 'row': row['id'], 'rows': [row['id']], 'path': source, 'clip': str(self.film),
             'finalized': True, 'file_rec_ms': base, 'sha256': self.sha},
        ]
        (self.out / 'recording.jsonl').write_text(''.join(json.dumps(record) + '\n' for record in records))
        return self.save()

    def test_named_obs_two_distinct_intervals_share_one_finalized_original(self):
        first_png, second_png = self.cue_pngs()
        self.named_obs()
        with (patch.object(console_evidence, 'inspect_film', return_value={
                  'readable': True, 'sha256': self.sha, 'duration_s': 2.1}),
              patch('film.extract_still', side_effect=(first_png, first_png, second_png)) as extract):
            code, error = self.run_grade(0.2)
            self.assertEqual(code, 0, error)
            first = json.loads(self.path.read_text())
            self.assertEqual(first['status'], 'RAN-UNVERIFIED')
            self.assertEqual(first['visual_read']['film_interval_ms'], [507100, 507300])
            self.assertEqual(self.run_grade(0.2)[0], 1)
            self.assertEqual(self.run_grade(0.45)[0], 1)
            code, error = self.run_grade(0.5)
            self.assertEqual(code, 1)
            self.assertIn('its own picture', error)
            self.assertEqual(json.loads(self.path.read_text()), first)
            code, error = self.run_grade(0.5)
            self.assertEqual(code, 0, error)
        actual = json.loads(self.path.read_text())
        self.assertEqual(actual['status'], 'PASS')
        self.assertEqual(actual['visual_read']['film_interval_ms'], [507400, 507600])
        self.assertEqual(actual['visual_read']['film_mark_ms'], 507500)
        self.assertEqual(extract.call_count, 3)
        self.assertEqual(list(self.row_dir.glob('*.mp4')), [self.film])
        self.assertEqual(self.journal.read_bytes(), self.raw)
        sample = {'obs': {'verified': True}, 'film': {'certified': True, 'sha256': self.sha,
                                                       'start_s': 0.0, 'end_s': 2.0}}
        self.assertEqual(console_evidence._visual_grade(self.out, actual, sample)[0], 'PASS')
        Path(first['visual_read']['still']).unlink()
        self.assertIsNone(console_evidence._visual_grade(self.out, actual, sample)[0])

    def test_named_obs_refuses_missing_loss_overlapping_duplicate_and_unfinalized_intervals(self):
        for fixture, options, diagnosis in [
            ('missing', {'missing_loss': True}, 'missing this row'),
            ('overlap', {'second': (507250, 507350, 507450)}, 'non-overlapping'),
            ('duplicate', {'second': (507100, 507150, 507300)}, 'non-overlapping'),
            ('unfinalized', {}, 'not a finalized'),
        ]:
            with self.subTest(fixture=fixture):
                self.named_obs(**options)
                if fixture == 'unfinalized':
                    self.receipt['clip_finalized'] = False
                before = self.save()
                with patch.object(console_evidence, 'inspect_film', return_value={
                    'readable': True, 'sha256': self.sha, 'duration_s': 2.1,
                }):
                    code, error = self.run_grade(0.2)
                self.assertEqual(code, 1)
                self.assertIn(diagnosis, error)
                self.assertEqual(self.path.read_bytes(), before)
                self.assertEqual(list(self.row_dir.glob('*.png')), [])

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
