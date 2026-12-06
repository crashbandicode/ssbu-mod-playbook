from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "library/packets/hw-ldn"), str(HERE / "library/packets/hw-btt"), str(HERE)]
import joined_panel
import joined_speed


class JoinedPanelTests(unittest.TestCase):
    def test_failed_match_restores_witnessed_two_attacking_partners(self):
        guest = MagicMock()
        guest.shot.return_value = "focus.png"
        guest.runner.still_records = {"focus.png": {"status": "fresh"}}
        distance = {name: 0 for name in joined_panel.TWO}
        write = MagicMock()
        with (patch.object(joined_panel, "admit"),
              patch.object(joined_panel.panel, "screen"),
              patch.object(joined_panel.panel, "caption_distances", return_value=distance),
              patch.object(joined_panel.panel, "tap") as tap,
              patch.object(joined_panel.time, "sleep"),
              patch.object(joined_panel.routes, "_fetch_settings", return_value=b"preserved")):
            joined_panel.restore_after_error({"guest": guest}, {}, b"preserved", write)
        self.assertEqual([call.args[1] for call in tap.call_args_list], ["plus", "right", "up", "left", "b"])

    def test_speed_cleanup_fences_initial_and_final_native_choices(self):
        guest = MagicMock()
        sent = []

        def popup(_guest, direction, steps, opening, selected):
            opening()
            sent.append((direction, steps))
            selected()

        with (patch.object(joined_speed, "read_speed", return_value={"mode": "1/2"}),
              patch.object(joined_speed, "popup_state", side_effect=[{"mode": "1/2"}, {"mode": "x1"}, {"mode": "1/4"}]),
              patch.object(joined_speed.joined_panel, "admit"),
              patch.object(joined_speed.routes, "waiting_speed_popup", side_effect=popup)):
            visit = {"boots": {"guest": "boot"}}
            joined_speed.restore_after_error({"guest": guest}, visit, "x1", MagicMock())
            with self.assertRaisesRegex(RuntimeError, "changed before cleanup input"):
                joined_speed.restore_after_error({"guest": guest}, visit, "x1", MagicMock())
        self.assertEqual(sent, [("right", 2)])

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
