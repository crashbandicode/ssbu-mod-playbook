"""Regressions for the saved moving-course controls and physical contact evidence."""
import copy
import sys
from contextlib import nullcontext
import unittest
from unittest.mock import Mock, patch
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import moving_hitbox_choice as moving


def layout():
    # v051-moving-selected/corridor-layouts_layout-5-battlefield.json.
    return {
        "schema_version": 4, "stage": 0,
        "targets": [[-31.35002, 6.9427533], [-2.626481, 18.004732]],
        "paths": [{"slot": 0, "via": [[-300, 69]], "speed": 1024, "back_and_forth": True}],
        "precision": {"selections": [{"number": 0, "key": {"kind": 8, "motion": 41277334910,
                      "slot": 0, "part": 0, "line": 262685448891185, "ordinal": 1}}],
                      "options": {"flash": True, "counters": True, "random": False}},
    }


class MovingCourse(unittest.TestCase):
    def test_cursor_requires_both_coordinates_on_one_placing_sample(self):
        ctx = Mock(on="offline")
        ctx.runner.parity_boots = {}
        placing = {**moving.editor.PLACEMENT, "score": "0"}
        samples = [placing, {**placing, "wizard.x": "-4"},
                   {**placing, "wizard.y": "8"}, {**placing, "wizard.x": "-3", "wizard.y": "7"}]
        with patch.object(moving.editor.routes, "BridgePickerIO") as io:
            read = io.return_value.read
            read.side_effect = [Mock(block={"schema": "tr.practice/1", "boot": "same", "rev": 1,
                                            "values": values}) for values in samples]
            self.assertEqual(moving.editor.cursor(ctx), [-3.0, 7.0])
            self.assertEqual(read.call_count, 4)
        ctx.stick.assert_not_called()

    def test_absent_cursor_coordinates_expire_at_the_original_deadline(self):
        ctx = Mock(on="offline")
        ctx.runner.parity_boots = {}
        block = {"schema": "tr.practice/1", "boot": "same", "rev": 1,
                 "values": {**moving.editor.PLACEMENT, "score": "0"}}
        with (patch.object(moving.editor.routes, "BridgePickerIO") as io,
              patch.object(moving.editor.time, "monotonic", side_effect=[100, 100, 106]),
              patch.object(moving.editor.time, "sleep")):
            io.return_value.read.return_value.block = block
            with self.assertRaises(moving.editor.harness.UnconfirmedBridgeState) as failed:
                moving.editor.cursor(ctx)
            self.assertEqual(failed.exception.field, "tr.practice.wizard.x")
            io.return_value.read.assert_called_once_with("tr.practice", 5)
        ctx.stick.assert_not_called()

    def test_real_selected_any_and_matched_feedback(self):
        baseline = layout()
        for any_hit, feedback in ((False, True), (True, True), (False, False)):
            course = copy.deepcopy(baseline)
            # CourseOptions writes exactly one requirement field on the native card.
            course["precision"]["options"] = {"flash": feedback, "counters": feedback,
                                            **({"any": True} if any_hit else {"random": False})}
            moving.verify_course(course, any_hit=any_hit, feedback=feedback, original=baseline)

    def test_flash_off_control_keeps_accuracy_on_and_uses_identical_geometry(self):
        baseline = layout()
        course = copy.deepcopy(baseline)
        course["precision"]["options"]["flash"] = False
        moving.verify_course(course, any_hit=False, feedback=False, accuracy=True, original=baseline)
        course["precision"]["options"]["counters"] = False
        with self.assertRaises(RuntimeError):
            moving.verify_course(course, any_hit=False, feedback=False, accuracy=True, original=baseline)

    def test_static_wrong_slot_reversed_or_different_path_are_rejected(self):
        baseline = layout()
        for patch in ({"via": []}, {"via": [[-320, 69]]}, {"via": [[-300, 70]]},
                      {"slot": 1}, {"speed": 512}, {"back_and_forth": False}):
            course = layout()
            course["paths"][0].update(patch)
            with self.subTest(patch=patch), self.assertRaises(RuntimeError):
                moving.verify_course(course, any_hit=False, feedback=True)
        for field in ("targets", "paths"):
            course = layout()
            if field == "targets":
                course["targets"][1][0] += 1
            else:
                course["paths"][0]["via"][0][0] += 1
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                moving.verify_course(course, any_hit=False, feedback=True, original=baseline)

    def test_bounded_restore_keeps_empty_original_distinct_from_thunder_scratch(self):
        original = {"layout": {"targets": [[-40, 74]]}, "path": "layouts/original.json"}
        cleared = {"layout": {"targets": [[-40, 74]]}, "path": "layouts/cleared.json"}
        prior = {"original_course": original, "cleared": cleared, "original_targets": 0}
        for terminal, expected, count in ((False, cleared, 1), (True, original, 0)):
            ctx = Mock()
            with (self.subTest(terminal=terminal), patch.object(moving.common, "read_prior", return_value=prior),
                  patch.object(moving, "prepared", return_value={"original_options": {}}),
                  patch.object(moving.choice, "take", return_value=nullcontext(Mock())),
                  patch.object(moving.terrain, "load_saved_course") as load,
                  patch.object(moving.choice, "finish_restore") as finish):
                moving.restore(ctx, finish_session=terminal)
                self.assertEqual(load.call_args.args[1], expected)
                restored = finish.call_args.args[1]
                self.assertEqual(restored["original_course"], expected)
                self.assertEqual(restored["original_targets"], count)

    def test_wrong_body_key_and_feedback_mismatch_are_rejected(self):
        for key in moving.JAB["key"]:
            course = layout()
            course["precision"]["selections"][0]["key"][key] += 1
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                moving.verify_course(course, any_hit=False, feedback=True)
        for flag in ("random", "any", "flash", "counters"):
            course = layout()
            opts = course["precision"]["options"]
            opts[flag] = not opts.get(flag, False)
            with self.subTest(flag=flag), self.assertRaises(RuntimeError):
                moving.verify_course(course, any_hit=False, feedback=True)


class MovingCompletion(unittest.TestCase):
    def test_waits_for_attempt_timer_on_completed_state(self):
        ctx = Mock(on="offline")
        ctx.runner.parity_boots = {}
        done = {"game": "btt", "phase": "done", "score": "2", "target.count": "2"}
        samples = [done, {**done, "score": "1", "attempt.frames": "64"},
                   {**done, "attempt.frames": "65"}]
        with (patch.object(moving, "arm"), patch.object(moving, "timed_strike"),
              patch.object(moving.choice, "take", return_value=nullcontext(Mock())),
              patch.object(moving.choice, "option"), patch.object(moving.common, "stop"),
              patch.object(moving.course_io, "events"), patch.object(moving.terrain, "event"),
              patch.object(moving.editor.routes, "BridgePickerIO") as io):
            read = io.return_value.read
            read.side_effect = [Mock(block={"schema": "tr.practice/1", "boot": "same",
                                            "rev": rev, "values": values})
                                for rev, values in enumerate(samples, 1)]
            receipt = moving.ordinary(ctx)
        self.assertEqual(receipt["done"], samples[-1])
        self.assertEqual(read.call_count, 3)


if __name__ == "__main__":
    unittest.main()
