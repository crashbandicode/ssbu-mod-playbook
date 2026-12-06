"""The Dodge Staling claim requires a native return to the reset position."""

from contextlib import nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "library" / "packets" / "hw-cpu-vis"))

import rows_timing


def pair(frame, p1_x=-40, cpu_x=40):
    return [
        {"kind": 8, "frame": frame, "status": 0, "situation": 0, "x": p1_x, "y": 24, "dmg": 0},
        {"kind": 2, "frame": frame, "status": 0, "situation": 0, "x": cpu_x, "y": 24, "dmg": 0},
    ]


class DodgeReset(unittest.TestCase):
    def test_row_requires_a_real_return_before_sampling_off_after_reset(self):
        start = pair(10)
        before = pair(30)
        displaced = pair(40, -32)
        fresh = [(30, 34)] * 6
        staling = [(30, 34)] * 3 + [(43, 47)] * 3
        for after, passes in ((pair(50, -32), False), (pair(50, -39.5), False), (pair(50), True)):
            with self.subTest(after=after):
                ctx, mark, adjust = Mock(), Mock(), Mock()
                proof = {"samples": {}}

                def reset(_ctx, read):
                    # Both actors remain at zero damage, even if the last chord was dropped.
                    return [start, pair(20), after][reset_mock.call_count - 1]

                with (patch.object(rows_timing, "taking", return_value=nullcontext((proof, mark))),
                      patch.object(rows_timing, "restoring", return_value=nullcontext(adjust)),
                      patch.object(rows_timing, "roles", return_value=before),
                      patch.object(rows_timing, "action_positions", side_effect=[before, displaced]),
                      patch.object(rows_timing, "reset", side_effect=reset) as reset_mock,
                      patch.object(rows_timing, "dodge_series", side_effect=[fresh, staling, fresh]) as series):
                    if passes:
                        rows_timing.dodge_staling(ctx)
                        self.assertEqual(series.call_count, 3)
                    else:
                        with self.assertRaisesRegex(ValueError, r"L\+R\+A did not restore"):
                            rows_timing.dodge_staling(ctx)
                        self.assertEqual(series.call_count, 2)
                ctx.stick.assert_called_once()
                self.assertEqual(proof["reset_witness"]["displaced"], displaced)
                self.assertEqual(proof["reset_witness"]["restored"], after)


if __name__ == "__main__":
    unittest.main()
