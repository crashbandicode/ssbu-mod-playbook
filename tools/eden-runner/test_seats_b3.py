"""CPU seat witness and stock Pause ownership for Feature Ledger #58."""

from contextlib import contextmanager
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
for name in ("hw-cpu-vis", "hw-roster", "tr-smoke", "hw-saves"):
    sys.path.insert(0, str(HERE / "library" / "packets" / name))

import preload
import roster
import rows_seats_b3 as seats


def training(frame, *kinds):
    return {"scene": {"class": "training"}, "stage": 0, "frame": frame,
            "fighters": {entry: {"kind": kind} for entry, kind in enumerate(kinds)}}


class CPUSeats(unittest.TestCase):
    def test_pause_is_opened_once_and_closed_once_after_two_count_actions(self):
        for start, delta, button in ((1, 2, "right"), (3, -2, "left")):
            with self.subTest(start=start), patch.object(seats, "state") as state:
                ctx, cue, proof = Mock(), Mock(), {}
                seats.change_count(ctx, proof, cue, start, delta, boot="boot")
                self.assertEqual(ctx.press.call_args_list,
                                 [call("plus", 100), call(button, 88), call(button, 88), call("plus", 100)])
                self.assertEqual([checked.args[2] for checked in state.call_args_list],
                                 [{**expected, "boot": "boot"} for expected in
                                  (seats.CLOSED, seats.COUNT_FOCUS, seats.COUNT_FOCUS,
                                   seats.COUNT_FOCUS, seats.CLOSED)])
                ctx.shot.assert_called_once_with("raise-count-3" if delta > 0 else "lower-count-1")
                self.assertEqual(cue.call_count, 4)

    def test_recovery_preserves_prior_evidence_and_takes_no_extra_picture(self):
        ctx = Mock()
        original = {"closed": {}}
        proof = {"raise": original}
        with patch.object(seats, "state"):
            seats.change_count(ctx, proof, Mock(), 3, -2, boot="boot", recovery=True)
        self.assertIs(proof["raise"], original)
        self.assertIn("closed", proof["recovery"])
        self.assertNotIn("lower", proof)
        ctx.shot.assert_not_called()

    def test_unknown_pause_focus_sends_no_direction_or_close(self):
        ctx = Mock()
        with patch.object(seats, "state", side_effect=[seats.CLOSED, RuntimeError("unknown focus")]):
            with self.assertRaisesRegex(RuntimeError, "unknown focus"):
                seats.change_count(ctx, {}, Mock(), 1, 2, boot="boot")
        self.assertEqual(ctx.press.call_args_list, [call("plus", 100)])

    def test_run_restores_count_and_settings_after_open_and_closed_failures(self):
        for failure in ("raise-count-3", "lower-count-1", "cpu-fixed-seat-three-bodies",
                        "open-ack", "close-ack", "close-read"):
            with self.subTest(failure=failure):
                self.check_checkout(failure)

    def check_checkout(self, failure):
        boot = "boot"
        proof = {"samples": {}}
        ctx = Mock()
        initial = {"menu": {"player_roster": ["unchanged"], "cpu_roster": ["original"],
                            "cycle_preload_slots": [1, 0]},
                   "defaults_menu": {"player_roster": ["unchanged"], "cpu_roster": ["original"]}}
        current = {**initial, "menu": dict(initial["menu"])}
        paused = False
        selected = active = 1
        frame = 0
        first = True

        @contextmanager
        def taking(*_):
            yield proof, Mock()

        def press(button, _):
            nonlocal paused, selected, active, first
            if button == "plus":
                if paused:
                    active = selected
                else:
                    selected = active
                paused = not paused
                if first and failure == ("open-ack" if paused else "close-ack"):
                    first = False
                    raise RuntimeError(failure)
            else:
                self.assertTrue(paused)
                selected += 1 if button == "right" else -1

        def read(_ctx, _provider, expected):
            nonlocal first
            observed = {**(seats.COUNT_FOCUS if paused else seats.CLOSED), "boot": boot}
            if (first and failure == "close-read" and active == 3
                    and expected == {**seats.CLOSED, "boot": boot}):
                first = False
                raise RuntimeError(failure)
            self.assertTrue(all(observed.get(key) == value for key, value in expected.items()), observed)
            return observed

        def picture(label):
            if label == failure:
                raise RuntimeError(failure)

        def snapshot(*_args, **_kwargs):
            nonlocal frame
            frame += 1
            return training(frame, *(8, 2, 0, 1)[:active + 1])

        def poll(_ctx, check, **_kwargs):
            for _ in range(3):
                sample = snapshot()
                if check(sample):
                    return sample
            self.fail("native seat predicate never settled")

        def settings(_):
            return json.dumps(current).encode()

        def set_list(*_):
            current["menu"]["cpu_roster"] = ["changed"]

        def restore_lists(_ctx, before):
            current["menu"]["cpu_roster"] = json.loads(before)["menu"]["cpu_roster"]

        def set_slots(_ctx, count):
            current["menu"]["cycle_preload_slots"] = [1, 0] if count == 0 else [0, 1]

        ctx.press.side_effect = press
        ctx.shot.side_effect = picture
        baseline = json.dumps(initial).encode()
        with patch.object(seats, "taking", taking), patch.object(seats, "state", read), patch.object(
            seats.routes, "native_state", snapshot
        ), patch.object(seats.routes, "wait_native", poll), patch.object(
            roster, "evidence_start", return_value=(baseline, {"ui": {"boot": boot}})
        ), patch.object(roster, "settings", settings), patch.object(roster, "set_list", set_list), patch.object(
            roster, "restore_lists", restore_lists
        ), patch.object(roster, "evidence_end") as evidence_end, patch.object(preload, "slots", set_slots):
            with self.assertRaisesRegex(RuntimeError, failure):
                seats.run(ctx)
            evidence_end.assert_called_once()
        self.assertFalse(paused)
        self.assertEqual(active, 1)
        self.assertEqual(selected, 1)
        self.assertEqual(current, initial)
        self.assertEqual(set(proof["checkout_seats"]["fighters"]), {0, 1})
        self.assertIn("count_checkout", proof)

    def test_recovery_requires_native_focus_before_closing_pause(self):
        ctx = Mock()
        unknown = {**seats.COUNT_FOCUS, "focus.source": "unknown"}
        with patch.object(seats, "state", return_value=unknown), self.assertRaisesRegex(
                RuntimeError, "unqualified native UI"):
            seats.recover_count(ctx, {}, {0: 8, 1: 2}, "boot")
        ctx.press.assert_not_called()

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
