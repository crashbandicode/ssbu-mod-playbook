"""Portable front door exercises only local files until the explicit run."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ENTRY = Path(__file__).resolve().parents[1] / 'console-test.py'
spec = importlib.util.spec_from_file_location('console_entry', ENTRY)
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


class ConsoleEntryTests(unittest.TestCase):
    def test_incomplete_example_lists_independent_missing_inputs_before_dispatch(self):
        example = ENTRY.parent / 'eden-runner/library/console-session.example.json'
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'rig.json'
            path.write_bytes(example.read_bytes())
            err = io.StringIO()
            with patch.object(entry.subprocess, 'call') as dispatch, contextlib.redirect_stderr(err):
                self.assertEqual(entry.main([str(path), '--dry-run', '--out', str(Path(root)/'dry')]), 2)
            for key in ('source_tree', 'rig.navigation_profile', 'ftp.baseline', 'ftp.source',
                        'rig.parity_session.cold_title', 'rig.parity_session.post_chord_main'):
                self.assertIn(key, err.getvalue())
            dispatch.assert_not_called()

    def test_missing_fallback_inputs_all_identified_locally(self):
        with tempfile.TemporaryDirectory() as root:
            cfg = {"rig": {}, "ftp": {}, "packets": [{"manifest": "test.json"}],
                   "bridge_fallback": {"source": "prior.nro", "pins": "prior-pins.json",
                                       "manifests": {"cpu": "old-cpu.json"}}}
            issues = entry.prerequisites(cfg, Path(root))
            for name in ("source", "pins", "manifests.cpu"):
                self.assertTrue(any(issue.startswith("bridge_fallback." + name + ":") for issue in issues))

    def test_same_interpreter_and_private_config_for_run_and_offline_check(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / 'rig.json'
            host = Path(root) / 'client'
            p.write_text(json.dumps({'rig': {'switch_remote_dir': str(host)}}))
            for mode, flag in [('dry-run', ['--dry-run']), ('run', [])]:
                with patch.object(entry, 'prerequisites', return_value=[]), patch.object(
                        entry.subprocess, 'call', return_value=0) as dispatch:
                    self.assertEqual(entry.main([str(p), *flag, '--out', str(Path(root)/mode)]), 0)
                args = dispatch.call_args
                self.assertEqual(args.args[0][:6], [entry.sys.executable, '-I', '-B', str(entry.SESSION), mode, str(p)])
                self.assertEqual(args.kwargs['env']['SWITCH_REMOTE_DIR'], str(host))

    def test_recovery_uses_original_session_directory_without_requirements_for_output_creation(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / 'session.json').write_text('{"rig":{}}')
            with patch.object(entry.subprocess, 'call', return_value=0) as dispatch:
                self.assertEqual(entry.main([root, '--recover']), 0)
            self.assertEqual(dispatch.call_args.args[0][-2:], ['restore-from-baseline', root])
