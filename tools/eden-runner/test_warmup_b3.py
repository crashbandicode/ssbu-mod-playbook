from contextlib import nullcontext
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

PACKETS = Path(__file__).resolve().parent / "library" / "packets"
sys.path[:0] = [str(PACKETS / packet) for packet in ("hw-roster", "tr-smoke")]

import warmup_b3


class WarmupNoticeTests(unittest.TestCase):
    def sample(self, capacity, full, before, sequence):
        arm = {"capacity": capacity, "full": full, "fighter": "P1", "closed_monotonic": 10}
        times = iter(range(10, 29))
        menus = iter(sequence)

        def next_menu(*args, **kwargs):
            body = next(menus, "")
            return {"notice.header": "Fighters", "notice.body": body}

        clock = SimpleNamespace(monotonic=lambda: next(times), sleep=lambda _: None)
        with patch.object(warmup_b3, "time", clock), patch.object(warmup_b3.roster, "menu", next_menu):
            return warmup_b3._notice_after_edit(Mock(), arm, {"body": before}), arm

    def test_each_arm_uses_native_demand_instead_of_ready_badge_count(self):
        ctx = Mock()
        for full, needed, expected_cap in ((False, 6, 7), (True, 7, 7)):
            with self.subTest(full=full):
                arm = {"full": full}
                menus = [
                    {"notice.header": "Fighters", "notice.body": "Ready 6/6", "ack": "350"},
                    {"notice.header": "Fighters", "notice.body":
                     f"Ready 6/6 · Ready Fighters 5/{needed}: {needed - 5} "
                     f"{'stays' if needed == 6 else 'stay'} cold"},
                    {"notice.header": "Fighters", "notice.body": "Ready 6/6", "ack": "368"},
                ]
                clock = SimpleNamespace(monotonic=iter(range(28)).__next__, sleep=Mock())
                budget = [int(n + 2 == expected_cap) for n in range(11)]
                saved = json.dumps({"menu": {"cycle_preload_ready_fighters": budget}})
                with (patch.object(warmup_b3, "time", clock),
                      patch.object(warmup_b3.roster, "menu", side_effect=menus),
                      patch.object(warmup_b3.roster, "settings", return_value=saved),
                      patch.object(warmup_b3.preload, "loading_choice") as choice):
                    warmup_b3._prepare_capacity(ctx, arm)
                self.assertEqual(arm["capacity"], expected_cap)
                self.assertEqual(arm["demand_before_edit"], needed)
                self.assertIn(f"Ready Fighters 5/{needed}", arm["capacity_probe"]["body"])
                self.assertEqual(arm["before_notice"]["body"], "Ready 6/6")
                self.assertEqual([item.args[-1] for item in choice.call_args_list],
                                 [3, expected_cap - 2])

    def test_unchanged_ready_badge_cannot_admit_an_arm(self):
        for full in (False, True):
            with self.subTest(full=full):
                arm = {"full": full}
                clock = SimpleNamespace(monotonic=iter(range(28)).__next__, sleep=Mock())
                stale = {"notice.header": "Fighters", "notice.body": "Ready 6/6", "ack": "368"}
                with (patch.object(warmup_b3, "time", clock),
                      patch.object(warmup_b3.roster, "menu", return_value=stale),
                      patch.object(warmup_b3.preload, "loading_choice") as choice,
                      self.assertRaisesRegex(RuntimeError, "current Ready Fighters demand")):
                    warmup_b3._prepare_capacity(Mock(), arm)
                choice.assert_called_once()
                self.assertNotIn("before_notice", arm)

    def test_warm_notice_records_loading_and_ready_before_cycle(self):
        result, arm = self.sample(6, False, "Ready 2/2", [
            "Ready 2/2", "Loading 2/3", "Ready 3/3"
        ])
        self.assertEqual(result["body"], "Ready 3/3")
        self.assertEqual([n["body"] for n in arm["after_close_notices"]],
                         ["Ready 2/2", "Loading 2/3", "Ready 3/3"])

    def test_warm_requires_one_new_ready_body(self):
        for invalid in ("Ready 2/2", "Ready 2/3", "Ready 4/4"):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(RuntimeError, "fresh pre-press"):
                    self.sample(6, False, "Ready 2/2", ["Loading 1/3", invalid])

    def test_cold_requires_one_cold_fighter_at_measured_capacity(self):
        cold = "Ready 3/3 · Ready Fighters 5/6: 1 stays cold"
        result, _ = self.sample(5, True, "Ready 3/3", ["Ready 3/3", cold])
        self.assertEqual(result["body"], cold)
        for before, invalid in ((cold, cold), ("Ready 3/3", "Ready Fighters 4/5: 1 stays cold"),
                                ("Ready 3/3", "Loaded 3/4 (1 waiting for memory)")):
            with self.subTest(before=before, invalid=invalid):
                with self.assertRaisesRegex(RuntimeError, "fresh pre-press"):
                    self.sample(5, True, before, [invalid])


class WarmupCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.ctx = Mock()
        self.baseline_menu = {
            "player_character": [0, 1],
            "player_roster": [1, 0, 0, 0, 0],
            "cpu_roster": [1, 0, 0, 0, 0],
            "trio_practice": [0, 1],
            "cycle_preload_slots": [0, 0, 0, 1],
            "cycle_preload_ready_fighters": [0, 1],
            "cycle_preload_sources": [0, 0, 1],
        }
        self.evidence = {"ui": {"boot": "0x123"}}
        catalog = [{"kind": 0}, {"kind": 8}]
        table = patch.object(warmup_b3.routes, "tables", return_value={"roster_catalog": catalog})
        self.start = Mock(side_effect=lambda _: (json.dumps({"menu": self.baseline_menu}).encode(), self.evidence))
        calls = Mock()
        self.calls = calls
        self.controls = [
            table,
            patch.object(warmup_b3.routes, "fighter_entry", return_value={"kind": 8}),
            patch.object(warmup_b3.routes, "tr_close", calls.close),
            patch.object(warmup_b3.routes, "_save", calls.save),
            patch.object(warmup_b3.preload, "slots", calls.slots),
            patch.object(warmup_b3.preload, "loading_choice", calls.choice),
            patch.object(warmup_b3.roster, "evidence_start", self.start),
            patch.object(warmup_b3.roster, "evidence_end", calls.end),
            patch.object(warmup_b3.roster, "set_list", calls.set_list),
            patch.object(warmup_b3.roster, "swapping", calls.swapping),
            patch.object(warmup_b3.roster, "cycle", calls.cycle),
            patch.object(warmup_b3.roster, "pick", calls.pick),
            patch.object(warmup_b3.roster, "restore_lists", calls.restore_lists),
            patch.object(warmup_b3.film, "take", return_value=nullcontext(Mock())),
            patch.object(warmup_b3, "_arm", calls.arm),
        ]
        for control in self.controls:
            control.start()
            self.addCleanup(control.stop)

    def test_alternate_or_missing_saved_player_choice_refuses_before_mutation(self):
        for selector in ([1, 0], None):
            with self.subTest(selector=selector):
                self.baseline_menu["player_character"] = selector
                with self.assertRaisesRegex(RuntimeError, "saved ordinary Pikachu selector"):
                    warmup_b3.cycle_warmup(self.ctx)
        self.assertEqual(self.calls.mock_calls, [])

    def test_write_failure_only_propagates_after_exact_checkout(self):
        original = OSError("receipt write failed")
        self.calls.save.side_effect = original
        with self.assertRaises(OSError) as raised:
            warmup_b3.cycle_warmup(self.ctx)
        self.assertIs(raised.exception, original)
        baseline = json.dumps({"menu": self.baseline_menu}).encode()
        self.assertEqual(self.calls.mock_calls[-10:], [
            call.close(self.ctx), call.slots(self.ctx, 0), call.pick(self.ctx, 0, "Pikachu"),
            call.restore_lists(self.ctx, baseline),
            call.choice(self.ctx, "cycle_preload_ready_fighters", 1),
            call.choice(self.ctx, "cycle_preload_sources", 2),
            call.choice(self.ctx, "cycle_preload_slots", 3), call.swapping(self.ctx, False),
            call.end(self.ctx, baseline, self.evidence),
            call.save(self.ctx, "fighters-cycle-warmup", self.evidence),
        ])

    def test_original_failure_keeps_checkout_and_evidence_errors(self):
        original = RuntimeError("notice missing")
        self.calls.arm.side_effect = original
        self.calls.pick.side_effect = RuntimeError("native picker lost")
        self.calls.save.side_effect = OSError("receipt write failed")
        with self.assertRaises(RuntimeError) as raised:
            warmup_b3.cycle_warmup(self.ctx)
        self.assertIs(raised.exception, original)
        self.assertIn("native picker lost", self.evidence["restore_failure"])
        self.assertTrue(any("native picker lost" in note for note in original.__notes__))
        self.assertTrue(any("receipt write failed" in note for note in original.__notes__))
        self.calls.save.assert_called_once()
        self.ctx.log.assert_called_once_with({
            "row": "fighters-cycle-warmup", "restore_failure": repr(self.calls.pick.side_effect),
            "receipt_error": repr(self.calls.save.side_effect),
        })
