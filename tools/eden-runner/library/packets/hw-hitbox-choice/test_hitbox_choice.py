"""Negative controls for the Thunder fixture's saved keys, geometry and origin."""
import copy
import sys
import unittest
from itertools import count, repeat
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
RUNNER = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent/"tr-smoke"), str(RUNNER)]
import fake_clock
import hw_hitbox_choice as choice
from harness import UnconfirmedBridgeState


def bolt(number, line):
    return {"number": number, "key": {
        "kind": -79, "motion": 31313691604, "slot": 0,
        "part": 0, "ordinal": 1, "line": line,
    }}


class ThunderControls(unittest.TestCase):
    def test_inherited_draft_selections_refuse_before_record_or_clear(self):
        from contextlib import nullcontext
        ctx = Mock()
        inherited = [bolt(8, choice.EARLY)]
        def capture(_ctx, data):
            data["original_course"] = {"layout": {"precision": {"selections": inherited}}}
        with (patch.object(choice, "take", return_value=nullcontext(Mock())),
              patch.object(choice, "original", side_effect=capture),
              patch.object(choice, "record", side_effect=AssertionError("recorded over inherited draft")) as record):
            with self.assertRaisesRegex(RuntimeError, "inherited"):
                choice.jab(ctx)
        record.assert_not_called()
        ctx.press.assert_not_called()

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


class NativeChoiceReads(unittest.TestCase):
    def setUp(self):
        self.clock = fake_clock.install(self, choice, choice.editor)
        self.ctx = Mock(on="offline")
        self.ctx.runner.parity_boots = {}

    def provider_reads(self, provider, rows):
        snapshots = iter(rows)
        revisions = count(1)

        def read(name, cap):
            self.assertEqual(name, provider)
            self.assertGreater(cap, 0)
            self.clock.spend(min(.1, cap))
            return Mock(block={"schema": provider + "/1", "boot": "same",
                               "rev": next(revisions), "filtered": False,
                               "values": next(snapshots)})

        io = patch.object(choice.routes, "BridgePickerIO")
        instance = io.start().return_value
        self.addCleanup(io.stop)
        instance.read.side_effect = read
        return instance.read

    def test_empty_field_and_then_silence_classifies_the_missing_option(self):
        row = {"open": "1", "row_id": "btt_projectiles", "list.value": ""}
        read = self.provider_reads("tr.menu", [row])
        first = read.side_effect

        def silent(provider, cap):
            if read.call_count == 1:
                return first(provider, cap)
            self.clock.spend(cap)
            raise RuntimeError("no fenced bridge reply for state tr.menu")

        read.side_effect = silent
        with self.assertRaises(choice.editor.harness.UnconfirmedBridgeState) as caught:
            choice.editor.state(self.ctx, "tr.menu", {"open": 1}, fields=("list.value",))
        self.assertEqual(caught.exception.field, "tr.menu.list.value")
        self.assertEqual(read.call_count, 2)

    def test_shared_helpers_wait_before_deciding_whether_to_send_input(self):
        placing = {**choice.editor.PLACEMENT, "score": "0", "target.count": "0"}
        self.provider_reads("tr.practice", [{}, {"game": "btt"}, placing, placing])
        with patch.object(choice.common, "choose") as choose:
            self.assertEqual(choice.common.place_editor(self.ctx), placing)
        choose.assert_not_called()

        self.provider_reads("tr.practice", [{}, {"game": "btt"}, {"game": "none", "phase": "idle"}])
        with patch.object(choice.common.menu, "action") as focus, \
                patch.object(choice.common, "menu_state"), patch.object(choice.routes, "play") as play, \
                patch.object(choice.routes, "tr_close"):
            choice.common.stop(self.ctx)
        focus.assert_called_once_with(self.ctx, "start.2")
        play.assert_called_once_with(self.ctx, "tap-a1")

    def test_option_waits_for_value_before_and_after_one_input(self):
        key = "btt_projectiles"
        row = {"open": "1", "row_id": key}
        read = self.provider_reads("tr.menu", [
            row, {**row, "list.value": "< Off >"},
            {**row, "row_id": "wrong-row", "list.value": "< On >"},
            row, {**row, "list.value": "< On >"},
        ])
        with patch.object(choice.menu_steps, "action"), patch.object(choice.routes, "tr_close"):
            self.assertEqual(choice.option(self.ctx, key, "On"), "Off")
        self.ctx.press.assert_called_once_with("right", 65)
        self.assertEqual(read.call_count, 5)

    def test_option_missing_result_field_times_out_without_repeating_input(self):
        key = "btt_projectiles"
        row = {"open": "1", "row_id": key}

        def rows():
            yield {**row, "list.value": "Off"}
            yield from repeat(row)

        self.provider_reads("tr.menu", rows())
        with patch.object(choice.menu_steps, "action"), patch.object(choice.routes, "tr_close"):
            with self.assertRaisesRegex(UnconfirmedBridgeState, "missing.*list.value"):
                choice.option(self.ctx, key, "On")
        self.ctx.press.assert_called_once_with("right", 65)

    def test_wrong_thunder_waits_for_its_qualified_live_attempt_frames(self):
        live = {"game": "btt", "phase": "live", "score": "0", "target.count": "1"}
        read = self.provider_reads("tr.practice", [
            live, {**live, "attempt.frames": "5"},
            {**live, "score": "1", "attempt.frames": "100"},
            {**live, "attempt.frames": "65"}, {**live, "attempt.frames": "66"},
        ])
        self.assertEqual(choice.observe_wrong_cast(self.ctx), {**live, "attempt.frames": "66"})
        self.assertEqual(read.call_count, 5)

    def test_wrong_thunder_preserves_failure_if_live_attempt_does_not_advance(self):
        live = {"game": "btt", "phase": "live", "score": "0", "target.count": "1", "attempt.frames": "65"}
        self.provider_reads("tr.practice", repeat(live))
        start = self.clock.monotonic()
        with self.assertRaisesRegex(RuntimeError, "did not cover the complete cast"):
            choice.observe_wrong_cast(self.ctx)
        self.assertAlmostEqual(self.clock.monotonic() - start, 8.1)


if __name__ == "__main__":
    unittest.main()
