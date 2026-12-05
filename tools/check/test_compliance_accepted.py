"""Regression cases for the two narrowly scoped operator acceptances."""
import contextlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import compliance


APPROVAL = """date = 2026-12-05
quote = "fix the checkers, keep the size optimization, don't change the guards."
"""
REST = """opt-level = "s"
codegen-units = 1
panic = "abort"
"""
ACCEPTED = 'accepted by operator (2026-12-05)'
SITE = 'const INLINE_GUARD: [u8; 20] = [0x12; 20];'
WORDS = 'const SITE_WORDS: [u32; 5] = [0xaabb_ccdd; 5];'


ORIGIN = "https://git.syntaxbyexample.com/intpa/plugin"


def manifest(*sites):
    return ('version = 1\n[plugins.plugin]\norigin = "' + ORIGIN + '"\n' + APPROVAL
            + '[plugins.plugin.release-profile]\nlto = "thin"\n' + REST
            + ''.join('[[plugins.plugin.site-guards.sites]]\n'
                      f'path = "src/runtime.rs"\nname = "{name}"\nbytes = {size}\n'
                      for name, size in sites))


class AcceptedRows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        (self.repo / 'src').mkdir()
        self.accepted = self.repo.parent / (self.repo.name + '-playbook-registry.toml')
        self.addCleanup(self.accepted.unlink)
        self.accepted.write_text('version = 1\n[plugins]\n', encoding='utf-8')
        self.enterContext(patch.object(compliance, 'ACCEPTED_FILE', self.accepted))
        self.remote = self.enterContext(patch.object(compliance, 'git', return_value=ORIGIN))
        self.write('Cargo.toml', '[package]\nname = "plugin"\n[profile.release]\nlto = "thin"\n' + REST)
        self.write('src/runtime.rs', SITE + '\n' + WORDS)

    def write(self, path, text):
        (self.repo / path).write_text(text, encoding='utf-8')

    def registry(self, text):
        self.accepted.write_text(text, encoding='utf-8', newline='\n')

    def rows(self):
        return {label: (status, evidence) for label, _, status, evidence
                in compliance.rows_for(self.repo, None)}

    def test_matching_thin_lto_and_named_byte_and_word_guards_are_accepted(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        rows = self.rows()
        for label in ('release profile', 'every site guard'):
            verdict, evidence = next(row for key, row in rows.items() if key.startswith(label))
            self.assertEqual(verdict, ACCEPTED)
            self.assertIn("fix the checkers", evidence)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            compliance.main([str(self.repo)])
        self.assertLess(out.getvalue().index('## Operator acceptances'),
                        out.getvalue().index('| Requirement |'))

    def test_changed_value_missing_and_unlisted_sites_still_fail(self):
        self.registry(manifest(('INLINE_GUARD', 21), ('MISSING_GUARD', 20)))
        self.write('Cargo.toml', '[package]\nname = "plugin"\n[profile.release]\nlto = "fat"\n' + REST)
        rows = self.rows()
        release = next(row for key, row in rows.items() if key.startswith('release profile'))
        guards = rows['every site guard is 64 bytes']
        self.assertEqual(release[0], 'fail')
        self.assertIn('expected', release[1])
        self.assertEqual(guards[0], 'fail')
        for name in ('INLINE_GUARD', 'MISSING_GUARD'):
            self.assertIn(name, guards[1])

    def test_added_inline_guard_is_detected_with_accepted_named_sites(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.write('src/runtime.rs', SITE + '\n' + WORDS + '\nlet x = Site { guard: [0; 32] };')
        status, evidence = self.rows()['every site guard is 64 bytes']
        self.assertEqual(status, 'fail')
        self.assertIn('32', evidence)

    def test_acceptance_for_lto_leaves_other_release_settings_strict(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.write('Cargo.toml', '[package]\nname = "plugin"\n[profile.release]\nlto = "thin"\n' + REST.replace('1', '2'))
        status, evidence = next(row for key, row in self.rows().items()
                                if key.startswith('release profile'))
        self.assertEqual(status, 'fail')
        self.assertIn('codegen-units', evidence)

    def test_thin_lto_acceptance_requires_size_opt_level_s(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.write('Cargo.toml', '[package]\nname = "plugin"\n[profile.release]\nlto = "thin"\n' + REST.replace('"s"', '"z"'))
        status, evidence = next(row for key, row in self.rows().items()
                                if key.startswith('release profile'))
        self.assertEqual(status, 'fail')
        self.assertIn('opt-level', evidence)

    def test_unlisted_named_arrays_are_outside_legacy_inline_discovery(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.write('src/runtime.rs', SITE + '\n' + WORDS
                   + '\nconst EXTRA_GUARD: [u8; 8] = [0x44; 8];')
        self.assertEqual(self.rows()['every site guard is 64 bytes'][0], ACCEPTED)

    def test_duplicate_symbol_is_rejected_even_with_a_different_type(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.write('src/runtime.rs', SITE + '\n' + WORDS
                   + '\nconst INLINE_GUARD: [u64; 2] = [0; 2];')
        status, evidence = self.rows()['every site guard is 64 bytes']
        self.assertEqual(status, 'fail')
        self.assertIn('duplicate guard declaration src/runtime.rs::INLINE_GUARD', evidence)

    def test_guard_moved_into_cfg_test_cannot_satisfy_acceptance(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.write('src/runtime.rs', WORDS + '\n#[cfg(test)]\nmod tests {\n' + SITE + '\n}')
        status, evidence = self.rows()['every site guard is 64 bytes']
        self.assertEqual(status, 'fail')
        self.assertIn('missing accepted guard src/runtime.rs::INLINE_GUARD', evidence)

    def test_plugin_files_cannot_grant_acceptance(self):
        self.write('playbook-accepted.toml', manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.assertFalse(any(status == ACCEPTED for status, _ in self.rows().values()))

    def test_same_package_with_other_origin_cannot_inherit_trusted_record(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        self.remote.return_value = ORIGIN + '-other'
        self.assertFalse(any(status == ACCEPTED for status, _ in self.rows().values()))

    def test_different_package_cannot_inherit_trusted_record(self):
        self.registry(manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20)))
        cargo = (self.repo / 'Cargo.toml').read_text(encoding='utf-8')
        self.write('Cargo.toml', cargo.replace('name = "plugin"', 'name = "other"'))
        self.assertFalse(any(status == ACCEPTED for status, _ in self.rows().values()))

    def test_unknown_and_malformed_acceptances_fail_closed(self):
        settings = manifest(('INLINE_GUARD', 20), ('SITE_WORDS', 20))
        for text in (settings + '\n[plugins.plugin.skip-anything]\npass = true',
                     settings.replace('bytes = 20', 'bytes = true'),
                     settings.replace('lto = "thin"', 'lto = "off"'),
                     settings.replace('src/runtime.rs', 'src/../runtime.rs'),
                     settings.replace('date = 2026-12-05', 'date = "yesterday"'),
                     settings.replace(APPROVAL.splitlines()[1], 'quote = "  "'),
                     settings.replace('name = "SITE_WORDS"', 'name = "INLINE_GUARD"'),
                     settings.replace('name = "SITE_WORDS"', 'name = "SITE_WORDS')):
            with self.subTest(text=text):
                self.registry(text)
                rows = self.rows()
                self.assertEqual(rows[self.accepted.name][0], 'fail')
                self.assertFalse(any(status == ACCEPTED for status, _ in rows.values()))


if __name__ == '__main__':
    unittest.main()
