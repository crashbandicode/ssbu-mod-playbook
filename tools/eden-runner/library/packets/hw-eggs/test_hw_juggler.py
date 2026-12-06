"""The physical Juggler witnesses separate neutral landings from player hits."""
from contextlib import nullcontext
import hashlib
from pathlib import Path
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, patch

packet = Path(__file__).resolve().parent
sys.path[:0] = [str(packet), str(packet.parent / "tr-smoke"), str(packet.parents[2])]
import hw_juggler
from hw_juggler import landed, positive_contact


DEFAULT = {"wizard.step": "preview", "wizard.x": "0", "wizard.y": "76.5",
           "wizard.player.x": "0", "wizard.player.y": "0", "wizard.value": "60"}


class JugglerWitnesses(unittest.TestCase):
    def test_idle_landing_requires_zero_hits_and_measured_airtime(self):
        state = dict(phase="result", attempts="1", hits="0", best="19",
                     **{"last.outcome":"landed", "attempt.frames":"19"})
        self.assertTrue(landed(state))
        for key, value in (("phase","live"), ("attempts","0"), ("hits","2"), ("last.outcome","ko"),
                           ("attempt.frames","0"), ("best","0")):
            self.assertFalse(landed({**state, key:value}))

    def test_hit_and_damage_must_share_the_launched_attempt(self):
        live = {"phase":"live", "attempts":"2", "hits":"0"}
        after = {**live, "hits":"2"}
        pair = {"positions":{0:{"kind":"8"}, 1:{"kind":"2", "dmg":"64.536"}}}
        self.assertTrue(positive_contact(live, after, pair))
        self.assertFalse(positive_contact(live, {**after,"attempts":"3"}, pair))
        self.assertFalse(positive_contact(live, {**after,"hits":"0"}, pair))
        pair["positions"][1]["dmg"] = "60"
        self.assertFalse(positive_contact(live, after, pair))

    def test_level_changes_inside_current_cpu_popup_and_returns_to_juggler(self):
        ctx = Mock()
        def option(level):
            return {"file": {"menu": {"juggle_cpu_level": [int(i == level) for i in range(1, 10)]}}}
        with (patch.object(hw_juggler, "settings", side_effect=[option(9), option(1)]),
              patch.object(hw_juggler, "focus"), patch.object(hw_juggler, "menu") as observed,
              patch.object(hw_juggler.routes, "tr_close")):
            self.assertEqual(hw_juggler.level(ctx, 1), 9)
        self.assertEqual([call.args for call in ctx.press.call_args_list],
                         [("a", 88), ("a", 88), ("x", 88), ("b", 88), ("b", 88)])
        self.assertEqual([call.kwargs.get("editor.sel_key") for call in observed.call_args_list],
                         ["", "CPU 9", "CPU 1", "", None])

    def test_preview_inspection_only_advances_the_uncommitted_pages(self):
        ctx = Mock()
        with patch.object(hw_juggler, "juggler", side_effect=[{}, {}, {}, DEFAULT]):
            self.assertEqual(hw_juggler.initial_preview(ctx), DEFAULT)
        self.assertEqual([call.args for call in ctx.press.call_args_list], [("a", 88)] * 3)

    def test_start_refuses_an_unowned_remembered_geometry_before_opening_an_editor(self):
        ctx = Mock()
        ctx.runner.juggler_restored = {"boot": "old-boot", "geometry": hw_juggler.geometry(DEFAULT)}
        with (patch.object(hw_juggler, "arm") as arm,
              patch.object(hw_juggler, "juggler", return_value={"phase": "ready"}),
              patch.object(hw_juggler, "setup_page") as setup,
              patch.object(hw_juggler, "initial_preview") as read):
            with self.assertRaisesRegex(RuntimeError, "remembered start"):
                hw_juggler.original_preview(ctx, "current-boot")
        setup.assert_not_called()
        read.assert_not_called()
        arm.assert_called_once_with(ctx, hw_juggler.START)

    def test_first_use_reads_and_cancels_default_draft(self):
        ctx = Mock()
        with (patch.object(hw_juggler, "arm") as arm,
              patch.object(hw_juggler, "juggler", return_value={"phase": "wizard", "wizard.step": "cpu"}),
              patch.object(hw_juggler, "initial_preview", return_value=DEFAULT),
              patch.object(hw_juggler, "cancel_wizard") as cancel):
            self.assertEqual(hw_juggler.original_preview(ctx, "boot"), DEFAULT)
        cancel.assert_called_once_with(ctx, DEFAULT)
        arm.assert_called_once_with(ctx, hw_juggler.START)

    def test_restore_does_not_cancel_or_stop_a_foreign_juggler(self):
        for phase in ("wizard", "live"):
            with self.subTest(phase=phase):
                ctx = Mock(on="a", runner=SimpleNamespace())
                state = {"game": "juggler", "phase": phase, "wizard.step": "cpu"}
                with (patch.object(hw_juggler, "qualify_training", return_value="boot"),
                      patch.object(hw_juggler, "see", return_value=state),
                      patch.object(hw_juggler.routes, "BridgePickerIO") as native,
                      patch.object(hw_juggler, "toggle_round") as toggle):
                    with self.assertRaisesRegex(RuntimeError, "no run-owned Start receipt"):
                        hw_juggler.restore_row(ctx, "boot", {}, None, {}, False, False)
                ctx.press.assert_not_called()
                native.assert_not_called()
                toggle.assert_not_called()

    def test_owned_juggler_wizard_cleanup_uses_its_exact_start_ack(self):
        ctx = Mock(on="a", runner=SimpleNamespace(juggler_rounds={"a": ("one", "training", 13)}))
        current = {"game": "juggler", "phase": "wizard", "wizard.step": "cpu"}
        for ack in (14, 13):
            with self.subTest(ack=ack):
                state = SimpleNamespace(block={"boot": "one"}, values={
                    "ack": str(ack), "scene": "training", "game": "Juggler", "open": "0"})
                with (patch.object(hw_juggler.routes, "BridgePickerIO"),
                      patch.object(hw_juggler, "round_menu", return_value=state),
                      patch.object(hw_juggler, "see")):
                    if ack == 14:
                        with self.assertRaisesRegex(RuntimeError, "no longer matches"):
                            hw_juggler.cancel_wizard(ctx, current)
                        ctx.press.assert_not_called()
                    else:
                        hw_juggler.cancel_wizard(ctx, current)
                        ctx.press.assert_called_once_with("b", 88)
                        self.assertEqual(ctx.runner.juggler_rounds, {})

    def test_failed_attempt_still_restores_level_and_geometry_after_commit(self):
        ctx = Mock()
        original = {"file": {"menu": {key: [1] for key in
                    ("juggle_cpu_fighter", "juggle_attempts", "juggle_difficulty")}}, "sha256": "original"}
        pair = {"positions": {0: {"kind": "8", "situation": "0"},
                              1: {"kind": "2", "situation": "2", "dmg": "60"}}}
        error = RuntimeError("failed native landing")
        with (patch.object(hw_juggler, "qualify_training", return_value="boot"),
              patch.object(hw_juggler, "see"), patch.object(hw_juggler, "reset"),
              patch.object(hw_juggler, "stock_pair", return_value="stock"),
              patch.object(hw_juggler, "settings", return_value=original),
              patch.object(hw_juggler.common, "take", return_value=nullcontext(Mock())),
              patch.object(hw_juggler, "original_preview", return_value=DEFAULT),
              patch.object(hw_juggler.routes, "tr_close"), patch.object(hw_juggler, "level"),
              patch.object(hw_juggler, "setup_page"), patch.object(hw_juggler, "preview"),
              patch.object(hw_juggler, "juggler"),
              patch.object(hw_juggler.routes, "fenced_positions", return_value=pair),
              patch.object(hw_juggler, "idle_attempt", side_effect=error),
              patch.object(hw_juggler, "restore_row") as restore):
            with self.assertRaises(RuntimeError) as raised:
                hw_juggler.run(ctx)
        self.assertIs(raised.exception, error)
        self.assertEqual(restore.call_args.args[:4], (ctx, "boot", original, "stock"))
        self.assertEqual(restore.call_args.args[5:], (True, True))

    def test_cleanup_never_confirms_a_different_default_draft(self):
        ctx = Mock()
        current = {**DEFAULT, "wizard.y": "66.0"}
        data = {"original_geometry": DEFAULT}
        original = {"file": {"menu": {"juggle_cpu_level": [0, 1]}}, "sha256": "original"}
        with (patch.object(hw_juggler, "qualify_training"),
              patch.object(hw_juggler, "see", return_value={"game": "none", "phase": "idle"}),
              patch.object(hw_juggler, "menu"), patch.object(hw_juggler.routes, "tr_close"),
              patch.object(hw_juggler, "level") as level, patch.object(hw_juggler, "reset"),
              patch.object(hw_juggler, "stock_pair", return_value="stock"),
              patch.object(hw_juggler, "setup_page"),
              patch.object(hw_juggler, "initial_preview", return_value=current),
              patch.object(hw_juggler, "cancel_wizard") as cancel):
            with self.assertRaisesRegex(RuntimeError, "did not reproduce"):
                hw_juggler.restore_row(ctx, "boot", original, "stock", data, True, True)
        level.assert_called_once_with(ctx, 2)
        cancel.assert_called_once_with(ctx, current)
        ctx.press.assert_not_called()

    def test_cleanup_rechecks_boot_before_any_input(self):
        ctx = Mock()
        with (patch.object(hw_juggler.editor_hooks, "state", return_value={"boot": "different"}),
              patch.object(hw_juggler, "reset") as reset):
            with self.assertRaisesRegex(RuntimeError, "admitted bridge boot"):
                hw_juggler.restore_row(ctx, "accepted", {}, None, {}, True, True)
        reset.assert_not_called()
        ctx.press.assert_not_called()

    def test_both_rows_admit_the_original_settings_and_measured_pad_controls(self):
        raw = b'{"menu":{"juggle_cpu_fighter":[1],"juggle_attempts":[1],"juggle_difficulty":[1]}}'
        bindings = {"jump": "x", "attack": "a"}
        ctx = Mock()

        class RecordingStarted(Exception):
            pass

        for strike in (False, True):
            with (self.subTest(strike=strike), patch.object(hw_juggler.editor_hooks, "state"),
                  patch.object(hw_juggler, "see"), patch.object(hw_juggler, "reset"),
                  patch.object(hw_juggler, "stock_pair", return_value={}),
                  patch.object(hw_juggler.routes, "_fetch_settings", return_value=raw) as read,
                  patch.object(hw_juggler.routes, "gameplay_button", side_effect=lambda _, action: bindings[action]),
                  patch.object(hw_juggler.common, "take", side_effect=RecordingStarted) as take):
                with self.assertRaises(RecordingStarted):
                    hw_juggler.run(ctx, strike=strike)
                read.assert_called_once_with(ctx, cap=12)
                witness = take.call_args.args[2]
                self.assertEqual(witness["settings_before"], hashlib.sha256(raw).hexdigest())
                self.assertEqual(witness["mapped"], bindings if strike else {})
