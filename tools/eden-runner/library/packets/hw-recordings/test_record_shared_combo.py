"""Default eligibility, real source identity and separate named save checks."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_shared_combo as shared
from recording_fixtures import KIRBY, ORIGINALS


class SharedCombo(unittest.TestCase):
    def setUp(self):
        self.inventory = {KIRBY: ORIGINALS[KIRBY]}
        self.menu = {"open":"1","page":"recording","row_id":"combo_helper","list.value":"[ON]"}
        self.clean = {"active":{"player":None,"cpu":None}}

    def test_default_requires_absent_original_and_untouched_option(self):
        shared.verify_default(self.inventory, self.menu, self.clean)
        for inventory, menu, index in ((dict(self.inventory, **{"settings.json":"old"}), self.menu, self.clean),
                (self.inventory, dict(self.menu, **{"list.value":"[OFF]"}), self.clean),
                (self.inventory, dict(self.menu, row_id="other"), self.clean),
                ({KIRBY:"wrong"}, self.menu, self.clean),
                (self.inventory, self.menu, dict(self.clean, drill={"kind":"combo","id":"foreign"}))):
            with self.subTest(inventory=inventory, menu=menu, index=index), self.assertRaises(RuntimeError):
                shared.verify_default(inventory, menu, index)

    def test_current_fighter_and_new_native_selected_file_are_both_required(self):
        name = "combo-2"
        donor = {"name":"Kirby tilt up 2","recorded_on":"Kirby"}
        link = {"from":"jab","to":"jab","from_shown":{"variant":1},"to_shown":{"variant":2}}
        combo = {"name":name,"recorded_on":"Mario","links":[link]}
        original = {"active":{"player":None,"cpu":None},"drill":{"kind":"combo","id":shared.KIRBY_ID}}
        selected = dict(original, drill={"kind":"combo","id":name})
        shared.verify_created(name, combo, donor, "Mario", original, selected)
        for actual, after in ((dict(combo, recorded_on="Kirby"), selected), (dict(combo, name="other"), selected),
                         (dict(combo, links=[dict(link, to="side_tilt")]), selected), (combo, original),
                         (combo, dict(selected, active={"player":"foreign","cpu":None}))):
            with self.subTest(actual=actual, after=after), self.assertRaises(RuntimeError):
                shared.verify_created(name, actual, donor, "Mario", original, after)

    def test_keyboard_refusal_keeps_accepted_grade_and_cannot_claim_new_file(self):
        with patch.object(shared, "keyboard_cursor", return_value=(0,0)), \
             patch.object(shared, "type_name", side_effect=RuntimeError("native refused")), \
             patch.object(shared.batch, "readback") as claim, patch.object(shared, "save") as note:
            with self.assertRaisesRegex(RuntimeError, "native refused"):
                shared.submit_and_read(object(), "combo-2", {}, "Mario", {})
            claim.assert_not_called()
            self.assertEqual(note.call_args.args[2]["status"], "unconfirmed")

    def test_native_name_cannot_claim_a_different_selected_file(self):
        with patch.object(shared, "keyboard_cursor", return_value=(0,0)), \
             patch.object(shared, "type_name"), patch.object(shared, "read_selection", return_value={
                 "drill":{"kind":"combo","id":"someone-elses"}}), patch.object(shared.batch, "readback") as claim:
            with self.assertRaisesRegex(RuntimeError, "different drill"):
                shared.submit_and_read(object(), "combo-2", {}, "Mario", {})
            claim.assert_not_called()

    def test_actual_file_bytes_and_native_drill_identify_the_named_save(self):
        donor = {"name":"Kirby tilt up 2", "recorded_on":"Kirby"}
        original = dict(self.clean, drill={"kind":"combo", "id":shared.KIRBY_ID})
        after = dict(original, drill={"kind":"combo", "id":"combo-2"})
        payload = {"name":"combo-2", "recorded_on":"Mario", "links":[{
            "from":"jab", "to":"jab", "from_shown":{"variant":1}, "to_shown":{"variant":2}}]}
        raw = json.dumps(payload).encode()
        def readback(_ctx, paths, *, validate):
            self.assertEqual(paths, ("combos/combo-2.json",))
            result = {paths[0]: raw}
            validate(result)
            return result
        with patch.object(shared, "keyboard_cursor", return_value=(0,0)), \
             patch.object(shared, "type_name"), patch.object(shared, "read_selection", return_value=after), \
             patch.object(shared.batch, "readback", side_effect=readback):
            actual = shared.submit_and_read(object(), "combo-2", donor, "Mario", original)
            self.assertEqual(actual, {"id":"combo-2", "sha256":hashlib.sha256(raw).hexdigest(), "file":payload})

    def test_naming_row_refuses_another_boot_before_character_selection(self):
        with TemporaryDirectory() as tmp, patch.object(shared, "setup_contact") as movement:
            out = Path(tmp)
            earlier = out / shared.ROW
            earlier.mkdir()
            selected = dict(self.clean, drill={"kind":"combo","id":shared.KIRBY_ID})
            (earlier/"shared-combo-attempt.json").write_text(json.dumps({
                "boot":"old", "active":selected, "sha256":shared.KIRBY_SHA}))
            (earlier/"shared-combo-proof.json").write_text(json.dumps({"result":{"index":selected}}))
            with self.assertRaisesRegex(RuntimeError, "current boot"):
                shared.named_combo(SimpleNamespace(row_dir=out/shared.NAME_ROW), None,
                                   SimpleNamespace(block={"boot":"new"}), (8,2), selected, {}, {}, [], None)
            movement.assert_not_called()

    def test_restore_refuses_unowned_pair(self):
        with patch.object(shared, "kinds", return_value=(7,2)), patch.object(shared, "pair"), \
             patch.object(shared, "change") as change:
            with self.assertRaisesRegex(RuntimeError, "fighter pair"):
                shared.restore_roster(object(), (8,2), [(0,2),(0,60)])
            change.assert_not_called()
