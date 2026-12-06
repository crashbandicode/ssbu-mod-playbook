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
