"""Offline assertions for native snap geometry and the physical steering records."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/"library/packets/tr-smoke")]
import smoke_snap as snap


class SnapGeometry(unittest.TestCase):
    def test_exact_finite_faces_and_one_f32_step(self):
        for name, (axis, level, low, high, inward) in snap.FACES.items():
            with self.subTest(face=name):
                point = [0., 0.]
                point[axis] = level
                for endpoint in (low, high):
                    point[1-axis] = endpoint
                    self.assertTrue(snap.measure(point, name)["projected"])
                point[1-axis] = low - .01
                self.assertFalse(snap.measure(point, name)["projected"])
                point[1-axis] = (low + high)/2
                point[axis] += inward * .00001
                read = snap.measure(point, name)
                self.assertGreater(read["signed_inward"], 0)
                self.assertFalse(read["projected"])

    def test_transition_retains_two_observed_points_and_physical_pulse(self):
        ctx = Mock()
        floor = {"xy": [-40, snap.FACES["floor"][1]], "frame": 70}
        left = {"xy": [-40, snap.FACES["left"][1]], "frame": 74}
        history = []
        with patch.object(snap, "sample", side_effect=[floor, floor, left]), \
             patch.object(snap.common, "still", return_value="shot"), patch.object(snap.time,"sleep"):
            read = snap.transition(ctx, Mock(), "floor", "left", (0,.6), history)
        self.assertEqual((read["from"], read["to"]), (floor,left))
        self.assertEqual(ctx.call.call_count, 2)
        self.assertEqual(ctx.call.call_args_list[0].args[1]["y"], .6)
        self.assertEqual(ctx.call.call_args_list[1].args[1]["y"], 0)

    def test_stationary_reversed_and_off_face_tangents_fail(self):
        y = snap.FACES["top"][1]
        self.assertEqual(snap.require_progress({"xy":[1,y]}, {"xy":[2,y]}, "top", 1)["tangent"], 2)
        for after in ([1,y], [0,y], [2,y + .01], [19,y]):
            with self.assertRaises(RuntimeError):
                snap.require_progress({"xy":[1,y]}, {"xy":after}, "top", 1)

    def test_release_checks_both_origin_and_free_step(self):
        shown = {"xy": [1., snap.FACES["left"][1]]}
        step = {"xy": [1., snap.battlefield.f32(shown["xy"][1]+1)]}
        for observations, passes in (([shown,step], True), ([step], False), ([shown,shown], False)):
            with patch.object(snap, "sample", side_effect=observations), patch.object(snap.routes, "play"):
                if passes:
                    snap.check_release(Mock(), shown, (1,1), {})
                else:
                    with self.assertRaises(RuntimeError):
                        snap.check_release(Mock(), shown, (1,1), {})


if __name__ == "__main__":
    unittest.main()
