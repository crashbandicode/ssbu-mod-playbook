import sys
import unittest
from pathlib import Path

PACKETS = Path(__file__).resolve().parent / "library/packets"
sys.path[:0] = [str(PACKETS / folder) for folder in ("tr-smoke", "hw-ldn")]
import course_io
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
