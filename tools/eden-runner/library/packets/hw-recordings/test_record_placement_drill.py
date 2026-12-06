"""The placement verdict and the foreign combo both require independent native observations."""
import copy
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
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
    def test_foreign_jab_calibration_needs_this_facing_pair_and_real_damage(self):
        before = positions(31.8)
        for index, kind, facing in ((0, 9, 1), (1, 2, -1)):
            before["positions"][index].update(kind=kind, lr=facing, frame=12, status=0, situation=0)
        for key, value in (("dmg", 0), ("kind", 99), ("frame", 12)):
            after = copy.deepcopy(before)
            for body in after["positions"].values():
                body["frame"] = 19
            after["positions"][1]["dmg"] = 2
            after["positions"][1][key] = value
            self.assertIsNone(drill.jab_contact(before, after, (9, 2)))
        hit = copy.deepcopy(before)
        for body in hit["positions"].values():
            body["frame"] = 19
        hit["positions"][1]["dmg"] = 2
        self.assertEqual(drill.jab_contact(before, hit, (9, 2)), 40 - 31.8)
        before["positions"][0]["lr"] = -1
        self.assertIsNone(drill.jab_contact(before, hit, (9, 2)))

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

    def test_change_placement_qualifies_the_open_menu_before_entering_picker(self):
        ctx = Mock()
        open_role = {"recording.popup.role": ""}
        def focus(*_):
            open_role["recording.popup.role"] = "player"
        def destination(*_, **__):
            if open_role["recording.popup.role"] != "player":
                raise RuntimeError("closed model has no role")
            return b"owned"
        with patch.object(place, "focus_option", side_effect=focus), \
                patch.object(place, "placement_target", side_effect=destination), \
                patch.object(place.routes, "BridgePickerIO"), patch.object(place, "picker_menu"), \
                patch.object(place, "menu", return_value={}), \
                patch.object(place, "write_picker", return_value=(b"edited", [])):
            self.assertEqual(place.edit(ctx, "mine", "saves/start.json", 1), (b"edited", []))
        self.assertEqual([call.args[0] for call in ctx.press.call_args_list], ["down", "a"])

    def test_picker_uses_active_placement_seat_and_checks_the_current_macro(self):
        ctx = Mock()
        for seat, active, allowed in (("p1", "mine", True), ("cpu", "mine", False), ("p1", "other", False)):
            state = {"recording.popup.role": "", "place.phase":"pages","place.page":"spot","place.edit":seat}
            with self.subTest(seat=seat, active=active), \
                    patch.object(place, "menu", return_value=state), \
                    patch.object(place, "index", return_value={"active":{"player":active}}), \
                    patch.object(place, "macros", return_value={"mine":{"start_save":"start"}}), \
                    patch.object(place, "owned_bytes", side_effect=[b'{"start_save":"start"}',b"start"]), \
                    patch.object(place.batch, "originals", return_value={}), patch.object(place, "file_bytes", return_value=None):
                if allowed:
                    self.assertEqual(place.placement_target(ctx, "mine", "saves/start.json", picker=True), b"start")
                else:
                    with self.assertRaises(RuntimeError):
                        place.placement_target(ctx, "mine", "saves/start.json", picker=True)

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
        before = b'{"name":"Owned","player":{"x":-47},"cpu":{"x":40}}'
        with patch.object(place, "placement_target", side_effect=[before, RuntimeError("different active")]), \
                patch.object(place, "ask_target"), \
                patch.object(place.routes, "BridgePickerIO"), \
                patch.object(place, "focus_option"), patch.object(place.time, "sleep"), \
                patch.object(place, "menu", return_value={}), \
                patch.object(place, "picker_menu", side_effect=[
                    Mock(), Mock(), Mock(), Mock(), Mock(values=point), Mock(values=moved),
                    Mock(values={"place.phase":"idle"})]), \
                patch.object(place.batch, "readback") as claim:
            with self.assertRaisesRegex(RuntimeError, "different active"):
                place.edit(ctx, "mine", "saves/start.json", 1, steps=1)
            self.assertNotIn("plus", [call.args[0] for call in ctx.press.call_args_list])
            claim.assert_not_called()

    def test_target_checks_popup_active_macro_link_and_save_backup(self):
        ctx = Mock()
        ctx.runner.session_checks = None
        ctx.runner.boot_directory = Path(self.enterContext(TemporaryDirectory()))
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
        collisions = json.loads((ctx.runner.boot_directory / "pre-dispatch-collisions.json").read_bytes())
        self.assertEqual(set(collisions), {"saves/start.json.tmp", "saves/start.json.bak"})

    def test_activation_restore_only_changes_the_scratch_player_slot(self):
        ctx, io, anchor = Mock(), Mock(), Mock()
        original={"player":None,"cpu":"cpu-recording"}
        owned={"active":{"player":"mine","cpu":"cpu-recording"}}
        unrelated = {"active":{"player":"other","cpu":"cpu-recording"}}
        with patch.object(place, "file_bytes", side_effect=[json.dumps(owned), json.dumps(unrelated)]), \
                patch.object(place, "index", return_value=owned), patch.object(place, "picker_menu"), \
                patch.object(place, "owned_bytes", return_value=b"macro"), patch.object(place, "restore_roles") as restore:
            place.restore_active(ctx,"mine",original,io=io,anchor=anchor)
            restore.assert_called_once_with(ctx,original)
            with self.assertRaises(RuntimeError):
                place.restore_active(ctx,"mine",original,io=io,anchor=anchor)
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
        ctx, io, anchor = Mock(), Mock(), Mock()
        spot = {**place.SPOT}
        where = {**spot, "place.page": "where"}
        with patch.object(place, "picker_menu", side_effect=[Mock(values=spot),
                    Mock(values=where), Mock(values={"place.phase":"idle"})]):
            place.cancel_picker(ctx, io, anchor)
        self.assertEqual([call.args for call in ctx.press.call_args_list], [("b",88),("b",88)])

    def test_duplicate_name_remains_ambiguous_for_one_or_two_hot_files(self):
        ctx=Mock()
        hashes={"combos/a.json":"a"*64,"combos/b.json":"b"*64}
        with patch.object(combos.batch,"originals",return_value=hashes), patch.object(combos.batch,"shared_owners",return_value={}), \
                patch.object(combos,"combo_fixture",return_value={"name":"Twin"}), \
                patch.object(combos,"file_bytes") as read, patch.object(combos,"section") as section:
            for recent in (["b","b"], ["b","a"]):
                read.return_value = json.dumps({"hot":{"combo":recent}}).encode()
                with self.subTest(recent=recent), self.assertRaisesRegex(RuntimeError,"ambiguous"):
                    combos.focus_combo(ctx,"b")
            section.assert_not_called()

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

    def test_checkout_refuses_foreign_pair_without_changing_either_seat(self):
        for p1, cpu in ((6, 2), (0, 3), (8, 3)):
            with self.subTest(p1=p1, cpu=cpu), patch.object(drill, "pair", return_value={"positions":{
                    0: {"kind":p1}, 1: {"kind":cpu}}}), patch.object(drill, "change") as replace:
                with self.assertRaisesRegex(RuntimeError, "Unexpected fighter pair"):
                    drill.restore_fighter("ctx", {"kind":8, "name":"Pikachu"}, {"kind":2}, {"kind":0})
                replace.assert_not_called()

    def test_choice_checkout_requires_an_owned_drill_and_dispatched_switch(self):
        from record_fighter_choices import checkout_target
        baseline = {"drill": None, "active": {"cpu": None, "player": None}}
        first, second = ({"kind":"combo", "id":s} for s in ("one", "two"))
        actual = dict(baseline, drill=first)
        self.assertEqual(checkout_target(baseline, actual, [first, second], (8,2), (8,2), None), first)
        self.assertEqual(checkout_target(baseline, dict(actual, drill=second), [first, second],
                                         (8,2), (0,2), 0), second)
        for index, pair, dispatched in ((dict(actual, drill={"kind":"combo","id":"foreign"}), (8,2), None),
                                        (dict(actual, active={"cpu":"foreign","player":None}), (8,2), None),
                                        (actual, (0,2), None), (actual, (8,3), 0), (actual, (6,2), 0)):
            with self.subTest(index=index, pair=pair, dispatched=dispatched), self.assertRaises(RuntimeError):
                checkout_target(baseline, index, [first, second], (8,2), pair, dispatched)

    def test_choice_checkout_refuses_unrelated_changes_inside_the_index(self):
        from record_fighter_choices import checkout_target
        prior = {"active": {"player": None, "cpu": None}, "bound_save": "home"}
        target = {"kind":"combo", "id":"one"}
        legitimate = dict(prior, drill=target, last_used={"save":{"home":18},"combo":{"one":19}},
                          hot={"save":["home"], "combo":["one"]})
        self.assertEqual(checkout_target(prior, legitimate, [target], (8,2), (8,2), None), target)
        for unexpected in ({"bound_save":"someone-else"}, {"slots":["other"]},
                           {"last_used":{"combo":{"foreign":9}}},
                           {"hot":{"combo":["foreign"]}}):
            with self.subTest(unexpected=unexpected), self.assertRaises(RuntimeError):
                checkout_target(prior, dict(legitimate, **unexpected), [target], (8,2), (8,2), None)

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
            selected = {"place.role": "cpu"}
            counts = {"player": 2}
            stub("training", return_value=selected)
            stub("index", return_value={"loop": counts})
            stub("admitted_index", side_effect=lambda _: (
                None, place.index_doc(json.dumps({"loop": counts}).encode())))
            confirm_index = stub("confirm_index")
            stub("picker_menu", side_effect=lambda *_, **__: Mock(values={
                **selected, "recording.popup.open": "0"
            }))
            cleanup.enter_context(patch.object(place.routes, "BridgePickerIO"))
            cleanup.enter_context(patch.object(place.routes, "_fetch_settings", return_value=b'{"menu":{}}'))
            stub("take", return_value=nullcontext(Mock()))
            stub("reset", return_value=positions(-40))
            role = stub("set_popup_role", side_effect=lambda ctx, value:
                        selected.update({"place.role": "p1" if value == "player" else "cpu"}))
            stub("stationary", return_value=("mine", "start"))
            stub("owned_bytes", side_effect=[raw, b'macro',changed])
            stub("file_bytes", return_value=changed)
            def change_loop(_ctx, role, count):
                previous = counts[role]
                counts[role] = count
                return previous

            loops = stub("loop", side_effect=change_loop)
            stub("replay", side_effect=[before, before])
            edits = stub("edit", side_effect=[(changed, []), (raw, [])])
            with self.assertRaisesRegex(RuntimeError, "expected x"):
                place.placement(ctx)
            self.assertEqual([call.args for call in edits.call_args_list],
                             [(ctx, "mine", "saves/start.json", 1), (ctx, "mine", "saves/start.json", -1)])
            self.assertEqual(loops.call_args.args, (ctx, "player", 2))
            self.assertEqual(role.call_args.args, (ctx, "cpu"))
            confirmed = place.index_doc(b'{"loop":{"player":2}}')
            confirm_index.assert_called_once_with(ctx, confirmed, loop_count=1)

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
