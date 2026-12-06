"""Proof and checkout for recording-other-fighter."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_other_fighter as drill


def state(**fields):
    return SimpleNamespace(block={"boot": "boot-1", "name": "tr.menu"}, connection=0,
                           values={"ack": "12", "ack.result": "handled", **fields})


class OtherFighterCheckout(unittest.TestCase):
    def test_file_label_refusal_cannot_dispatch_the_generic_drill_action(self):
        ctx, io = Mock(), Mock()
        selected = state(open="1", page="recording", depth="0", list=drill.PAGE,
                         **{"list.index": "2", "list.count": "4", "recording.page.role": "player"})
        actions = state(ack="13", **drill.DRILL_ROW)
        with (patch.object(drill, "calibrated_combo"),
              patch.object(drill, "file_bytes", return_value=None),
              patch.object(drill, "focus_combo", return_value=selected.values),
              patch.object(drill, "snapshot", return_value=selected),
              patch.object(drill.routes, "_wait_training_owner"),
              patch.object(drill, "verify_combo_label", side_effect=[selected, RuntimeError("wrong breadcrumb")]),
              patch.object(drill.routes, "_tr_current", return_value=actions)):
            with self.assertRaisesRegex(RuntimeError, "wrong breadcrumb"):
                drill.open_qualified_drill(ctx, io, selected, "combo-1", {"active": {"player": None, "cpu": None}})
        ctx.press.assert_called_once_with("a", 88)

    def test_unacknowledged_activation_checks_out_fighter_and_all_options(self):
        row = {"id": drill.ROW, "on": "offline",
               "footprint": [{"path": "recording-index.json", "restore": "baseline"}]}
        ctx, io = Mock(runner=SimpleNamespace(plan={"rows": [row]}), on="offline"), Mock()
        anchor = state()
        positions = {"positions": {0: {"kind": 0}, 1: {"kind": 2}}}
        selection = {"active": {"player": None, "cpu": None}}
        steps = []

        @contextmanager
        def setting(_, action, value):
            steps.append(("set", action, value))
            try:
                yield None
            finally:
                steps.append(("restore", action))

        with (patch.object(drill, "pair", return_value=positions),
              patch.object(drill, "take", return_value=nullcontext(Mock())),
              patch.object(drill, "temporary_option", side_effect=setting),
              patch.object(drill, "change") as change,
              patch.object(drill, "calibrate_jab"),
              patch.object(drill, "contact_setup"),
              patch.object(drill, "header"),
              patch.object(drill, "save"),
              patch.object(drill, "open_qualified_drill", return_value=anchor),
              patch.object(drill.routes, "_tr_current", side_effect=RuntimeError("no handled ACK")),
              patch.object(drill, "snapshot", return_value=anchor),
              patch.object(drill, "close_drill_view") as close,
              patch.object(drill, "restore_fighter") as restore,
              patch.object(drill, "restore_drill") as prior,
              patch.object(drill, "record_index_if_present") as receipt):
            with self.assertRaisesRegex(RuntimeError, "no handled ACK"):
                drill.exercise(ctx, io, anchor, "combo-1", {"links": []}, selection)
        ctx.press.assert_called_once_with("a", 88)
        change.assert_called_once()
        close.assert_called_once_with(ctx, io, anchor)
        restore.assert_called_once()
        prior.assert_called_once_with(ctx, io, anchor, selection, {"kind": "combo", "id": "combo-1"})
        receipt.assert_called_once_with(ctx)
        self.assertEqual(steps[-3:], [("restore", "fighter_prompt"), ("restore", "combo_after"),
                                     ("restore", "combo_helper")])

    def test_unqualified_prior_and_undeclared_empty_drill_refuse_before_any_pad_input(self):
        ctx, io = Mock(runner=SimpleNamespace(plan={})), Mock()
        anchor = state()
        with patch.object(drill, "open_qualified_drill") as qualified:
            with self.assertRaisesRegex(RuntimeError, "No declared terminal checkout"):
                drill.qualify_prior_drill(ctx, io, anchor, {})
            for target in ({"kind": "sequence", "id": "other"}, {"kind": "combo", "id": "unqualified"}):
                with self.subTest(target=target), self.assertRaisesRegex(RuntimeError, "live restoration"):
                    drill.qualify_prior_drill(ctx, io, anchor, {"drill": target})
            qualified.assert_not_called()
            ctx.press.assert_not_called()

    def test_drill_checkout_uses_a_qualified_prior_and_leaves_absent_or_foreign_drill_alone(self):
        ctx, io = Mock(), Mock()
        anchor = state()
        trial = {"kind": "combo", "id": "combo-1"}
        prior = {"kind": "combo", "id": "kirby-tilt-up-2"}
        active = {"player": None, "cpu": None}
        with (patch.object(drill, "read_selection", return_value={"drill": trial, "active": active}) as read,
              patch.object(drill, "temporary_option", return_value=nullcontext()),
              patch.object(drill, "open_qualified_drill", return_value=anchor) as qualified,
              patch.object(drill, "press_once") as pressed, patch.object(drill.routes, "_close_menu")):
            self.assertEqual(drill.restore_drill(ctx, io, anchor, {"active": active}, trial),
                             "closed-title recording-index baseline")
            qualified.assert_not_called()
            read.return_value = {"drill": {"kind": "sequence", "id": "other"}, "active": active}
            with self.assertRaisesRegex(RuntimeError, "differs from the row"):
                drill.restore_drill(ctx, io, anchor, {"active": active}, trial)
            qualified.assert_not_called()
            previous = {"drill": prior, "active": active}
            read.side_effect = [{"drill": trial, "active": active}, previous]
            self.assertEqual(drill.restore_drill(ctx, io, anchor, previous, trial), "native prior drill")
            qualified.assert_called_once_with(ctx, io, anchor, prior["id"], {"drill": trial, "active": active})
            pressed.assert_called_once_with(ctx, io, anchor)
