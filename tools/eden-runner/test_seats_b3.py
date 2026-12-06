"""CPU seat witness and stock Pause ownership for Feature Ledger #58."""

from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
for name in ("hw-cpu-vis", "hw-roster", "tr-smoke", "hw-saves"):
    sys.path.insert(0, str(HERE / "library" / "packets" / name))

import rows_seats_b3 as seats


def training(frame, *kinds):
    return {"scene": {"class": "training"}, "stage": 0, "frame": frame,
            "fighters": {entry: {"kind": kind} for entry, kind in enumerate(kinds)}}


class CPUSeats(unittest.TestCase):
    def test_pause_is_opened_once_and_closed_once_after_two_count_actions(self):
        for start, delta, button in ((1, 2, "right"), (3, -2, "left")):
            with self.subTest(start=start), patch.object(seats, "state") as state:
                ctx, cue, proof = Mock(), Mock(), {}
                seats.change_count(ctx, proof, cue, start, delta)
                self.assertEqual(ctx.press.call_args_list,
                                 [call("plus", 100), call(button, 88), call(button, 88), call("plus", 100)])
                self.assertEqual([checked.args[2] for checked in state.call_args_list],
                                 [seats.CLOSED, seats.CPU_COUNT, seats.CPU_COUNT, seats.CPU_COUNT, seats.CLOSED])
                ctx.shot.assert_called_once_with("raise-count-3" if delta > 0 else "lower-count-1")
                self.assertEqual(cue.call_count, 4)

    def test_recovery_preserves_prior_evidence_and_takes_no_extra_picture(self):
        ctx = Mock()
        original = {"closed": {}}
        proof = {"raise": original}
        with patch.object(seats, "state"):
            seats.change_count(ctx, proof, Mock(), 3, -2, recovery=True)
        self.assertIs(proof["raise"], original)
        self.assertIn("closed", proof["recovery"])
        self.assertNotIn("lower", proof)
        ctx.shot.assert_not_called()

    def test_unknown_pause_focus_sends_no_direction_or_close(self):
        ctx = Mock()
        with patch.object(seats, "state", side_effect=[seats.CLOSED, RuntimeError("unknown focus")]):
            with self.assertRaisesRegex(RuntimeError, "unknown focus"):
                seats.change_count(ctx, {}, Mock(), 1, 2)
        self.assertEqual(ctx.press.call_args_list, [call("plus", 100)])

    def test_raise_requires_correct_seat_order_cpu_one_and_native_scene(self):
        expected = {0: 8, 1: 2, 2: 0, 3: 1}
        wrong_stage = {**training(100, 8, 2, 0, 1), "stage": 308}
        samples = [wrong_stage, training(101, 8, 2, 1, 0), training(102, 8, 5, 0, 1),
                   training(103, 8, 2, 0, 1)]

        def poll(ctx, accept, **options):
            self.assertEqual(options["fresh"], ("scene", "fighters"))
            for snap in samples[:-1]:
                self.assertFalse(accept(snap))
            self.assertTrue(accept(samples[-1]))
            return samples[-1]

        observed = []
        with patch.object(seats.routes, "wait_native", side_effect=poll):
            self.assertEqual(seats.await_seats(Mock(), expected, observed), samples[-1])
        self.assertEqual([sample["frame"] for sample in observed], [100, 101, 102, 103])
        self.assertIsNone(observed[0]["kinds"])


if __name__ == "__main__":
    unittest.main()
