"""Native fighter-answer ownership, glyph identity and bounded physical dispatch."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch, call

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import fighter_question as question


class FighterQuestionTests(unittest.TestCase):
    def test_bridge_distinguishes_provider_absence_closed_question_and_wrong_origin(self):
        self.assertIs(question.bridge_choice({}), NotImplemented)
        self.assertIsNone(question.bridge_choice({"question": "", "question.answer": ""}))
        for selected in ("keep", "switch"):
            self.assertEqual(question.bridge_choice({"question": "fighter.recording", "question.answer": selected}), selected)
        for fields in ({"question": ""}, {"question.answer": "keep"},
                       {"question": "fighter.combo", "question.answer": "keep"},
                       {"question": "", "question.answer": "switch"},
                       {"question": "fighter.recording", "question.answer": ""}):
            with self.subTest(fields=fields), self.assertRaises(RuntimeError):
                question.bridge_choice(fields)

    def frame(self, chosen):
        import json
        source = HERE / "refs"
        meta = json.loads((source / "fighter-question.json").read_bytes())
        frame = Image.new("RGB", meta["viewport"], "black")
        for key, part in meta["references"].items():
            if key.endswith("label") or key.startswith(chosen):
                with Image.open(source / part["file"]) as im:
                    frame.paste(im, tuple(part["roi"][:2]))
        return frame

    def test_requires_both_labels_and_exactly_one_focused_border(self):
        ref = question.reference_masks(HERE / "refs")
        for chosen in ("keep", "switch"):
            with self.subTest(chosen=chosen):
                frame = self.frame(chosen)
                self.assertEqual(question.picture_choice(frame, ref)[0], chosen)
                for missing in ("switch-label", "keep-label", chosen + "-outline"):
                    changed = frame.copy()
                    changed.paste("black", ref[1][missing][0])
                    self.assertIsNone(question.picture_choice(changed, ref)[0])
                both = frame.copy()
                other = "keep" if chosen == "switch" else "switch"
                roi = ref[1][other + "-outline"][0]
                both.paste(self.frame(other).crop(roi), roi[:2])
                self.assertIsNone(question.picture_choice(both, ref)[0])
        with self.assertRaisesRegex(RuntimeError, "viewport"):
            question.picture_choice(Image.new("RGB", (1024, 768)), ref)

    def test_switch_must_arrive_and_survive_the_observation_before_its_one_a(self):
        for final in ("switch", "keep", None):
            for drift in (False, True):
                with self.subTest(final=final, drift=drift):
                    ctx, gate, cue = Mock(), Mock(), Mock()
                    with (patch.object(question, "wait_choice", side_effect=["opened", "moved"]) as wait,
                          patch.object(question, "observed", return_value=(final, "final", {})),
                          patch.object(question, "check_focus", side_effect=RuntimeError("wrong epoch") if drift else None)):
                        if final == "switch" and not drift:
                            question.answer(ctx, "io", "drill", "switch", cue, "switch-answer", before_press=gate)
                            self.assertEqual(ctx.press.call_args_list, [call("down", 88), call("a", 88)])
                            gate.assert_called_once()
                        else:
                            with self.assertRaises(RuntimeError):
                                question.answer(ctx, "io", "drill", "switch", cue, "switch-answer", before_press=gate)
                            self.assertEqual(ctx.press.call_args_list, [call("down", 88)])
                            gate.assert_not_called()
                    self.assertEqual([args.args[3] for args in wait.call_args_list], ["keep", "switch"])

    def test_late_positive_cannot_dispatch_or_claim_ownership(self):
        ctx = Mock()
        with (patch.object(question, "observed", return_value=("keep", "state", {})),
              patch.object(question.time, "monotonic", side_effect=[0.0, 1.0, 8.1, 8.2])):
            with self.assertRaisesRegex(RuntimeError, "transition budget"):
                question.answer(ctx, None, None, "keep", Mock(), "keep-answer")
        ctx.press.assert_not_called()
