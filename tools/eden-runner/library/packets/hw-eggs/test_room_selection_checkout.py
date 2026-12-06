"""Bounded recovery of a native Eggs selection when closing Review is unconfirmed."""
from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import room_eggs as room


class RoomSelectionCheckout(unittest.TestCase):
    def test_lost_close_after_first_selection_restores_solo_and_guest(self):
        for solo in (True, False):
            with self.subTest(solo=solo):
                self.lost_close(solo)

    def lost_close(self, solo):
        ctx = Mock()
        base = [room.PIKACHU_JAB] if solo else []
        added = [*base, room.MARIO_JAB if solo else room.PIKACHU_JAB]
        keys = base
        owner = None
        choices = []

        def settings(_):
            menu = {**room.HISTORICAL_MENU, "input_record": [int(i in (7, 9)) for i in range(16)],
                    room.eggs.PRECISION: rules(ctx)}
            return {"sha256": "original" if keys == base else "changed", "file": {"menu": menu}}

        def rules(_):
            return {"selections": keys, "options": {"counters": True, "flash": True, "random": True}}

        def select(_, label, *, before_press):
            nonlocal keys
            before_press()
            choices.append(label)
            keys = added if len(choices) == 1 else base
            return "still"

        def remember(_, value):
            nonlocal owner
            owner = list(value)

        def require_owner(_, keys):
            self.assertEqual(owner, keys, "Restore tried to remove an unowned guest selection")

        with (patch.object(room.routes, "wait_native"), patch.object(room, "positions"),
              patch.object(room.eggs, "settings", side_effect=settings),
              patch.object(room.eggs, "rules", side_effect=rules),
              patch.object(room.eggs, "remember_selections", side_effect=remember),
              patch.object(room.eggs, "require_owned_selections", side_effect=require_owner),
              patch.object(room.eggs, "see"), patch.object(room.eggs, "stop"),
              patch.object(room.common, "take", return_value=nullcontext(Mock())),
              patch.object(room, "controls", return_value={"attack": "a"}),
              patch.object(room, "record_jab"), patch.object(room, "select_cell", side_effect=select),
              patch.object(room, "review", return_value="reopened"),
              patch.object(room, "close_review", side_effect=[RuntimeError("lost close"), None]),
              patch.object(room, "trial") as trial):
            with self.assertRaisesRegex(RuntimeError, "^lost close$") as failure:
                room.run(ctx, "0" if solo else "8", lambda: {"visit": "same"}, solo=solo)
        trial.assert_not_called()
        self.assertEqual(len(choices), 2)
        self.assertEqual(keys, base)
        self.assertFalse(getattr(failure.exception, "__notes__", []))


    def test_guest_trial_leaves_an_unattempted_external_removal_in_place(self):
        self.guest_removal(dispatched=False, same_visit=True)

    def test_guest_recovers_a_dispatched_removal_after_lost_close(self):
        self.guest_removal(dispatched=True, same_visit=True)

    def test_guest_does_not_repair_a_dispatched_removal_in_another_visit(self):
        self.guest_removal(dispatched=True, same_visit=False)

    def guest_removal(self, *, dispatched, same_visit):
        ctx = Mock()
        original = [room.PIKACHU_JAB]
        keys = original.copy()
        visit = {"guest_boot": "one", "room": "initial"}
        choices = []

        def guard():
            return visit.copy()

        def rules(_):
            return {"selections": keys.copy(), "options": {"counters": True, "flash": True, "random": True}}

        def settings(_):
            menu = {**room.HISTORICAL_MENU, "input_record": [int(i in (7, 9)) for i in range(16)],
                    room.eggs.PRECISION: rules(ctx)}
            return {"sha256": "original" if keys == original else "changed", "file": {"menu": menu}}

        def trial(*_):
            if not dispatched:
                keys.clear()
                raise RuntimeError("trial interrupted before a selection input")

        def press(button, hold):
            self.assertEqual((button, hold), ("a", 70))
            if keys == original:
                keys.clear()
                choices.append("removed")
                if not same_visit:
                    visit["room"] = "different"
            else:
                keys[:] = original
                choices.append("added")

        ctx.press.side_effect = press
        error = "lost close" if dispatched else "trial interrupted before a selection input"
        with (patch.object(room.routes, "wait_native"), patch.object(room, "positions"),
              patch.object(room.eggs, "settings", side_effect=settings),
              patch.object(room.eggs, "rules", side_effect=rules),
              patch.object(room.eggs, "remember_selections"),
              patch.object(room.eggs, "require_owned_selections"),
              patch.object(room.eggs, "see"), patch.object(room.eggs, "stop"),
              patch.object(room.common, "take", return_value=nullcontext(Mock())),
              patch.object(room, "controls", return_value={"attack": "a"}),
              patch.object(room, "record_jab"), patch.object(room.trace, "trace_still", return_value="still"),
              patch.object(room.time, "sleep"),
              patch.object(room, "close_review", side_effect=[RuntimeError("lost close"), None]),
              patch.object(room, "trial", side_effect=trial)):
            with self.assertRaisesRegex(RuntimeError, f"^{error}$") as failure:
                room.run(ctx, "8", guard, solo=False)

        if dispatched and same_visit:
            self.assertEqual(choices, ["removed", "added"])
            self.assertEqual(keys, original)
            self.assertFalse(getattr(failure.exception, "__notes__", []))
        else:
            self.assertEqual(choices, ["removed"] if dispatched else [])
            self.assertEqual(keys, [])
            self.assertIn("terminal checkout", failure.exception.__notes__[0])


if __name__ == "__main__":
    unittest.main()
