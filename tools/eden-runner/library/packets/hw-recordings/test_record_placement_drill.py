"""The placement verdict and the foreign combo both require independent native observations."""
import copy
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_placement as place
import record_other_fighter as drill


def positions(x):
    return {"positions": {i: {"kind": k, "x": xx, "y": 24.129, "lr": lr, "dmg": 0}
                          for i, (k, xx, lr) in enumerate(((8, x, 1), (2, 40, -1)))}}


class PlacementDrill(unittest.TestCase):
    def test_check_uses_both_live_poses_and_both_reset_positions(self):
        before = {"reset": positions(-40), "play": positions(-50)}
        after = {"reset": positions(-40), "play": positions(-45)}
        place.check_replay(before, after, 5)
        for stage, seat, field in (("play", 0, "x"), ("play", 1, "x"), ("play", 0, "y"),
                                   ("reset", 1, "lr"), ("play", 1, "kind")):
            wrong = copy.deepcopy(after)
            wrong[stage]["positions"][seat][field] += 1
            with self.subTest(stage=stage, seat=seat, field=field), self.assertRaises(RuntimeError):
                place.check_replay(before, wrong, 5)

    def test_each_picker_step_moves_only_selected_p1_one_unit(self):
        first = {"place.p1": "on -50 24.119 standard 0", "place.cpu":"on 40 24.129 standard 0"}
        for direction in (-1, 1):
            new = dict(first)
            new["place.p1"] = f"on {-50 + direction} 24.119 standard 0"
            place.check_step(first, new, direction)
        for field, bad in (("place.p1", first["place.p1"]), ("place.p1", "on -48 24.119 standard 0"),
                           ("place.cpu", "on 41 24.129 standard 0")):
            with self.assertRaises(RuntimeError):
                place.check_step(first, {**first, field: bad}, 1)

    def test_foreign_drill_requires_identified_pair_selected_id_and_actual_contact(self):
        start = positions(0)
        hit = copy.deepcopy(start)
        hit["positions"][1]["dmg"] = 5
        result = {"kind": "combo", "id": "owned"}
        drill.check_attempt("owned", (8, 2), start, hit, result)
        for invalid in (positions(0), {**hit, "positions": {**hit["positions"], 0: {**hit["positions"][0], "kind": 0}}}):
            with self.assertRaises(RuntimeError):
                drill.check_attempt("owned", (8, 2), start, invalid, result)
        with self.assertRaises(RuntimeError):
            drill.check_attempt("owned", (8, 2), start, hit, {"kind":"combo","id":"other"})

    def test_placement_undo_uses_the_same_qualified_save_after_wrong_replay(self):
        ctx = Mock()
        src = {"player": {"x": -47.0, "y": 24.119}, "cpu": {"x": 40.0, "y": 24.129}, "name": "Owned"}
        moved = copy.deepcopy(src)
        moved["player"]["x"] += 5
        raw, changed = (json.dumps(x).encode() for x in (src, moved))
        before = {"reset": positions(-40), "play": positions(-47)}
        with ExitStack() as cleanup:
            def stub(name, **kwargs):
                return cleanup.enter_context(patch.object(place, name, **kwargs))
            stub("training")
            cleanup.enter_context(patch.object(place.routes, "_fetch_settings", return_value=b'{"menu":{}}'))
            stub("take", return_value=nullcontext(Mock()))
            stub("reset", return_value=positions(-40))
            role = stub("set_popup_role", return_value="cpu")
            stub("stationary", return_value=("mine", "start"))
            stub("owned_bytes", side_effect=[raw, b'macro'])
            loops = stub("loop", return_value=2)
            stub("replay", side_effect=[before, before])
            edits = stub("edit", side_effect=[(changed, []), (raw, [])])
            with self.assertRaisesRegex(RuntimeError, "expected x"):
                place.placement(ctx)
            self.assertEqual([call.args for call in edits.call_args_list],
                             [(ctx, "saves/start.json", 1), (ctx, "saves/start.json", -1)])
            self.assertEqual(loops.call_args.args, (ctx, "player", 2))
            self.assertEqual(role.call_args.args, (ctx, "cpu"))

    def test_saved_delta_does_not_excuse_a_cpu_or_other_field_change(self):
        original = {"player": {"x": -47, "y": 24.119}, "cpu": {"x": 40, "y": 24.129}, "name": "A"}
        moved = copy.deepcopy(original)
        moved["player"]["x"] += 5
        place.check_saved_move(original, moved, 5)
        for key in ("player", "cpu"):
            wrong = copy.deepcopy(moved)
            wrong[key]["y"] += 0.01
            with self.assertRaises(RuntimeError):
                place.check_saved_move(original, wrong, 5)
