"""Negative controls for the Thunder fixture's saved keys, geometry and origin."""
import copy
import json
import sys
import unittest
from contextlib import nullcontext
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
    save_settings = json.dumps({"menu": {"save_state_save": choice.SAVE_LAYOUT}}).encode()
    battlefield = {"stage": 0, "scene": {"class": "training"}}

    def test_inherited_draft_selections_refuse_before_record_or_clear(self):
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

    def test_save_does_not_press_the_generic_chord_after_placement_boot_changes(self):
        ctx = Mock()
        before = {"boot": "before", "values": {"target.count": "1"}}
        with (patch.object(choice.editor, "placement", side_effect=[before, {**before, "boot": "after"}]) as placed,
              patch.object(choice.editor, "state", return_value={"boot": "before"}),
              patch.object(choice.routes, "_fetch_settings", return_value=self.save_settings),
              patch.object(choice.routes, "native_state", return_value=self.battlefield),
              patch.object(choice.course_io, "prepare_save", return_value="layouts/scratch.json") as reserve,
              patch.object(choice.course_io, "collected") as collect,
              patch.object(choice.routes, "play") as play):
            with self.assertRaisesRegex(RuntimeError, "placement boot changed"):
                choice.save_placement(ctx, "scratch")
        reserve.assert_called_once_with(ctx)
        self.assertEqual(placed.call_args.args, (ctx, 1))
        play.assert_not_called()
        collect.assert_not_called()

    def test_save_refuses_changed_chord_before_input(self):
        ctx = Mock()
        before = {"boot": "boot", "values": {"target.count": "1"}}
        settings = json.dumps({"menu": {"save_state_save": choice.RECORD}}).encode()
        with (patch.object(choice.editor, "placement", return_value=before),
              patch.object(choice.course_io, "prepare_save"),
              patch.object(choice.routes, "_fetch_settings", return_value=settings),
              patch.object(choice.routes, "play") as play):
            with self.assertRaisesRegex(RuntimeError, "Layout Save chord"):
                choice.save_placement(ctx, "scratch")
        play.assert_not_called()

    def test_save_refuses_a_different_stage_before_input(self):
        ctx = Mock()
        before = {"boot": "boot", "values": {"target.count": "1"}}
        with (patch.object(choice.editor, "placement", return_value=before),
              patch.object(choice.editor, "state", return_value=before),
              patch.object(choice.course_io, "prepare_save"),
              patch.object(choice.routes, "_fetch_settings", return_value=self.save_settings),
              patch.object(choice.routes, "native_state", return_value={**self.battlefield, "stage": 2}),
              patch.object(choice.routes, "play") as play):
            with self.assertRaisesRegex(RuntimeError, "reserved Battlefield stage"):
                choice.save_placement(ctx, "scratch")
        play.assert_not_called()

    def test_save_reserves_then_rechecks_native_owner_before_one_chord(self):
        ctx = Mock()
        before = {"boot": "boot", "values": {"target.count": "1"}}
        path = "layouts/scratch.json"
        saved = {"layout": {"targets": [[0, 0]]}}
        calls = []
        with (patch.object(choice.editor, "placement", side_effect=lambda *_: calls.append("placement") or before),
              patch.object(choice.editor, "state", side_effect=lambda *_: calls.append("closed menu") or before),
              patch.object(choice.course_io, "prepare_save", side_effect=lambda *_: calls.append("reserve") or path),
              patch.object(choice.routes, "_fetch_settings", return_value=self.save_settings),
              patch.object(choice.routes, "native_state", return_value=self.battlefield),
              patch.object(choice.course_io, "collected", return_value=saved) as collect,
              patch.object(choice.routes, "play", side_effect=lambda *_: calls.append("save")) as play):
            self.assertEqual(choice.save_placement(ctx, "scratch"), saved)
        self.assertEqual(calls, ["placement", "reserve", "closed menu", "placement", "save"])
        play.assert_called_once_with(ctx, "tr-save")
        collect.assert_called_once_with(ctx, path, "scratch")

    def test_thunder_refuses_changed_cleared_handoff_before_record_or_option(self):
        ctx = Mock()
        original = {"targets": [[0, 0]]}
        different = {"targets": [[2, 1]]}
        moved = {**original, "paths": [{"slot": 0, "via": [[2, 0]]}]}
        selected = {**original, "precision": {"selections": [bolt(8, choice.EARLY)]}}
        for draft in (different, moved, selected):
            with (
                self.subTest(draft=draft),
                patch.object(choice.common, "read_prior", return_value={"loaded": original}),
                patch.object(choice, "take", return_value=nullcontext(Mock())),
                patch.object(choice.common, "place_editor"),
                patch.object(choice, "save_placement", return_value={"layout": draft}),
                patch.object(choice, "record") as record,
                patch.object(choice, "option") as option,
            ):
                with self.assertRaisesRegex(RuntimeError, "requires the cleared draft"):
                    choice.thunder_record(ctx)
                record.assert_not_called()
                option.assert_not_called()

    def test_clear_refuses_a_replaced_same_count_draft_before_b(self):
        ctx = Mock()
        inherited = {"targets": [[1.5, 1.5]]}
        with (patch.object(choice.common, "place_editor"),
              patch.object(choice.editor, "placement", return_value={"boot": "boot"}),
              patch.object(choice, "save_placement", return_value={"layout": inherited}),
              patch.object(choice.editor, "steer") as steer):
            with self.assertRaisesRegex(RuntimeError, "geometry changed before clear"):
                choice.clear_course(ctx, {"targets": [[1, 1]]})
        steer.assert_not_called()
        ctx.press.assert_not_called()

    def test_clear_requalifies_course_and_cursor_after_steering_before_each_b(self):
        anchor, neighbor = [1, 76], [32, -8]
        path = {"slot": 0, "via": [[200, 760]]}
        for variant in ("owned", "foreign-target", "moved-cursor", "wrong-boot"):
            with self.subTest(variant=variant):
                ctx = Mock()
                targets = [anchor, neighbor]
                cursor, saved, removed = [], [], []
                layout = {"targets": targets.copy(), "paths": [path]}

                def snapshot(_ctx, label, *, boot=None):
                    saved.append((label, boot, targets.copy()))
                    return {"layout": {"targets": targets.copy(), "paths": [path]}}

                def placement(_ctx, count, *, fields=()):
                    self.assertEqual(count, len(targets))
                    boot = "other" if fields and variant == "wrong-boot" else "boot"
                    return {"boot": boot, "values": dict(zip(fields, map(str, cursor)))}

                def steer(_ctx, target):
                    cursor[:] = target
                    focused = cursor.copy()
                    if variant == "foreign-target":
                        targets[-1] = [12, 24]
                    if variant == "moved-cursor":
                        cursor[:] = anchor
                    return {"xy": focused}

                def press(button, hold):
                    self.assertEqual((button, hold), ("b", 88))
                    slot = targets.index(cursor) if cursor in targets else -1
                    removed.append(targets.pop(slot))

                ctx.press.side_effect = press
                with (patch.object(choice.common, "place_editor"),
                      patch.object(choice.editor, "placement", side_effect=placement),
                      patch.object(choice.editor, "steer", side_effect=steer) as move,
                      patch.object(choice.editor, "state", return_value={"boot": "boot"}),
                      patch.object(choice, "save_placement", side_effect=snapshot)):
                    if variant == "owned":
                        choice.clear_course(ctx, layout)
                        self.assertEqual(ctx.press.call_count, 2)
                        self.assertEqual(targets, [])
                        self.assertEqual(removed, [neighbor, anchor])
                        self.assertEqual([points for _, _, points in saved],
                                         [[anchor, neighbor], [anchor, neighbor], [anchor], [anchor]])
                        self.assertTrue(all(boot == "boot" for _, boot, _ in saved))
                    else:
                        with self.assertRaisesRegex(RuntimeError, "geometry changed after steering|cursor no longer|boot changed") as stopped:
                            choice.clear_course(ctx, layout)
                        ctx.press.assert_not_called()
                        self.assertEqual(move.call_count, 1)
                        self.assertIn("stopped checkout", stopped.exception.__notes__[0])
                        self.assertEqual(len(targets), 2)

    def test_jab_does_not_rollback_a_temporary_anchor_without_current_native_geometry(self):
        anchor, foreign = (1, 76), (32, -8)
        for variant in ("foreign-tail", "unconfirmed-owned-anchor", "foreign-save",
                        "inherited-selections", "qualified"):
            with self.subTest(variant=variant):
                ctx = Mock()
                raw = json.dumps({"menu": {"input_record": choice.RECORD}}).encode()
                targets = []
                save_error = RuntimeError("layout reply lost")
                reached_record = RuntimeError("reached qualified Jab recording")

                def placement(_ctx, count=None):
                    if count is not None:
                        self.assertEqual(len(targets), count)
                    return {"boot": "boot", "values": {"target.count": str(len(targets))}}

                def place(_ctx, point, count):
                    self.assertEqual(point, anchor)
                    targets.append(point)
                    return {"cursor": {"xy": list(point)}, "placement": placement(ctx, count)}

                def snapshot(_ctx, _label, **kwargs):
                    self.assertEqual(targets, [anchor])
                    if variant in {"foreign-tail", "foreign-save"}:
                        targets[:] = [foreign]
                    if variant in {"foreign-tail", "unconfirmed-owned-anchor"}:
                        raise save_error
                    return {"layout": {"targets": [list(point) for point in targets], "precision": {
                        "selections": [bolt(8, choice.EARLY)] if variant == "inherited-selections" else [],
                    }}}

                def press(button, hold):
                    if button == "b":
                        targets.pop()

                ctx.press.side_effect = press
                with (patch.object(choice, "take", return_value=nullcontext(Mock())),
                      patch.object(choice.routes, "_fetch_settings", return_value=raw),
                      patch.object(choice, "player", return_value={"x": 1, "y": 2}),
                      patch.object(choice.common, "place_editor"),
                      patch.object(choice.common, "stop") as stop,
                      patch.object(choice.editor, "placement", side_effect=placement),
                      patch.object(choice.editor, "place", side_effect=place),
                      patch.object(choice.editor, "steer") as steer,
                      patch.object(choice, "save_placement", side_effect=snapshot) as save,
                      patch.object(choice, "record", side_effect=reached_record) as record):
                    with self.assertRaises(RuntimeError) as stopped:
                        choice.jab(ctx)
                steer.assert_not_called()
                ctx.press.assert_not_called()
                self.assertEqual(save.call_count, 1)
                if variant == "qualified":
                    self.assertIs(stopped.exception, reached_record)
                    record.assert_called_once()
                    stop.assert_called_once_with(ctx)
                else:
                    if variant == "inherited-selections":
                        self.assertRegex(str(stopped.exception), "inherited selections")
                    elif variant == "foreign-save":
                        self.assertRegex(str(stopped.exception), "did not confirm this run's temporary anchor")
                    else:
                        self.assertIs(stopped.exception, save_error)
                    self.assertIn("stopped checkout", stopped.exception.__notes__[0])
                    record.assert_not_called()
                    stop.assert_not_called()
                self.assertEqual(targets, [foreign if variant in {"foreign-tail", "foreign-save"} else anchor])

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
        originals = {}
        with patch.object(choice.menu_steps, "action"), patch.object(choice.routes, "tr_close"):
            with self.assertRaisesRegex(UnconfirmedBridgeState, "missing.*list.value"):
                choice.option(self.ctx, key, "On", originals=originals)
        self.ctx.press.assert_called_once_with("right", 65)
        self.assertEqual(originals, {key: "Off"})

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
