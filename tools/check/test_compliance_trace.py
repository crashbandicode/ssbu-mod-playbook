import contextlib
import io
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

from compliance import main, rows_for


class ExternalDesignTrace(unittest.TestCase):
    REPOSITORY = 'example/imgui-smash'
    COMMIT = 'b' * 40

    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix='design-trace-')
        self.addCleanup(directory.cleanup)
        self.plugin = Path(directory.name)
        self.trace = self.plugin / 'design.md'
        self.receipt = self.plugin / 'green.txt'
        self.git('init', '-q')
        self.git('config', 'user.email', 'test@example.invalid')
        self.git('config', 'user.name', 'Test')

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.plugin), *args], check=True, capture_output=True)

    def grade(self, *, tests='`test_glyph_height`', receipt='[Suite](green.txt)',
              commit=None, repository=None, clause='equal capitals'):
        self.trace.write_text(
            '| Operator clause | Design | Test | Repository | Commit | Receipt |\n'
            '| --- | --- | --- | --- | --- | --- |\n'
            f'| {clause} | render comparable glyphs | {tests} | '
            f'{self.REPOSITORY if repository is None else repository} | '
            f'{self.COMMIT if commit is None else commit} | {receipt} |\n',
            encoding='utf-8', newline='\n',
        )
        return next(row for row in rows_for(self.plugin, None, traces=(self.trace,))
                    if row[0].startswith('Design report traces every operator clause'))

    def write_receipt(self, tests=(('test_glyph_height', 'PASS'),), *, commit=True):
        self.receipt.write_text(
            f'Repository: {self.REPOSITORY}\nCommit: {self.COMMIT}\n\n'
            '| Test | Result |\n| --- | --- |\n'
            + ''.join(f'| `{name}` | {result} |\n' for name, result in tests),
            encoding='utf-8', newline='\n',
        )
        if commit:
            self.git('add', 'green.txt')
            self.git('commit', '-qm', 'Pin receipt', '--allow-empty')

    def test_committed_receipt_passes_offline(self):
        self.write_receipt()
        row = self.grade()
        self.assertEqual(row[2], 'pass', row)
        self.assertIn(f'{self.REPOSITORY}@{self.COMMIT}', row[3])
        self.assertIn('committed receipt', row[3])

    def test_absent_clause_test_or_required_pins_fail(self):
        self.write_receipt()
        for override in ({'clause': ''}, {'tests': ''}, {'repository': ''}, {'repository': 'TBD'},
                         {'commit': ''}, {'commit': self.COMMIT[:8]}, {'receipt': ''}):
            with self.subTest(override=override):
                self.assertEqual(self.grade(**override)[2], 'fail')

    def test_receipt_identity_must_match(self):
        self.write_receipt()
        for override in ({'repository': 'example/unrelated'}, {'commit': 'e' * 40}):
            with self.subTest(override=override):
                self.assertEqual(self.grade(**override)[2], 'fail')

    def test_remote_url_and_bare_local_filename_fail(self):
        self.write_receipt()
        remote = f'https://example.invalid/imgui/fork/src/commit/{self.COMMIT}/green.txt'
        for link in ('green.txt', '[Missing](missing.txt)', f'[Pin]({remote})'):
            with self.subTest(link=link):
                self.assertEqual(self.grade(receipt=link)[2], 'fail')

    def test_uncommitted_staged_and_dirty_receipt_fail(self):
        self.write_receipt(commit=False)
        self.assertEqual(self.grade()[2], 'fail')
        self.git('add', 'green.txt')
        self.assertEqual(self.grade()[2], 'fail')
        self.git('commit', '-qm', 'Pin receipt')
        self.assertEqual(self.grade()[2], 'pass')
        with self.receipt.open('a', encoding='utf-8', newline='\n') as handle:
            handle.write('Dirty worktree\n')
        self.assertEqual(self.grade()[2], 'fail')

    def test_checkout_only_symlink_and_absolute_path_fail(self):
        self.write_receipt()
        alias = self.plugin / 'alias.txt'
        try:
            alias.symlink_to(self.receipt.name)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unavailable')
        for target in (alias.name, self.receipt.as_posix()):
            with self.subTest(target=target):
                self.assertEqual(self.grade(receipt=f'[Receipt](<{target}>)')[2], 'fail')

    def test_fenced_and_indented_examples_are_not_test_results(self):
        self.write_receipt()
        identity, table = self.receipt.read_text(encoding='utf-8').split('\n\n', 1)
        for example in ('```markdown\n' + table + '```\n',
                        '~~~markdown\n' + table + '~~~\n',
                        ''.join('    ' + line for line in table.splitlines(keepends=True))):
            with self.subTest(example=example):
                self.receipt.write_text(identity + '\n\n' + example, encoding='utf-8', newline='\n')
                self.git('add', 'green.txt')
                self.git('commit', '-qm', 'Record example', '--allow-empty')
                self.assertEqual(self.grade()[2], 'fail')

    def test_report_receipt_link_resolves_from_output_directory(self):
        self.write_receipt()
        self.grade()
        with tempfile.TemporaryDirectory(prefix='outside checkout ') as outside:
            report = Path(outside) / 'report.md'
            with contextlib.redirect_stdout(io.StringIO()):
                main([str(self.plugin), '--trace', str(self.trace), '--out', str(report)])
            text = report.read_text(encoding='utf-8')
            link = re.search(r'\[committed receipt\]\(<([^>]+)>\)', text)
            self.assertIsNotNone(link, text)
            self.assertEqual((report.parent / unquote(link[1])).resolve(), self.receipt.resolve())

    def test_every_named_test_must_pass(self):
        names = '`test_glyph_height`, `test_capitals`'
        self.write_receipt()
        self.assertEqual(self.grade(tests=names)[2], 'fail')
        for status in ('FAIL', 'SKIP', 'untested', 'pass', 'PASS'):
            with self.subTest(status=status):
                self.write_receipt((('test_glyph_height', 'PASS'), ('test_capitals', status)))
                self.assertEqual(self.grade(tests=names)[2], 'pass' if status == 'PASS' else 'fail')
        self.write_receipt((('test_glyph_height', 'PASS'), ('test_glyph_height', 'FAIL')))
        self.assertEqual(self.grade()[2], 'fail')

    def test_unqualified_foreign_test_remains_failed(self):
        self.assertEqual(self.grade(repository='', commit='')[2], 'fail')

    def test_local_and_foreign_rows_can_share_a_table(self):
        local = self.plugin / 'tests'
        local.mkdir()
        (local / 'font.rs').write_text('#[test]\nfn test_local_font() {}\n', encoding='utf-8')
        self.write_receipt()
        self.grade()
        with self.trace.open('a', encoding='utf-8', newline='\n') as handle:
            handle.write('| local resizing | font | `test_local_font` | | | |\n')
        row = next(row for row in rows_for(self.plugin, None, traces=(self.trace,))
                   if row[0].startswith('Design report traces every operator clause'))
        self.assertEqual(row[2], 'pass', row)


if __name__ == '__main__':
    unittest.main()
