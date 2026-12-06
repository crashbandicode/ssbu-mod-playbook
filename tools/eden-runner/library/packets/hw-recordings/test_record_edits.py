"""Recording edit rows must identify the opened file and persist the requested change."""
import hashlib
import json
from pathlib import Path
import sys
from unittest import TestCase
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]

import record_edits as edit


class RecordingEdits(TestCase):
    def test_stale_bytes_inherited_file_and_sidecars_block_write_before_input(self):
        ctx = Mock()
        raw = b'{"name":"A"}'
        path = "macros/m.json"
        sha = hashlib.sha256(raw).hexdigest()
        for originals, owners, current, neighbor in (({path:sha},{path:sha},raw,None),
                ({},{path:sha},b'{}',None), ({},{path:sha},raw,b'old')):
            with self.subTest(original=originals, current=current, neighbor=neighbor):
                with patch.object(edit.batch, "originals", return_value=originals), \
                     patch.object(edit.batch, "shared_owners", return_value=owners), \
                     patch.object(edit, "file_bytes", side_effect=lambda c,p,**kw: current if p == path else neighbor):
                    with self.assertRaises(RuntimeError):
                        edit.owned_bytes(ctx, path)
                ctx.press.assert_not_called()

    def test_exact_rename_rejects_name_only_file_or_unchanged_draft(self):
        old = {"name":"Macro 1","frames":[1,2],"start_save":"macro-1-start"}
        edit.check_rename(old, {**old, "name":"ren-1"}, "ren-1")
        for wrong in (old, {"name":"ren-1"}, {**old, "name":"ren-1","frames":[1]}):
            with self.assertRaises(RuntimeError):
                edit.check_rename(old, wrong, "ren-1")

    def test_crop_requires_exact_strict_window_of_original(self):
        src = {"name":"Macro 1","frames":[1,2,3,4]}
        cut = {"name":"cut-1","frames":[2,3,4]}
        edit.check_crop(src, cut, "cut-1", 1, 4)
        for test, first, end in ((dict(cut,frames=[1,2,3]),1,4),(dict(cut,frames=[1,2,3,4]),0,4),
                                (dict(cut,name="Macro 1"),1,4),(cut,-1,4),(cut,1,8)):
            with self.assertRaises(RuntimeError):
                edit.check_crop(src, test, "cut-1", first, end)

    def test_made_combo_requires_source_name_fighter_and_real_links(self):
        made = {"name":"Combo 2","made_from":"macro-1","recorded_on":"Pikachu","links":[{"from":"jab","to":"jab"}]}
        edit.check_made(made, "Combo 2", "macro-1")
        for bad in ({"made_from":"macro-2"},{"name":"Unrelated"},{"links":[]},{"recorded_on":"Mario"},
                    {"kind":"input_drill"},{"links":[{"from":"jump","to":"jump"}]}):
            with self.assertRaises(RuntimeError):
                edit.check_made({**made, **bad}, "Combo 2", "macro-1")

    def test_sequence_edit_changes_only_member_order(self):
        original = {"name":"seq-1", "combos":["mario","kirby"], "schema":1}
        edit.check_sequence_edit(original,{**original,"combos":["kirby","mario"]}, ["kirby","mario"])
        for wrong in (original, {**original, "combos":["mario","mario"]},
                      {"name":"other", "combos":["kirby","mario"], "schema":1}):
            with self.assertRaises(RuntimeError):
                edit.check_sequence_edit(original,wrong,["kirby","mario"])

    def test_native_combo_name_and_filename_collisions_are_independent(self):
        # The first supplied file is named "combo-1", so "Combo 1" is a free label.
        docs = {"combo-1":{"name":"combo-1"}, "other":{"name":"Combo 2"}}
        files = {"combos/combo-1.json", "combos/combo-1-2.json.bak"}
        self.assertEqual(edit.numbered_combo(docs, files), ("Combo 1","combo-1-3"))

    def test_ordinary_file_action_observes_role_after_approach_before_press(self):
        from contextlib import ExitStack
        for live_role, live_id in (("cpu","p"),("player","other"),("player","p")):
            with self.subTest(live_role=live_role, live_id=live_id), ExitStack() as stack:
                ctx = Mock()
                def stub(name, result):
                    return stack.enter_context(patch.object(edit, name, return_value=result))
                stub("macros", {"p":{"name":"P"}})
                stub("section", {"recording.page.role":"cpu"})
                stub("point_macro", {})
                stub("open_active_control", {"list.count":"10","list.value":"On · Player 1"})
                stub("same_control", None)
                button = stub("at", {"list.count":"10","recording.page.role":live_role})
                stub("index", {"active":{"player":live_id}})
                stub("owned_bytes", b"payload")
                if live_role == "player" and live_id == "p":
                    self.assertEqual(edit.macro_action(ctx,"p",b"payload",3), ("cpu", button.return_value))
                else:
                    with self.assertRaises(RuntimeError):
                        edit.macro_action(ctx,"p",b"payload",3)
                if live_id == "p":
                    button.assert_called_once_with(ctx, "recording/file", 7)
                else:
                    button.assert_not_called()
                ctx.press.assert_not_called()

    def test_change_after_file_transfer_or_cue_does_not_confirm(self):
        control = {"scene": "training", "open": "1", "ack": "13", "ack.result": "handled",
                   "page": "recording", "keyboard": "0", "editor": "", "list": "recording/file",
                   "list.count": "10", "list.index": "5", "list.value": "", "recording.page.role": "player"}
        for change in ({"ack": "15"}, {"list.index": "9"}, {"recording.page.role": "cpu"},
                       {"list": "recording/picker"}, {"editor": "different"}, {}):
            with self.subTest(change=change):
                ctx = Mock()
                with patch.object(edit, "menu", return_value={**control, **change}):
                    if change:
                        with self.assertRaisesRegex(RuntimeError, "changed"):
                            edit.confirm_control(ctx, control, "a")
                        ctx.press.assert_not_called()
                    else:
                        edit.confirm_control(ctx, control, "a")
                        ctx.press.assert_called_once_with("a", 88)

    def test_wrong_identity_at_confirmation_never_submits_the_keyboard(self):
        import recording_library as lib
        ctx = Mock()
        with patch.object(lib.routes,"on_switch",return_value=True), self.assertRaisesRegex(RuntimeError,"changed"):
            lib.type_name(ctx, (0,0), "", before_submit=Mock(side_effect=RuntimeError("changed")))
        ctx.press.assert_not_called()

    def test_inventory_can_identify_two_ordered_combos_beside_an_input_drill(self):
        combos = {"b":{"name":"Bravo"}, "a":{"name":"alpha"}, "drill":{"name":"0","kind":"input_drill"}}
        ctx = Mock()
        with patch.object(edit,"menu",return_value={"list.count":"2"}):
            self.assertEqual(edit.show_picker(ctx, ["b","a"],combos), ["a","b"])
            with self.assertRaisesRegex(RuntimeError,"uniquely"):
                edit.show_picker(ctx, ["b","a"],{**combos,"a":{"name":"Bravo"}})
        ctx.press.assert_not_called()
