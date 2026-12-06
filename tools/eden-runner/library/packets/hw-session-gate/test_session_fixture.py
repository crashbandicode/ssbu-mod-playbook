"""The standalone packet cannot Save over the original binding or lose its custody receipt."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
LIB = HERE.parent
sys.path[:0] = [str(HERE), str(LIB / "hw-recordings"), str(LIB / "hw-saves"),
                str(LIB / "hw-cpu-vis"), str(LIB / "tr-smoke"), str(HERE.parents[2])]
import cloud
import session_fixture as fixture
import recording_batch
import save_support


class SessionGatePacketTests(unittest.TestCase):
    def test_claimed_boot_owns_reservations_even_with_an_independent_output_parent(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            output = base / "receipt-copy" / "out"
            output.mkdir(parents=True)
            trap = output.parent / "parity-file-intents.json"
            trap.write_text('{"unrelated":"preserve"}')
            for backend in ("switch", "eden"):
                boot = base / backend
                boot.mkdir()
                (boot / "parity-session.json").write_text('{"file_inventory":{}}')
                runner = SimpleNamespace(out=output)
                if backend == "switch":
                    runner.session_checks = SimpleNamespace(directory=boot)
                else:
                    runner.boot_directory = boot
                    runner.session_checks = SimpleNamespace(session=base / "cold-baseline")
                ctx = SimpleNamespace(runner=runner, row_dir=output / "new-save")
                with patch.object(save_support, "observed_file", return_value=None):
                    save_support.reserve(ctx, "saves/save-1.json")
                self.assertEqual(recording_batch.journal(ctx).parent, boot)
                intent = json.loads((boot / "parity-file-intents.json").read_bytes())
                self.assertEqual(intent, {"saves/save-1.json": {"row":"new-save", "was_absent":True}})
            self.assertEqual(json.loads(trap.read_bytes()), {"unrelated":"preserve"})

    def test_numbered_save_issues_no_chord_if_original_remains_bound(self):
        ctx = Mock()
        records = {"save-1":{"name":"Save 1"}}
        with patch.object(fixture, "ledger", return_value={"file_inventory": {}}), \
                patch.object(fixture, "observed_file", return_value=None), \
                patch.object(fixture, "saves", return_value=records), patch.object(fixture, "reserve") as reserve, \
                patch.object(fixture, "set_binding") as change, patch.object(fixture, "index_state",
                    return_value={"bound_save":"save-1"}), patch.object(fixture.routes, "play") as chord:
            with self.assertRaisesRegex(RuntimeError, "still bound"):
                fixture.create_numbered(ctx, "save-1")
            reserve.assert_called_once_with(ctx, "saves/save-2.json")
            change.assert_called_once_with(ctx, records, "save-1", False)
            chord.assert_not_called()

    def test_existing_backup_refuses_before_reservation_or_pad(self):
        for inventory, current in (({"saves/save-1.json.bak": "original"}, None), ({}, b"new")):
            with self.subTest(inventory=inventory), patch.object(fixture, "saves", return_value={}), \
                    patch.object(fixture, "ledger", return_value={"file_inventory": inventory}), \
                    patch.object(fixture, "observed_file", return_value=current), \
                    patch.object(fixture, "reserve") as reserve, patch.object(fixture.routes, "play") as pad:
                with self.assertRaisesRegex(RuntimeError, "existing backup"):
                    fixture.create_numbered(Mock(), None)
                reserve.assert_not_called()
                pad.assert_not_called()

    def test_prepare_publishes_the_positive_bound_pair_under_the_row_directory(self):
        ctx = Mock()
        with tempfile.TemporaryDirectory() as directory:
            ctx.row_dir = directory
            actors = {"player": {"fighter_kind": 8}, "cpu": {"fighter_kind": 2}}
            created = {"id": "save-2", "path": "saves/save-2.json", "sha256": "2"*64, "saved": actors}
            expected = {"boot": "boot-1", "bound": {**{k: created[k] for k in ("id","path","sha256")}, **actors}}
            steps = []
            with patch.object(fixture, "prepare_before_save", side_effect=lambda _: steps.append("notice")), patch.object(fixture, "training"), patch.object(fixture, "saves", return_value={"save-1": {}}), patch.object(fixture, "options"), \
                    patch.object(fixture.routes, "_fetch_settings", return_value=json.dumps({"menu": fixture.SAVE_OPTIONS}).encode()), \
                    patch.object(fixture, "index_state", return_value={"bound_save":"save-1"}), \
                    patch.object(fixture, "create_numbered", side_effect=lambda *_: steps.append("save") or created) as create, \
                    patch.object(fixture, "observe", return_value=Mock(clock=("boot-1",1,2))):
                self.assertEqual(fixture.prepare(ctx), expected)
            create.assert_called_once_with(ctx, "save-1")
            self.assertEqual(steps, ["notice", "save"])
            self.assertEqual(json.loads((Path(directory)/"ko-native-save.json").read_bytes()), expected)
            self.assertEqual(json.loads((Path(directory)/"prepared-save.json").read_bytes())["bound_save"], "save-1")

    def test_duplicate_inactive_saves_do_not_receive_a_binding_press(self):
        records = {key: {"name": "Duplicate"} for key in ("old", "other", "scratch")}
        index = {"bound_save": "scratch"}
        page = SimpleNamespace(values={"list":"recording/page/8/0","list.count":"3","list.index":"0"})
        opened = SimpleNamespace(values={"list":"recording/file","list.count":"5","list.index":"0","list.value":"Off"})
        with patch.object(fixture, "section"), patch.object(cloud, "index", return_value=index), patch.object(
                cloud.routes, "tr_open"), patch.object(cloud.native, "menu", return_value=page), patch.object(
                cloud.native, "tap_menu", return_value=opened) as pad, patch.object(cloud.routes, "tr_close"):
            with self.assertRaisesRegex(RuntimeError, "identify"):
                fixture.set_binding(Mock(), records, "old", True)
            self.assertFalse(any(call.args[-1] == "main-menu-right" for call in pad.call_args_list))

    def test_native_bind_on_and_only_inactive_save_identify_the_open_file(self):
        for enable in (False, True):
            with self.subTest(enable=enable):
                index = {"bound_save": "scratch" if enable else "old"}
                records = {"old": {}, "scratch": {}}
                page = SimpleNamespace(values={"list":"recording/page/8/0","list.count":"2","list.index":"0"})
                opened = SimpleNamespace(values={"list":"recording/file","list.count":"5","list.index":"0",
                                                  "list.value":"Off" if enable else "On"})
                def tap(ctx, menu, action):
                    if action == "tap-a1":
                        return opened
                    self.assertEqual(action, "main-menu-right" if enable else "main-menu-left")
                    index["bound_save"] = "old" if enable else None
                records["old"]["name"], records["scratch"]["name"] = "A", "Z"
                with patch.object(fixture, "section"), patch.object(cloud, "index", return_value=index), patch.object(
                        cloud.routes, "tr_open"), patch.object(cloud.native, "menu", return_value=page), patch.object(
                        cloud.native, "tap_menu", side_effect=tap), patch.object(cloud.routes, "tr_close"):
                    fixture.set_binding(Mock(), records, "old", enable)
                    self.assertEqual(index["bound_save"], "old" if enable else None)

    def test_ambiguous_original_refuses_before_any_setting_or_save_mutation(self):
        with patch.object(fixture, "training"), patch.object(fixture.routes, "_fetch_settings",
                return_value=json.dumps({"menu": fixture.SAVE_OPTIONS}).encode()), patch.object(
                fixture, "saves", return_value={"old": {}, "other": {}}), patch.object(fixture, "index_state",
                return_value={"bound_save": "old"}), patch.object(fixture, "options") as options, patch.object(
                fixture, "create_numbered") as create, patch.object(fixture, "save"):
            with self.assertRaisesRegex(RuntimeError, "identify"):
                fixture.prepare(Mock())
            options.assert_not_called()
            create.assert_not_called()

    def test_restore_refuses_foreign_binding_before_any_pad(self):
        ctx = Mock()
        with patch.object(fixture, "saves", return_value={}), patch.object(fixture, "set_binding") as setting, \
                patch.object(fixture, "index_state", return_value={"bound_save":"other"}):
            with self.assertRaisesRegex(RuntimeError, "binding"):
                fixture.restore_binding(ctx, "original", "created")
            setting.assert_not_called()

    def test_manifest_materializes_the_four_candidate_rows_without_affecting_full_recordings(self):
        spec = importlib.util.spec_from_file_location("materialize_session", LIB/"tr-smoke"/"materialize.py")
        materializer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(materializer)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sha = "2" * 64
            pins = root/"pins.json"
            names = {"libtraining_rooms.nro":sha, **{f"other-{i}.nro":sha for i in range(20)}}
            pins.write_text(json.dumps({"plugins":names}))
            plan = materializer.materialize(root/"packet","offline",root,"3"*40,sha,pins=pins,packet=HERE)
            self.assertEqual([r["id"] for r in plan["rows"]], ["session-training","recording-discard-reset",
                "recording-discard-quit","recording-discard-load","ordinary-smash-session-gate"])
            self.assertEqual([r["end"] for r in plan["rows"][:-1]], [r["start"] for r in plan["rows"][1:]])
            self.assertEqual(plan["rows"][2]["steps"][0]["args"]["reentry_fighters"], ["Pikachu","Link"])
            physical = materializer.materialize(root/"physical", "sw", root, "3"*40, sha,
                                                hardware=True, pins=pins, packet=HERE)
            for packet, folder in ((plan, root/"packet"), (physical, root/"physical")):
                ordinary = next(row for row in packet["rows"] if row["id"] == "ordinary-smash-session-gate")
                self.assertEqual([step["run"] for step in ordinary["steps"]],
                                 ["reviewed_offline.py:run", "session_fixture.py:restore"])
                for filename in ("reviewed_offline.py", "stock_d_rules.py", "stock_qt_osk.py"):
                    self.assertTrue((folder/filename).is_file(), filename)
            for row in plan["rows"]:
                for step in row["steps"]:
                    module = step["run"].split(":")[0]
                    if module.endswith(".py"):
                        self.assertTrue((root/"packet"/module).is_file(), module)
            all_recordings = json.loads((LIB/"hw-recordings"/"rows.json").read_bytes())
            self.assertFalse({r["id"] for r in all_recordings["rows"]} & {r["id"] for r in plan["rows"][1:]})
