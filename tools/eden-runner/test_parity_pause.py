"""Offline D03 controls; no input or native film is produced by these tests."""
from pathlib import Path
import sys
import json
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE),str(HERE/"library/packets/tr-smoke")]
import smoke_pause as d03


def line(buttons, frame):
    return f"input slot=0 src=npad buttons={buttons:#x} lx=0 ly=0 rx=0 ry=0 frame={frame} wall={frame*17}"


class ReadyPause(unittest.TestCase):
    def test_candidate_needs_second_plus_close_in_ready_and_control(self):
        self.assertEqual(d03.outcome("training","training"),"PASS")
        self.assertEqual(d03.outcome("pause","training"),"PRODUCT-FAIL")
        self.assertEqual(d03.outcome("pause","pause"),"PENDING-SETUP")
        self.assertEqual(d03.outcome("training","pause"),"PENDING-SETUP")

    def test_overlap_needs_simultaneous_a_plus_and_fresh_release(self):
        for raw in ([line(1024,4),line(0,5),line(1,7),line(0,8)],
                    [line(1025,4),line(0,4)], [line(1025,4)]):
            with self.assertRaises(RuntimeError):
                d03.edges(raw, ("plus","a"))
        with self.assertRaises(RuntimeError):
            d03.edges([line(1024,3),line(1025,4),line(1,8),line(0,9)],("plus","a"))
        result = d03.edges([line(0,3),line(1025,4),line(0,9)],("plus","a"))
        self.assertEqual(result["guest_frame_delta"],5)

    def test_overlap_uses_one_pinned_five_frame_command(self):
        ctx=Mock()
        witness={}
        with patch.object(d03.time,"sleep"), patch.object(d03.battlefield,"input_lines",
                return_value=[line(0,10),line(1025,11),line(0,16)]):
            d03.interval(ctx,Mock(),("plus","a"),None,witness)
        ctx.play.assert_called_once_with("ready-plus-a-five-frames")
        ctx.call.assert_not_called()
        self.assertEqual(witness["requested_game_frames"],5)
        self.assertNotIn("requested_ms",witness)

    def test_short_controls_have_one_active_macro_frame(self):
        root = HERE / "library/packets/tr-smoke"
        segments = json.loads((root / "rows.json").read_text())["segments"]
        for button, mask in d03.BITS.items():
            with self.subTest(button=button):
                segment = segments[f"d03-{button}-one-frame"]
                events = json.loads((root / segment["file"]).read_text())["events"]
                self.assertEqual([(event["frame"], event["buttons"]) for event in events],
                                 [(0, mask), (1, 0)])

    def test_duration_is_timed_by_backend_and_confirmed_from_guest(self):
        self.assertEqual([(a,b) for _,a,b in d03.CASES], [(88,88),(133,88),(133,133),(None,None)])
        for ms,frames,ok in ((88,5,True),(133,8,True),(88,1,False),(None,1,True),(None,6,False)):
            with self.subTest(ms=ms,frames=frames), patch.object(d03.time,"sleep"), \
                 patch.object(d03.battlefield,"input_lines",
                 return_value=[line(1024,11),line(0,11+frames)]):
                ctx=Mock()
                if ok:
                    d03.interval(ctx,Mock(),("plus",),ms,{})
                else:
                    with self.assertRaises(RuntimeError):
                        d03.interval(ctx,Mock(),("plus",),ms,{})
                if ms is None:
                    ctx.play.assert_called_once_with("d03-plus-one-frame")
                else:
                    self.assertEqual(ctx.call.call_args.args[1]["duration_ms"], ms)


if __name__ == "__main__":
    unittest.main()
