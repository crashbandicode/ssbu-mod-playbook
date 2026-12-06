"""Solo follow-up order, room-bound handbacks and stock rollback."""
from contextlib import nullcontext
import importlib.util
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock, call, patch

PACKETS = Path(__file__).resolve().parent / "library" / "packets"
BTT = PACKETS / "hw-btt"
sys.path[:0] = [str(PACKETS / "tr-smoke"), str(BTT)]

import room_controls
import room_panel
import smoke_room

spec = importlib.util.spec_from_file_location("hw_btt_materialize", BTT / "materialize.py")
packet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packet)


class SoloRoomFinal(unittest.TestCase):
    def test_exhaustive_pointer_scores_every_origin_with_shared_ink_mismatch(self):
        from PIL import Image

        plane = Image.frombytes("L", (5, 4), bytes((
            0, 1, 0, 1, 1,
            1, 0, 1, 1, 1,
            1, 1, 0, 1, 1,
            0, 0, 0, 1, 1,
        )))
        reference = {"box": [0, 0, 2, 2], "rows": ["3", "3"]}
        packed = room_panel.packed_region(plane, reference, reference)
        observed = list(room_panel.matching_origins([packed], plane.size, reference["box"]))
        expected = []
        for y in range(3):
            for x in range(4):
                sample = plane.crop((x, y, x + 2, y + 2)).tobytes()
                mismatch = room_panel.routes.ink_mismatch([1, 1, 1, 1], sample)
                if mismatch <= room_panel.LIMIT:
                    expected.append((x, y, mismatch))
        self.assertIn((3, 2, 0.), expected)
        self.assertEqual(observed, expected)

    def test_live_nameplate_counts_use_canonical_crop_midpoint_and_contrast(self):
        from PIL import Image

        box = (1, 1, 4, 3)
        reference = (1, 1, 0, 0, 1, 0)
        reference_ink = tuple(i for i, dark in enumerate(reference) if dark)
        for lo, hi in ((210, 210), (201, 240), (200, 240), (90, 160), (186, 255)):
            with self.subTest(lo=lo, hi=hi):
                frame = Image.new("L", (5, 4), 255)
                crop = Image.frombytes("L", (3, 2), bytes((
                    lo, lo, hi, hi, (lo + hi) // 2, hi,
                )))
                frame.paste(crop, box[:2])
                canonical = room_panel.routes._ink(frame.crop(box))
                actual = room_panel.plate_ink_counts(frame, box, reference_ink)
                if hi - lo < 40:
                    self.assertIsNone(canonical)
                    self.assertIsNone(actual)
                else:
                    dark = [not bit for bit in canonical]
                    self.assertEqual(actual, (sum(dark), sum(a and b for a, b in zip(reference, dark))))
                    self.assertEqual(actual, (3, 3))

    def test_panel_refuses_two_pointer_objects_and_accepts_overlapping_origins_as_one(self):
        from PIL import Image

        reference = room_panel.GLYPHS["player_arrow"]
        ref_x, ref_y, _, _ = reference["box"]
        frame = Image.new("RGB", (425, 80), "white")
        distances = {"leave": 1.0, "move_list": 1.0, "waiting_banner": 0.0}

        def place(region, origin_x, origin_y, rgb):
            offset_x, offset_y, _, _ = region["box"]
            for y, row in enumerate(room_panel.glyph_rows(region)):
                for x, ink in enumerate(row):
                    if ink:
                        frame.putpixel((origin_x + offset_x - ref_x + x,
                                        origin_y + offset_y - ref_y + y), rgb)

        def observe():
            with (patch.object(room_panel, "picture", return_value=frame),
                  patch.object(room_panel, "fixed_distances", return_value=distances),
                  patch.object(room_controls.common, "still", return_value="frame.png")):
                return room_panel.panel_state(Mock(), "panel-test")

        self.assertEqual(observe()["visibility"], "unknown")
        low = 186
        place(reference["plate"], 2, 4, (low, low, low))
        self.assertEqual(observe()["visibility"], "unknown")
        place(reference["arrow"], 2, 4, (255, 0, 0))
        one = observe()
        self.assertEqual(one["visibility"], "closed")
        self.assertEqual(len(one["player_arrow_objects"]), 1)
        self.assertGreater(one["player_arrow"]["qualified_origins"], 1)

        # Include the rightmost and lowest origin in the exhaustive search.
        _, _, ref_right, ref_bottom = reference["box"]
        far_x = frame.width - (ref_right - ref_x)
        far_y = frame.height - (ref_bottom - ref_y)
        place(reference["plate"], far_x, far_y, (low, low, low))
        place(reference["arrow"], far_x, far_y, (255, 0, 0))
        two = observe()
        self.assertEqual(two["visibility"], "unknown")
        self.assertNotIn("player_arrow", two)
        self.assertEqual([item["box"][:2] for item in two["player_arrow_objects"]],
                         [[2, 4], [far_x, far_y]])

    def test_actual_panel_run_rolls_back_stock_after_closed_exchange_failure(self):
        ctx, owner = Mock(), {"boot": "owned"}
        ctx.stick.side_effect = RuntimeError("exchange interrupted")
        initial = {"input_display_strip": [1, 0], "frame_advantage": [0, 1]}
        panel = {"open": False, "focus": "partners", "count": "one", "behavior": "stop"}

        def tap(_ctx, button):
            if button == "plus":
                panel["open"] = not panel["open"]
            elif button == "b":
                panel["open"] = False
            elif button == "down":
                panel["focus"] = "behavior"
            elif button == "up":
                panel["focus"] = "partners"
            elif panel["focus"] == "partners":
                panel["count"] = "two" if button == "right" else "one"
            else:
                panel["behavior"] = "stop" if button == "right" else "attack"

        def witness(_ctx, _label, *, visibility=None, expected=None):
            found = "open" if panel["open"] else "closed"
            if visibility is not None:
                self.assertEqual(found, visibility)
            if expected is not None:
                self.assertEqual(room_panel.stock_values(panel), expected)
            return {**panel, "visibility": found}

        live = {"positions": {0: {"x": 0, "y": 0, "dmg": 0}, 4: {"x": 10, "y": 0, "dmg": 0}}}
        with (patch.object(room_controls, "idle", return_value={"identity": owner}),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting"),
              patch.object(room_controls.common, "take", return_value=nullcontext(Mock())),
              patch.object(room_controls.common, "save"),
              patch.object(room_panel, "tap", side_effect=tap),
              patch.object(room_panel, "pair", return_value=live),
              patch.object(room_panel, "verified_panel", side_effect=witness),
              patch.object(room_panel, "reset_pair", create=True),
              patch.object(room_panel.routes, "_current_settings", return_value={"menu": initial})):
            with self.assertRaisesRegex(RuntimeError, "exchange interrupted"):
                room_panel.run(ctx)
        self.assertEqual(panel, {"open": False, "focus": "partners", "count": "one", "behavior": "stop"})

    def test_panel_reopens_and_restores_the_values_after_failed_exchange(self):
        owner = {"boot": "boot"}
        ctx = Mock()
        data = {"baseline": {}, "original_stock": dict(zip(room_panel.STOCK_FIELDS, room_panel.BASELINE))}
        initial = {"input_display_strip": [1, 0], "frame_advantage": [0, 1]}
        states = [
            {"focus": "behavior", "count": "two", "behavior": "attack"},
            {"focus": "behavior", "count": "two", "behavior": "stop"},
            {"focus": "partners", "count": "two", "behavior": "stop"},
            {"focus": "partners", "count": "one", "behavior": "stop"},
        ]
        states = [{**state, "visibility": "open"} for state in states]
        with (patch.object(room_panel, "verified_panel", return_value={"visibility": "closed"}),
              patch.object(room_panel, "verified_stock", side_effect=states + states[-1:]),
              patch.object(room_panel, "tap") as tap,
              patch.object(room_panel, "close_stock"),
              patch.object(room_panel, "reset_pair", return_value={"restored": True}),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting") as setting,
              patch.object(room_controls, "idle", return_value={"identity": owner}),
              patch.object(room_panel.routes, "_current_settings", return_value={"menu": initial})):
            room_panel.restore(ctx, owner, data, initial, list(initial), panel_attempted=True,
                               stock_changed=True, moved=True)
        self.assertEqual([entry.args[1] for entry in tap.call_args_list], ["plus", "right", "up", "left"])
        self.assertEqual(data["rollback_stock"]["baseline"], states[-1])
        self.assertEqual(data["restored_idle"]["identity"], owner)
        self.assertEqual(setting.call_args_list,
                         [call(ctx, field, original, owner) for field, original in initial.items()])

    def test_reset_error_keeps_verified_display_rollback_independent(self):
        ctx, owner, data = Mock(), {"boot": "boot"}, {"baseline": {}}
        initial = {"input_display_strip": [1, 0], "frame_advantage": [0, 1]}
        with (patch.object(room_panel, "reset_pair", side_effect=RuntimeError("positions drifted")),
              patch.object(room_panel, "verified_panel", return_value={"visibility": "closed"}),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting",
                           side_effect=[RuntimeError("strip"), "restored"]) as setting,
              patch.object(room_controls, "idle") as idle,
              patch.object(room_panel.routes, "_current_settings", return_value={"menu": initial})):
            with self.assertRaisesRegex(RuntimeError, "positions drifted.*strip"):
                room_panel.restore(ctx, owner, data, initial, list(initial), panel_attempted=True,
                                   stock_changed=False, moved=True)
        self.assertEqual(list(data["restored_display"]), ["frame_advantage"])
        self.assertEqual(setting.call_count, 2)
        idle.assert_not_called()

    def test_uncertain_stock_overlay_refuses_independent_menu_input(self):
        ctx, owner = Mock(), {"boot": "boot"}
        with (patch.object(room_panel, "verified_panel", side_effect=RuntimeError("still open")),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting") as setting):
            with self.assertRaisesRegex(RuntimeError, "still open"):
                room_panel.restore(ctx, owner, {}, {}, ["frame_advantage"], panel_attempted=True,
                                   stock_changed=False, moved=False)
        setting.assert_not_called()

    def test_inherited_automatic_attack_is_set_explicitly_and_restored(self):
        self._assert_inherited_panel_handback(lose_first_ack=False)

    def test_partially_applied_fixture_reacquires_and_restores_the_original(self):
        self._assert_inherited_panel_handback(lose_first_ack=True)

    def test_closed_overlay_after_lost_close_ack_is_reopened_and_restored(self):
        self._assert_inherited_panel_handback(lose_first_ack=False, lose_close_ack=True)

    def test_lost_plus_ack_reobserves_actual_overlay_without_replaying_plus(self):
        for applied in (False, True):
            with self.subTest(applied=applied):
                self._assert_inherited_panel_handback(lose_first_ack=False, lost_plus_applied=applied)

    def _assert_inherited_panel_handback(self, *, lose_first_ack, lose_close_ack=False, lost_plus_applied=None):
        ctx, owner = Mock(), {"boot": "owned"}
        ctx.stick.side_effect = RuntimeError("exchange interrupted")
        initial = {"input_display_strip": [1, 0], "frame_advantage": [0, 1]}
        display = initial.copy()
        original = {"focus": "partners", "count": "automatic", "behavior": "attack"}
        panel = original.copy()
        opened = False
        buttons = []
        confirmed = []
        records = {}

        def tap(_ctx, button):
            nonlocal opened
            buttons.append(button)
            if button == "plus":
                if len(buttons) == 1 and lost_plus_applied is not None:
                    opened = lost_plus_applied
                    raise RuntimeError("open acknowledgment lost")
                opened = True
            elif button == "b":
                opened = False
                if lose_close_ack and buttons.count("b") == 1:
                    raise RuntimeError("close acknowledgment lost")
            elif button in {"up", "down"}:
                panel["focus"] = "partners" if button == "up" else "behavior"
            elif panel["focus"] == "partners":
                counts = ("automatic", "one", "two")
                panel["count"] = counts[counts.index(panel["count"]) + (1 if button == "right" else -1)]
            else:
                panel["behavior"] = "stop" if button == "right" else "attack"

        def witness(_ctx, label, *, visibility=None, expected=None):
            mode = "open" if opened else "closed"
            state = {**panel, "visibility": mode} if opened else {"visibility": mode}
            if label == "panel-fixture-explicit-count" and lose_first_ack:
                raise RuntimeError("first fixture acknowledgment lost")
            if visibility is not None:
                self.assertEqual(mode, visibility)
            if expected is not None:
                self.assertEqual(room_panel.stock_values(state), expected)
            confirmed.append((label, state))
            return state

        def setting(_ctx, name, value, _owner):
            self.assertFalse(opened)
            display[name] = value
            return value

        live = {"positions": {0: {"x": 0, "y": 0, "dmg": 0}, 4: {"x": 10, "y": 0, "dmg": 0}}}
        with (patch.object(room_controls, "idle", return_value={"identity": owner}),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting", side_effect=setting) as settings,
              patch.object(room_controls.common, "take", return_value=nullcontext(Mock())),
              patch.object(room_controls.common, "save", side_effect=lambda _ctx, row, data: records.update({row: data})),
              patch.object(room_panel, "tap", side_effect=tap),
              patch.object(room_panel, "pair", return_value=live),
              patch.object(room_panel, "verified_panel", side_effect=witness),
              patch.object(room_panel, "reset_pair"),
              patch.object(room_panel.routes, "_current_settings", side_effect=lambda *_: {"menu": display.copy()})):
            failure = "exchange interrupted"
            if lose_first_ack:
                failure = "first fixture acknowledgment lost"
            if lose_close_ack:
                failure = "close acknowledgment lost"
            if lost_plus_applied is not None:
                failure = "open acknowledgment lost"
            with self.assertRaisesRegex(RuntimeError, failure):
                room_panel.run(ctx, qualified_chain=True)

        self.assertEqual(panel, original)
        self.assertEqual(display, initial)
        self.assertFalse(opened)
        ctx.runner.stop_input.assert_not_called()
        verified = dict(confirmed)
        receipt = records["solo-room-panel"]
        self.assertEqual(receipt["restored_idle"], {"identity": owner})
        self.assertEqual(receipt["effect_error"], failure)
        if lost_plus_applied is not None:
            self.assertEqual(buttons, ["plus", "b"] if lost_plus_applied else ["plus"])
            self.assertEqual(receipt["rollback_overlay"]["visibility"], "open" if lost_plus_applied else "closed")
            settings.assert_not_called()
            return
        self.assertEqual(verified["panel-inherited-values"], {**original, "visibility": "open"})
        self.assertEqual(verified["native-restore-stock-confirmed"], {**original, "visibility": "open"})
        if lose_close_ack:
            self.assertEqual(buttons.count("plus"), 2)
            self.assertEqual(buttons.count("b"), 2)
            self.assertEqual(receipt["rollback_overlay"]["visibility"], "closed")
            self.assertNotIn("restoration_error", receipt)
            settings.assert_not_called()
            return
        if lose_first_ack:
            # The first Right reached native stock. Recovery must freshly read
            # One before sending a single Left, rather than replaying the Right.
            self.assertEqual(buttons, ["plus", "right", "left", "b"])
            self.assertEqual(receipt["rollback_stock"]["before"]["count"], "one")
            settings.assert_not_called()
        else:
            baseline = dict(zip(room_panel.STOCK_FIELDS, room_panel.BASELINE), visibility="open")
            self.assertEqual(verified["panel-fixture-confirmed"], baseline)
            self.assertEqual(verified["panel-native-one-and-stop"], baseline)
            self.assertEqual(settings.call_count, 4)

    def test_stock_picture_observes_through_slide_without_dispatch(self):
        ctx = Mock()
        shown = {"visibility": "open", "focus": "partners", "count": "automatic", "behavior": "attack"}
        loop = room_panel.routes.closed_loop
        real_loop = loop.run

        def fast_observation(*args, **kwargs):
            return real_loop(*args, **kwargs, clock=lambda: 0, sleep=lambda _: None)

        with (patch.object(room_panel, "panel_state", side_effect=[
                  {"visibility": "unknown"}, shown]) as sample,
              patch.object(loop, "run", side_effect=fast_observation) as observe):
            self.assertEqual(room_panel.verified_stock(ctx, "retained"), shown)
        self.assertEqual(sample.call_args_list, [call(ctx, "retained")] * 2)
        self.assertEqual(observe.call_args.kwargs, {})
        ctx.press.assert_not_called()

    def test_chain_stops_when_handback_receipt_names_a_different_room(self):
        ctx, owner = Mock(), {"boot": "run", "ldn.net.key": "current"}
        old = {**owner, "ldn.net.key": "old"}
        with (patch.object(smoke_room, "entered_identity", return_value=owner),
              patch.object(smoke_room.common, "read_prior", side_effect=[
                  {"restored_idle": {"identity": old}},
                  {"restored_motion": {"after": {"identity": old}}},
              ]),
              patch.object(smoke_room, "practice_ready") as ready):
            for gate in (smoke_room.after_panel, smoke_room.after_motion):
                with self.assertRaisesRegex(RuntimeError, "No completed"):
                    gate(ctx)
        ready.assert_not_called()

    def test_ambiguous_open_panel_cannot_be_closed_or_send_display_input(self):
        ctx, owner = Mock(), {"boot": "owned"}
        with (patch.object(room_panel, "verified_panel", side_effect=RuntimeError("not proved closed: partial picture")),
              patch.object(room_panel, "tap") as tap,
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting") as setting):
            with self.assertRaisesRegex(RuntimeError, "not proved closed.*partial picture"):
                room_panel.restore(ctx, owner, {}, {}, ["frame_advantage"], panel_attempted=True,
                                   stock_changed=False, moved=False)
        tap.assert_not_called()
        setting.assert_not_called()

    def test_room_reentry_needs_both_native_identity_fields_to_change_on_same_boot(self):
        first = {"boot": "0xab", "ldn.net.key": "first", "ldn.net.session": "old"}
        for changes in ({"ldn.net.key": "second"}, {"ldn.net.session": "new"},
                        {"boot": "0xcd", "ldn.net.key": "second", "ldn.net.session": "new"}, {}):
            with self.subTest(changes=changes), self.assertRaisesRegex(RuntimeError, "new native network key and session"):
                smoke_room.require_new_room(first, {**first, **changes})
        smoke_room.require_new_room(first, {**first, "ldn.net.key": "second", "ldn.net.session": "new"})

    def test_reentered_panel_requires_the_second_room_before_mutation(self):
        ctx, second = Mock(), {"boot": "run", "ldn.net.key": "second"}
        with (patch.object(smoke_room, "entered_identity", return_value=second) as entry,
              patch.object(room_controls, "idle", side_effect=RuntimeError("foreign room")) as idle,
              patch.object(room_panel, "tap") as tap):
            with self.assertRaisesRegex(RuntimeError, "foreign room"):
                room_panel.run(ctx, qualified_chain=True, reenter=True)
        entry.assert_called_once_with(ctx, "solo-room-items-entry")
        idle.assert_called_once_with(ctx, second)
        tap.assert_not_called()

    def test_items_handoff_requires_completed_panel_restore_of_the_second_room(self):
        ctx = Mock()
        initial = {"boot": "run", "ldn.net.key": "first"}
        second = {"boot": "run", "ldn.net.key": "second"}
        with (patch.object(smoke_room, "entered_identity", return_value=second) as entry,
              patch.object(smoke_room.common, "read_prior", side_effect=[
                  {"restored_idle": {"identity": initial}},
                  {},
                  {"restored_idle": {"identity": second}},
              ]),
              patch.object(smoke_room, "practice_ready", return_value={"identity": second}) as ready):
            with self.assertRaisesRegex(RuntimeError, "No completed"):
                smoke_room.after_panel(ctx, reenter=True)
            with self.assertRaisesRegex(RuntimeError, "No completed"):
                smoke_room.after_panel(ctx, reenter=True)
            self.assertEqual(smoke_room.after_panel(ctx, reenter=True), {"identity": second})
        self.assertEqual(entry.call_args_list, [call(ctx, "solo-room-items-entry")] * 3)
        ready.assert_called_once_with(ctx, second)

    def test_return_first_packet_uses_independent_leave_and_gates_items_on_panel_handback(self):
        row_ids = ("training", "solo-room-entry", "solo-room-panel", "solo-room-motion",
                   "solo-room-return", "solo-room-items")
        original = {"start": "title", "rows": [{"id": name, "end": name + "-done", "steps": [{"args": {}}]}
                                               for name in row_ids]}
        rows = packet.solo_panel_fixture_project(original, "offline")["rows"]
        self.assertEqual([row["id"] for row in rows], [
            "training", "solo-room-entry", "solo-room-leave", "solo-room-return",
            "solo-room-items-entry", "solo-room-panel", "solo-room-items",
        ])
        for previous, following in zip(rows, rows[1:]):
            self.assertEqual(previous["end"], following["start"])
        self.assertEqual(rows[2]["steps"][0]["run"], "smoke_room.py:before_return")
        self.assertNotIn("recover", rows[2])
        self.assertEqual(rows[-2]["steps"][0]["args"], {"qualified_chain": True, "reenter": True})
        self.assertEqual(rows[-2]["on_failure"], "continue")
        handback = {"run": "smoke_room.py:after_panel", "check": True, "args": {"reenter": True}}
        self.assertEqual(rows[-1]["recover"], [handback])
        self.assertEqual(rows[-1]["steps"][0], handback)
        self.assertEqual(rows[-1]["steps"][1]["args"], {"traced_reentry": True})
        self.assertEqual(rows[-1]["start_gate"], "settled-solo-host")
        self.assertTrue(all(row["steps"][0]["args"] == {} for row in original["rows"]))

    def test_traced_items_requalify_late_and_keep_collecting_to_recorder_stop(self):
        ctx, owner, data, trace, cue = Mock(), {"boot": "owned"}, {}, Mock(), Mock()
        cue.remaining.side_effect = [100, 100, 30, 24, 20, 2, 1, 0]
        empty = {"items": []}
        menu = {"boot": "owned"}
        with (patch.object(room_controls, "item_interval", return_value=[empty]),
              patch.object(room_controls, "idle", return_value={"identity": owner}) as ready,
              patch.object(room_controls, "lobby_items"),
              patch.object(room_controls.editor, "state", return_value=menu),
              patch.object(room_controls.routes, "_current_settings", return_value={"menu": {"lobby_items": [1, 0]}}),
              patch.object(room_controls.item_ram, "snapshot", return_value=empty),
              patch.object(room_controls.time, "sleep")):
            self.assertEqual(room_controls.observe_natural_items(ctx, owner, data, cue, trace), [])
        self.assertEqual(trace.sample.call_args_list, [call("off"), call("on"), call("terminal")])
        self.assertEqual(trace.collect.call_count, 3)
        self.assertEqual(ready.call_count, 2)
        self.assertEqual(data["terminal_menu"], menu)

    def test_packet_interposes_return_before_new_owned_items_entry(self):
        row_ids = ("training", "solo-room-entry", "solo-room-panel", "solo-room-motion",
                   "solo-room-return", "solo-room-speed", "solo-room-items")
        original = {"start": "title", "rows": [{"id": name, "end": name + "-done", "steps": [{"args": {}}]}
                                               for name in row_ids]}
        plan = packet.solo_final_project(original, "offline")
        rows = plan["rows"]
        self.assertEqual([row["id"] for row in rows], [
            "training", "solo-room-entry", "solo-room-panel", "solo-room-motion",
            "solo-room-leave", "solo-room-return", "solo-room-items-entry", "solo-room-items",
        ])
        self.assertEqual([row["id"] for row in rows if row.get("on_failure") == "continue"],
                         ["solo-room-panel", "solo-room-motion"])
        for previous, next_row in zip(rows, rows[1:]):
            self.assertEqual(previous["end"], next_row["start"])
        self.assertEqual(rows[-2]["steps"][0]["args"], {"reenter": True})
        self.assertEqual(rows[-1]["steps"][0]["args"], {"traced_reentry": True})
