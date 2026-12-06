"""Exercise stock Training menu-open timeout admission and the single resend."""

from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes
from test_native_picker import native, snapshot


class MenuOpenRetry(unittest.TestCase):
    def attempt(self, *, closed=None, ui=None, second_opens=True, failure=None, until=12):
        native_ui = native(2, screen="training", **{"screen.context": "training", "pause.open": "no"})
        initial = self.menu(1, frame=10)
        timed_out = False
        sent = []
        now = 0.

        def read(provider, cap):
            nonlocal now, timed_out
            if provider == "ssbu.ui":
                if isinstance(ui, Exception):
                    raise ui
                return ui or native(3, screen="training", **{"screen.context": "training", "pause.open": "no"})
            self.assertEqual(provider, "tr.menu")
            if not sent:
                return initial
            if len(sent) == 2 and second_opens:
                return self.menu(2, frame=40, opened=True)
            if len(sent) == 1 and timed_out:
                if isinstance(closed, Exception):
                    raise closed
                return closed or self.menu(1, frame=30)
            timed_out = True
            now += cap
            raise RuntimeError("no fenced bridge reply for state tr.menu: final read timed out")

        def send(macro, *, until):
            sent.append((macro, until))

        io = Mock()
        metrics = {"stalls": [], "retries": 0}
        io.ctx = SimpleNamespace(runner=SimpleNamespace(setup_metrics=metrics))
        io.read.side_effect = read
        io.send.side_effect = send
        with (patch.object(routes.time, "monotonic", side_effect=lambda: now),
              patch.object(routes, "_wait_training_owner", return_value=native_ui),
              patch.object(routes, "_armed_native_sample", return_value=native_ui),
              patch.object(routes, "_bridge_tail", return_value=""),
              patch.object(routes, "_append_stall") as stalls):
            if failure:
                with self.assertRaisesRegex(RuntimeError, failure):
                    routes._open_menu(io, until, None)
            else:
                observed, _ = routes._open_menu(io, until, None)
                self.assertEqual(observed.values["open"], "1")
        self.assertEqual(stalls.call_count, max(0, len(sent) - 1))
        self.assertEqual(metrics["retries"], stalls.call_count)
        return sent

    @staticmethod
    def menu(rev, *, frame, opened=False, epoch=1, **extra):
        sample = snapshot("tr.menu", rev, {
            "scene": "training", "open": str(int(opened)), "keyboard": "0",
            "recording.popup.open": "0", "game.running": "0", **extra,
        }, epoch)
        sample.block["frame"] = frame
        return sample

    def test_dropped_chord_resends_once_within_original_deadline(self):
        self.assertEqual(self.attempt(), [("tr-menu-open", 12)] * 2)

    def test_second_dropped_chord_cannot_send_a_third(self):
        self.assertEqual(self.attempt(second_opens=False, failure="no fenced bridge reply"),
                         [("tr-menu-open", 12)] * 2)

    def test_expired_original_deadline_does_not_resend(self):
        self.assertEqual(self.attempt(until=2, failure="no fenced bridge reply"), [("tr-menu-open", 2)])

    def test_late_open_is_accepted_without_a_resend(self):
        self.assertEqual(self.attempt(closed=self.menu(2, frame=30, opened=True)), [("tr-menu-open", 12)])

    def test_missing_fresh_menu_reply_does_not_resend(self):
        offline = RuntimeError("no fenced bridge reply for state tr.menu: capture ended")
        self.assertEqual(self.attempt(closed=offline, failure="capture ended"), [("tr-menu-open", 12)])

    def test_missing_native_ui_reply_does_not_resend(self):
        offline = RuntimeError("no fenced bridge reply for state ssbu.ui: capture ended")
        self.assertEqual(self.attempt(ui=offline, failure="capture ended"), [("tr-menu-open", 12)])

    def test_active_popup_or_practice_game_does_not_resend(self):
        for key in ("recording.popup.open", "game.running"):
            with self.subTest(key=key):
                menu = self.menu(1, frame=30, **{key: "1"})
                self.assertEqual(self.attempt(closed=menu, failure="ordinary closed"),
                                 [("tr-menu-open", 12)])

    def test_replayed_closed_menu_frame_does_not_resend(self):
        self.assertEqual(self.attempt(closed=self.menu(1, frame=10), failure="no fresh"),
                         [("tr-menu-open", 12)])

    def test_unknown_or_changed_owner_does_not_resend(self):
        for owner in ("unknown", "tr.menu"):
            with self.subTest(owner=owner):
                ui = native(3, screen="training", **{"screen.context": "training", "pause.open": "no",
                                                    "input.owner": owner})
                self.assertEqual(self.attempt(ui=ui, failure="native Training input owner"),
                                 [("tr-menu-open", 12)])

    def test_boot_or_connection_change_does_not_resend(self):
        first = self.menu(1, frame=30)
        first.block["boot"] = "0x0000000000000002"
        for latest, error in ((first, "bridge boot changed"),
                              (self.menu(1, frame=30, epoch=2), "bridge connection changed")):
            with self.subTest(error=error):
                self.assertEqual(self.attempt(closed=latest, failure=error), [("tr-menu-open", 12)])


if __name__ == "__main__":
    unittest.main()
