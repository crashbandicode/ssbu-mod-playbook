"""Behavioral regressions for isolated native display controls."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "library/packets/hw-cpu-vis"))
import rows_display


class DisplayRowsTests(unittest.TestCase):
    def test_strip_chord_isolates_grader_and_restores_original_options(self):
        for original_strip in ([0, 1], [1, 0]):
            with self.subTest(original_strip=original_strip):
                menu = {"spacing_grader": [1, 0], "input_display_strip": original_strip,
                        "input_display_toggle": [int(i in (5, 9)) for i in range(16)]}
                proof = {"samples": {}, "settings": []}
                ctx = Mock()
                edges = []

                def set_option(_ctx, page, row, kind, target, labels):
                    self.assertEqual((page, row, kind), ("display_controls", "spacing_grader", "toggle"))
                    menu[row] = target
                    return {"row": row, "after": target}

                def toggle_strip(_ctx, target):
                    self.assertEqual(menu["spacing_grader"], [0, 1])
                    self.assertNotEqual(menu["input_display_strip"], target)
                    menu["input_display_strip"] = target
                    edges.append(target)
                    return {"screen": "training"}

                with (patch("native.settings", return_value=menu),
                      patch("native.set_option", side_effect=set_option),
                      patch.object(rows_display, "settings", return_value=menu),
                      patch.object(rows_display, "taking", return_value=nullcontext((proof, Mock()))),
                      patch.object(rows_display, "toggle_strip", side_effect=toggle_strip),
                      patch.object(rows_display, "tap_action"), patch.object(rows_display, "roles"),
                      patch.object(rows_display.time, "sleep")):
                    rows_display.input_display(ctx)

                self.assertEqual(edges, [[1, 0], [0, 1]] if original_strip == [0, 1]
                                 else [[0, 1], [1, 0], [0, 1], [1, 0]])
                self.assertEqual(menu["spacing_grader"], [1, 0])
                self.assertEqual(menu["input_display_strip"], original_strip)

    def test_hit_grab_samples_steady_guard_while_mapped_button_is_held(self):
        ctx = Mock()
        initial = [dict(frame=100, kind=kind, status=0, x=x, y=.01, dmg=0)
                   for kind, x in ((0, 0), (2, 10))]
        proof = {"samples": {}, "settings": []}
        active = False

        @contextmanager
        def holding(_ctx, button, *, until):
            nonlocal active
            self.assertEqual(button, "zl")
            self.assertGreaterEqual(until, 780)
            active = True
            try:
                yield
            finally:
                active = False

        def position(_ctx, roles):
            self.assertTrue(active)
            self.assertIs(roles, initial)
            return [{**roles[0], "status": 28, "frame": 107}, {**roles[1], "frame": 107}]

        def observe(_ctx, samples, read, _seconds):
            samples.append(read())

        def speed(_ctx, _direction, _target):
            self.assertFalse(active)
            return {}

        with (patch.object(rows_display, "taking", return_value=nullcontext((proof, Mock()))),
              patch.object(rows_display, "restoring", return_value=nullcontext(Mock())),
              patch.object(rows_display, "select_train"), patch.object(rows_display, "reset"),
              patch.object(rows_display, "roles", return_value=initial),
              patch.object(rows_display, "action_button", return_value="zl"),
              patch.object(rows_display, "held", side_effect=holding),
              patch.object(rows_display, "action_positions", side_effect=position),
              patch.object(rows_display, "observe", side_effect=observe),
              patch.object(rows_display, "speed", side_effect=speed),
              patch.object(rows_display, "fighter_action", return_value=123),
              patch.object(rows_display.time, "sleep")):
            rows_display.hit_grab(ctx)

        self.assertEqual(proof["shield"], 107)
        self.assertEqual(proof["samples"]["Shield bubble over hurtboxes"][1][0]["status"], 28)


if __name__ == "__main__":
    unittest.main()
