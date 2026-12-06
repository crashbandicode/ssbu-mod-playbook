"""Exercise registered effect declarations with the recording hooks and contradictory native replies."""
import contextlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
RUNNER = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(RUNNER)]
import runner
import hw_recordings as hw
import record_cpu as cpu
import record_playback as playback
import record_file
import record_chain


def body(status=0, situation=0, damage=0, x=0):
    return {"status": status, "situation": situation, "dmg": damage, "x": x, "y": 0, "frame": 1}


class RecordingVerdicts(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((HERE / "rows.json").read_bytes())
        self.ctx = Mock()
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)

    def replace(self, module, name, **kwargs):
        return self.stack.enter_context(patch.object(module, name, **kwargs))

    def exercise(self, row_id, hook):
        row = next(r for r in self.plan["rows"] if r["id"] == row_id)
        obj = object.__new__(runner.Runner)
        self.assertEqual(row["steps"][0]["run"], f"{hook.__module__}.py:{hook.__name__}")
        obj.base, obj.plan, obj.current_row = HERE, self.plan, row
        obj.effects_passed, obj.empty_effect_hooks, obj.unverified_hooks = [], [], []
        with patch.object(runner, "load_step", return_value=hook), patch.object(runner, "StepContext", return_value=self.ctx):
            obj._step_run("offline", row["steps"][0])
        self.assertEqual(obj.passed_status({}), "PASS")
        self.assertEqual(obj.effects_passed, ["run:" + row["steps"][0]["run"]])

    def film(self, module):
        self.replace(module, "take", side_effect=lambda *a, **kw: contextlib.nullcontext(Mock()))
        self.replace(module, "save", side_effect=lambda ctx, name, data: data)
        self.replace(module, "training", return_value={})

    def test_popup_restores_the_actual_initial_role(self):
        self.film(hw)
        self.replace(hw.routes, "_fetch_settings", return_value=b"{}")
        state = {"open": "0", "recording.popup.open": "0", "recording.popup.role": "player"}
        self.ctx.play.side_effect = lambda *a: state.update({"recording.popup.open": "1"})
        def press(key, ms):
            if key == "zr":
                state["recording.popup.role"] = "cpu" if state["recording.popup.role"] == "player" else "player"
            elif key == "b":
                state["recording.popup.open"] = "0"
        self.ctx.press.side_effect = press
        def menu(ctx, **expected):
            if any(state.get(k) != v for k, v in expected.items()):
                raise RuntimeError("wrong popup or role")
            return state.copy()
        self.replace(hw, "menu", side_effect=menu)
        self.replace(hw, "training", side_effect=lambda ctx: state.copy())
        original = self.ctx.press.side_effect
        self.ctx.press.side_effect = lambda key, ms: None if key == "zr" else original(key, ms)
        with self.assertRaisesRegex(RuntimeError, "wrong popup or role"):
            self.exercise("recording-popup-roles", hw.popup)
        state["recording.popup.role"] = "player"
        self.ctx.press.side_effect = original
        self.exercise("recording-popup-roles", hw.popup)

    def test_replay_rejects_damage_reset_across_second_pass(self):
        self.film(playback)
        self.replace(playback.batch, "load", return_value={"roles": {"player": "p"}})
        self.replace(playback.batch, "write")
        self.replace(playback.batch, "index_receipt")
        self.replace(playback, "index", return_value={"active": {"player": "p"}})
        self.replace(playback, "load_owned_macro", return_value=({"start_save": "start"}, {"cpu": {"percent": 0}}))
        self.replace(playback, "loop", return_value=1)
        def trace(damages):
            return {"samples": [{"positions": {1: body(damage=n)}} for n in damages]}
        sample = self.replace(playback, "sample_play")
        sample.side_effect = [trace([3]), trace([0]), trace([0, 3, 0, 5])]
        with self.assertRaisesRegex(RuntimeError, "retained first-pass damage"):
            self.exercise("recording-player-replay", playback.replay)
        sample.side_effect = [trace([3]), trace([0]), trace([0, 3, 3, 5])]
        self.exercise("recording-player-replay", playback.replay)

    def test_replay_refuses_tampered_take_or_start_before_controller_actions(self):
        from hashlib import sha256

        self.replace(playback, "training")
        self.replace(playback, "index", return_value={"active": {"player": "p"}})
        self.replace(playback.batch, "load", return_value={"roles": {"player": "p"}})
        macro, start = "macros/p.json", "saves/start.json"
        retained = {macro: b'{"start_save":"start"}', start: b'{"cpu":{"percent":0}}'}
        files = retained.copy()
        self.replace(playback.batch, "file_bytes", side_effect=lambda ctx, path: files[path])
        self.replace(playback.batch, "originals", return_value={})
        self.replace(playback.batch, "shared_owners",
                     return_value={path: sha256(raw).hexdigest() for path, raw in retained.items()})
        loop = self.replace(playback, "loop", side_effect=AssertionError("Controller action before byte verification"))
        for path in (macro, start):
            with self.subTest(path=path):
                files.update(retained)
                files[path] += b" "  # Same valid JSON and same logical ID, different file bytes.
                with self.assertRaisesRegex(RuntimeError, "Owned file hash changed"):
                    playback.replay(self.ctx)
        loop.assert_not_called()
        self.ctx.play.assert_not_called()
        self.ctx.press.assert_not_called()

    def test_interruption_requires_airborne_jump_after_impact(self):
        self.film(cpu)
        for key in ("role_ids", "option", "checkboxes", "menu"):
            self.replace(cpu, key, return_value={})
        self.replace(cpu, "controls", return_value={"attack": "x"})
        self.replace(cpu.routes, "_fetch_settings", return_value=b'{"menu":{"mash_triggers":[1],"mash_state":[0,1]}}')
        self.replace(cpu.batch, "index_receipt")
        timer = self.replace(cpu, "time")
        pair = self.replace(cpu, "pair")
        for airborne in (False, True):
            timer.monotonic.side_effect = [0, 1, 2, 3, 4, 10]
            pair.side_effect = [{"positions": {1: b}} for b in
                                [body(471), body(71, damage=2), body(11, int(airborne), 2), body(damage=2)]]
            if airborne:
                self.exercise("recording-mash-interrupt", cpu.interruption)
            else:
                with self.assertRaisesRegex(RuntimeError, "last phase jump"):
                    self.exercise("recording-mash-interrupt", cpu.interruption)

    def test_joint_requires_both_native_jabs_and_positive_damage(self):
        self.film(cpu)
        for module, name in ((record_chain, "active"), (record_chain, "toggle"), (record_file, "restore_active"),
                             (cpu.batch, "index_receipt"),
                             (cpu, "loop"), (cpu, "option"), (cpu, "flags"), (cpu, "checkboxes"),
                             (cpu, "menu"), (cpu, "displaced")):
            self.replace(module, name, return_value={})
        self.replace(cpu, "role_ids", return_value={"player": "p", "cpu": "c"})
        self.replace(cpu, "load_owned_macro",
                     return_value=({"start_save": "start", "frames": [{"lstick_x": 1}]},
                                   {"player": {"x": 0, "y": 0}, "cpu": {"x": 0, "percent": 0}}))
        self.replace(cpu, "pair", side_effect=[{"positions": {0: body(), 1: body(s, x=1)}} for s in (1,39,1,39)])
        joint = self.replace(cpu, "observe_both")
        for second in (0, 39):
            joint.return_value = ({"playback.indicator": "both"}, [{"positions": {0: body(39), 1: body(second, damage=2)}}])
            if second:
                self.exercise("recording-joint", cpu.joint)
            else:
                with self.assertRaisesRegex(RuntimeError, "lacked both native jabs"):
                    self.exercise("recording-joint", cpu.joint)
