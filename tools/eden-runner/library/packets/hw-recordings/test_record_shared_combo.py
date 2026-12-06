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
                shared.submit_and_read(object(), "combo-2", {}, "Mario", {},
                                       before_submit=lambda: self.fail("submit not reached"),same_boot=lambda: None)
            claim.assert_not_called()
            self.assertEqual(note.call_args.args[2]["status"], "unconfirmed")

    def test_native_name_cannot_claim_a_different_selected_file(self):
        foreign = json.dumps({"drill":{"kind":"combo", "id":"foreign"}}).encode()
        with patch.object(shared, "keyboard_cursor", return_value=(0,0)), \
             patch.object(shared, "type_name", side_effect=lambda *a, before_submit: before_submit()), \
             patch.object(shared, "file_bytes", side_effect=lambda ctx,path,**unused: foreign if path == shared.batch.INDEX else None), \
             patch.object(shared.batch, "load", return_value={"files":{shared.batch.INDEX:{"before_sha":None}}}), \
             patch.object(shared.batch, "protect_pre_dispatch") as protect, patch.object(shared.batch, "readback") as claim:
            with self.assertRaisesRegex(RuntimeError, "different drill"):
                shared.submit_and_read(object(), "combo-2", {}, "Mario", {}, before_submit=lambda: None, same_boot=lambda: None)
            claim.assert_not_called()
            protect.assert_called_once()

    def test_actual_file_bytes_and_native_drill_identify_the_named_save(self):
        donor = {"name":"Kirby tilt up 2", "recorded_on":"Kirby"}
        original = dict(self.clean, drill={"kind":"combo", "id":shared.KIRBY_ID})
        after = dict(original, drill={"kind":"combo", "id":"combo-2"},
                     last_used={"combo":{"combo-2":7}},hot={"combo":["combo-2"]})
        payload = {"name":"combo-2", "recorded_on":"Mario", "links":[{
            "from":"jab", "to":"jab", "from_shown":{"variant":1}, "to_shown":{"variant":2}}]}
        raw = json.dumps(payload).encode()
        def readback(_ctx, paths, *, validate):
            self.assertEqual(paths, ("combos/combo-2.json",))
            result = {paths[0]: raw}
            validate(result)
            return result
        with patch.object(shared, "keyboard_cursor", return_value=(0,0)), \
             patch.object(shared, "type_name", side_effect=lambda *a, before_submit: before_submit()), \
             patch.object(shared, "file_bytes", return_value=json.dumps(after).encode()), \
             patch.object(shared.batch, "load", return_value={"files":{shared.batch.INDEX:{"before_sha":None}}}), \
             patch.object(shared.batch, "index_receipt"), patch.object(shared.batch, "readback", side_effect=readback):
            actual = shared.submit_and_read(object(), "combo-2", donor, "Mario", original, before_submit=lambda: None, same_boot=lambda: None)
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

class SharedJournal(unittest.TestCase):
    """Use the real reservation, ownership, collision and index receipt on both rows."""
    def setUp(self):
        import contextlib
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        root = Path(self.stack.enter_context(TemporaryDirectory()))
        self.boot = root / "boot"
        self.boot.mkdir()
        self.ctx = SimpleNamespace(runner=SimpleNamespace(boot_directory=self.boot, out=root / "out"),
                                   row_dir=root / "out" / shared.ROW)
        self.ctx.row_dir.mkdir(parents=True)
        self.inventory = {KIRBY: ORIGINALS[KIRBY]}
        (self.boot / "parity-session.json").write_text(json.dumps({"file_inventory":self.inventory}))
        self.disk = {}
        self.index = shared.batch.INDEX
        self.path = "combos/combo-1.json"
        self.fighter = "Mario"
        self.donor = {"name":"Kirby tilt up 2", "recorded_on":"Kirby"}
        self.combo = {"name":"combo-1", "recorded_on":"Mario", "links":[{
            "from":"jab", "to":"jab", "from_shown":{"variant":1}, "to_shown":{"variant":2}}]}
        self.before = {"active":{"player":None,"cpu":None}}
        self.selected = {**self.before, "drill":{"kind":"combo","id":shared.KIRBY_ID},
            "last_used":{"combo":{shared.KIRBY_ID:7}}, "hot":{"combo":[shared.KIRBY_ID]}}
        self.after = {**self.selected, "drill":{"kind":"combo","id":"combo-1"},
            "last_used":{"combo":{shared.KIRBY_ID:7,"combo-1":12}}, "hot":{"combo":["combo-1",shared.KIRBY_ID]}}
        self.raw = lambda doc: json.dumps(doc).encode()
        def read(ctx, path, missing=False):
            self.assertIs(ctx, self.ctx)
            if path not in self.disk and not missing:
                raise RuntimeError("missing native " + path)
            return self.disk.get(path)
        for mod in [shared, shared.batch]:
            self.stack.enter_context(patch.object(mod, "file_bytes", side_effect=read))
        self.stack.enter_context(patch.object(shared, "keyboard_cursor", return_value=(0,0)))
        self.stack.enter_context(patch.object(shared, "snapshot"))
        self.stack.enter_context(patch.object(shared, "check_focus"))
        self.stack.enter_context(patch.object(shared.routes, "_close_menu"))
        self.stack.enter_context(patch.object(shared, "save"))
        self.stack.enter_context(patch.object(shared.routes, "on_switch", return_value=False))
        self.stack.enter_context(patch.object(shared, "observe_name"))
        self.input = self.stack.enter_context(patch.object(shared, "press_once", side_effect=self.activate))
        self.anchor = SimpleNamespace(block={"boot":"native","schema":"tr.menu/1","filtered":False,"rev":1},
                                      connection=2,values={"scene":"training","keyboard":"0"})
        self.stack.enter_context(patch.object(shared, "read_selection", side_effect=lambda ctx:
            json.loads(self.disk[self.index]) if self.index in self.disk else self.before))

    def activate(self, *args):
        self.disk[self.index] = self.raw(self.selected)

    def drill(self):
        return shared.activate_shared_drill(self.ctx, None, self.anchor, self.anchor, self.before, self.inventory)

    def prepare_save(self):
        self.assertEqual(self.drill(), self.selected)
        self.assertEqual(shared.batch.load(self.ctx)["files"][self.index]["preclose_sha"],
                         hashlib.sha256(self.disk[self.index]).hexdigest())
        self.ctx.row_dir = self.ctx.row_dir.parent / shared.NAME_ROW
        self.ctx.row_dir.mkdir()
        shared.batch.reserve(self.ctx, shared.NAME_ROW, (self.path,), self.inventory)

    def submit(self, write):
        with patch.object(shared, "type_name", side_effect=write):
            return shared.submit_and_read(self.ctx, "combo-1", self.donor, self.fighter, self.selected,
                same_boot=lambda: None, before_submit=lambda: shared.reserve_write(
                    self.ctx, shared.NAME_ROW, (self.path,), self.inventory, self.selected, same_boot=lambda: None))

    def test_absent_then_selected_then_named_with_real_custody(self):
        self.prepare_save()
        def write(ctx, start, name, *, before_submit):
            before_submit()
            self.disk[self.index] = self.raw(self.after)
            self.disk[self.path] = self.raw(self.combo)
        saved = self.submit(write)
        self.assertEqual(saved["id"],"combo-1")
        self.assertEqual(shared.batch.shared_owners(self.ctx),{self.path:saved["sha256"]})
        self.assertEqual(shared.batch.load(self.ctx)["files"][self.index]["preclose_sha"],
                         hashlib.sha256(self.disk[self.index]).hexdigest())

    def test_registered_first_row_hands_off_to_registered_naming_row(self):
        from contextlib import nullcontext
        from unittest.mock import Mock
        self.ctx.runner.plan = {"rows":[{"id":"recordings-training"},{"id":shared.ROW}]}
        self.ctx.press = Mock()
        self.anchor.block["boot"] = "native"
        expected_focus = {"open":"1","page":"recording","row_id":"combo_helper","list.value":"[ON]"}
        for name, result in (("focus_option",expected_focus),("setup_contact",({},0,60)),
                             ("temporary_option",nullcontext()),("open_qualified_drill",self.anchor),
                             ("play_jabs",{}),("calibrated_combo",self.donor),
                             ("new_name","combo-1"),("section",None),("at",{"recording.page.role":"player","ack":"5"}),
                             ("pair",{"positions":{0:{"kind":"0"},1:{"kind":"60"}}}),("focus_combo",{})):
            self.stack.enter_context(patch.object(shared,name,return_value=result))
        self.stack.enter_context(patch.object(shared.time,"sleep"))
        self.stack.enter_context(patch.object(shared.routes,"tr_close"))
        self.stack.enter_context(patch.object(shared.routes,"fighter_entry",return_value={"name":"Mario"}))
        self.anchor.values.update({"list":shared.PAGE,"list.index":"0","ack":"5"})
        self.stack.enter_context(patch.object(shared,"snapshot",return_value=self.anchor))
        self.stack.enter_context(patch.object(shared,"save",side_effect=lambda ctx,name,obj:
            (Path(ctx.row_dir)/(name+".json")).write_text(json.dumps(obj))))
        first = shared.default_drill(self.ctx,None,self.anchor,(8,2),self.before,self.donor,self.inventory,[],Mock())
        (self.ctx.row_dir/"shared-combo-proof.json").write_text(json.dumps({"result":first}))
        self.ctx.row_dir = self.ctx.row_dir.parent/shared.NAME_ROW
        self.ctx.row_dir.mkdir()
        def write(ctx,start,name,*,before_submit):
            before_submit()
            self.disk[self.index] = self.raw(self.after)
            self.disk[self.path] = self.raw(self.combo)
        with patch.object(shared,"type_name",side_effect=write):
            io = Mock()
            io.read.return_value = self.anchor
            second = shared.named_combo(self.ctx,io,self.anchor,(8,2),self.selected,self.donor,self.inventory,[],Mock())
        self.assertEqual(second["id"],"combo-1")
        self.assertEqual(shared.batch.shared_owners(self.ctx)[self.path],second["sha256"])
        self.assertEqual(shared.batch.load(self.ctx)["files"][self.index]["preclose_sha"],
                         hashlib.sha256(self.disk[self.index]).hexdigest())

    def test_same_bytes_on_another_connection_or_boot_withhold_native_confirm(self):
        from unittest.mock import Mock
        self.prepare_save()
        for boot, connection in [("other",2),("native",3)]:
            with self.subTest(boot=boot,connection=connection):
                io = Mock()
                io.read.return_value = SimpleNamespace(block={**self.anchor.block,"boot":boot},connection=connection,
                                                       values={"scene":"training"})
                confirm = Mock()
                def real_keyboard(ctx, start, name, *, before_submit):
                    before_submit()
                    confirm()
                with patch.object(shared,"type_name",side_effect=real_keyboard), self.assertRaisesRegex(RuntimeError,"bridge"):
                    shared.submit_and_read(self.ctx,"combo-1",self.donor,"Mario",self.selected,
                        before_submit=lambda: shared.reserve_name_submission(
                            self.ctx,io,self.anchor,"combo-1",self.inventory,self.selected),
                        same_boot=lambda: self.fail("submission withheld"))
                confirm.assert_not_called()
                self.assertNotIn(self.path,shared.batch.shared_owners(self.ctx))

    def test_dismissed_applet_prevents_submit_even_when_index_and_boot_match(self):
        from unittest.mock import Mock
        self.prepare_save()
        for physical,read_keyboard in [(False,"observe_name"),(True,"keyboard_cursor")]:
            with self.subTest(physical=physical):
                io = Mock()
                io.read.return_value = self.anchor
                with patch.object(shared.routes,"on_switch",return_value=physical), \
                     patch.object(shared,read_keyboard,side_effect=RuntimeError("no owned keyboard")), \
                     self.assertRaisesRegex(RuntimeError,"no owned keyboard"):
                    shared.reserve_name_submission(self.ctx,io,self.anchor,"combo-1",self.inventory,self.selected)
                self.assertEqual(shared.batch.shared_owners(self.ctx),{})

    def test_committed_name_may_close_after_the_first_post_submit_read(self):
        from unittest.mock import Mock
        io = Mock()
        visible = SimpleNamespace(connection=self.anchor.connection,block=self.anchor.block,
                                  values={"scene":"training","keyboard":"1"})
        io.read.side_effect = [visible,self.anchor]
        self.ctx.check_stop = Mock()
        self.assertIs(shared.submitted_name_session(self.ctx,io,self.anchor),self.anchor)
        self.ctx.check_stop.assert_called_once()

    def test_reconnect_after_native_save_does_not_claim_or_protect_foreign_file(self):
        from console_fixtures import terminal_collisions
        from unittest.mock import Mock
        self.prepare_save()
        def write(ctx, start, name, *, before_submit):
            before_submit()
            self.disk[self.path] = self.raw(self.combo)
            self.disk[self.index] = self.raw(self.after)
        identity = Mock(side_effect=[None,None,RuntimeError("another boot"),RuntimeError("another boot")])
        with patch.object(shared,"type_name",side_effect=write), self.assertRaisesRegex(RuntimeError,"another boot"):
            shared.submit_and_read(self.ctx,"combo-1",self.donor,"Mario",self.selected,
                                   before_submit=lambda: None,same_boot=identity)
        self.assertFalse(shared.batch.shared_owners(self.ctx))
        self.assertFalse(terminal_collisions(self.boot))

    def test_lost_submit_with_foreign_file_preserves_it_for_checkout(self):
        from console_fixtures import terminal_collisions
        self.prepare_save()
        def lost(ctx, start, name, *, before_submit):
            before_submit()
            self.disk[self.index] = self.raw(self.after)
            self.disk[self.path] = self.raw({**self.combo, "recorded_on":"Kirby"})
            raise RuntimeError("lost foreign file receipt")
        with self.assertRaisesRegex(RuntimeError,"lost foreign file receipt"):
            self.submit(lost)
        self.assertNotIn(self.path, shared.batch.shared_owners(self.ctx))
        self.assertIn(self.path, terminal_collisions(self.boot))

    def test_pre_submit_callback_precedes_final_pad_input_on_each_keyboard(self):
        import recording_library as library
        from unittest.mock import Mock
        for hardware, confirm in [(True,"plus"),(False,"a")]:
            calls = []
            ctx = Mock()
            ctx.press.side_effect = lambda key,ms: calls.append(key)
            ctx.call.return_value = []
            with self.subTest(hardware=hardware), patch.object(library.routes,"on_switch",return_value=hardware), \
                    patch.object(library,"observe_name"), patch.object(library.time,"sleep"), patch.object(library,"save"):
                library.type_name(ctx,(0,0),"1",before_submit=lambda: calls.append("qualified"))
            self.assertEqual(calls[-2:],["qualified",confirm])
            self.assertEqual(calls.count("qualified"),1)

    def test_unattributed_index_refused_before_first_drill(self):
        self.disk[self.index] = self.raw(self.before)
        with self.assertRaisesRegex(RuntimeError,"baseline"):
            self.drill()
        self.input.assert_not_called()
        self.assertFalse(shared.batch.journal(self.ctx).exists())

    def test_same_index_bytes_after_disconnect_cannot_advance_the_drill_receipt(self):
        original_reader = shared.batch.file_bytes
        connection_lost = False
        def read(ctx, path, **options):
            nonlocal connection_lost
            raw = original_reader(ctx, path, **options)
            if path == self.index and raw == self.raw(self.selected):
                connection_lost = True
            return raw
        def observe(*args):
            if connection_lost:
                raise RuntimeError("bridge connection changed")
            return self.anchor
        with patch.object(shared.batch,"file_bytes",side_effect=read), patch.object(shared,"snapshot",side_effect=observe):
            with self.assertRaisesRegex(RuntimeError,"bridge connection changed"):
                self.drill()
        self.input.assert_called_once()
        self.assertNotIn("preclose_sha",shared.batch.load(self.ctx)["files"][self.index])

    def test_late_committed_index_is_qualified_without_a_second_confirm(self):
        from unittest.mock import Mock
        self.prepare_save()
        called = Mock()
        def write(ctx, start, name, *, before_submit):
            before_submit()
            called()
            self.disk[self.path] = self.raw(self.combo)
            raise RuntimeError("acknowledgement lost before native publication")
        self.ctx.check_stop = Mock(side_effect=lambda: self.disk.update({self.index:self.raw(self.after)}))
        with self.assertRaisesRegex(RuntimeError,"acknowledgement lost"):
            self.submit(write)
        called.assert_called_once()
        self.ctx.check_stop.assert_called_once()
        self.assertEqual(shared.batch.shared_owners(self.ctx)[self.path],hashlib.sha256(self.disk[self.path]).hexdigest())

    def test_foreign_index_fields_on_drill_are_not_adopted(self):
        self.selected["slots"] = ["foreign",None,None,None,None]
        with self.assertRaisesRegex(RuntimeError,"outside"):
            self.drill()
        self.assertNotIn("preclose_sha",shared.batch.load(self.ctx)["files"][self.index])
        self.input.assert_called_once()

    def test_each_collision_at_keyboard_confirmation_withholds_submit(self):
        from console_fixtures import terminal_collisions
        self.prepare_save()
        for path in (self.path, self.path+".tmp", self.path+".bak", self.index, self.index+".tmp",self.index+".bak"):
            def collide(ctx, start, name, *, before_submit):
                self.disk[path] = b"foreign"
                before_submit()
                self.fail("submitted a colliding name")
            with self.subTest(path=path), self.assertRaises(RuntimeError):
                self.submit(collide)
            self.assertIn(path,terminal_collisions(self.boot))
            if path == self.index:
                self.disk[path] = self.raw(self.selected)
            else:
                del self.disk[path]
        self.assertEqual(shared.batch.shared_owners(self.ctx),{})

    def test_lost_drill_receipt_is_reconciled_without_replay(self):
        def lost(*args):
            self.activate()
            raise RuntimeError("lost Drill acknowledgement")
        self.input.side_effect = lost
        with self.assertRaisesRegex(RuntimeError,"lost Drill acknowledgement"):
            self.drill()
        self.input.assert_called_once()
        self.assertEqual(shared.batch.load(self.ctx)["files"][self.index]["preclose_sha"],
                         hashlib.sha256(self.disk[self.index]).hexdigest())

    def test_lost_keyboard_acknowledgement_claims_only_verified_outputs(self):
        self.prepare_save()
        def lost(ctx, start, name, *, before_submit):
            before_submit()
            self.disk[self.index] = self.raw(self.after)
            self.disk[self.path] = self.raw(self.combo)
            raise RuntimeError("lost keyboard receipt")
        with self.assertRaisesRegex(RuntimeError,"lost keyboard receipt"):
            self.submit(lost)
        self.assertEqual(shared.batch.shared_owners(self.ctx),
                         {self.path:hashlib.sha256(self.disk[self.path]).hexdigest()})
        self.assertEqual(shared.batch.load(self.ctx)["files"][self.index]["preclose_sha"],
                         hashlib.sha256(self.disk[self.index]).hexdigest())
