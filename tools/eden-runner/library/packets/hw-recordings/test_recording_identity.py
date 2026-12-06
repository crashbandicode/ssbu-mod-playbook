"""Exercise file actions against a native list independent of the chooser's projection."""
from contextlib import ExitStack, nullcontext
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_chain
import record_file
import record_drills
import record_notices
from recording_library import page_order


class NativeSaves:
    """Model only the five-row save file and its native binding, using explicit IDs."""

    def __init__(self, ids, files, binding):
        self.ids = list(ids)
        self.files = files
        self.binding = binding
        self.file = None
        self.cursor = 0
        self.deleted = []

    def section(self, ctx, group, column):
        assert (group, column) == (8, 0)
        self.file = None
        self.cursor = 0
        return self.menu(ctx)

    def at(self, ctx, page, position):
        state = self.menu(ctx, list=page)
        assert 0 <= position < int(state["list.count"])
        self.cursor = position
        return self.menu(ctx)

    def menu(self, ctx, **expected):
        if "playback.indicator" in expected:
            return expected
        state = {"open": "1", "list": "recording/file" if self.file else "recording/page/8/0",
                 "list.count": "5" if self.file else str(len(self.ids)), "list.index": str(self.cursor),
                 "list.value": "On" if self.file and self.file == self.binding and self.cursor == 0 else "Off"}
        for field, value in expected.items():
            if state[field] != value:
                raise RuntimeError(f"Native {field} expected {value}, observed {state[field]}")
        return state

    def press(self, button, ms):
        if button == "a" and self.file is None:
            self.file = self.ids[self.cursor]
            self.cursor = 0
        elif button == "a" and self.cursor == 4:
            self.deleted.append(self.file)
            del self.files[f"saves/{self.file}.json"]
            self.ids.remove(self.file)
            if self.binding == self.file:
                self.binding = None
            self.file = None
            self.cursor = 0
        elif button in ("right", "left") and self.file and self.cursor == 0:
            if button == "right":
                self.binding = self.file
            elif self.binding == self.file:
                self.binding = None
        elif button == "b" and self.file:
            self.file = None
            self.cursor = 0
        else:
            raise AssertionError((button, self.file, self.cursor))


class FileIdentity(TestCase):
    def test_cold_mixed_case_delete_leaves_inherited_file_byte_identical(self):
        self.check_delete(["own", "prior"], binding="prior", should_delete=True)

    def test_grouped_missing_start_advances_the_verified_root_only_after_handback(self):
        self.check_delete(["own", "prior"], binding=None, should_delete=True)
        self.check_delete(["own", "prior"], binding="prior", should_delete=True, foreign_index=True)

    def test_cold_mixed_case_reordered_native_target_refuses_and_restores_binding(self):
        for binding in (None, "prior"):
            with self.subTest(binding=binding):
                self.check_delete(["prior", "own"], binding=binding, should_delete=False)

    def test_mispredicted_donor_and_mispredicted_original_binding_are_recovered(self):
        self.check_delete(["third", "own", "prior"], binding="prior", should_delete=False)

    def test_changed_file_during_film_cue_cannot_spend_an_earlier_binding(self):
        self.check_delete(["own", "prior"], binding=None, should_delete=False, refocus=True)

    def test_new_backup_during_film_cue_survives_and_prevents_delete(self):
        self.check_delete(["own", "prior"], binding=None, should_delete=False, late_backup=True)

    def test_refocus_during_file_read_cannot_spend_an_earlier_binding(self):
        self.check_delete(["own", "prior"], binding="prior", should_delete=False, late_refocus=True)

    def test_delete_with_lost_ack_restores_the_inherited_binding(self):
        self.check_delete(["own", "prior"], binding="prior", should_delete=True, lost_ack=True)

    def test_save_id_shared_with_a_playback_slot_is_refused(self):
        self.check_delete(["own", "prior"], binding=None, should_delete=False, slot="own")

    def check_delete(self, ids, binding, should_delete, refocus=False, slot=None, late_backup=False,
                     late_refocus=False, lost_ack=False, foreign_index=False):
        row = record_notices
        inherited = b'{"name":"apple","player":{}}'
        owned = b'{"name":"Zebra","player":{}}'
        macro = b'{"start_save":"own"}'
        files = {"saves/prior.json": inherited, "saves/own.json": owned, "macros/take.json": macro}
        if "third" in ids:
            files["saves/third.json"] = b'{"name":"pear","player":{}}'
        hashes = {p: sha256(data).hexdigest() for p, data in files.items()}
        original = {f"saves/{key}.json": hashes.pop(f"saves/{key}.json") for key in ids if key != "own"}
        entries = {p: {"row": "first-reminder", "state": "created", "preclose_sha": digest}
                   for p, digest in hashes.items()}
        index_path = row.batch.INDEX
        native_index = {
            "active": {"player": "take", "cpu": None}, "loop": {"player": 1}, "bound_save": binding,
            "slots": [slot], "chord_notice_seen": True, "hot": {"macro": [], "save": []},
            "last_used": {"macro": {}, "save": {}},
        }
        prior_index = json.dumps(native_index).encode()
        entries[index_path] = {"restore": "baseline", "preclose_sha": sha256(prior_index).hexdigest()}
        rig = NativeSaves(ids, files, binding)
        selection_writes = 0
        position = {"positions": {i: {"x": i, "y": 0} for i in range(2)}}
        receipts = {}
        with TemporaryDirectory() as directory, ExitStack() as stack:
            def press(button, ms):
                nonlocal selection_writes
                rig.press(button, ms)
                if button == "right":
                    selection_writes += 1
                    at = selection_writes * 100
                    native_index["last_used"]["macro"]["take"] = at
                    native_index["last_used"]["save"][rig.binding] = at + 2
                    for kind, entries_by_kind in native_index["last_used"].items():
                        native_index["hot"][kind] = sorted(
                            entries_by_kind, key=lambda item: (-entries_by_kind[item], item))[:5]
                native_index["bound_save"] = rig.binding
                if lost_ack and button == "a" and rig.deleted and rig.file is None:
                    raise RuntimeError("Lost Delete acknowledgement")
            ctx = Mock(row_dir=Path(directory), press=press)
            ctx.runner.session_checks.directory = Path(directory)
            if foreign_index:
                ctx.play.side_effect = lambda _: native_index.update(migration={"unexpected": True})
            sample = row.routes.native_picker.Sample({"boot": "recording-test", "values": {
                "place.phase": "idle", "recording.popup.open": "0", "recording.capture.role": "",
                "playback.indicator": "",
            }}, 0)
            stack.enter_context(patch.object(row.routes, "BridgePickerIO"))
            stack.enter_context(patch.object(row.routes, "_tr_current", return_value=sample))
            def cue(label, **kwargs):
                if refocus and label == "delete-owned-start":
                    rig.file = "prior"
                if late_backup and label == "delete-owned-start":
                    files["saves/own.json.bak"] = b"retain this backup"
            def read_file(ctx, path, missing=False):
                if path == index_path:
                    return json.dumps(native_index).encode()
                if late_refocus and path == "saves/own.json.bak":
                    rig.file = "prior"
                return files.get(path) if missing else files[path]
            for name, fn in {
                "training": Mock(), "section": rig.section, "at": rig.at, "menu": rig.menu,
                "index": lambda ctx: {"hot": {"save": []}, "loop": {"player": 1},
                                      "active": {"player": "take"}, "bound_save": rig.binding, "slots": [slot]},
                "file_bytes": read_file,
                "take": lambda *args: nullcontext(cue), "loop": Mock(),
                "pair": lambda ctx: position, "displaced": lambda *args: position,
                "save": lambda ctx, name, data: receipts.setdefault(name, data),
            }.items():
                stack.enter_context(patch.object(row, name, fn))
            stack.enter_context(patch.object(row.routes, "tr_close", side_effect=lambda ctx: rig.section(ctx, 8, 0)))
            stack.enter_context(patch.object(row.batch, "file_bytes", side_effect=read_file))
            stack.enter_context(patch.object(row.batch, "originals", return_value=original))
            stack.enter_context(patch.object(row.batch, "shared_owners", return_value=hashes))
            stack.enter_context(patch.object(row.batch, "load", return_value={"roles": {"player": "take"}, "files": entries}))
            stack.enter_context(patch.object(row.batch, "removed"))
            write = stack.enter_context(patch.object(row.batch, "write"))
            if should_delete:
                if lost_ack or foreign_index:
                    message = "Lost Delete acknowledgement" if lost_ack else "qualified missing-start action"
                    with self.assertRaisesRegex(RuntimeError, message):
                        row.missing_start(ctx)
                    write.assert_not_called()
                    self.assertEqual(entries[index_path]["preclose_sha"], sha256(prior_index).hexdigest())
                else:
                    row.missing_start(ctx)
                    write.assert_called_once()
                    raw = read_file(ctx, index_path)
                    receipt = json.loads((Path(directory) / "recording-index-footprint.json").read_bytes())
                    self.assertEqual(receipt["preclose_sha"], sha256(raw).hexdigest())
                    self.assertEqual(entries[index_path]["preclose_sha"], sha256(raw).hexdigest())
                    self.assertNotEqual(raw, prior_index)
                self.assertEqual(rig.deleted, ["own"])
                self.assertEqual(receipts["delete-target"]["bound_save"], "own")
                self.assertNotIn("saves/own.json", files)
            else:
                error = "intended save"
                if slot:
                    error = "also selected"
                if refocus or late_refocus:
                    error = "Native list.value"
                if late_backup:
                    error = "backup"
                with self.assertRaisesRegex(RuntimeError, error):
                    row.missing_start(ctx)
                self.assertEqual(rig.deleted, [])
                self.assertNotIn("delete-target", receipts)
                self.assertEqual(files["saves/own.json"], owned)
            if late_backup:
                witness = json.loads((Path(directory) / "pre-dispatch-collisions.json").read_bytes())
                self.assertEqual(witness, {"saves/own.json.bak": [sha256(b"retain this backup").hexdigest()]})
            self.assertEqual((Path(directory) / "deleted-start-save.json").read_bytes(), owned)
        if late_backup:
            self.assertEqual(files["saves/own.json.bak"], b"retain this backup")
        self.assertEqual(files["saves/prior.json"], inherited)
        self.assertEqual(files["macros/take.json"], macro)
        self.assertEqual(rig.binding, binding)
        self.assertEqual({p: sha256(files[p]).hexdigest() for p in original}, original)

    def test_macro_menu_uses_hot_then_display_name_and_catalog_ties(self):
        names = {"chain": "Same", "take": "Same", "old": "apple", "own": "Zebra", "hi": "Recent"}
        self.assertEqual(page_order(names, ["gone", "hi", "hi"], {"chain"}),
                         ["hi", "take", "chain", "own", "old"])

    def test_role_assignment_requires_unique_native_file_witness(self):
        row = record_file
        for label, duplicate, succeeds in (("Zebra start", False, True), ("apple start", False, False),
                                           ("Zebra start", True, False)):
            with self.subTest(label=label, duplicate=duplicate), ExitStack() as stack:
                lib = {"own": {"name": "Zebra", "start_save": "z"},
                       "prior": {"name": "apple", "start_save": "z" if duplicate else "a"}}
                assigned = {"player": None, "cpu": "prior"}
                actions = []
                def press(button, ms):
                    actions.append(button)
                    assigned["player"] = "own" if label == "Zebra start" else "prior"
                ctx = Mock(press=press)
                index = lambda ctx: {"active": assigned}
                stack.enter_context(patch.object(record_chain, "macros", return_value=lib))
                stack.enter_context(patch.object(record_chain, "focus_macro", return_value=nullcontext()))
                stack.enter_context(patch.object(record_chain, "index", index))
                stack.enter_context(patch.object(row, "index", index))
                stack.enter_context(patch.object(row, "enter_macro", return_value={"list.count": "10"}))
                stack.enter_context(patch.object(row, "at", side_effect=lambda ctx, page, pos: {
                    "list.value": label + " · On" if pos == 0 else "Off", "recording.page.role": "player"}))
                stack.enter_context(patch.object(row, "file_bytes", side_effect=lambda ctx, path, missing:
                    b'{"name":"Zebra start"}' if path == "saves/z.json" else b'{"name":"apple start"}'))
                if succeeds:
                    record_chain.active(ctx, "own")
                else:
                    with self.assertRaisesRegex(RuntimeError, "uniquely identify"):
                        record_chain.active(ctx, "own")
                self.assertEqual(actions, ["right"] if succeeds else [])
                self.assertEqual(assigned, {"player": "own" if succeeds else None, "cpu": "prior"})

    def test_chain_file_is_identified_by_shape_and_unique_linked_start(self):
        # Role activation uses the real chooser. Supply actual native order separately.
        for order, writes in ((["take", "chain"], ["right"]), (["chain", "take"], [])):
            with self.subTest(order=order), ExitStack() as stack:
                lib = {"chain": {"name": "Zebra", "kind": "chain", "recordings": ["take"]},
                       "take": {"name": "Beta", "start_save": "landing"}}
                assigned = {"player": None, "cpu": "take"}
                native = {}
                actions = []
                def at(ctx, page, pos):
                    if page == "recording/page/8/1":
                        native["file"] = order[pos - 1]
                        return {"list.index": str(pos)}
                    value = "Landing · On" if pos == 0 else "Off"
                    return {"list.value": value, "recording.page.role": "player"}
                def press(button, ms):
                    actions.append(button)
                    assigned["player"] = native["file"]
                def index(ctx):
                    return {"hot": {"macro": []}, "active": dict(assigned)}
                for module, name, fn in (
                    (record_chain, "macros", lambda ctx: lib), (record_chain, "index", index),
                    (record_file, "section", lambda *args: {"recording.page.role": "player", "list.count": "4"}),
                    (record_file, "index", index), (record_file, "at", at), (record_file, "close_file", Mock()),
                    (record_file, "enter_macro", lambda ctx: {"list.count": "7" if native["file"] == "chain" else "10"}),
                    (record_file, "file_bytes", lambda ctx, path, missing: b'{"name":"Landing"}'),
                ):
                    stack.enter_context(patch.object(module, name, fn))
                ctx = Mock(press=press)
                if writes:
                    record_chain.active(ctx, "chain")
                else:
                    with self.assertRaisesRegex(RuntimeError, "identifiable"):
                        record_chain.active(ctx, "chain")
                self.assertEqual(actions, writes)
                self.assertEqual(assigned["cpu"], "take")

    def test_drill_does_not_assign_another_visible_or_unaccounted_combo(self):
        row = record_drills
        for count in (3, 4):
            with self.subTest(count=count), ExitStack() as stack:
                ctx = Mock()
                data = b'{"links":[]}'
                digest = sha256(data).hexdigest()
                for module, name, fn in (
                    (row, "training", Mock()), (row, "index", lambda ctx: {"drill": {"kind": "combo", "id": "owned"}}),
                    (row, "require_roster", Mock()), (row, "training_epoch", lambda ctx: nullcontext(Mock())),
                    (row, "roster_checkout", lambda *args, **kw: nullcontext()),
                    (row, "controls", lambda ctx: {"attack": "a"}),
                    (row, "section", lambda *args: {"list.count": str(count)}),
                    (row, "file_bytes", lambda *args: data),
                    (row, "temporary_option", lambda *args: nullcontext()),
                    (row.batch, "load", lambda ctx: {"roles": {"combo": "owned"}}),
                    (row.batch, "owned_bytes", lambda ctx, path: data),
                    (row.batch, "originals", lambda ctx: {"combos/prior.json": digest}),
                    (row.batch, "shared_owners", lambda ctx: {"combos/owned.json": digest}),
                ):
                    stack.enter_context(patch.object(module, name, fn))
                with self.assertRaisesRegex(RuntimeError, "isolate|identify"):
                    row.grade(ctx)
                ctx.press.assert_not_called()

    def test_active_file_with_ambiguous_start_is_never_cleared_for_reopen(self):
        ctx = Mock()
        library = {key: {"name": key, "start_save": "shared"} for key in ("own", "prior")}
        with ExitStack() as stack:
            for name, fn in (
                ("enter_macro", lambda ctx: {"list.count": "10"}),
                ("at", lambda ctx, page, pos: {"recording.page.role": "player",
                                               "list.value": "Start · On" if pos == 0 else "On · Player 1"}),
                ("index", lambda ctx: {"active": {"player": "own", "cpu": None}}),
                ("file_bytes", lambda ctx, path, missing: b'{"name":"Start"}'),
            ):
                stack.enter_context(patch.object(record_file, name, fn))
            with self.assertRaisesRegex(RuntimeError, "uniquely identify"):
                record_file.open_active_control(ctx, "own", "player", library, must_reopen=True)
        ctx.press.assert_not_called()

    def test_author_mixed_case_tie_and_hot_duplicate_refuse_restore_before_press(self):
        lib = {"beta": {"name": "Beta"}, "a-chain": {"name": "Same", "kind": "chain", "recordings": ["z-normal"]},
               "z-normal": {"name": "Same", "start_save": "normal"}, "alpha": {"name": "alpha"}}
        for hot, expected_page in (([], ["beta", "z-normal", "a-chain", "alpha"]),
                                   (["alpha", "alpha"], ["alpha", "beta", "z-normal", "a-chain"])):
            for target in ("z-normal", "a-chain"):
                with self.subTest(hot=hot, target=target), ExitStack() as stack:
                    ctx = Mock()
                    current = {"player": None, "cpu": "alpha"}
                    focused = []
                    def at(ctx, page, pos):
                        if page == "recording/page/8/1":
                            focused.append(expected_page[pos - 1])
                        return {"list.value": "Start · On" if pos == 0 else "Off", "recording.page.role": "player"}
                    def opened(ctx):
                        return {"list.count": "7" if focused[-1] == "a-chain" else "10"}
                    for name, fn in (
                        ("macros", lambda ctx: lib),
                        ("index", lambda ctx: {"hot": {"macro": hot}, "active": current.copy()}),
                        ("section", lambda *args: {"list.count": "6", "recording.page.role": "player"}),
                        ("at", at), ("close_file", Mock()), ("enter_macro", opened),
                    ):
                        stack.enter_context(patch.object(record_file, name, fn))
                    with self.assertRaisesRegex(RuntimeError, "Ambiguous recording name 'Same'"):
                        record_file.restore_active(ctx, {"player": target, "cpu": "alpha"})
                    self.assertEqual(focused, [target])
                    ctx.press.assert_not_called()
                    self.assertEqual(current, {"player": None, "cpu": "alpha"})

    def test_exact_active_role_id_is_available_even_with_duplicate_names(self):
        ctx = Mock()
        lib = {key: {"name": "Same"} for key in ("take", "other")}
        with patch.object(record_file, "at", return_value={"list.value": "On · CPU", "recording.page.role": "cpu"}), \
                patch.object(record_file, "index", return_value={"active": {"player": None, "cpu": "take"}}):
            control = record_file.verify_active_control(ctx, "take", "cpu", lib, {"list.count": "7"})
            self.assertEqual(control["list.value"], "On · CPU")
            with self.assertRaisesRegex(RuntimeError, "disagrees"):
                record_file.verify_active_control(ctx, "other", "cpu", lib, {"list.count": "7"})
        ctx.press.assert_not_called()

    def test_cannot_replace_role_when_its_previous_target_would_be_ambiguous(self):
        ctx = Mock()
        lib = {key: {"name": name} for key, name in (("own", "New"), ("prior", "Same"), ("other", "Same"))}
        original = {"player": "prior", "cpu": "other"}
        with patch.object(record_chain, "macros", return_value=lib), \
                patch.object(record_chain, "index", return_value={"active": original}), \
                patch.object(record_chain, "focus_macro", return_value=nullcontext()) as focus, \
                patch.object(record_file, "index", return_value={"active": original}), \
                patch.object(record_file, "at", return_value={"recording.page.role": "player", "list.value": "On · Player 1"}), \
                patch.object(record_file, "enter_macro", return_value={"list.count": "7"}):
            with self.assertRaisesRegex(RuntimeError, "Ambiguous recording name"):
                record_chain.active(ctx, "own")
        focus.assert_called_once_with(ctx, "prior", "player", lib)
        ctx.press.assert_not_called()

    def test_new_chain_and_combo_skip_renamed_display_label_and_backup(self):
        for folder, prefix in (("macros", "chain"), ("combos", "combo")):
            with self.subTest(folder=folder):
                payload = ('{"name":"' + prefix + '-1"}').encode()
                files = {f"{folder}/renamed.json": sha256(payload).hexdigest(), f"{folder}/{prefix}-2.json.bak": "backup"}
                with patch.object(record_drills.batch, "originals", return_value=files), \
                        patch.object(record_drills.batch, "shared_owners", return_value={}), \
                        patch.object(record_drills, "file_bytes", return_value=payload) as read:
                    self.assertEqual(record_drills.new_name(None, folder, prefix), prefix + "-3")
                    read.assert_called_once_with(None, f"{folder}/renamed.json")
