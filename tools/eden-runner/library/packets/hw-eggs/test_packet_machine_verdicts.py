"""Exercise the packet declarations through the runner with controlled provider observations."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
PACKETS = HERE.parent
RUNNER = HERE.parents[2]
sys.path[:0] = [str(HERE), str(PACKETS / "hw-hitbox-choice"), str(PACKETS / "tr-smoke"), str(RUNNER)]

import hw_eggs as eggs
import hw_hitbox_choice as choice
import runner
from test_judge_queue import make_plan, receipt


class MachineVerdicts(unittest.TestCase):
    def exercise(self, family, row_id, witness, failure):
        packet = json.loads((PACKETS / family / "rows.json").read_text())
        original = next(row for row in packet["rows"] if row["id"] == row_id)
        row = {key: original[key] for key in ("id", "role", "steps", "outcome") if key in original}
        for valid in (False, True):
            with self.subTest(row=row_id, valid=valid), tempfile.TemporaryDirectory() as folder:
                folder = Path(folder)
                engine = make_plan(folder, [row], target={})
                with patch.object(runner, "load_step", return_value=lambda ctx, **args: witness(valid)), \
                        contextlib.redirect_stdout(io.StringIO()):
                    if valid:
                        engine.run()
                    else:
                        with self.assertRaisesRegex(Exception, failure):
                            engine.run()
                actual = receipt(folder, row_id)
                self.assertEqual(actual["status"], "PASS" if valid else "FAILED")
                if valid:
                    self.assertEqual(actual["effects_passed"], ["run:" + original["steps"][0]["run"]])

    def test_timed_filter_bests(self):
        def rounds(valid):
            a = {"score": "1", "best": "1"}
            off = {"score": "0", "best": "0"}
            again = {"score": "0", "best": "1" if valid else "0"}
            with contextlib.ExitStack() as stack:
                for name in ("setup", "cpu", "start", "stop"):
                    stack.enter_context(patch.object(eggs, name))
                stack.enter_context(patch.object(eggs.common, "take", return_value=contextlib.nullcontext(Mock())))
                stack.enter_context(patch.object(eggs.common, "read_prior", return_value={"selections": ["Jolt"]}))
                stack.enter_context(patch.object(eggs, "options", return_value={"selections": ["Jolt"]}))
                stack.enter_context(patch.object(eggs, "terminal", side_effect=[a, off, again]))
                stack.enter_context(patch.object(eggs.common, "save", side_effect=lambda ctx, key, data: data))
                owned = stack.enter_context(patch.object(eggs, "require_owned_selections"))
                ctx = Mock()
                try:
                    return eggs.timed(ctx)
                finally:
                    owned.assert_called_once_with(ctx, ["Jolt"])
        self.exercise("hw-eggs", "eggs-timed", rounds, "Three timed filter groups differ")

    def test_cold_focus_wraps_to_record(self):
        def cycle(valid):
            first, second = choice.menu_steps.FRESH
            observed = iter([second, first if valid else second])
            def focus(ctx, *, open, row_id):
                actual = next(observed)
                if actual != row_id:
                    raise RuntimeError(f"unexpected row_id {actual}, expected {row_id}")
                return {"row_id": actual}
            with patch.object(choice, "focused"), patch.object(choice.common, "menu_state", side_effect=focus), \
                    patch.object(choice.routes, "tr_close"), patch.object(choice, "player", return_value={"kind": 8}), \
                    patch.object(choice.common, "observe"), patch.object(choice, "take", return_value=contextlib.nullcontext(Mock())):
                return choice.cold(Mock())
        self.exercise("hw-hitbox-choice", "choice-cold", cycle, "unexpected row_id")

    def test_thunder_any_uses_same_floor_pose(self):
        def check(valid):
            floor = {"x": -40, "y": 0, "lr": 1}
            cast = {**floor, "lr": 1 if valid else -1}
            choice.require_same_cast({"before_cast": floor}, cast, {}, middle=False)
            return cast
        self.exercise("hw-hitbox-choice", "choice-thunder-any", check, "same P1 floor position")

    def test_restore_rejects_different_pose(self):
        def restore(valid):
            original = {"x": -40, "y": 0, "lr": 1}
            pose = {**original, "x": -40 if valid else -25}
            prior = {"original_pose": original, "original_targets": 1}
            data = {}
            with patch.object(choice.common, "stop"), patch.object(choice.common, "observe", return_value={"phase": "idle"}), \
                    patch.object(choice.routes, "play"), patch.object(choice, "player", return_value=pose), \
                    patch.object(choice.course_io, "inventory"), patch.object(choice.course_io, "ledger", return_value=[]), \
                    patch.object(choice.course_io, "session", return_value={"layout_inventory": {}}):
                choice.finish_restore(Mock(), prior, data)
            return data
        self.exercise("hw-hitbox-choice", "choice-restore", restore, "did not restore the original pose")


if __name__ == "__main__":
    unittest.main()
