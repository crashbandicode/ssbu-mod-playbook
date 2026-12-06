import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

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
