"""The physical Juggler witnesses separate neutral landings from player hits."""
import hashlib
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

packet = Path(__file__).resolve().parent
sys.path[:0] = [str(packet), str(packet.parent / "tr-smoke"), str(packet.parents[2])]
import hw_juggler
from hw_juggler import landed, positive_contact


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
