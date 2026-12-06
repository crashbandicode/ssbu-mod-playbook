"""Inputs and observations used for the recording popup and P1 chord tests."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import hw_recordings as hw
import record_take


class PartialRows(unittest.TestCase):
    def test_popup_tab_uses_r_and_never_changes_the_role(self):
        state = {"list":"recording/popup/8/1", "recording.popup.role":"cpu", "recording.popup.open":"1"}
        ctx = Mock()
        with patch.object(hw, "menu", side_effect=[state, dict(state, list="recording/popup/9/0")]):
            self.assertEqual(hw.set_popup_tab(ctx, 9, "cpu")["list"], "recording/popup/9/0")
        ctx.press.assert_called_once_with("r", 88)
        for wrong in ("recording/file", "recording/page/8/0", "recording/popup/11/1"):
            with self.subTest(wrong=wrong), self.assertRaises(RuntimeError):
                hw.popup_tab({"list":wrong})

    def test_chord_mask_checks_every_stored_poll_and_each_positive_attack(self):
        frames = [{"buttons":w} for w in [0,513,513,0,513,0,513,0,513]]
        self.assertEqual(record_take.check_jab_words(frames)["attack_runs"], 4)
        flagged = [{"buttons":f["buttons"] | 0x8000} for f in frames]
        self.assertEqual(record_take.check_jab_words(flagged)["words"], [0x8000, 0x8201])
        for words in ([0,513,0,513,0,513,0,513,8], [0,513,0,513,0,513,0,513|1024],
                      [0,513,0,513,0,513], [0]*10):
            with self.subTest(words=words), self.assertRaises(RuntimeError):
                record_take.check_jab_words([{"buttons":w} for w in words])


    def test_record_chord_needs_advancing_grounded_idle_player_observations(self):
        def body(frame, status=0, situation=0):
            return {"frame":frame, "positions":{0:{"frame":frame, "kind":"8", "status":status, "situation":situation}}}
        record_take.check_idle_record_chord(body(5), body(12))
        for first, last in [(body(5), body(5)), (body(5), body(12, 3)), (body(5), body(12, situation=1))]:
            with self.assertRaises(RuntimeError):
                record_take.check_idle_record_chord(first, last)
