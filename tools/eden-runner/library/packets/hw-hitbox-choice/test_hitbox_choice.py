"""Negative controls for the Thunder fixture's saved keys, geometry and origin."""
import copy
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNNER = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent/"tr-smoke"), str(RUNNER)]
import hw_hitbox_choice as choice


def bolt(number, line):
    return {"number": number, "key": {
        "kind": -79, "motion": 31313691604, "slot": 0,
        "part": 0, "ordinal": 1, "line": line,
    }}


class ThunderControls(unittest.TestCase):
    def test_late_and_early_share_slot_but_have_distinct_lines(self):
        pair = [bolt(8, choice.EARLY), bolt(9, choice.LATE)]
        layout = {"layout": {"precision": {"selections": pair}}}
        choice.require_bolts(layout, [choice.EARLY, choice.LATE])
        for field in ("kind", "motion", "slot", "part", "ordinal", "line"):
            with self.subTest(field=field):
                changed = copy.deepcopy(layout)
                changed["layout"]["precision"]["selections"][1]["key"][field] += 1
                with self.assertRaises(RuntimeError):
                    choice.require_bolts(changed, [choice.EARLY, choice.LATE])
        with self.assertRaises(RuntimeError):
            choice.require_bolts(layout, [choice.EARLY])

    def test_middle_controls_share_target_and_grounded_origin(self):
        pose = {"x": -40, "y": .010259508, "lr": 1}
        course = {"targets": [[-40.092785, 74.07237]]}
        earlier = {"before_cast": pose, "saved": {"layout": course}}
        choice.require_same_cast(earlier, pose, course, middle=True)
        for other in ({**pose,"x": -39}, {**pose,"y":24.129}, {**pose,"lr":-1}):
            with self.assertRaises(RuntimeError):
                choice.require_same_cast(earlier, other, course, middle=True)
        with self.assertRaises(RuntimeError):
            choice.require_same_cast(earlier, pose, {"targets":[[-40.092785,93.70716]]}, middle=True)


if __name__ == "__main__":
    unittest.main()
