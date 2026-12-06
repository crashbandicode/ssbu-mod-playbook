"""Offline checks for the shield readout and Deluxe shortcut procedures."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, call, patch

PACKETS = Path(__file__).resolve().parent / "library/packets"
for name in ("tr-smoke", "hw-cpu-vis"):
    sys.path.insert(0, str(PACKETS / name))

import rows_menu_b3 as rows
import rows_timing


class ShieldReadoutTests(unittest.TestCase):
    @staticmethod
    def sample(frame, player, cpu, damage=0):
        return [{"frame": frame, "status": player, "dmg": 0},
                {"frame": frame, "status": cpu, "dmg": damage}]

    def test_requires_new_shieldstun_after_the_named_move(self):
        sequence = [self.sample(101, 0, 28), self.sample(103, 42, 28),
                    self.sample(108, 42, 30), self.sample(112, 0, 28)]
        self.assertEqual(rows.shield_contact(sequence, 42),
                         {"attack_frame": 103, "shieldstun_frame": 108})

    def test_rejects_whiff_damage_stale_and_wrong_move(self):
        shield = self.sample(101, 0, 28)
        for suffix in ([self.sample(103, 42, 28)],
                       [self.sample(103, 42, 30, 1)],
                       [self.sample(100, 42, 30)],
                       [self.sample(103, 39, 30)],
                       [self.sample(102, 0, 30), self.sample(105, 42, 28)]):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                rows.shield_contact([shield, *suffix], 42)

    def test_forward_tilt_holds_direction_through_mapped_attack_and_sampling(self):
        for facing in (1, -1):
            with self.subTest(facing=facing):
                ctx = Mock()
                timeline = Mock()
                timeline.attach_mock(ctx.call, "dispatch")
                start = self.sample(101, 0, 28)
                start[0]["lr"] = facing
                motion = [self.sample(103, 42, 28), self.sample(108, 42, 30)]
                read = Mock()

                def add_samples(_ctx, samples, _read, _seconds):
                    samples.extend(motion)

                with (patch.object(rows.routes, "on_switch", return_value=False),
                      patch.object(rows.time, "sleep") as sleep,
                      patch.object(rows, "observe", side_effect=add_samples) as observe):
                    timeline.attach_mock(sleep, "wait")
                    timeline.attach_mock(observe, "sample")
                    samples = rows.shield_attack(ctx, 42, start, read)

                self.assertEqual(timeline.mock_calls, [
                    call.dispatch("input.stick", {"stick": "left", "x": .45 * facing,
                                                  "y": 0, "lease_ms": 1300}),
                    call.wait(.25),
                    call.dispatch("input.button", {"button": "a", "state": "tap",
                                                   "duration_ms": 250, "lease_ms": 550}),
                    call.sample(ctx, motion, read, .5),
                    call.dispatch("input.stick", {"stick": "left", "x": 0, "y": 0, "lease_ms": 100}),
                ])
                self.assertEqual(samples, motion)
                self.assertEqual(rows.shield_contact([start, *samples], 42),
                                 {"attack_frame": 103, "shieldstun_frame": 108})

    def test_neutral_air_waits_for_the_fenced_air_situation(self):
        ctx = Mock()
        grounded = [{"frame": 101, "situation": 0}, {}]
        airborne = [{"frame": 102, "situation": 2}, {}]
        with patch.object(rows, "tap_action") as tap:
            samples = rows.shield_attack(ctx, 54, [{"lr": 1}], Mock(side_effect=[grounded, airborne]))
        self.assertEqual(samples, [grounded, airborne])
        self.assertEqual([call.args[1] for call in tap.call_args_list], ["jump", "attack"])

    def test_forward_smash_uses_sealed_macro_and_measured_switch_attack(self):
        for physical, expected in ((False, "cpu-smash-right"), (True, "cpu-smash-right-y")):
            with self.subTest(physical=physical):
                ctx = Mock()
                with (patch.object(rows.routes, "on_switch", return_value=physical),
                      patch.object(rows, "action_button", return_value="y") as binding):
                    self.assertEqual(rows.shield_attack(ctx, 47, [{"lr": 1}], Mock()), [])
                ctx.play.assert_called_once_with(expected, among=rows.SMASH_SEGMENTS)
                if physical:
                    binding.assert_called_once_with(ctx, "attack")
                else:
                    binding.assert_not_called()

    def test_partial_shield_roster_setup_returns_to_the_admitted_fixture(self):
        ctx = Mock()
        baseline = [1, 0]
        with (patch.object(rows, "roles", return_value=[{}, {"kind": 6}]) as roles,
              patch.object(rows, "settings", side_effect=[{"cpu_character": baseline},
                                                         {"cpu_character": [0, 1]},
                                                         {"cpu_character": baseline}]),
              patch.object(rows.routes, "_roster_value", return_value=baseline) as admitted,
              patch.object(rows, "select_train", side_effect=RuntimeError("lost CSS witness")) as start,
              patch.object(rows.routes, "reach_training") as recover,
              patch.object(rows.routes, "set_cpu") as restore,
              self.assertRaisesRegex(RuntimeError, "lost CSS witness")):
            rows.on_shield_timing(ctx)
        admitted.assert_called_once_with({"menu": {"cpu_character": baseline}}, "cpu_character", 6)
        start.assert_called_once_with(ctx, "Training", ("Mario", "Mario"))
        recover.assert_called_once_with(ctx, p1="Pikachu", cpu="Link", stage="Battlefield", cap=210)
        restore.assert_called_once_with(ctx, "Link")
        self.assertEqual(roles.call_count, 3)

    def test_partial_shield_speed_setup_recovers_before_returning_roster(self):
        ctx = Mock()
        baseline = [1, 0]
        events = []

        def partial_speed(_ctx, _direction, _expect, on_open=None):
            if on_open:
                on_open()
            raise RuntimeError("lost speed witness")

        with (patch.object(rows, "roles", return_value=[{}, {"kind": 6}]),
              patch.object(rows, "settings", return_value={"cpu_character": baseline}),
              patch.object(rows.routes, "_roster_value", return_value=baseline),
              patch.object(rows, "select_train"),
              patch.object(rows, "taking", return_value=nullcontext(({"samples": {}}, Mock()))),
              patch.object(rows, "restoring", return_value=nullcontext(Mock())),
              patch.object(rows_timing, "speed", side_effect=partial_speed),
              patch.object(rows, "speed", side_effect=partial_speed, create=True),
              patch.object(rows_timing, "normal_speed", side_effect=lambda *_a, **_kw: events.append("x1")) as normal,
              patch.object(rows.routes, "reach_training", side_effect=lambda *_a, **_kw: events.append("roster")),
              patch.object(rows, "reset") as start_move,
              self.assertRaisesRegex(RuntimeError, "lost speed witness")):
            rows.on_shield_timing(ctx)
        normal.assert_called_once_with(ctx, restore=True)
        self.assertEqual(events, ["x1", "roster"])
        start_move.assert_not_called()


class DeluxeInputTests(unittest.TestCase):
    def test_negative_observation_checks_closed_popup_before_and_after_release(self):
        ctx = Mock()
        closed = {"scene": "training", "open": "0", "recording.popup.open": "0"}
        with patch.object(rows, "state", return_value={**closed, "recording.popup.open": "1"}):
            with self.assertRaisesRegex(ValueError, "Recording"):
                rows.deluxe_closed(ctx)
        with patch.object(rows, "state", return_value=closed) as state:
            self.assertEqual(rows.deluxe_closed(ctx), closed)
            state.assert_called_once_with(ctx, "tr.menu", {"scene": "training"})

    def test_deluxe_chords_keep_shoulders_held_through_the_full_direction_pulse(self):
        for action, shoulders, direction in ((rows.deluxe_toggle, ("l", "r"), "down"),
                                              (rows.recording_chord, ("zr",), "right")):
            with self.subTest(action=action.__name__):
                events = []
                ctx = Mock()

                @contextmanager
                def held(_ctx, *buttons):
                    events.append(("press", buttons))
                    try:
                        yield
                    finally:
                        events.append(("release", buttons))

                ctx.press.side_effect = lambda button, duration: events.append(("pulse", button, duration))
                with patch.object(rows, "held", held), patch.object(rows.time, "sleep"):
                    action(ctx)
                self.assertEqual(events, [("press", shoulders),
                                          ("pulse", direction, 100),
                                          ("release", shoulders)])
                ctx.call.assert_not_called()

    def test_full_deluxe_course_requires_the_actual_hidden_control(self):
        for expected in (True, False):
            with self.subTest(hidden_opens=expected):
                self.exercise_deluxe(expected)

    def exercise_deluxe(self, opens_when_hidden):
        ctx = Mock()
        events = []
        view = -1
        popup = False

        @contextmanager
        def taking(_ctx, _row, _cap):
            yield {}, lambda _label: None

        @contextmanager
        def held(_ctx, *buttons):
            events.append(("hold", buttons))
            yield

        def cycle(_ctx):
            nonlocal view
            view += 1
            events.append(("page", view))

        def tap(_ctx, key, _duration=88):
            nonlocal popup
            if key == "right":
                popup = view == 6 and opens_when_hidden
            elif key == "b":
                popup = False
            events.append(("tap", key))

        ctx.press.side_effect = lambda key, duration: tap(ctx, key, duration)

        def state(_ctx, provider, wanted):
            current = {**rows.MENU, rows.POPUP: str(int(popup))} if provider == "tr.menu" else rows.TRAINING
            if any(current.get(k) != v for k, v in wanted.items()):
                raise ValueError("Recorded provider never reached the expected state")
            return current

        with (patch.object(rows, "taking", taking), patch.object(rows, "state", state),
              patch.object(rows, "held", held), patch.object(rows, "tap", tap),
              patch.object(rows, "deluxe_toggle", cycle), patch.object(rows.time, "sleep"),
              patch.object(rows, "settings", return_value={"recording_popup": [int(i in (7, 11)) for i in range(16)]})):
            if not opens_when_hidden:
                with self.assertRaisesRegex(ValueError, "expected state"):
                    rows.deluxe_menu_input(ctx)
                return
            proof = rows.deluxe_menu_input(ctx)
        self.assertEqual(proof["while_deluxe"][rows.POPUP], "0")
        self.assertEqual(proof["after_deluxe_chord"][rows.POPUP], "0")
        self.assertEqual(proof["hidden_control"][rows.POPUP], "1")
        self.assertEqual(proof["closed"][rows.POPUP], "0")
        self.assertEqual([value for action, value in events if action == "tap"],
                         ["right", "left", "left", "right", "b"])
