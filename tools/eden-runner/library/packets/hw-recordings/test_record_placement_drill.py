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
import record_connections as combos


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

    def test_write_stops_before_plus_when_the_active_role_changes_in_the_picker(self):
        ctx = Mock()
        point = {"place.p1":"on -47 24 standard 0", "place.cpu":"on 40 24 standard 0"}
        moved = {**point, "place.p1":"on -46 24 standard 0"}
        with patch.object(place, "placement_target", side_effect=[b"before", RuntimeError("different active")]), \
                patch.object(place, "focus_option"), patch.object(place.time, "sleep"), \
                patch.object(place, "menu", side_effect=[{}, {}, {}, point, moved, {"place.phase":"idle"}]), \
                patch.object(place.batch, "readback") as claim:
            with self.assertRaisesRegex(RuntimeError, "different active"):
                place.edit(ctx, "mine", "saves/start.json", 1, steps=1)
            self.assertNotIn("plus", [call.args[0] for call in ctx.press.call_args_list])
            claim.assert_not_called()

    def test_target_checks_popup_active_macro_link_and_save_backup(self):
        ctx = Mock()
        for role, active, link, backup, allowed in (("player", "mine", "start", None, True),
                ("cpu", "mine", "start", None, False), ("player", "other", "start", None, False),
                ("player", "mine", "unrelated", None, False), ("player", "mine", "start", b"recovery", False)):
            docs = {"mine":{"start_save":link}}
            with self.subTest(role=role,active=active,link=link,backup=backup), \
                    patch.object(place, "menu", return_value={"recording.popup.role":role}), \
                    patch.object(place, "index", return_value={"active":{"player":active,"cpu":None}}), \
                    patch.object(place, "macros", return_value=docs), \
                    patch.object(place, "owned_bytes", side_effect=lambda c,p: json.dumps(docs["mine"]).encode() if p.startswith("macros") else b"start"), \
                    patch.object(place.batch,"originals",return_value={}), patch.object(place,"file_bytes",return_value=backup):
                if allowed:
                    self.assertEqual(place.placement_target(ctx, "mine", "saves/start.json"), b"start")
                else:
                    with self.assertRaises(RuntimeError):
                        place.placement_target(ctx, "mine", "saves/start.json")

    def test_activation_restore_only_changes_the_scratch_player_slot(self):
        ctx=Mock()
        original={"player":None,"cpu":"cpu-recording"}
        with patch.object(place, "index", side_effect=[{"active":{"player":"mine","cpu":"cpu-recording"}},
                    {"active":{"player":"other","cpu":"cpu-recording"}}]), \
                patch.object(place, "owned_bytes", return_value=b"macro"), patch.object(place, "restore_roles") as restore:
            place.restore_active(ctx,"mine",original)
            restore.assert_called_once_with(ctx,original)
            with self.assertRaises(RuntimeError):
                place.restore_active(ctx,"mine",original)
            restore.assert_called_once()

    def test_unordered_tied_combo_names_cannot_select_a_drill(self):
        ctx=Mock()
        hashes={"combos/a.json":"a"*64,"combos/b.json":"b"*64}
        with patch.object(combos.batch,"originals",return_value=hashes), patch.object(combos.batch,"shared_owners",return_value={}), \
                patch.object(combos,"combo_fixture",return_value={"name":"Twin"}), patch.object(combos,"file_bytes",return_value=None), \
                patch.object(combos,"section") as opened, patch.object(combos,"at") as focus:
            with self.assertRaisesRegex(RuntimeError,"ambiguous"):
                combos.focus_combo(ctx,"b")
            opened.assert_not_called()
            focus.assert_not_called()

    def test_roster_checkout_keeps_independent_cpu_and_restores_only_actual_luigi(self):
        ctx = Mock()
        cpu, p1, luigi = {"kind":2}, {"kind":0, "name":"Mario"}, {"kind":9}
        def sample(player, other):
            return {"positions":{0:{"kind":player},1:{"kind":other}}}
        with patch.object(drill,"change") as change, patch.object(drill,"pair",side_effect=[
                sample(9,2), sample(0,2), sample(9,4)]):
            drill.restore_fighter(ctx,p1,cpu,luigi)
            change.assert_called_once_with(ctx,0,"Mario",2)
            drill.restore_fighter(ctx,p1,cpu,luigi)
            with self.assertRaises(RuntimeError):
                drill.restore_fighter(ctx,p1,cpu,luigi)
            change.assert_called_once()

    def test_failed_edit_cancels_the_observed_spot_without_writing(self):
        ctx=Mock()
        with patch.object(place, "menu", side_effect=[{"place.phase":"pages","place.edit":"p1","place.page":"spot"},
                    {"place.phase":"pages","place.edit":"p1","place.page":"where"}, {"place.phase":"idle"}]):
            place.cancel_picker(ctx)
        self.assertEqual([call.args for call in ctx.press.call_args_list], [("b",88),("b",88)])

    def test_duplicate_cold_names_do_not_hide_explicit_hot_combo_id(self):
        ctx=Mock()
        hashes={"combos/a.json":"a"*64,"combos/b.json":"b"*64}
        with patch.object(combos.batch,"originals",return_value=hashes), patch.object(combos.batch,"shared_owners",return_value={}), \
                patch.object(combos,"combo_fixture",return_value={"name":"Twin"}), \
                patch.object(combos,"file_bytes",return_value=b'{"hot":{"combo":["b","b"]}}'), \
                patch.object(combos,"section",return_value={"list.count":"4"}), patch.object(combos,"at") as focus:
            combos.focus_combo(ctx,"b")
            focus.assert_called_once_with(ctx,combos.PAGE,1)

    def test_mismatch_choice_requires_new_native_fighter_frames_same_cpu_and_unchanged_swap_option(self):
        def sample(frame, player, cpu=2):
            return {"positions": {seat: {"frame": frame, "kind": kind}
                                  for seat, kind in enumerate((player, cpu))}}
        selected = {"kind": "combo", "id": "combo-1"}
        original, keep, switch = sample(10, 8), sample(11, 8), sample(20, 0)
        drill.verify_fighter_choice("keep", original, keep, 0, "combo-1", selected, [0, 1])
        drill.verify_fighter_choice("switch", original, switch, 0, "combo-1", selected, [0, 1])
        for choice, result, saved, option in (
                ("keep", switch, selected, [0, 1]), ("switch", keep, selected, [0, 1]),
                ("switch", sample(10, 0), selected, [0, 1]), ("switch", sample(20, 0, 3), selected, [0, 1]),
                ("switch", switch, {"kind": "combo", "id": "other"}, [0, 1]),
                ("switch", switch, selected, [1, 0])):
            with self.subTest(choice=choice, result=result, saved=saved, option=option):
                with self.assertRaises(RuntimeError):
                    drill.verify_fighter_choice(choice, original, result, 0, "combo-1", saved, option)

    def test_each_drill_receipts_the_index_in_its_own_row(self):
        for name in ("recording-other-fighter", "recording-fighter-choices"):
            ctx = Mock(row_dir=Path("out")/name)
            with patch.object(drill, "file_bytes", return_value=b"{}"), \
                    patch.object(drill.batch, "index_receipt") as receipt:
                drill.record_index_if_present(ctx)
                receipt.assert_called_once_with(ctx, name)

    def test_checkout_repairs_the_observed_pair_after_either_failed_answer(self):
        for p1, cpu in ((0, 2), (6, 3), (8, 3), (8, 2)):
            with self.subTest(p1=p1, cpu=cpu), patch.object(drill, "pair", return_value={"positions":{
                    0: {"kind":p1}, 1: {"kind":cpu}}}), patch.object(drill, "change") as replace:
                drill.restore_pair("ctx", ({"kind":8, "name":"Pikachu"}, {"kind":2, "name":"Link"}))
                expected = ([("ctx", 0, "Pikachu", cpu)] if p1 != 8 else []) + (
                    [("ctx", 1, "Link", 8)] if cpu != 2 else [])
                self.assertEqual([c.args for c in replace.call_args_list], expected)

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
            stub("owned_bytes", side_effect=[raw, b'macro',changed])
            stub("file_bytes", return_value=changed)
            loops = stub("loop", return_value=2)
            stub("replay", side_effect=[before, before])
            edits = stub("edit", side_effect=[(changed, []), (raw, [])])
            with self.assertRaisesRegex(RuntimeError, "expected x"):
                place.placement(ctx)
            self.assertEqual([call.args for call in edits.call_args_list],
                             [(ctx, "mine", "saves/start.json", 1), (ctx, "mine", "saves/start.json", -1)])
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
