"""Acceptance witnesses for placement on both backends. No device I/O."""
import sys
import json
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "library/packets/tr-smoke")]
import smoke_c_battlefield as battlefield


class Placement(unittest.TestCase):
    def test_unqualified_cursor_persists_failure_without_issuing_a(self):
        observed = {"values": {"wizard.x": "5", "wizard.y": "6"}}
        with (patch.object(battlefield.editor, "placement", return_value=observed),
              patch.object(battlefield.common, "still", return_value="before.png"),
              patch.object(battlefield.common, "save") as save,
              patch.object(battlefield, "press_a") as press):
            with self.assertRaisesRegex(RuntimeError, "does not qualify"):
                battlefield.press_and_check(object(), Mock(), "exact-line", {"identity": [0., 72.]},
                    delta=1, expected_status="no refusal", qualify=lambda xy: xy[1] == battlefield.PLATFORM_Y)
            press.assert_not_called()
            receipt = save.call_args.args[-1]
            self.assertEqual(receipt["logical_xy"], [5., 6.])
            self.assertTrue(receipt["qualification"].startswith("failed"))

    def test_observed_counts_include_first_frame_and_native_save_identity(self):
        ctx = object()
        at = [1., 2.]
        sentinel = {"identity": [0., 72.]}
        def placing(n):
            return {"values": {"wizard.x": 1., "wizard.y": 2., "target.count": n}}
        for counts, saved, ok in [((2, 2), [sentinel["identity"], at], True),
                                  ((1, 2), [sentinel["identity"], at], False),
                                  ((2, 2), [at, sentinel["identity"]], False)]:
            with self.subTest(counts=counts, saved=saved), ExitStack() as stack:
                def stub(obj, name, **kw):
                    return stack.enter_context(patch.object(obj, name, **kw))
                stub(battlefield.editor, "placement", side_effect=[placing(1), *(placing(n) for n in counts)])
                stub(battlefield.editor, "cursor", return_value=at)
                stub(battlefield.editor, "save_native", return_value={"layout": {"targets": saved}})
                stub(battlefield.common, "observe", return_value={"target.count": 2})
                stub(battlefield.common, "still", return_value="frame.png")
                stub(battlefield.common, "save")
                stub(battlefield.routes, "play")
                stub(battlefield.time, "sleep")
                stub(battlefield, "press_a")
                def run():
                    return battlefield.press_and_check(ctx, Mock(), "offscreen", sentinel,
                                                       delta=1, expected_status="no refusal")
                if ok:
                    self.assertTrue(run()["coordinate_count_checks_pass"])
                else:
                    with self.assertRaisesRegex(RuntimeError, "survival mismatch"):
                        run()

    def test_button_matches_eden_profile_and_the_admitted_live_physical_pad(self):
        with TemporaryDirectory() as root:
            directory = Path(root)
            ctx = SimpleNamespace(instance={"profile": root}, runner=SimpleNamespace(out=directory/"out"))
            config = directory/"user/config/qt-config.ini"
            config.parent.mkdir(parents=True)
            with patch.object(battlefield.routes, "on_switch", return_value=False):
                for number, key in ((0, "l"), (5, "zr")):
                    config.write_text(f"[Controls]\nplayer_0_type={number}\n")
                    self.assertEqual(battlefield.snap_button(ctx), key)
                config.write_text("[Controls]\nplayer_0_type=6\n")
                with self.assertRaisesRegex(RuntimeError, "Unqualified controller"):
                    battlefield.snap_button(ctx)
            (directory/"journal.json").write_text(json.dumps({"pad": {"fw": "test", "mode": "gc"}}))
            with patch.object(battlefield.routes, "on_switch", return_value=True):
                live = {"backend": "usb", "state": "reachable", "fw": "test", "mode": "gc",
                        "usb_mounted": "1", "gc_init": "1"}
                ctx.call = Mock(return_value=live)
                self.assertEqual(battlefield.snap_button(ctx), "zr")
                live["mode"] = "pro"
                with self.assertRaisesRegex(ValueError, "mode differs"):
                    battlefield.snap_button(ctx)

    def test_snap_exact_platform_requires_the_same_xy_after_physical_release(self):
        line = battlefield.PLATFORM_Y
        held = {"frame": 140, "values": {"wizard.x": -40., "wizard.y": line}}
        for offset in (0., .01):
            with self.subTest(offset=offset), ExitStack() as stack:
                order = []
                @contextmanager
                def hold(ctx, button):
                    order.append(("hold", button))
                    try:
                        yield
                    finally:
                        order.append(("release", button))
                released = {"frame": 141, "values": {"wizard.x": -40., "wizard.y": line + offset}}
                def placement(ctx, count):
                    order.append("sample")
                    return released if ("release", "approved-modifier") in order else held
                stack.enter_context(patch.object(battlefield, "aim"))
                stack.enter_context(patch.object(battlefield, "engage_snap"))
                stack.enter_context(patch.object(battlefield.editor, "cursor", return_value=[-40., line + 1]))
                stack.enter_context(patch.object(battlefield.editor, "hold_button", hold))
                stack.enter_context(patch.object(battlefield.editor, "placement", placement))
                if offset:
                    with self.assertRaisesRegex(RuntimeError, "left the snapped point"):
                        battlefield.aim_platform_exact(object(), "approved-modifier")
                else:
                    self.assertEqual(battlefield.aim_platform_exact(object(), "approved-modifier")["release_frame"], 141)
                self.assertEqual(order, [("hold", "approved-modifier"), "sample",
                                         ("release", "approved-modifier"), "sample"])

    def test_joined_finite_line_and_ordered_group_predicates(self):
        c = battlefield.checks
        line = c.L11[0][1]
        centre = [-40., line]
        low, high = [-40., c.f32(line - 1)], [-40., c.f32(line + 1)]
        self.assertTrue(c.exact_l11(centre))
        self.assertTrue(c.offset_l11(high, 1))
        self.assertFalse(c.offset_l11([-40., high[1] + .01], 1))
        self.assertTrue(c.crosses_l11(low, high, 1))
        self.assertFalse(c.crosses_l11(low, [-70., high[1]], 1))
        self.assertTrue(c.overlaps_l11_tip([c.L11[0][0] - 1, line]))
        with self.assertRaisesRegex(RuntimeError, "Incomplete placement group"):
            c.assert_placements([{"name": "wrong", "coordinate_count_checks_pass": True}], ["right"])

    def test_each_outward_stroke_requires_polled_input_and_a_later_neutral(self):
        for label, _, _, words in battlefield.STROKES:
            with self.subTest(label=label):
                pulse = f"input slot=0 src=npad buttons=0 lx={words[0]} ly={words[1]} frame=30"
                release = "input slot=0 src=npad buttons=0 lx=0 ly=0 frame=31"
                self.assertTrue(battlefield.physical_pulse([pulse, release], words))
                self.assertFalse(battlefield.physical_pulse([pulse], words))
                self.assertFalse(battlefield.physical_pulse([pulse.replace("slot=0", "slot=1"), release], words))
                self.assertFalse(battlefield.physical_pulse([pulse, release.replace("31", "30")], words))

    def test_frozen_or_inward_cursor_does_not_pass_signed_retreat(self):
        slope = battlefield.faces.REFERENCE["contacts"]["slope"]
        point = slope["reference_contact"]["xy"]
        for _, x, y, _ in battlefield.STROKES:
            outward = [point[0] + x, point[1] + y]
            inward = [point[0] - x, point[1] - y]
            def displacement(stop):
                return battlefield.signed_motion(slope["face"], point, stop)["outward"]
            self.assertGreater(displacement(outward), 0)
            self.assertEqual(displacement(point), 0)
            self.assertLess(displacement(inward), 0)

    def test_face_limit_is_signed_and_on_finite_segment(self):
        floor = battlefield.faces.REFERENCE["contacts"]["floor"]
        point = floor["reference_contact"]["xy"]
        battlefield.faces.certify("floor", point)
        for other in ([point[0], point[1] - .04], [1e4, point[1]], [float("nan"), point[1]]):
            with self.assertRaises(RuntimeError):
                battlefield.faces.certify("floor", other)


if __name__ == "__main__":
    unittest.main()
