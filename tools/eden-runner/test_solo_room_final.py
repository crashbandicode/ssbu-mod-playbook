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

        def stock(_ctx, _label, *args):
            self.assertTrue(panel["open"])
            return dict(panel)

        live = {"positions": {0: {"x": 0, "y": 0, "dmg": 0}, 4: {"x": 10, "y": 0, "dmg": 0}}}
        with (patch.object(room_controls, "idle", return_value={"identity": owner}),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting"),
              patch.object(room_controls.common, "take", return_value=nullcontext(Mock())),
              patch.object(room_controls.common, "save"),
              patch.object(room_panel, "tap", side_effect=tap),
              patch.object(room_panel, "pair", return_value=live),
              patch.object(room_panel, "screen", return_value={"still": "registered"}),
              patch.object(room_panel, "caption_distances", side_effect=lambda *_: {"leave": 0 if panel["open"] else 1.0}),
              patch.object(room_panel, "verified_stock", side_effect=stock, create=True),
              patch.object(room_panel, "reset_pair", create=True),
              patch.object(room_panel.routes, "_current_settings", return_value={"menu": initial})):
            with self.assertRaisesRegex(RuntimeError, "exchange interrupted"):
                room_panel.run(ctx)
        self.assertEqual(panel, {"open": False, "focus": "partners", "count": "one", "behavior": "stop"})

    def test_panel_reopens_and_restores_the_values_after_failed_exchange(self):
        owner = {"boot": "boot"}
        ctx = Mock()
        data = {"baseline": {}}
        initial = {"input_display_strip": [1, 0], "frame_advantage": [0, 1]}
        states = [
            {"focus": "behavior", "count": "two", "behavior": "attack"},
            {"focus": "behavior", "count": "two", "behavior": "stop"},
            {"focus": "partners", "count": "two", "behavior": "stop"},
            {"focus": "partners", "count": "one", "behavior": "stop"},
        ]
        with (patch.object(room_panel, "screen", return_value={"still": "registered"}),
              patch.object(room_panel, "caption_distances", return_value={"leave": 1.0}),
              patch.object(room_panel, "verified_stock", side_effect=states),
              patch.object(room_panel, "tap") as tap,
              patch.object(room_panel, "close_stock"),
              patch.object(room_panel, "reset_pair", return_value={"restored": True}),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting") as setting,
              patch.object(room_controls, "idle", return_value={"identity": owner}),
              patch.object(room_panel.routes, "_current_settings", return_value={"menu": initial})):
            room_panel.restore(ctx, owner, data, initial, list(initial), opened=False,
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
              patch.object(room_panel, "screen"),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting",
                           side_effect=[RuntimeError("strip"), "restored"]) as setting,
              patch.object(room_controls, "idle") as idle,
              patch.object(room_panel.routes, "_current_settings", return_value={"menu": initial})):
            with self.assertRaisesRegex(RuntimeError, "positions drifted.*strip"):
                room_panel.restore(ctx, owner, data, initial, list(initial), opened=False,
                                   stock_changed=False, moved=True)
        self.assertEqual(list(data["restored_display"]), ["frame_advantage"])
        self.assertEqual(setting.call_count, 2)
        idle.assert_not_called()

    def test_uncertain_stock_overlay_refuses_independent_menu_input(self):
        ctx, owner = Mock(), {"boot": "boot"}
        with (patch.object(room_panel, "screen", side_effect=RuntimeError("still open")),
              patch.object(room_controls, "identity"),
              patch.object(room_controls, "room_setting") as setting):
            with self.assertRaisesRegex(RuntimeError, "still open"):
                room_panel.restore(ctx, owner, {}, {}, ["frame_advantage"], opened=False,
                                   stock_changed=False, moved=False)
        setting.assert_not_called()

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
