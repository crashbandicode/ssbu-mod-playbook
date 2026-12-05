"""Offline regressions for ordinary, frame-authenticated top, side and L1 motion."""
import copy
import json
import math
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import zlib

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/"library/packets/tr-smoke")]
import smoke_face_slide as slide


def point(face, fraction, outward=0):
    return [origin + fraction * face["length"] * tangent + outward * normal for
            origin, tangent, normal in zip(face["endpoints"][0], face["tangent"], face["outward"])]


class FaceSlide(unittest.TestCase):

    def test_native_poll_files_have_both_neutral_motion_sensors(self):
        segments = HERE / "library/packets/tr-smoke/segments"
        neutral = {"accel": [0, 0, -1], "gyro": [0, 0, 0], "delta_us": 1000}
        for name in slide.POLL_SEGMENTS:
            macro = json.loads((segments / f"{name}.edenmacro.json").read_bytes())
            for event in macro["events"]:
                with self.subTest(segment=name, frame=event["frame"]):
                    self.assertEqual(event.get("motion"), [neutral, neutral])

    def test_each_integrated_control_requires_three_distinct_contact_and_travel_polls(self):
        for name, index, _, _, _, request in slide.FACES:
            with self.subTest(face=name):
                face = slide.frame(index)
                direction = math.copysign(1, slide.dot(face["tangent"],request))
                rest = slide.measured_rest(face,[point(face,.5,x) for x in (0.,.0008,-.0008,0.)])
                stroke = [{"xy":point(face,.5 + direction*i*.01), "held_frame":i*10,
                           "neutral_frame":i*10+1, "state_frame":i*10+2, "delivered_xy":request}
                          for i in (1,2,3)]
                def grade(records, survives=True):
                    return slide.verdict(face,rest,records,direction,survives)["verdict"]
                self.assertEqual(grade(stroke), "PASS")
                close = copy.deepcopy(stroke)
                for i, residual in enumerate((-.0009, .0009, -.00095), 1):
                    close[i-1]["xy"] = point(face, .5 + direction*i*.01, residual)
                measured = slide.verdict(face, rest, close, direction, True)
                self.assertEqual(measured["verdict"], "PASS")
                for sample, expected in zip(measured["samples"], (-.0009, .0009, -.00095)):
                    self.assertAlmostEqual(sample["geometry"]["surface_residual"]["difference"], expected)
                self.assertEqual(grade(stroke,False), "FAIL")
                for failure in ("outside","open","inward","reverse","stall"):
                    altered=copy.deepcopy(stroke)
                    altered[1]["xy"] = {"outside": point(face,1.02), "open":point(face,.52,.0011),
                        "inward":point(face,.52,-.0011), "reverse":point(face,.5),
                        "stall":stroke[0]["xy"]}[failure]
                    self.assertEqual(grade(altered), "FAIL", failure)
                for bad_field, value in (("neutral_frame",23),("state_frame",20),("held_frame",12)):
                    altered=copy.deepcopy(stroke)
                    altered[1][bad_field]=value
                    with self.assertRaises(slide.Unqualified):
                        grade(altered)
                with self.assertRaises(slide.Unqualified):
                    grade(stroke[:-1])

    def test_receipt_pairs_frame_stamp_to_exact_crc_checked_block(self):
        rows = ["wizard.x=-32", "wizard.y=4", "target.count=1"]
        crc = zlib.crc32(chr(10).join(rows).encode())
        head = "[Bridge] state begin name=tr.practice schema=tr.practice/1 rev=9 boot=0x1 lines=3 filtered=0"
        end = f"[Bridge] state end name=tr.practice rev=9 crc={crc:08x}"
        def lines(frame, payload):
            return [head + f" frame={frame} wall=2",
                    *[f"[Bridge] state.{i} {v} frame={frame} wall=2" for i,v in enumerate(payload)],
                    end + f" frame={frame} wall=2"]
        genuine = lines(14,rows)
        provider = slide.state_gate.blocks(chr(10).join(genuine), "tr.practice")[0]
        with patch.object(slide.editor, "placement", return_value={**provider, "frame":14, "wall":2}), \
             patch.object(slide.placement, "input_lines", return_value=genuine+lines(19,rows[:2])):
            self.assertEqual(slide.observed_block(None,None,0,"0x1")["state_frame"],14)
            with self.assertRaises(slide.Unqualified):
                slide.observed_block(None,None,0,"0x2")

    def test_watch_requires_exact_solo_active_and_later_neutral(self):
        def line(frame, x=0, y=0, buttons=0, right=0):
            return f"input slot=0 src=npad buttons={buttons:#x} lx={x} ly={y} rx={right} ry=0 frame={frame}"
        x,y=slide.FACES[-1][-1]
        active=line(13,round(x*32767),round(y*32767),0x10000)
        release=line(14)
        self.assertEqual(slide.guest_words([active,release],(x,y))["held_guest_frames"],1)
        for records in ([release], [active,active,release], [active,line(13)], [active,line(14,right=1)],
                        [active,line(14,buttons=1)], [line(13,4,3),release]):
            with self.assertRaises(slide.Unqualified):
                slide.guest_words(records,(x,y))


if __name__ == "__main__":
    unittest.main()
