"""Offline assertions for native snap geometry and the physical steering records."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE/"library/packets/tr-smoke")]
import smoke_snap as snap


class SnapGeometry(unittest.TestCase):
    def test_room_and_training_share_the_same_floor_distance_before_transition(self):
        ctx = Mock()
        floor = {"xy": [-42, snap.FACES["floor"][1] + .0005]}
        with ExitStack() as mocks:
            for owner, name, value in (
                    (snap.battlefield, "snap_button", "l"), (snap.common, "take", nullcontext(Mock())),
                    (snap.battlefield, "place_air_sentinel", {}), (snap.battlefield, "aim", {}),
                    (snap.editor, "hold_button", nullcontext(Mock())), (snap.battlefield, "engage_snap", None),
                    (snap, "sample", floor)):
                mocks.enter_context(patch.object(owner, name, return_value=value))
            class ReachedTransition(Exception):
                pass
            mocks.enter_context(patch.object(snap, "transition", side_effect=ReachedTransition))
            for room in (False, True):
                for offset in (-.0009, .0009, -.0011, .0011):
                    with self.subTest(room=room, offset=offset):
                        floor["xy"][1] = snap.FACES["floor"][1] + offset
                        if abs(offset) < .001:
                            with self.assertRaises(ReachedTransition):
                                snap.prove_chain(ctx, room=room)
                        else:
                            with self.assertRaisesRegex(RuntimeError, "finite floor face"):
                                snap.prove_chain(ctx, room=room)

    def test_gamecube_requires_confirmed_mode_before_inputs(self):
        ctx = Mock()
        with patch.object(snap.battlefield, "snap_button", return_value="l"), patch.object(snap.common, "stop") as stop:
            with self.assertRaisesRegex(RuntimeError, "GameCube P1"):
                snap.gamecube(ctx)
            stop.assert_not_called()
        ctx.call.assert_not_called()

    def test_pending_save_is_refused_and_speed_restored_on_each_early_write(self):
        for early in (0, 1):
            with self.subTest(early=early), ExitStack() as mocks:
                def stub(owner, name, **kwargs):
                    return mocks.enter_context(patch.object(owner, name, **kwargs))
                ctx = Mock()
                stub(snap.battlefield, "snap_button", return_value="l")
                stub(snap.common, "stop")
                stub(snap.routes, "tr_settings")
                stub(snap.routes, "_current_settings", return_value={"menu":{"game_speed":snap.one.SPEED_CHORD}})
                stub(snap.routes, "tr_close")
                stub(snap.common, "take", return_value=nullcontext(Mock()))
                stub(snap.battlefield, "place_air_sentinel", return_value={"identity":[0.,72.]})
                aim = stub(snap.battlefield, "aim", side_effect=lambda ctx, xy: {"xy": xy})
                stub(snap.course_io, "prepare_save", return_value="layouts/new.json")
                speeds = stub(snap.one, "speed")
                stub(snap.editor, "hold_button", return_value=nullcontext(Mock()))
                stub(snap, "stroke")
                stub(snap.course_io, "file_bytes", side_effect=[None]*early + [b"{}"])
                stub(snap.common, "still")
                steps = stub(snap.one, "step")
                stub(snap, "sample", return_value={"xy":[-43.,snap.FACES["left"][1]]})
                stub(snap.battlefield, "press_a")
                stub(snap.editor, "placement", return_value={"values": {
                    "target.count": "1", "wizard.x": "-43", "wizard.y": "24.119",
                }})
                stub(snap.routes, "play")
                collect = stub(snap.course_io, "collected")
                with self.assertRaisesRegex(RuntimeError, "before the placement step"):
                    snap.one_frame(ctx)
                self.assertEqual([call.args[1] for call in speeds.call_args_list], ["left", "right"])
                self.assertEqual(steps.call_count, early)
                if early:
                    aim.assert_called_with(ctx, (0, 65))
                collect.assert_not_called()

    def test_gc_held_a_releases_before_ordinary_a(self):
        with ExitStack() as mocks:
            def stub(owner, name, **kwargs):
                return mocks.enter_context(patch.object(owner, name, **kwargs))
            ctx = Mock()
            flags = []
            class Hold:
                def __enter__(self):
                    flags.append(True)
                    return Mock()
                def __exit__(self, *_):
                    flags.append(False)
            stub(snap.battlefield, "snap_button", return_value="zr")
            stub(snap.common, "stop")
            stub(snap.common, "take", return_value=nullcontext(Mock()))
            stub(snap.battlefield, "place_air_sentinel", return_value={"identity":[0.,72.]})
            stub(snap.editor, "placement")
            stub(snap.editor, "hold_button", side_effect=lambda *_: Hold())
            stub(snap.common, "still")
            stub(snap.time, "sleep")
            stub(snap.battlefield, "aim")
            projected = [-43.,snap.FACES["left"][1]]
            stub(snap, "sample", return_value={"xy":projected})
            def press(ctx, cue, label, sentinel, *, qualify, **kwargs):
                if label == "gc-held-r-a":
                    self.assertTrue(flags[-1])
                    self.assertTrue(qualify(projected))
                    kwargs["release_after_first"]()
                else:
                    self.assertFalse(flags[-1])
                    self.assertTrue(qualify([-40,34]))
                return label
            stub(snap.battlefield, "press_and_check", side_effect=press)
            asserted = stub(snap.checks, "assert_placements")
            snap.gamecube(ctx)
            self.assertEqual(flags, [True, False, True, False])
            asserted.assert_called_once()

    def test_nearest_finite_faces_allow_both_sides_within_world_distance(self):
        for name in ("floor", "left", "top"):
            axis, level, low, high, inward = snap.FACES[name]
            with self.subTest(face=name):
                point = [0., 0.]
                point[axis] = level
                for endpoint in (low, high):
                    point[1-axis] = endpoint
                    self.assertTrue(snap.measure(point, name)["projected"])
                for direction in (-1, 1):
                    point[1-axis] = (low + high) / 2
                    point[axis] = level + direction * inward * .0009
                    read = snap.measure(point, name)
                    self.assertTrue(read["projected"])
                    self.assertGreater(direction * read["signed_inward"], 0)
                    point[axis] = level + direction * inward * .0011
                    self.assertFalse(snap.measure(point, name)["projected"])
                point[1-axis] = low - .0008
                point[axis] = level + .0008
                self.assertFalse(snap.measure(point, name)["projected"])
                point[axis] = level
                self.assertTrue(snap.measure(point, name)["projected"])

    def test_independent_exterior_side_still_requires_exact_native_coordinate(self):
        axis, level, low, high, inward = snap.FACES["side"]
        point = [level, (low + high) / 2]
        self.assertTrue(snap.measure(point, "side")["projected"])
        point[axis] += inward * .0001
        self.assertFalse(snap.measure(point, "side")["projected"])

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
