from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "library/packets/hw-ldn"), str(HERE / "library/packets/hw-btt"), str(HERE)]
import joined_panel


class JoinedPanelTests(unittest.TestCase):
    def test_post_match_proves_reset_focus_and_persistent_values_before_restoration(self):
        guest = MagicMock()
        events = []
        with (patch.object(joined_panel, "admit"),
              patch.object(joined_panel.routes, "_fetch_settings", return_value=b"starting settings"),
              patch.object(joined_panel.panel, "screen", side_effect=lambda c,k,n: events.append(("screen", n))),
              patch.object(joined_panel.panel, "tap", side_effect=lambda c,k: events.append(("tap",k)))):
            joined_panel.after({"guest":guest}, {}, b"starting settings", MagicMock())
        self.assertEqual(events, [("tap","plus"), ("screen",("leave","partners_selected")), ("tap","down"),
                                  ("screen",joined_panel.TWO), ("tap","right"), ("tap","up"), ("tap","left"),
                                  ("screen",joined_panel.ONE), ("tap","b")])

    def test_unrecognized_initial_partner_values_suppress_mutating_input(self):
        with (patch.object(joined_panel, "admit"), patch.object(joined_panel.routes, "_fetch_settings"),
              patch.object(joined_panel.panel, "tap") as tap,
              patch.object(joined_panel.panel, "screen", side_effect=RuntimeError("unknown focus")),
              self.assertRaisesRegex(RuntimeError,"unknown focus")):
            joined_panel.before({"guest":"owned"}, {}, MagicMock())
        tap.assert_called_once_with("owned","plus")


if __name__ == "__main__":
    unittest.main()
