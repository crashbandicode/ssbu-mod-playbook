"""Exercise native room Eggs rules and protect the paired row chain."""
import importlib.util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
PACKETS = ROOT / "library/packets"
sys.path[:0] = [str(ROOT), *(str(PACKETS / name) for name in ("hw-eggs", "tr-smoke", "hw-ldn"))]

import room_eggs

spec = importlib.util.spec_from_file_location("room_eggs_ldn_materialize", PACKETS / "hw-ldn/materialize.py")
ldn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ldn)


class RoomEggs(unittest.TestCase):
    def test_both_room_variants_request_an_admitted_native_recording(self):
        import film

        menu = {**room_eggs.HISTORICAL_MENU, "input_record": [int(i in (7, 9)) for i in range(16)],
                room_eggs.eggs.PRECISION: {"selections": [room_eggs.PIKACHU_JAB],
                    "options": {"counters": True, "flash": True, "random": True}}}
        for solo, kind, label in ((True, "0", "host-room-eggs"), (False, "8", "guest-room-eggs")):
            with (self.subTest(solo=solo),
                patch.object(room_eggs.routes, "wait_native", return_value={}),
                patch.object(room_eggs.eggs, "settings", return_value={"file": {"menu": menu}}),
                patch.object(room_eggs.eggs, "require_owned_selections"),
                patch.object(room_eggs.eggs, "see"),
                patch.object(room_eggs, "positions"),
                patch.object(room_eggs.common, "take", side_effect=RuntimeError("stop before input")) as take,
            ):
                with self.assertRaisesRegex(RuntimeError, "stop before input"):
                    room_eggs.run(object(), kind, lambda: {}, solo=solo)
                self.assertEqual(take.call_args.args[1], label)
                self.assertLessEqual(take.call_args.kwargs["cap"], film.NATIVE_MP4_MAX_SECONDS)
                self.assertTrue(take.call_args.kwargs["sample_game"])

    def test_native_contact_requires_same_callback_and_shared_platform(self):
        def body(x, y, frame=18):
            return {"x": str(x), "y": str(y), "frame": str(frame), "situation": "0", "status": "0", "lr": "1"}

        local, target = body(-8.48819, 70.269005), body(-.22995907, 70.259)
        self.assertTrue(room_eggs.firing_pose(local, target))
        self.assertFalse(room_eggs.firing_pose(local, body(-.22995907, 7.722425)))
        self.assertFalse(room_eggs.firing_pose(local, body(-.22995907, 70.259, frame=19)))
        self.assertFalse(room_eggs.firing_pose(local | {"lr": "-1"}, target))

    def test_exact_retained_rule_and_independent_temporary_mario_key(self):
        base = {"options": {"counters": True, "flash": True, "random": True},
                "selections": [room_eggs.PIKACHU_JAB]}
        self.assertEqual(room_eggs.baseline_rules(base), [room_eggs.PIKACHU_JAB])
        with self.assertRaisesRegex(RuntimeError, "Pikachu"):
            room_eggs.baseline_rules(base | {"selections": []})
        self.assertTrue(room_eggs.added_mario([room_eggs.PIKACHU_JAB, room_eggs.MARIO_JAB]))
        self.assertFalse(room_eggs.added_mario([room_eggs.MARIO_JAB]))
        self.assertFalse(room_eggs.added_mario([room_eggs.PIKACHU_JAB | {"number": 3}, room_eggs.MARIO_JAB]))

    def test_paired_effect_is_independent_and_has_its_own_native_checkpoint(self):
        join, match = {"id": "join", "end": "paired"}, {"id": "match", "start": "paired", "reads": []}
        plan = {"rows": [join, match]}
        ldn.add_guest_eggs(plan, match)
        row = plan["rows"][1]
        self.assertEqual((row["id"], row["on"], row["start"], row["end"]),
                         ("ldn-guest-eggs", "sw", "paired", match["start"]))
        self.assertEqual(row["steps"][0]["run"], "room_eggs.py:guest")
        self.assertTrue(row["steps"][0]["effect"])
        self.assertNotIn("recover", match)
        self.assertEqual(row["footprint"], [{"path": "settings.json", "restore": "baseline"}])

    def test_guest_selector_checks_removed_then_restored_key(self):
        ctx = Mock()
        result = {"requested_frame": 19}
        with (patch.object(room_eggs, "record_jab", return_value=result),
              patch.object(room_eggs, "select_cell", return_value="still") as tap,
              patch.object(room_eggs, "close_review"),
              patch.object(room_eggs, "review", return_value="reopen"),
              patch.object(room_eggs.eggs, "require_owned_selections") as check,
              patch.object(room_eggs.eggs, "remember_selections"),
              patch.object(room_eggs, "selection", side_effect=[[], [], [room_eggs.PIKACHU_JAB]])):
            receipt = room_eggs.guest_review(ctx, "a")
        check.assert_called_once_with(ctx, [room_eggs.PIKACHU_JAB])
        self.assertEqual(tap.call_count, 2)
        self.assertEqual(receipt["reopened"], "reopen")


if __name__ == "__main__":
    unittest.main()
