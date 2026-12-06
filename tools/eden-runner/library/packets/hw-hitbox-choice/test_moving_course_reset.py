"""Native course topology and pad evidence for the one-aerial / purple control."""
import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import moving_course_reset as reset


class CourseControl(unittest.TestCase):
    def setUp(self):
        self.anchors = [[-12.900031, 29.800003], [-20, 7]]
        self.course = {"stage": 0, "schema_version": 4, "targets": self.anchors,
                       "purple": [1], "precision": {"options": {"flash": True, "counters": True, "random": False},
                                                       "selections": [reset.moving.JAB]},
                       "paths": [{"slot": 0, "speed": 2048, "back_and_forth": True, "via": [[-102, 298]]},
                                 {"slot": 1, "speed": 1024, "back_and_forth": True, "via": [[-189, 70]]}]}

    def test_verified_and_altered_native_layouts(self):
        reset.verify_layout(self.course, self.anchors)
        for change in ({"purple": []}, {"purple": [0]}, {"paths": self.course["paths"][:1]},
                       {"targets": self.anchors[::-1]}, {"precision": {}}):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                reset.verify_layout({**self.course, **change}, self.anchors)
        for field, wrong in (("speed", 512), ("back_and_forth", False), ("via", [[-135, 298]])):
            layout = copy.deepcopy(self.course)
            layout["paths"][0][field] = wrong
            with self.assertRaises(RuntimeError):
                reset.verify_layout(layout, self.anchors)

    def test_one_jump_one_directional_attack_and_release_on_error(self):
        for failing in (False, True):
            ctx = Mock()
            if failing:
                ctx.call.side_effect = [None, None, RuntimeError("input refused"), None]
            with patch.object(reset.time, "sleep"):
                if failing:
                    with self.assertRaisesRegex(RuntimeError, "input refused"):
                        reset.forward_aerial(ctx, "r", "x")
                else:
                    reset.forward_aerial(ctx, "r", "x")
            inputs = [(name, params) for call in ctx.call.call_args_list for name, params in [call.args]]
            self.assertEqual([params["button"] for name, params in inputs if name == "input.button"], ["r", "x"])
            self.assertEqual([params["x"] for name, params in inputs if name == "input.stick"], [.69, 0])


if __name__ == "__main__":
    unittest.main()
