import tempfile
import unittest
from pathlib import Path

from compliance import rows_for


class ExternalDesignTrace(unittest.TestCase):
    REPOSITORY = 'example/imgui-smash'
    COMMIT = 'b' * 40

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='design-trace-')
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.plugin = self.root / 'plugin'
        self.plugin.mkdir()
        self.trace = self.root / 'design.md'
        self.receipt = self.root / 'green.txt'

    def grade(self, *, tests='\x60test_glyph_height\x60', receipt='[Suite](green.txt)',
              commit=None, repository=None, clause='equal capitals'):
        self.trace.write_text(
            '| Operator clause | Design | Test | Repository | Commit | Receipt |\n'
            '| --- | --- | --- | --- | --- | --- |\n'
            f'| {clause} | render comparable glyphs | {tests} | '
            f'{self.REPOSITORY if repository is None else repository} | '
            f'{self.COMMIT if commit is None else commit} | {receipt} |\n'
        )
        return self.trace_row()

    def trace_row(self):
        return next(row for row in rows_for(self.plugin, None, traces=(self.trace,))
                    if row[0].startswith('Design report traces every operator clause'))

    def write_receipt(self, body, *, repo=None, commit=None):
        metadata = ''
        if repo is not None:
            metadata += f'Repository: {repo}\n'
        if commit is not None:
            metadata += f'Commit: {commit}\n'
        self.receipt.write_text(metadata + body)

    def test_named_markdown_and_log_receipts_pass_without_a_clone(self):
        for content in ('| Test | Result | Evidence |\n| --- | --- | --- |\n'
                        '| \x60test_glyph_height\x60 | PASS | specimen |\n',
                        'test font::test_glyph_height ... ok\n',
                        'tests/test_font.py::test_glyph_height PASSED [100%]\n',
                        'test_glyph_height: PASS\n'):
            with self.subTest(content=content):
                self.write_receipt(content)
                row = self.grade()
                self.assertEqual(row[2], 'pass', row)

    def test_named_git_identity_and_qualified_receipt_pass(self):
        self.write_receipt('test_glyph_height: PASS\n', repo=self.REPOSITORY, commit=self.COMMIT)
        row = self.grade()
        self.assertEqual(row[2], 'pass', row)

    def test_same_suite_links_can_cover_all_named_tests(self):
        self.write_receipt('test_glyph_height: PASS\n')
        second = self.root / 'another log.txt'
        second.write_text('test_capitals: PASS\n')
        row = self.grade(tests='\x60test_glyph_height\x60, \x60test_capitals\x60',
                         receipt='[First](green.txt), [Second](<another log.txt>)')
        self.assertEqual(row[2], 'pass', row)

    def test_absent_clause_test_or_required_pins_fail(self):
        self.write_receipt('test_glyph_height: PASS\n')
        for override in ({'clause': ''}, {'tests': ''}, {'repository': ''}, {'repository': 'TBD'},
                         {'commit': ''}, {'commit': 'HEAD'}, {'receipt': ''}):
            with self.subTest(override=override):
                row = self.grade(**override)
                self.assertEqual(row[2], 'fail', row)

    def test_receipt_identity_if_declared_must_match(self):
        self.write_receipt('test_glyph_height: PASS\n', repo=self.REPOSITORY, commit=self.COMMIT)
        for override in ({'repository': 'example/unrelated'}, {'commit': 'e' * 40}):
            with self.subTest(override=override):
                self.assertEqual(self.grade(**override)[2], 'fail')

    def test_abbreviated_commit_requires_corroboration_from_receipt(self):
        self.write_receipt(f'git HEAD was {self.COMMIT}\ntest_glyph_height: PASS\n')
        self.assertEqual(self.grade(commit=self.COMMIT[:8])[2], 'pass')
        self.assertEqual(self.grade(commit='e' * 8)[2], 'fail')
        self.write_receipt('test_glyph_height: PASS\n')
        self.assertEqual(self.grade(commit=self.COMMIT[:8])[2], 'fail')

    def test_unqualified_foreign_test_remains_failed(self):
        self.trace.write_text('| Operator clause | Test |\n| --- | --- |\n'
                              '| equal capitals | \x60test_glyph_height\x60 |\n')
        self.assertEqual(self.trace_row()[2], 'fail')

    def test_aggregate_count_without_test_names_is_not_evidence(self):
        self.write_receipt('host tests: 9 passed, 0 failed\n')
        self.assertEqual(self.grade()[2], 'fail')

    def test_one_suite_can_name_all_its_passing_tests(self):
        self.write_receipt('test_glyph_height: PASS\ntest_source_em: PASS\n')
        row = self.grade(tests='\x60test_glyph_height\x60, \x60test_source_em\x60')
        self.assertEqual(row[2], 'pass', row)
        self.assertIn('cross-repository', row[3])
        self.assertIn(f'{self.REPOSITORY}@{self.COMMIT}', row[3])
        self.assertIn(str(self.receipt), row[3])

    def test_explicit_named_failure_or_skip_overrules_the_link(self):
        for content in ('test_glyph_height: SKIPPED\n',
                        'test_glyph_height: PASS\ntest_glyph_height: FAIL\n',
                        '| test_glyph_height | not run |\n'):
            with self.subTest(content=content):
                self.write_receipt(content)
                row = self.grade()
                self.assertEqual(row[2], 'fail', row)

    def test_local_and_foreign_rows_can_share_the_same_table(self):
        local = self.plugin / 'tests'
        local.mkdir()
        (local / 'font.rs').write_text('#[test]\nfn test_local_font() {}\n')
        self.write_receipt('test_glyph_height: PASS\n')
        self.grade()
        self.trace.write_text(self.trace.read_text()
                              + '| local resizing | font | \x60test_local_font\x60 | | | |\n')
        self.assertEqual(self.trace_row()[2], 'pass')
        self.trace.write_text('| Operator clause | Test | Receipt |\n| --- | --- | --- |\n'
                              '| local resizing | \x60test_local_font\x60 | [old receipt](missing.md) |\n')
        self.assertEqual(self.trace_row()[2:], ('pass', '1 clause(s), every test found'))

    def test_nonempty_unrelated_receipt_and_missing_test_fail(self):
        self.write_receipt('A revised installation guide.\n')
        self.assertEqual(self.grade()[2], 'fail')
        self.write_receipt('test_glyph_height: PASS\n')
        row = self.grade(tests='\x60test_glyph_height\x60, \x60test_source_em\x60')
        self.assertEqual(row[2], 'fail')
        self.assertIn('no linked receipt names `test_source_em`', row[3])

    def test_only_supplied_link_is_resolved(self):
        self.write_receipt('test_glyph_height: PASS\n')
        for receipt in ('green.txt', '[PASS](missing.txt)', '[PASS](https://example.test/green.txt)'):
            with self.subTest(receipt=receipt):
                self.assertEqual(self.grade(receipt=receipt)[2], 'fail')

    def test_named_prose_receipt_needs_no_ci_format(self):
        self.write_receipt('The bench ran test_glyph_height with the fixed label fixture. '
                           'Both cap heights were 10 px, as required.\n')
        row = self.grade()
        self.assertEqual(row[2], 'pass', row)
        self.assertIn('linked evidence', row[3])

    def test_immutable_https_link_is_accepted_offline(self):
        permalink = 'https://git.example.test/imgui/fork/src/commit/' + self.COMMIT + '/evidence/green.txt'
        row = self.grade(receipt=f'[Host receipt]({permalink})')
        self.assertEqual(row[2], 'pass', row)
        self.assertIn(permalink, row[3])
        self.assertIn('linked evidence', row[3])
        mismatched = 'https://git.example.test/imgui/fork/src/commit/' + 'e' * 40 + '/evidence/green.txt'
        for invalid in ('https://git.example.test/imgui/fork/src/branch/main/evidence/green.txt',
                        'https://git.example.test/imgui/fork/blob/main/evidence/green.txt', mismatched):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.grade(receipt=f'[Host receipt]({invalid})')[2], 'fail')

    def test_explicitly_untested_named_prose_is_not_evidence(self):
        self.write_receipt('The test_glyph_height test was not run on this device.\n')
        self.assertEqual(self.grade()[2], 'fail')

    def test_partial_evidence_cannot_fall_back_to_local_test(self):
        local = self.plugin / 'tests'
        local.mkdir()
        (local / 'font.rs').write_text('#[test]\nfn test_glyph_height() {}\n')
        self.assertEqual(self.grade(receipt='')[2], 'fail')
        self.trace.write_text('| Operator clause | Test |\n| --- | --- |\n'
                              '| equal capitals | \x60test_glyph_height\x60 |\n')
        self.assertEqual(self.trace_row()[2], 'pass')


if __name__ == '__main__':
    unittest.main()
