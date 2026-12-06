"""Durable ordinary Smash ruleset custody and bounded failure recovery."""
from functools import partial
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]
import local_smash_route as routes
import offline_session
from runner import Runner


ORIGINAL = {"preset": "3 Stock - 7:00", "style": "Stock", "stocks": 3, "clock": "7:00",
            "hazards": "Off", "stage": "Battlefield", "form": "omega"}


PRESET = {"id": "ruleset_3_stock_7_00", "index": "4", "label": ORIGINAL["preset"]}
CHOOSER = {"focus.source": "native", **{f"focus.{key}": value for key, value in PRESET.items()}}
EDITOR = {"input.owner": "unknown", "dialog": "unknown", "focus.source": "unknown",
          "focus.id": "unknown", "focus.index": "unknown", "focus.label": "unknown"}


def screen(name="stage_select", boot="test-boot", **extra):
    return SimpleNamespace(clock=(boot, 2, 3), block={"filtered": False, "schema": "ssbu.ui/1"},
                           values={"screen": name, "screen.context": "smash", "observation.active": "yes",
                                   "input.owner": "native", "dialog": "none", **extra})


class RulesetRecoveryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        workdir = Path(temporary.name)
        self.bootdir = workdir / "claimed"
        self.out = workdir / "output"
        self.rowdir = self.out / "ordinary-smash-session-gate"
        self.bootdir.mkdir()
        self.rowdir.mkdir(parents=True)
        runner = SimpleNamespace(out=self.out, boot_directory=self.bootdir)
        self.ctx = Mock(row_dir=self.rowdir, runner=runner)
        self.nav = routes.LocalSmashRoute(self.ctx, Mock())
        self.nav.boot = "test-boot"
        self.nav.original.update(ORIGINAL)
        self.nav.rules_focus = PRESET.copy()

    def receipt(self):
        return json.loads(self.nav.ruleset_path.read_bytes())

    def test_original_and_edited_values_are_durable_before_rules_controls_can_change(self):
        def answer(name, *_args, **_kwargs):
            if name == "edit-preset":
                return {key: ORIGINAL[key] for key in ("preset", "style", "stocks", "clock")}
            if name == "original-stage-hazards":
                return {"hazards": "Off"}
            if name in ("edit-hazards", "edit-stock", "edit-save"):
                receipt = self.receipt()
                self.assertEqual(receipt["status"], "pending")
                self.assertEqual(receipt["boot"], "test-boot")
                self.assertEqual(receipt["original"], ORIGINAL)
                self.assertEqual(receipt["focus"], PRESET)
                self.assertEqual(receipt["edited"], {**ORIGINAL, "stocks": 1, "hazards": "On",
                                                     "stage": "Smashville", "form": "normal"})
                self.assertEqual(json.loads((self.rowdir / routes.RULESET_RECEIPT).read_bytes()), receipt)
                return {}
            self.fail(name)

        with patch.object(self.nav, "_read", side_effect=[
                screen("rules", **CHOOSER), screen()]), \
                patch.object(self.nav, "_challenge", side_effect=answer), patch.object(self.nav, "_keyboard"):
            self.nav._rules(True)

    def test_seeded_refusal_restores_qualified_stage_and_keeps_original_failure(self):
        failure = ValueError("seeded failure after one-stock edit")
        def refuse(*_args):
            self.nav._reserve_ruleset()
            raise failure

        def ready(name, _screens, actions, expected, **_kwargs):
            if name == "back-to-rules":
                self.assertEqual(actions, ("b",))
            elif name == "restored-three-stock-banner":
                self.assertEqual(expected, {"stocks": 3, "clock": "7:00", "stage": "Battlefield", "form": "omega"})
            elif name == "restored-persisted-hazards":
                self.assertEqual(expected, {"hazards": "Off"})
            return expected

        with patch.object(self.nav, "_read", return_value=screen()), \
                patch.object(self.nav, "_rules") as rules, patch.object(self.nav, "_challenge", side_effect=ready), \
                patch.object(offline_session, "LocalSmashRoute", return_value=self.nav), \
                patch.object(offline_session, "_run", side_effect=refuse) as body:
            with self.assertRaises(ValueError) as error:
                offline_session.run(self.ctx)
            self.assertIs(error.exception, failure)
            body.assert_called_once()
            rules.assert_called_once_with(False, recovery=True)
        self.assertEqual(self.receipt()["status"], "restored")
        self.assertEqual(self.receipt()["readback"]["rules"], {"hazards": "Off"})

    def test_wrong_boot_or_non_owned_screen_withholds_pad_and_reaches_summary(self):
        self.nav._reserve_ruleset()
        for state in (screen(boot="different-boot"), screen(**{"input.owner": "unknown"})):
            with self.subTest(state=state), patch.object(routes.routes, "BridgePickerIO"), \
                    patch.object(routes, "provider_read", side_effect=[state, TimeoutError("no owned screen")]), \
                    self.assertRaisesRegex(RuntimeError, "ruleset NOT restored") as failure:
                self.nav.recover_ruleset(ValueError("seeded original refusal"))
            self.ctx.press.assert_not_called()
            self.ctx.stick.assert_not_called()
            message = str(failure.exception)
            for fragment in (ORIGINAL["preset"], "7:00", "Stage Hazards Off", "Battlefield", "press X", "seeded original refusal"):
                self.assertIn(fragment, message)
            self.assertEqual(self.receipt()["status"], "not_restored")
            row = {"id": "ordinary-smash-session-gate"}
            runner = SimpleNamespace(plan={"rows": [row]}, outcomes={}, early_stop=None, out=self.out,
                                     classify_failure=Mock(return_value=("effect", "assertion", None)))
            runner.note = partial(Runner.note, runner)
            verdict = {"status": "FAILED", "error": repr(failure.exception)}
            Runner.apply_failure(runner, row, verdict, failure.exception)
            Runner.write_summary(runner)
            report = json.loads((self.out / "summary.json").read_bytes())
            for receipt in (verdict["error"], report["rows"][0]["reason"]):
                self.assertIn("ruleset NOT restored", receipt)
                self.assertIn("Stage Hazards Off", receipt)

    def test_only_requested_facts_can_change_the_saved_baseline(self):
        witness = {"id": "one", "sha256": "f" * 64}
        reply = {**witness, "press": "observe", "description": "Hazards are off",
                 "witness": "original-stage-hazards",
                 "facts": {"hazards": "Off", "preset": "wrong rules", "clock": "2:00"}}
        facts = routes.confirm_answer(witness, reply, ("observe",), reply["witness"], {"hazards": None})
        self.assertEqual(facts, {"hazards": "Off"})
        self.nav.original.update(facts)
        self.assertEqual(self.nav.original, ORIGINAL)

    def test_edit_and_recovery_refuse_wrong_focused_ruleset_before_attended_input(self):
        for recovery in (False, True):
            for fields in ({"focus.id": "ruleset_other"}, {"focus.index": "5"},
                           {"focus.label": "Other Rules"}, {"focus.label": "unknown"},
                           {"focus.source": "unknown"}):
                with self.subTest(recovery=recovery, fields=fields), \
                        patch.object(self.nav, "_read", return_value=screen("rules", **{**CHOOSER, **fields})), \
                        patch.object(self.nav, "_challenge") as action, self.assertRaises(RuntimeError):
                    self.nav._rules(not recovery, recovery=recovery)
                action.assert_not_called()
        self.assertEqual(self.nav._preset_focus(screen("rules", **CHOOSER)), PRESET)

    def test_rule_editor_input_requires_active_local_scene_and_attended_editor_fact(self):
        self.nav.recovering = True
        self.nav._begin()
        chooser = screen("rules", **CHOOSER)
        editor = screen("rules", **EDITOR)
        with patch.object(routes, "provider_read", side_effect=[chooser, editor]):
            self.assertIs(self.nav._ui(Mock(), ("rules",), rule_editor=True), editor)
        with patch.object(routes, "provider_read", side_effect=[editor, chooser]):
            self.assertIs(self.nav._ui(Mock(), ("rules",)), chooser)

        still = self.rowdir / "stock-step-01.png"
        still.write_bytes(b"current editor still")
        self.ctx.runner.still_records = {str(still): {"status": "fresh"}}
        self.ctx.shot.return_value = still
        def save(_ctx, key, record):
            if key == "stock-observation-01":
                self.assertEqual(record["navigation_facts"], {"screen": "Rules editor"})
                (self.rowdir / "stock-response-01.json").write_text(json.dumps({
                    "id": record["id"], "sha256": record["sha256"], "press": "down",
                    "description": "A focus appears below the highlighted row.",
                }))
        with patch.object(routes.routes, "BridgePickerIO"), patch.object(self.nav, "_ui", return_value=editor), \
                patch.object(routes.routes, "_save", side_effect=save), \
                self.assertRaisesRegex(RuntimeError, "picture must confirm screen"):
            self.nav._challenge("restore-stock", ("rules",), ("observe",), {"stocks": 3},
                                navigation=("down",), rule_editor=True)
        self.ctx.press.assert_not_called()

    def test_recovery_editor_accepts_a_current_attended_save_on_the_same_screen(self):
        self.nav.recovering = True
        self.nav._begin()
        editor = screen("rules", **EDITOR)
        still = self.rowdir / "stock-step-01.png"
        still.write_bytes(b"current editor still")
        self.ctx.runner.still_records = {str(still): {"status": "fresh"}}
        self.ctx.shot.return_value = still
        def save(_ctx, key, record):
            if key == "stock-observation-01":
                self.assertEqual(record["required_facts"], {"focus": "Save", "screen": "Rules editor"})
                (self.rowdir / "stock-response-01.json").write_text(json.dumps({
                    "id": record["id"], "sha256": record["sha256"], "press": "a", "witness": "restore-save",
                    "description": "Save is focused in the ordinary stock Rules editor.",
                    "facts": {"focus": "Save", "screen": "Rules editor"},
                }))
        with patch.object(routes.routes, "BridgePickerIO"), patch.object(self.nav, "_ui", return_value=editor), \
                patch.object(routes.routes, "_save", side_effect=save):
            self.assertEqual(self.nav._challenge("restore-save", ("rules",), ("a",), {"focus": "Save"},
                                                 rule_editor=True), {"focus": "Save"})
        self.ctx.press.assert_called_once_with("a", 105)

    def test_chooser_index_movement_after_attended_still_withholds_press(self):
        self.nav._begin()
        before = screen("rules", **CHOOSER)
        moved = screen("rules", **{**CHOOSER, "focus.index": "5"})
        still = self.rowdir / "stock-step-01.png"
        still.write_bytes(b"current chooser still")
        self.ctx.runner.still_records = {str(still): {"status": "fresh"}}
        self.ctx.shot.return_value = still
        def save(_ctx, key, record):
            if key == "stock-observation-01":
                (self.rowdir / "stock-response-01.json").write_text(json.dumps({
                    "id": record["id"], "sha256": record["sha256"], "press": "x",
                    "description": "The original three-stock preset is focused.", "witness": "edit-preset",
                    "facts": {"preset": ORIGINAL["preset"]},
                }))
        with patch.object(routes.routes, "BridgePickerIO"), \
                patch.object(self.nav, "_ui", side_effect=[before, moved]), \
                patch.object(routes.routes, "_save", side_effect=save), \
                self.assertRaisesRegex(RuntimeError, "Stock UI changed"):
            self.nav._challenge("edit-preset", ("rules",), ("x",), {"preset": ORIGINAL["preset"]},
                                preset_focus=True)
        self.ctx.press.assert_not_called()

    def test_recovery_without_persisted_readback_reports_unrestored(self):
        self.nav._reserve_ruleset()

        def answer(name, *_args, **_kwargs):
            if name == "restored-persisted-hazards":
                raise RuntimeError("editor still reports hazards On")
            return {}

        with patch.object(self.nav, "_read", return_value=screen()), patch.object(self.nav, "_rules"), \
                patch.object(self.nav, "_challenge", side_effect=answer), \
                self.assertRaisesRegex(RuntimeError, "ruleset NOT restored") as failure:
            self.nav.recover_ruleset(ValueError("seeded refusal"))
        self.assertIn("editor still reports hazards On", str(failure.exception))
        self.assertEqual(self.receipt()["status"], "not_restored")
        self.assertEqual(self.receipt()["original"], ORIGINAL)

    def test_new_route_resumes_interrupted_receipt_without_rerunning_bouts(self):
        self.nav._reserve_ruleset()
        reopened = routes.LocalSmashRoute(self.ctx, Mock())
        chooser = screen("rules", **CHOOSER)
        with patch.object(reopened, "_read", return_value=chooser), \
                patch.object(reopened, "_rules") as rules, patch.object(reopened, "_challenge", return_value={}), \
                patch.object(offline_session, "LocalSmashRoute", return_value=reopened), \
                patch.object(offline_session, "_run") as body:
            with self.assertRaisesRegex(RuntimeError, "interrupted row remains failed"):
                offline_session.run(self.ctx)
        self.assertEqual(reopened.boot, "test-boot")
        self.assertEqual(reopened.original, ORIGINAL)
        self.assertEqual(reopened.rules_focus, PRESET)
        self.assertEqual(self.receipt()["status"], "restored")
        rules.assert_called_once_with(False, recovery=True)
        body.assert_not_called()


if __name__ == "__main__":
    unittest.main()