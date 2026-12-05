import sys
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path

PACKETS = Path(__file__).resolve().parent / "library/packets"
sys.path[:0] = [str(PACKETS / folder) for folder in ("tr-smoke", "hw-ldn")]
import course_io
import joined_course
from joined_course import check_layout


class JoinedCourse(unittest.TestCase):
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
        self.assertEqual(samples[-1][1], {"advancing_attempt": True, "game": "btt", "phase": "live", "target.count": 1})

    def test_ready_crossed_guest_boot_fails(self):
        with (patch.object(joined_course, "qualified_visit"),
              patch.object(joined_course.routes, "tr_menu_in_room"),
              patch.object(joined_course, "sample", return_value={"boot": "other"}),
              self.assertRaisesRegex(RuntimeError, "same guest")):
            joined_course.ready_handback(MagicMock(), {"boots": {"guest": "guest"}})
