"""Offline interpreter checks. No SSH, title or ledger."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('lifecycle', Path(__file__).with_name('lifecycle.py'))
lifecycle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lifecycle)
PWSH = Path(r'C:\Program Files\PowerShell\7\pwsh.exe' if os.name == 'nt' else '/usr/bin/pwsh')


class WindowsInterpreterTests(unittest.TestCase):
    def test_relative_path_refused(self):
        for path in (r'venv\Scripts\python.exe', r'C:python.exe', r'\python.exe', ''):
            with self.subTest(path=path), self.assertRaisesRegex(lifecycle.Refused, 'absolute Windows'):
                lifecycle.windows_runner_python(path)

    def run_probe(self, executable):
        return subprocess.run([str(PWSH), '-NoLogo', '-NoProfile', '-NonInteractive', '-Command',
                               lifecycle.windows_python_check(str(executable)) + '[Console]::ReadLine()'],
                              input='lifecycle packet\n', capture_output=True, text=True, timeout=20)

    def test_python_leaves_forwarded_input_intact(self):
        result = self.run_probe(sys.executable)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'lifecycle packet')

    def test_successful_non_python_program_and_missing_path_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / "O’Neill's runner.ps1"
            script.write_text('exit 0\n')
            for path in (script, script.with_suffix('.exe')):
                with self.subTest(path=path):
                    result = self.run_probe(path)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertNotIn('lifecycle packet', result.stdout)
                    self.assertIn('isolated Python' if path == script else '.exe', result.stderr)


if __name__ == '__main__':
    unittest.main()
