import json
import sys
import unittest
from contextlib import nullcontext
from unittest.mock import MagicMock, patch
from pathlib import Path

PACKETS = Path(__file__).resolve().parent / "library/packets"
sys.path[:0] = [str(PACKETS / folder) for folder in ("tr-smoke", "hw-ldn")]
import course_io
import joined_course
from harness import UnconfirmedBridgeState
from joined_course import check_layout


class JoinedCourse(unittest.TestCase):
    def test_unwitnessed_layout_action_refuses_the_second_a(self):
        guest = MagicMock()
        path = "layouts/layout-1-battlefield.json"
        layout = {"stage": 0, "name": "Layout 1 · Battlefield", "used": 0, "targets": [[1, 2]]}
        raw = json.dumps(layout).encode()
        digest = course_io.digest(raw)
        saved = {"path": path, "layout": layout, "sha256": digest}
        visit = {"boots": {"guest": "guest"}}
        sample = {"boot": "guest", "frame": 42, "values": {"wizard.x": "1", "wizard.y": "2"}}
        with (patch.object(joined_course, "qualified_visit", return_value=visit),
              patch.object(joined_course, "sample", return_value=sample),
              patch.object(joined_course.routes, "native_state", return_value={"stage": 0, "pos": {0: {}, 4: {}}}),
              patch.object(joined_course.routes, "tr_menu_in_room"),
              patch.object(joined_course.routes, "_save"),
              patch.object(joined_course.film, "physical_instance", return_value=False),
              patch.object(joined_course.film, "take", return_value=nullcontext(MagicMock())),
              patch.object(course_io, "inventory", side_effect=[{}, {path: layout}]),
              patch.object(course_io, "prepare_save", return_value=path),
              patch.object(course_io, "prepare_load") as prepare_load,
              patch.object(course_io, "collected", return_value=saved),
              patch.object(course_io, "ledger", return_value={path: digest}),
              patch.object(course_io, "file_bytes", return_value=raw),
              patch.object(course_io, "session", return_value={}),
              patch.object(course_io, "accept_used", return_value=layout) as load):
            with self.assertRaisesRegex(UnconfirmedBridgeState, "Load-focus reference"):
                joined_course.run(guest)
        self.assertEqual([call.args for call in guest.press.call_args_list],
                         [("a", 88), ("down", 120), ("b", 88), ("a", 88)])
        prepare_load.assert_called_once_with(guest, path)
        load.assert_not_called()

    def test_december_guest_course_preserves_the_single_anchor_bits(self):
        point = (21.542646, 45.33336)
        layout = {"stage":2, "targets":[list(point)]}
        check_layout(layout, point, 2)
        for changed in ({"stage":0}, {"targets":[]}, {"targets":[[21.54264,45.33336]]},
                        {"purple":[0]}, {"paths":[{"slot":0}]}):
            with self.subTest(changed=changed), self.assertRaises(RuntimeError):
                check_layout({**layout, **changed}, point, 2)

    def test_other_stage_layouts_and_colliding_paths(self):
        docs = {"layouts/layout-1-battlefield.json":{"stage":0,"name":"Layout 1 · Battlefield"}}
        self.assertEqual(course_io.next_name(docs,2), "layouts/layout-1-big-battlefield.json")
        docs["layouts/layout-1-big-battlefield.json"] = {"stage":2,"name":"Renamed"}
        self.assertEqual(course_io.next_name(docs,2), "layouts/layout-1-big-battlefield-2.json")
        self.assertEqual(course_io.next_name(docs,0), "layouts/layout-2-battlefield.json")

    def test_fresh_a_follows_three_zero_clock_reads_on_the_same_guest(self):
        guest = MagicMock()
        samples = []
        def read(ctx, provider, **expected):
            samples.append((provider, expected))
            return {"boot": "guest"}
        with (patch.object(joined_course, "qualified_visit"),
              patch.object(joined_course.routes, "tr_menu_in_room"),
              patch.object(joined_course, "sample", side_effect=read)):
            joined_course.ready_handback(guest, {"boots": {"guest": "guest"}})
        self.assertEqual([call.args for call in guest.press.call_args_list], [("plus", 88), ("a", 88)])
        self.assertEqual([s["attempt.frames"] for p, s in samples if s.get("phase") == "ready"], [0, 0, 0])
        self.assertTrue(all(data["boot"] == "guest" for _, data in samples))
        self.assertEqual(samples[-1][1], {"boot": "guest", "advancing_attempt": True, "game": "btt",
                                          "phase": "live", "target.count": 1})

    def test_ready_crossed_guest_boot_fails(self):
        guest = MagicMock()
        ready = {"game": "btt", "phase": "ready", "score": "0", "attempt.frames": "0", "target.count": "1"}
        closed = {"open": "0", "scene": "lobby", "keyboard": "0"}
        reads = [("tr.practice", ready), ("tr.menu", {**closed, "open": "1"}),
                 ("tr.practice", ready), ("tr.menu", closed), ("tr.practice", ready)]
        for failed in range(len(reads)):
            guest.reset_mock()
            with (self.subTest(failed=failed),
                  patch.object(joined_course, "qualified_visit"),
                  patch.object(joined_course.routes, "tr_menu_in_room"),
                  patch.object(joined_course.routes, "BridgePickerIO") as io,
                  self.assertRaisesRegex(RuntimeError, "admitted guest boot")):
                io.return_value.read.side_effect = [
                    MagicMock(block={"boot": "other" if i == failed else "guest",
                                     "schema": provider + "/1", "filtered": False, "values": values})
                    for i, (provider, values) in enumerate(reads)
                ]
                joined_course.ready_handback(guest, {"boots": {"guest": "guest"}})
            guest.press.assert_called_once_with("plus", 88)

    def test_room_change_during_reservation_refuses_save_before_any_chord(self):
        guest = MagicMock()
        visit = {"boots": {"guest": "guest"}}
        reserved = False

        def qualify(*_args, **_kwargs):
            if reserved:
                raise RuntimeError("joined course crossed a room or boot")
            return visit

        def reserve(*_args):
            nonlocal reserved
            reserved = True
            return "layouts/layout-1-battlefield.json"

        cursor = {"boot": "guest", "values": {"wizard.x": "1", "wizard.y": "2"}}
        with (patch.object(joined_course, "qualified_visit", side_effect=qualify),
              patch.object(joined_course, "sample", return_value=cursor),
              patch.object(joined_course.routes, "native_state", return_value={"stage": 0, "pos": {0: {}, 4: {}}}),
              patch.object(joined_course.routes, "tr_menu_in_room"),
              patch.object(joined_course.film, "physical_instance", return_value=False),
              patch.object(joined_course.film, "take", return_value=nullcontext(MagicMock())),
              patch.object(course_io, "inventory", return_value={}),
              patch.object(course_io, "prepare_save", side_effect=reserve) as prepare,
              patch.object(course_io, "collected") as collect,
              self.assertRaisesRegex(RuntimeError, "crossed a room")):
            joined_course.run(guest)
        prepare.assert_called_once_with(guest, 0)
        guest.press.assert_called_once_with("a", 88)
        guest.call.assert_not_called()
        collect.assert_not_called()
