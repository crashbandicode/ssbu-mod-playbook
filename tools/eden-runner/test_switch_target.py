"""Physical entry points must reject an Eden-only packet before opening the rig."""
import importlib.util
import io
import json
from contextlib import redirect_stderr
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import console_phases
import console_session
import runner


HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("console_entry", HERE.parent / "console-test.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)
REFUSAL = "external-release.*Switch"


class SwitchTargetTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manifest = self.root / "manual.json"
        self.plan = {"target": {"kind": "external-release"}, "rows": []}
        self.manifest.write_text(json.dumps(self.plan))
        self.packet = {"name": "external", "manifest": str(self.manifest)}
        self.cfg = {"schema": 1, "rig": {}, "ftp": {}, "packets": [self.packet]}

    def test_source_and_manual_fallback_refused_by_front_door(self):
        for cfg in (self.cfg, {"rig": {}, "ftp": {}, "packets": [{"family": "hw-eggs"}],
                              "bridge_fallback": {"manifests": {"one": self.manifest.name}}}):
            with self.subTest(cfg=cfg):
                errors = entry.prerequisites(cfg, self.root)
                self.assertRegex("\n".join(errors), REFUSAL)

    def test_explicit_session_and_family_declarations_refused_before_materialization(self):
        for cfg in ({"target": self.plan["target"]},
                    {"packets": [{"family": "hw-eggs", "target": self.plan["target"]}]}):
            with self.subTest(cfg=cfg):
                path = self.root / "requested.json"
                path.write_text(json.dumps(cfg))
                with patch.object(console_session, "bind_packets", side_effect=AssertionError), self.assertRaisesRegex(
                        ValueError, REFUSAL):
                    console_session.prepare(path, self.root / "prepared")

    def test_hardware_materializer_refuses_explicit_external_template(self):
        materializer = HERE / "library/packets/tr-smoke/materialize.py"
        spec = importlib.util.spec_from_file_location("tr_materialize", materializer)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        (self.root / "rows.json").write_bytes(self.manifest.read_bytes())
        out = self.root / "bound"
        with self.assertRaisesRegex(ValueError, REFUSAL):
            module.materialize(out, "sw", self.root, "a" * 40, "b" * 64, hardware=True, packet=self.root)
        self.assertFalse(out.exists())

    def test_materialized_and_manual_session_refused_before_rig_preflight(self):
        materialized = self.root / "materialized" / "family" / "rows.json"
        materialized.parent.mkdir(parents=True)
        materialized.write_bytes(self.manifest.read_bytes())
        for manifest in (self.manifest, materialized):
            self.packet["manifest"] = str(manifest)
            with self.subTest(manifest=manifest), patch("console_rig.validate_platform",
                    side_effect=AssertionError("unexpected rig preflight")):
                with self.assertRaisesRegex(ValueError, REFUSAL):
                    console_session.validate(self.cfg, dry_run=True)

    def test_reopened_run_rejects_before_owner_or_recovery_dispatch(self):
        (self.root / "session.json").write_text(json.dumps(self.cfg))
        self.enterContext(patch("console_rig.RigAdapter", side_effect=AssertionError("unexpected rig")))
        self.enterContext(patch.object(console_phases.subprocess, "Popen", side_effect=AssertionError))
        for mode in ("up", "run", "down"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, REFUSAL):
                console_phases.execute(mode, self.root)
        for mode in ("all", "check", "down", "pace"):
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, REFUSAL):
                console_session.eden_phase(mode, self.root)
        with patch("console_rig.RigAdapter", side_effect=AssertionError("unexpected rig")):
            with self.assertRaisesRegex(ValueError, REFUSAL):
                console_session.main(["restore-from-baseline", str(self.root)])
        self.assertFalse((self.root / "console-owner").exists())

    def test_physical_endpoints_and_hardware_flag_reject_before_client(self):
        for endpoint in runner.SWITCH_SCHEMES:
            self.assert_refused({"other": {"socket": endpoint + "fake"}})
        self.assert_refused({"offline": {"socket": "fake", "hardware": True}})

    def assert_refused(self, instances):
        factory = Mock(side_effect=AssertionError("unexpected client creation"))
        for verb in ("record-start", "record-stop"):
            with self.subTest(verb=verb, instances=instances), self.assertRaisesRegex(ValueError, REFUSAL):
                runner.record_command(verb, self.manifest, instances, "sample", None, client_factory=factory)
        with self.assertRaisesRegex(ValueError, REFUSAL):
            runner.Runner(self.manifest, instances, self.root / "out", 15, client_factory=factory)
        factory.assert_not_called()

    def test_direct_runner_preflight_uses_bound_instances_before_hooks(self):
        instances = self.root / "instances.json"
        instances.write_text(json.dumps({"other": {"socket": "usb://fake"}}))
        for mode in ("up-check", "dry-run", "self-test", "capture-fixture", "run"):
            with self.subTest(mode=mode), patch.object(runner, "up_check", side_effect=AssertionError), patch.object(
                    runner, "dry_run", side_effect=AssertionError), redirect_stderr(io.StringIO()) as error:
                self.assertEqual(runner.main([mode, str(self.manifest), "--instances", str(instances)]), 1)
                self.assertRegex(error.getvalue(), REFUSAL)

    def test_existing_build_switch_and_eden_named_sw_still_reach_client(self):
        for target, instance in (({"plugin": {"commit": "a"*40}}, {"socket": "usb://fake"}),
                                 ({"kind": "external-release"}, {"socket": "eden.sock"})):
            with self.subTest(instance=instance):
                self.plan["target"] = target
                self.manifest.write_text(json.dumps(self.plan))
                factory = Mock()
                runner.Runner(self.manifest, {"sw": instance}, self.root / "out", 15, client_factory=factory)
                factory.assert_called_once_with(instance["socket"])
