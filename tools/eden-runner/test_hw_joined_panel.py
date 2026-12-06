from hashlib import sha256
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "library/packets/hw-ldn"), str(HERE / "library/packets/hw-btt"), str(HERE)]
import joined_panel
import joined_speed


class JoinedPanelTests(unittest.TestCase):
    @staticmethod
    def member(role, **changes):
        return {"name": "ssbu.ui", "filtered": False, "boot": "0x000000000000000" + ("1" if role == "host" else "2"),
                "values": {"screen": "ldn.waiting", "observation.active": "yes", "ldn.role": role,
                           "input.owner": "native", "input.ready": "yes", "dialog": "none",
                           "room.go": "yes", "ldn.request_pending": "no", "ldn.net.nodes": "2/8",
                           "ldn.net.key": "12345678", "ldn.net.bssid": "123456789012",
                           "ldn.net.session": "01234567890123456789012345678901", **changes}}

    def test_guest_unknown_owner_does_not_authorize_plus(self):
        host, guest = MagicMock(), MagicMock()
        host_ui = self.member("host")
        guest_ui = self.member("guest", **{"input.owner": "unknown"})
        visit = joined_panel.paired.joined(host_ui, guest_ui)
        menus = ({"open": "0", "keyboard": "0", "scene": "lobby"},
                 {"game": "none", "phase": "idle"})
        with (patch.object(joined_panel.paired, "_ui", side_effect=[host_ui, guest_ui]),
              patch.object(joined_panel.routes, "BridgePickerIO") as io,
              patch.object(joined_panel.panel, "tap") as tap,
              self.assertRaisesRegex(RuntimeError, "ownership is unconfirmed")):
            io.return_value.read.side_effect = [
                MagicMock(block={"boot": guest_ui["boot"], "filtered": False, "values": values})
                for values in menus
            ]
            joined_panel.before({"host": host, "guest": guest}, visit, MagicMock())
        tap.assert_not_called()

    def test_failed_match_restores_witnessed_two_attacking_partners(self):
        guest = MagicMock()
        ready = MagicMock()
        with (patch.object(joined_panel, "admit"),
              patch.object(joined_panel, "recovery_picture",
                           side_effect=[set(), set(joined_panel.TWO), set(joined_panel.ONE)]),
              patch.object(joined_panel.panel, "tap") as tap,
              patch.object(joined_panel.routes, "_fetch_settings", return_value=b"preserved")):
            joined_panel.restore_after_error({"guest": guest}, {},
                                             {"settings": b"preserved", "changed": True},
                                             MagicMock(), ready=ready)
        ready.assert_called_once_with()
        self.assertEqual([call.args[1] for call in tap.call_args_list], ["plus", "right", "up", "left", "b"])

    def test_lost_right_ack_restores_the_open_two_stop_panel_without_plus(self):
        guest = MagicMock()
        armed = []
        events = []
        ready = MagicMock(side_effect=AssertionError("an open panel cannot supply Ready"))

        def tap(_guest, button):
            events.append(button)
            if button == "right":
                raise RuntimeError("lost Right acknowledgement")

        with (patch.object(joined_panel, "admit"),
              patch.object(joined_panel.routes, "_fetch_settings", return_value=b"preserved"),
              patch.object(joined_panel.panel, "screen"),
              patch.object(joined_panel.panel, "tap", side_effect=tap),
              patch.object(joined_panel, "recovery_picture",
                           side_effect=[set(joined_panel.TWO_STOP), set(joined_panel.ONE)])):
            with self.assertRaisesRegex(RuntimeError, "lost Right"):
                joined_panel.before({"guest": guest}, {}, MagicMock(), preserve=armed.append)
            self.assertTrue(armed[0]["changed"])
            joined_panel.restore_after_error({"guest": guest}, {}, armed[0], MagicMock(), ready=ready)
        self.assertEqual(events, ["plus", "right", "left", "b"])
        ready.assert_not_called()

    def test_open_panel_recovery_requires_guest_ownership_at_the_picture_and_each_press(self):
        for unknown_at, expected in ((1, []), (3, []), (4, ["left"]), (None, ["left", "b"])):
            with self.subTest(unknown_at=unknown_at), TemporaryDirectory() as root:
                host, guest = MagicMock(), MagicMock()
                host_ui = self.member("host")
                guest_ui = self.member("guest")
                visit = joined_panel.paired.joined(host_ui, guest_ui)
                buttons = []
                guest_reads = 0

                def ui(seat):
                    nonlocal guest_reads
                    if seat is host:
                        return host_ui
                    guest_reads += 1
                    values = guest_ui["values"].copy()
                    if unknown_at is not None and guest_reads >= unknown_at:
                        values.update({"input.owner": "unknown", "input.ready": "unknown", "dialog": "unknown"})
                    return {**guest_ui, "frame": 11, "values": values}

                def read(name, cap):
                    values = ({"open": "0", "keyboard": "0", "scene": "lobby"} if name == "tr.menu"
                              else {"game": "none", "phase": "idle"})
                    return MagicMock(block={"boot": guest_ui["boot"], "filtered": False, "values": values})

                raw = b"registered open stock panel at frame eleven"
                still = Path(root) / "panel.png"
                still.write_bytes(raw)
                guest.shot.return_value = still
                guest.runner._still_record.return_value = {
                    "status": "fresh", "boot": guest_ui["boot"], "frame": 11, "sha256": sha256(raw).hexdigest()}
                ready = MagicMock(side_effect=AssertionError("panel already open"))
                with (patch.object(joined_panel.paired, "_ui", side_effect=ui),
                      patch.object(joined_panel.routes, "BridgePickerIO") as io,
                      patch.object(joined_panel.time, "sleep"),
                      patch.object(joined_panel.panel, "caption_distances", side_effect=lambda *_:
                                   dict.fromkeys(joined_panel.ONE if buttons else joined_panel.TWO_STOP, 0)),
                      patch.object(joined_panel.panel, "tap", side_effect=lambda _, button: buttons.append(button)),
                      patch.object(joined_panel.routes, "_fetch_settings", return_value=b"original")):
                    io.return_value.read.side_effect = read
                    def recover():
                        joined_panel.restore_after_error({"host": host, "guest": guest}, visit,
                                                         {"changed": True, "settings": b"original"},
                                                         MagicMock(), ready=ready)
                    if unknown_at is None:
                        recover()
                    else:
                        with self.assertRaisesRegex(RuntimeError, "ownership is unconfirmed"):
                            recover()
                self.assertEqual(buttons, expected)
                ready.assert_not_called()

    def test_recovery_picture_must_match_current_boot_frame_and_digest(self):
        guest = MagicMock()
        state = {"boot": "guest", "frame": 10, "values": {"screen": "ldn.waiting", "screen.gen": "2"}}
        raw = b"retained stock panel receipt"
        receipt = {"status": "fresh", "boot": "guest", "frame": 11, "sha256": sha256(raw).hexdigest()}
        with TemporaryDirectory() as root:
            still = Path(root) / "panel.png"
            still.write_bytes(raw)
            guest.shot.return_value = still
            for change in ({}, {"boot": "old"}, {"frame": 9}, {"sha256": "different"}):
                guest.runner._still_record.return_value = {**receipt, **change}
                with (self.subTest(change=change),
                      patch.object(joined_panel, "admit", side_effect=[state, {**state, "frame": 12}]),
                      patch.object(joined_panel.time, "sleep"),
                      patch.object(joined_panel.panel, "caption_distances",
                                   return_value=dict.fromkeys(joined_panel.TWO_STOP, 0)) as captions):
                    if change:
                        with self.assertRaisesRegex(RuntimeError, "focus picture is unavailable"):
                            joined_panel.recovery_picture({"guest": guest}, {}, "cleanup", MagicMock())
                        captions.assert_not_called()
                    else:
                        self.assertEqual(
                            joined_panel.recovery_picture({"guest": guest}, {}, "cleanup", MagicMock()),
                            set(joined_panel.TWO_STOP),
                        )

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

    def test_post_match_requires_original_native_x1_not_only_faster_callbacks(self):
        for mode in ("2/3", "x1"):
            with (self.subTest(mode=mode),
                  patch.object(joined_speed, "measurement", return_value={"callbacks_per_second": 40}),
                  patch.object(joined_speed, "read_speed", return_value={"mode": mode}) as read):
                seats, visit, write = {"guest": MagicMock()}, {}, MagicMock()
                if mode == "x1":
                    joined_speed.after(seats, visit, {"callbacks_per_second": 30}, write)
                else:
                    with self.assertRaisesRegex(RuntimeError, "original x1"):
                        joined_speed.after(seats, visit, {"callbacks_per_second": 30}, write)
                read.assert_called_once_with(seats, visit, picture="joined-speed-after-stock-match")
                write.assert_any_call("speed-returned-popup", {"mode": mode})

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
        guest = MagicMock()
        with (patch.object(joined_panel, "admit"), patch.object(joined_panel.routes, "_fetch_settings"),
              patch.object(joined_panel.panel, "tap") as tap,
              patch.object(joined_panel.panel, "screen", side_effect=RuntimeError("unknown focus")),
              self.assertRaisesRegex(RuntimeError,"unknown focus")):
            joined_panel.before({"guest": guest}, {}, MagicMock())
        tap.assert_called_once_with(guest, "plus")


if __name__ == "__main__":
    unittest.main()
