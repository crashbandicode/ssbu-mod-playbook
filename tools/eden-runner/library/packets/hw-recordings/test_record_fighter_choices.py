"""Exercise both answer dispatches and their failure checkout without a guest."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_fighter_choices as row
import record_other_fighter as drill


class ChoiceDispatch(unittest.TestCase):
    def failed_switch(self, when):
        original = {"active": {"player": None, "cpu": None}}
        selected = dict(original)
        fighter = 8
        frame = 0
        answers = []

        def sample(_):
            nonlocal frame
            frame += 1
            return {"positions": {0: {"kind": fighter, "frame": frame}, 1: {"kind": 2, "frame": frame}}}

        def activate(_ctx, _io, focused):
            selected["drill"] = {"kind": "combo", "id": focused}
            return focused

        def answer(_ctx, _io, key, choice, _cue, _label, *, before_press):
            nonlocal fighter
            answers.append((key, choice))
            if choice == "keep":
                before_press()
                return
            if when == "before":
                fighter = 0  # External change while the answer was still being qualified.
            else:
                before_press()
                fighter = 0  # Native Switch applied; transport lost the response.
            raise RuntimeError("answer interrupted")

        def restore(_ctx, _seat, _name, _cpu):
            nonlocal fighter
            fighter = 8

        options = {"trio_practice": [0, 1], "fighter_prompt": [1, 0]}
        names = {8: "Pikachu", 2: "Link", 6: "Kirby", 0: "Mario"}
        fighters = {key: {"kind": key, "name": value} for key, value in names.items()}
        fighters.update({value["name"]: value for value in tuple(fighters.values())})
        k, m = row.KIRBY_ID, row.COMBO_1_ID
        ctx = Mock()
        with ExitStack() as mocks:
            def bind(obj, name, **values):
                return mocks.enter_context(patch.object(obj, name, **values))
            for module, name in ((row, "training"), (row, "save"), (row.roster, "settled"),
                                 (row.routes, "_tr_current"), (row.routes, "_wait_training_owner"),
                                 (row.routes, "_close_menu"), (drill, "snapshot"), (drill, "close_drill_view"),
                                 (drill, "qualify_prior_drill"), (row.routes, "BridgePickerIO"),
                                 (row, "check_focus")):
                bind(module, name)
            bind(row, "take", return_value=nullcontext(Mock()))
            bind(row, "temporary_option", return_value=nullcontext())
            bind(row, "settings", return_value=options)
            bind(row.routes, "fighter_entry", side_effect=fighters.__getitem__)
            bind(row, "calibrated_combo", side_effect=lambda _, key, sha: {"recorded_on": "Kirby" if key == k else "Mario"})
            bind(row, "pair", side_effect=sample)
            bind(drill, "pair", side_effect=sample)
            bind(drill, "read_selection", side_effect=lambda _: dict(selected))
            bind(drill, "open_qualified_drill", side_effect=lambda _, io, a, key, index: key)
            bind(drill, "press_once", side_effect=activate)
            bind(row.fighter_question, "answer", side_effect=answer)
            change = bind(drill, "change", side_effect=restore)
            stamp = bind(drill, "record_index_if_present")
            with self.assertRaisesRegex(RuntimeError, "answer interrupted") as failure:
                row.fighter_choices(ctx)
            self.assertEqual(answers, [(k, "keep"), (m, "switch")])
            if when == "before":
                change.assert_not_called()
                stamp.assert_not_called()
                self.assertIn("Unexpected fighter pair", str(failure.exception.__notes__))
            else:
                change.assert_called_once_with(ctx, 0, "Pikachu", 2)
                stamp.assert_called_once_with(ctx)
                self.assertEqual(fighter, 8)
                self.assertEqual(selected["drill"]["id"], m)

    def test_lost_switch_ack_restores_only_the_dispatched_fighter(self):
        self.failed_switch("after")

    def test_pre_dispatch_foreign_switch_is_neither_restored_nor_stamped(self):
        self.failed_switch("before")

class ExactLuigiProof(unittest.TestCase):
    @staticmethod
    def sample(kind, frame):
        return {"positions": {0: {"kind": kind, "frame": frame}, 1: {"kind": 2, "frame": frame}}}

    def test_owned_luigi_trials_return_original_pair_on_success_or_lost_activation(self):
        for interrupted in (False, True):
            with self.subTest(interrupted=interrupted):
                ctx = Mock()
                before = self.sample(8, 10)
                result = "two observed answers"
                with (patch.object(row, "training"), patch.object(drill, "read_selection", return_value={}),
                      patch.object(row, "calibrated_combo"), patch("record_drills.change") as setup,
                      patch.object(row, "pair", side_effect=[before, self.sample(9, 20), self.sample(8, 40)]),
                      patch.object(drill, "restore_fighter") as restore, patch.object(row, "save") as saved,
                      patch.object(row, "fighter_choices", return_value=result,
                                   side_effect=RuntimeError("lost") if interrupted else None) as choices):
                    if interrupted:
                        with self.assertRaisesRegex(RuntimeError, "lost"):
                            row.luigi_switch(ctx)
                        saved.assert_not_called()
                    else:
                        row.luigi_switch(ctx)
                        self.assertEqual(saved.call_args.args[2]["answers"], result)
                    choices.assert_called_once_with(ctx, switch_id=row.COMBO_1_ID)
                    setup.assert_called_once_with(ctx, 0, "Luigi", 2)
                    self.assertEqual([actor["kind"] for actor in restore.call_args.args[1:]], [8, 2, 9])

    def test_preselected_kirby_cannot_reverse_the_proof_and_switch_to_kirby(self):
        ctx = Mock()
        with (patch.object(row, "training"), patch.object(row, "pair", return_value=self.sample(8, 4)),
              patch.object(drill, "read_selection", return_value={"drill": {"kind": "combo", "id": row.KIRBY_ID}}),
              patch("record_drills.change") as place, patch.object(row, "fighter_choices") as answer):
            with self.assertRaisesRegex(RuntimeError, "already active"):
                row.luigi_switch(ctx)
            place.assert_not_called()
            answer.assert_not_called()
