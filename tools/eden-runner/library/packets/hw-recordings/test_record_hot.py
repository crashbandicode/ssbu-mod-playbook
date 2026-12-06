"""Inputs and observations used for the recording popup and P1 chord tests."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import hw_recordings as hw
import record_hot as hot


class HotRecording(unittest.TestCase):
    def test_eviction_and_y_need_the_complete_active_roles_and_hot_order(self):
        before = {"active":{"player":"a","cpu":"cpu"},"hot":{"macro":list("abcde")}}
        after = {"active":{"player":"f","cpu":"cpu"},"hot":{"macro":list("fabcd")}}
        hot.check_promotion(before, after, "f", "player")
        for bad in [list("fabce"),list("fabcde"),list("abcdf")]:
            with self.assertRaises(RuntimeError):
                hot.check_promotion(before,dict(after,hot={"macro":bad}),"f","player")
        with self.assertRaises(RuntimeError):
            hot.check_promotion(before, dict(after,active={"player":"f","cpu":"f"}), "f", "player")

    def test_no_pin_checks_focus_role_and_bytes_after_y(self):
        before = {"recording.popup.open":"1", "recording.popup.role":"player", "list":hot.MACRO_LIST,
                  "list.count":"7", "list.index":"0", "list.value":""}
        hot.stable_y(before, dict(before), b"same owned index", b"same owned index")
        for field in before:
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                hot.stable_y(before, {**before, field:"changed"}, b"same", b"same")
        with self.assertRaises(RuntimeError):
            hot.stable_y(before, dict(before), b"original", b"new pin")

    def test_original_fixture_ids_and_native_lengths(self):
        import hot_fixture as fixture
        values = fixture.read_originals(lambda rel: (fixture.DIRECTORY / rel).read_bytes())
        self.assertEqual([len(m["frames"]) for m in values["macros"].values()], [41,44,42,44,47,43])
        self.assertEqual(values["index"]["hot"]["macro"], ["macro-6","macro-5","macro-4","macro-3","macro-2"])
        self.assertEqual(len(fixture.PINS), 13)

    def test_rejects_missing_extra_macro_and_corrupt_live_file_before_input(self):
        import hot_fixture as fixture
        ctx = Mock()
        pairs = {rel: pin["sha256"] for rel,pin in fixture.PINS.items()}
        for baseline in ({}, {**pairs, "macros/unrelated.json":"x"}, pairs):
            with self.subTest(baseline=list(baseline)), patch.object(hot, "training"), patch.object(hot.batch, "originals", return_value=baseline), patch.object(hot, "file_bytes", return_value=b"changed"), self.assertRaises(ValueError):
                hot.hot_five(ctx)
            ctx.press.assert_not_called()
            ctx.play.assert_not_called()

    def test_binding_does_not_replace_other_pins_or_write_after_failed_preflight(self):
        import hashlib
        import json
        import shutil
        import tempfile
        import hot_fixture as fixture
        with tempfile.TemporaryDirectory() as temp:
            run = Path(temp) / "owned"
            rows = run / "rows"
            shutil.copytree(fixture.DIRECTORY, rows / "fixtures/hot-five")
            row = {"id":"recording-hot-five", "on":"offline", "footprint":[
                {"path":name, "restore":"baseline"} for name in fixture.PINS]}
            plan = rows / "rows.json"
            plan.write_text(json.dumps({"rows": [row]}))
            config_path = run / "config.json"
            config = {"label":"owned", "state_dir":str(run / "state"),
                      "rows":{"path":str(plan), "sha256":hashlib.sha256(plan.read_bytes()).hexdigest()},
                      "instances":[{"key":"offline","files":[]}]}
            config_path.write_text(json.dumps(config))
            fixture.bind(run, "offline")
            bound = json.loads(config_path.read_bytes())
            self.assertEqual(len(bound["instances"][0]["files"]), 13)
            fixture.bind(run, "offline")
            self.assertEqual(bound, json.loads(config_path.read_bytes()))
            bound["instances"][0]["files"][-1]["sha256"] = "a" * 64
            config_path.write_text(json.dumps(bound))
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                fixture.bind(run, "offline")
            self.assertEqual(bound, json.loads(config_path.read_bytes()))
            alias = json.loads(json.dumps(config))
            alias["instances"][0]["files"] = [{"to":"user/sdmc/ultimate/TrainingRooms/./macros/macro-1.json",
                                                "path":"different", "sha256":"0"*64}]
            config_path.write_text(json.dumps(alias))
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                fixture.bind(run, "offline")
            self.assertEqual(alias, json.loads(config_path.read_bytes()))
            config_path.write_text(json.dumps(config))
            manifest = rows / "fixtures/hot-five/originals.json"
            pins = manifest.read_bytes()
            manifest.write_bytes(pins + b" ")
            with self.assertRaisesRegex(ValueError, "manifest differs"):
                fixture.bind(run, "offline")
            self.assertEqual(config, json.loads(config_path.read_bytes()))
            manifest.write_bytes(pins)
            (rows / "fixtures/hot-five/macros/macro-6.json").write_bytes(b"other")
            with self.assertRaisesRegex(ValueError, "macro-6"):
                fixture.bind(run, "offline")
            self.assertEqual(config, json.loads(config_path.read_bytes()))
