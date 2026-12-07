import contextlib
import io
import tempfile
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import digest_check
from digest_check import check, headings, pointers


def playbook(files):
    root = Path(tempfile.mkdtemp())
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding='utf-8')
    return root


BASE = {
    'README.md': '# Title\n\n## Start\n\n### Rules\n',
    'docs/EDEN.md': '# Eden\n\n## Up\n\n```text\n## not a heading\n```\n\n#### Deep\n',
    'tools/PROVENANCE.md': '# Tool provenance\n\nText.\n',
}
GOOD_DIGEST = ('# Digest\n\n- A rule (README.md, "Start") (README.md, "Rules").\n'
               '| Eden | (docs/EDEN.md, "Up"), (docs/EDEN.md, "Deep") |\n'
               '| Reference | (tools/PROVENANCE.md, "Tool provenance") |\n')


class Parsing(unittest.TestCase):
    def test_headings_skip_fenced_code(self):
        self.assertEqual(headings(BASE['docs/EDEN.md']), [(1, 'Eden'), (2, 'Up'), (4, 'Deep')])

    def test_headings_drop_closing_hashes(self):
        self.assertEqual(headings('## Up ##\n'), [(2, 'Up')])

    def test_pointer_heading_may_contain_quotes(self):
        text = '(docs/HOOK-SHARING.md, "Guards (what "the same guards" means in these plugins)")'
        self.assertEqual(pointers(text),
                         [('docs/HOOK-SHARING.md', 'Guards (what "the same guards" means in these plugins)')])

    def test_two_pointers_on_one_line(self):
        self.assertEqual(pointers('(README.md, "A"), (docs/X.md, "B (1)")'),
                         [('README.md', 'A'), ('docs/X.md', 'B (1)')])

    def test_invalid_markdown_path_is_seen_for_validation(self):
        self.assertEqual(pointers('(src/lib.rs, "x") (docs/../secret.md, "y")'),
                         [('src/lib.rs', 'x'), ('docs/../secret.md', 'y')])


class Check(unittest.TestCase):
    def test_complete_digest_passes(self):
        problems, summary = check(playbook({**BASE, 'docs/DIGEST.md': GOOD_DIGEST}))
        self.assertEqual(problems, [])
        self.assertIn('5 pointers', summary)
        self.assertIn('4 sections and files listed', summary)

    def test_missing_digest(self):
        problems, _ = check(playbook(BASE))
        self.assertEqual(problems, ['docs/DIGEST.md is missing'])

    def test_extra_pointer_with_wrong_directory(self):
        digest = GOOD_DIGEST + '(tool/PROVENANCE.md, "Tool provenance")\n'
        problems, _ = check(playbook({**BASE, 'docs/DIGEST.md': digest}))
        self.assertEqual(len(problems), 1)
        self.assertIn('tool/PROVENANCE.md', problems[0])

    def test_pointer_to_additional_source(self):
        files = {**BASE, 'skills/playbook/SKILL.md': '# Plugin work\n## Read order\n'}
        digest = GOOD_DIGEST + '(skills/playbook/SKILL.md, "Read order")\n'
        problems, _ = check(playbook({**files, 'docs/DIGEST.md': digest}))
        self.assertEqual(problems, [])

    def test_required_readme_missing_with_all_its_pointers(self):
        files = {rel: body for rel, body in BASE.items() if rel != 'README.md'}
        digest = '\n'.join(line for line in GOOD_DIGEST.splitlines() if 'README.md' not in line)
        problems, _ = check(playbook({**files, 'docs/DIGEST.md': digest}))
        self.assertEqual(problems, ['README.md is missing'])

    def test_missing_file_and_heading(self):
        digest = GOOD_DIGEST + '(docs/NOPE.md, "Up") (docs/EDEN.md, "Down")\n'
        problems, _ = check(playbook({**BASE, 'docs/DIGEST.md': digest}))
        self.assertEqual(problems, ['pointer names a missing file: (docs/NOPE.md, "Up")',
                                    'pointer names a missing heading: (docs/EDEN.md, "Down")'])

    def test_heading_inside_fence_is_not_a_target(self):
        digest = GOOD_DIGEST + '(docs/EDEN.md, "not a heading")\n'
        problems, _ = check(playbook({**BASE, 'docs/DIGEST.md': digest}))
        self.assertEqual(problems, ['pointer names a missing heading: (docs/EDEN.md, "not a heading")'])

    def test_unlisted_section(self):
        files = {**BASE, 'docs/GIFS.md': '# GIFs\n\n## Record\n', 'docs/DIGEST.md': GOOD_DIGEST}
        problems, _ = check(playbook(files))
        self.assertEqual(problems, ['section not listed: (docs/GIFS.md, "Record")'])

    def test_file_without_sections_must_be_named(self):
        digest = GOOD_DIGEST.replace('(tools/PROVENANCE.md, "Tool provenance")', '')
        problems, _ = check(playbook({**BASE, 'docs/DIGEST.md': digest}))
        self.assertEqual(problems, ['no pointer names tools/PROVENANCE.md'])

    def test_digest_headings_need_no_pointer(self):
        digest = '## Part A\n\n### Part B\n\n' + GOOD_DIGEST
        problems, _ = check(playbook({**BASE, 'docs/DIGEST.md': digest}))
        self.assertEqual(problems, [])

    def test_size_limit(self):
        digest = GOOD_DIGEST + 'x' * (30 * 1024)
        problems, _ = check(playbook({**BASE, 'docs/DIGEST.md': digest}))
        self.assertEqual(len(problems), 1)
        self.assertIn('over the 30720-byte limit', problems[0])

    def test_exactly_at_limit_passes(self):
        digest = GOOD_DIGEST + 'x' * (30 * 1024 - len(GOOD_DIGEST.encode()))
        problems, _ = check(playbook({**BASE, 'docs/DIGEST.md': digest}))
        self.assertEqual(problems, [])


class Main(unittest.TestCase):
    def run_main(self, root):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = digest_check.main([str(root)])
        return code, out.getvalue()

    def test_exit_zero_with_one_line(self):
        code, out = self.run_main(playbook({**BASE, 'docs/DIGEST.md': GOOD_DIGEST}))
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 1)
        self.assertTrue(out.startswith('digest_check: OK'))

    def test_exit_one_lists_problems(self):
        code, out = self.run_main(playbook({**BASE, 'docs/DIGEST.md': '(docs/EDEN.md, "Gone")\n'}))
        self.assertEqual(code, 1)
        lines = out.splitlines()
        self.assertEqual(lines[0], 'digest_check: 5 problem(s)')
        self.assertIn('- pointer names a missing heading: (docs/EDEN.md, "Gone")', lines)
        self.assertIn('- section not listed: (README.md, "Start")', lines)


if __name__ == '__main__':
    unittest.main()
