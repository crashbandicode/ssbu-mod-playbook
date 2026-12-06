"""Offline parity tests. All captures, reads and inputs in this suite are synthetic."""
from contextlib import contextmanager
import json
import importlib
import inspect
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
PACKET = HERE/"library/packets/tr-smoke"
sys.path.insert(0,str(PACKET))

import course_io
import editor_hooks
import layout_load
import materialize
import shared_arrows
import smoke_hitboxes
import smoke_one_frame
import item_ram
import smoke_common
import smoke_terrain


class ParityRows(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.ctx = SimpleNamespace(on="sw",row_dir=root,
            runner=SimpleNamespace(out=root/"out", session_checks=SimpleNamespace(directory=root), instances={"sw":{"hardware":True,"socket":"usb:///dev/test-pad"}}),
            check_stop=lambda:None)
        self.ctx.instance = self.ctx.runner.instances["sw"]

    def admit_layout_inventory(self, files=(), directories=None):
        baseline = self.ctx.row_dir / "baseline"
        baseline.mkdir(exist_ok=True)
        self.ctx.runner.session_checks.baseline = baseline
        inventory = {path: course_io.digest(raw) for path, raw in dict(files).items()}
        (baseline / "baseline.json").write_text(json.dumps({
            "files": {path: {"sha256": sha} for path, sha in inventory.items()},
            "directories": directories or {"": []},
        }))
        spec = {"file_inventory": inventory, "layout_inventory": {
            path: sha for path, sha in inventory.items()
            if Path(path).parent.as_posix() == "layouts" and path.endswith(".json")
        }}
        (self.ctx.row_dir / "parity-session.json").write_text(json.dumps(spec))
        return spec

    def test_clips_accept_verified_physical_take_only(self):
        @contextmanager
        def take(ctx,name,**kwargs):
            yield lambda label: None
            receipt = {"backend":"obs","film_complete":True,"film_probe":{"frames":12}}
            (ctx.row_dir/(name+"-take.json")).write_text(json.dumps(receipt))

        with patch.object(smoke_common.film,"fullscreen",return_value={}), patch.object(smoke_common.film,"take",take):
            with smoke_common.take(self.ctx,"physical",{}) as cue:
                cue("retained row action")
        witness=json.loads((self.ctx.row_dir/"physical-witness.json").read_text())
        self.assertTrue(witness["capture"]["film_complete"])

    def test_eden_uses_the_jump_observed_for_its_active_tag_and_boot(self):
        import routes
        self.ctx.instance["hardware"] = False
        mapping = {"boot": "tag1", "fighter": "8", "bindings": {"jump": "r", "attack": "x"},
                   "buttons": {"x": {"action": "attack"}, "r": {"action": "jump"}}}
        (self.ctx.row_dir / "control-mapping.json").write_text(json.dumps(mapping))
        io = Mock()
        io.read.return_value.block = {"boot": "tag1"}
        with patch.object(routes, "on_switch", return_value=False), \
             patch.object(routes, "BridgePickerIO", return_value=io), \
             patch.object(routes, "instance_path", return_value=self.ctx.row_dir / "bridge.log"):
            self.assertEqual(routes.gameplay_button(self.ctx, "jump"), "r")
            self.assertEqual(routes.gameplay_button(self.ctx, "attack"), "x")
            io.read.return_value.block = {"boot": "tag2"}
            with self.assertRaisesRegex(RuntimeError, "boot"):
                routes.gameplay_button(self.ctx, "jump")

    def test_stock_main_witness_rejects_demo_and_records_main(self):
        from contextlib import nullcontext
        import routes
        self.ctx.shot = Mock(return_value=self.ctx.row_dir / "stock.png")
        io = Mock()
        sample = SimpleNamespace(values={"screen": "demo"}, block={"boot": "first"})
        with patch.object(smoke_common.film, "take", return_value=nullcontext(Mock())), \
             patch.object(smoke_common.film, "fullscreen"), \
             patch.object(routes, "BridgePickerIO", return_value=io), \
             patch.object(routes.native_picker, "wait_sample", return_value=sample):
            with self.assertRaisesRegex(RuntimeError, "stock Main"):
                routes.record_parity_main(self.ctx)
            self.ctx.shot.assert_not_called()
            sample.values["screen"] = "main_menu"
            result = routes.record_parity_main(self.ctx)
        self.assertEqual(result["state"]["screen"], "main_menu")
        self.assertEqual(result["boot"], "first")
        self.ctx.shot.assert_called_once_with("stock-main")
        self.assertEqual(io.cursor.close.call_count, 2)

    def test_same_release_and_count_cannot_substitute_another_companion_at_start(self):
        pins = json.loads((PACKET/'card-pins.json').read_bytes())['plugins']
        other = dict(pins)
        other['libssbu_hw_bridge.nro'] = '0' * 64
        release = pins['libtraining_rooms.nro']
        self.ctx.runner.plan = {'target': {'plugin': {'nro_sha256': release}}}
        (self.ctx.row_dir/'journal.json').write_text(json.dumps({'lineup': {
            'release_sha256': release, 'plugin_count': 21, 'plugins': other}}))
        with patch.object(smoke_common.routes, 'bridge_alive', side_effect=AssertionError('unexpected I/O')):
            with self.assertRaisesRegex(RuntimeError, 'admission'):
                smoke_common.start(self.ctx)

    def test_warp_companion_preflight_on_main_precedes_fighter_selection_and_settings(self):
        self.ctx.runner.plan = {}
        reserve = Mock(side_effect=RuntimeError("occupied: save_states.json.bak"))
        picked = Mock()

        def train(ctx, *, after_main, **kwargs):
            after_main(ctx)
            picked()

        with (patch.dict(sys.modules, {"save_support": SimpleNamespace(reserve_numbered=reserve)}),
              patch.object(smoke_common.routes, "parity_training", side_effect=train),
              patch.object(smoke_common, "configure_settings") as settings,
              patch.object(smoke_common, "fixture_warp") as warp,
              self.assertRaisesRegex(RuntimeError, r"occupied: save_states\.json\.bak")):
            smoke_common.start(self.ctx)
        reserve.assert_called_once_with(self.ctx)
        picked.assert_not_called()
        settings.assert_not_called()
        warp.assert_not_called()

    def test_failed_media_refuses_gameplay_pass(self):
        @contextmanager
        def take(ctx,name,**kwargs):
            yield lambda label:None
        with patch.object(smoke_common.film,"fullscreen",return_value={}), patch.object(smoke_common.film,"take",take):
            with self.assertRaisesRegex(RuntimeError,"row media"):
                with smoke_common.take(self.ctx,"missing",{}):
                    pass

    def test_long_native_path_thresholds_apply_to_saved_geometry(self):
        anchors = [[-67.,65.],[69.,40.]]
        drawn = [{"anchor": p} for p in anchors]
        layout = {"targets": anchors, "paths": [{"slot": 0,"via": [[-170,650]]},
                                                {"slot": 1,"via": [[190,400]]}]}
        self.assertEqual([band["span_world_x"] for band in smoke_terrain.verified_bands(layout, drawn)], [50,50])
        layout["paths"][0]["via"][0][0] = -171
        with self.assertRaises(RuntimeError):
            smoke_terrain.verified_bands(layout, drawn)
        layout["paths"][0]["via"] = [[-400,590],[-170,650]]
        with self.assertRaises(RuntimeError):
            smoke_terrain.verified_bands(layout, drawn)

    def test_one_frame_requires_exact_tip_and_native_record(self):
        layout = {"schema_version": 4, "stage": 0, "used": 1, "name": "first",
                  "targets": [[0.,0.],[33.,7.]], "paths": [{"slot": 0,"via": [[180,0]]}]}
        smoke_one_frame.require_chord_layout(layout, layout["targets"], [180,0])
        with self.assertRaises(RuntimeError):
            smoke_one_frame.require_chord_layout(layout, layout["targets"], [179,0])
        smoke_one_frame.require_same_copy({**layout,"used":3,"name":"copy"}, layout)
        with self.assertRaises(RuntimeError):
            smoke_one_frame.require_same_copy({**layout,"paths":[]}, layout)

    def test_preview_back_must_preserve_count_and_both_anchors_at_native_precision(self):
        initial = [[-32.5,9.01029968],[-7.0,15.01029968]]
        smoke_one_frame.require_back_preserved("2","2",initial,initial)
        for count,targets in (("1",initial[:1]),("2",initial[::-1]),("2",[initial[0],[-7.0,15.02]])):
            with self.assertRaisesRegex(RuntimeError,"Preview Back changed"):
                smoke_one_frame.require_back_preserved("2",count,initial,targets)

    def test_shared_factory_read_rejects_wrong_native_module(self):
        synthetic = bytes(range(48))
        with patch.object(item_ram, "FACTORY_TAIL_SHA256", course_io.digest(synthetic)), \
             patch.object(item_ram,"reads",return_value={1:{"hex":synthetic.hex()}}) as read:
            self.assertEqual(item_ram.attest_factory(self.ctx)["length"],48)
            read.assert_called_once_with(self.ctx,("peek main+0x15db0c0 48",))
        with patch.object(item_ram,"reads",return_value={1:{"hex":"00"*48}}):
            with self.assertRaisesRegex(RuntimeError,"factory guard differs"):
                item_ram.attest_factory(self.ctx)

    def test_same_helpers_must_survive_wrong_upper_thunder(self):
        def snap(*ids):
            return {"items":[{"id":item,"kind":8} for item in ids]}
        smoke_hitboxes.require_two_helpers(snap(19,20),snap(20,19),snap(19,20))
        for replacement in (snap(19),snap(19,21),snap(19,20,21),snap(20,20)):
            with self.assertRaises(RuntimeError):
                smoke_hitboxes.require_two_helpers(snap(19,20),replacement)

    def test_exact_native_pose_checks_both_axes_and_facing(self):
        expected = {"x":1.0,"y":2.0,"lr":-1.0}
        self.assertTrue(smoke_common.same_pose(expected, expected))
        for key in expected:
            self.assertFalse(smoke_common.same_pose(expected,{**expected,key:expected[key]+.0001}))

    def test_native_state_refuses_unrelated_boot_or_filtered_reply(self):
        block={"values":{"phase":"placing"},"boot":"a","rev":3,"schema":"tr.practice/1","filtered":False}
        io = Mock()
        io.read.return_value.block = block
        with patch.object(editor_hooks.routes,"BridgePickerIO",return_value=io):
            self.assertEqual(editor_hooks.state(self.ctx,"tr.practice",{"phase":"placing"}),block)
            io.read.return_value.block = {**block,"boot":"b"}
            with self.assertRaisesRegex(RuntimeError,"guest boot"):
                editor_hooks.state(self.ctx,"tr.practice")
            io.read.return_value.block = {**block,"filtered":True}
            with self.assertRaisesRegex(RuntimeError,"Incomplete"):
                editor_hooks.state(self.ctx,"tr.practice")

    def test_new_layout_id_tracks_lowest_free_display_name_and_collision(self):
        docs = {"layouts/custom.json":{"name":"layout 1 · bAttLeFieLD","stage":0},
                "layouts/layout-2-battlefield.json":{"name":"Renamed","stage":0}}
        self.assertEqual(course_io.next_name(docs),"layouts/layout-2-battlefield-2.json")
        self.assertEqual(course_io.next_layout_slot(
            docs, 0, set(docs) | {"layouts/layout-2-battlefield-2.json.bak"}),
            "layouts/layout-2-battlefield-3.json")

    def test_native_save_is_journalled_before_pad_and_then_hashed(self):
        from console_rows import terminal_footprint

        name = "layouts/layout-1-battlefield.json"
        raw = json.dumps({"schema_version": 1, "name": "Layout 1 · Battlefield",
                          "stage": 0, "used": 1, "targets": [[0, 72]]}).encode()
        self.admit_layout_inventory()
        expected = {name, *course_io.companions(name)}
        def play(ctx, chord):
            self.assertEqual(chord,"tr-save")
            self.assertEqual(course_io.ledger(ctx),{name:"pending-native-save"})
            self.assertEqual(terminal_footprint(ctx.runner.session_checks.baseline, ctx.row_dir), expected)
        with patch.object(course_io,"file_bytes",side_effect=[None, None, None, raw, None, None]) as observed, \
             patch.object(course_io.routes,"play",play):
            result=course_io.save_native(self.ctx,"row")
        self.assertEqual({call.args[1] for call in observed.call_args_list}, expected)
        self.assertEqual(result["sha256"],course_io.digest(raw))
        self.assertEqual(course_io.ledger(self.ctx)[name],result["sha256"])

    def test_save_refuses_changed_inventory_and_unexpected_existing_layout(self):
        self.admit_layout_inventory({"layouts/u.json": b"original"})
        with patch.object(course_io,"file_bytes",return_value=b"{}"), patch.object(course_io.routes,"play") as play:
            with self.assertRaisesRegex(RuntimeError,"inventory"):
                course_io.save_native(self.ctx,"x")
            play.assert_not_called()
        self.admit_layout_inventory()
        name = "layouts/layout-1-battlefield.json"
        with (patch.object(course_io, "file_bytes", side_effect=lambda _, path, **kw: b"{}" if path == name else None),
              patch.object(course_io.console_fixtures, "protect_collision", create=True) as protect):
            with self.assertRaisesRegex(RuntimeError, "already exists"):
                course_io.prepare_save(self.ctx)
        protect.assert_called_once_with(self.ctx.row_dir, name, course_io.digest(b"{}"))

    def test_native_layout_write_refuses_partial_inventory_inherited_alias_or_live_sidecar(self):
        name = "layouts/layout-1-battlefield.json"
        tmp, bak = course_io.companions(name)
        for files, directories, live, incomplete, reason in (
                ({tmp.upper(): b"old"}, None, {}, False, "already exists"),
                ({tmp.upper(): b"old"}, None, {bak: b"new backup"}, False, "already exists"),
                ({"LAYOUTS/custom.json": b"old"}, {"": ["LAYOUTS"], "LAYOUTS": ["custom.json"]},
                 {}, False, "directory spelling"),
                ({}, {"": ["layouts"], "layouts": [Path(tmp).name], tmp: []}, {}, False, "already exists"),
                ({}, None, {tmp: b""}, False, "already exists"),
                ({}, None, {bak: b"orphan"}, False, "already exists"),
                ({bak: b"orphan"}, None, {}, False, "Unresolved original"),
                ({tmp: b"old"}, None, {}, True, "complete admitted file inventory")):
            with self.subTest(files=files, live=live, incomplete=incomplete):
                spec = self.admit_layout_inventory(files, directories)
                if incomplete:
                    spec["file_inventory"] = {}
                with patch.object(course_io, "session", return_value=spec), \
                     patch.object(course_io, "file_bytes", side_effect=lambda ctx, path, **kw: live.get(path)), \
                     patch.object(course_io.console_fixtures, "protect_collision", create=True) as protect, \
                     patch.object(course_io.routes, "play") as play:
                    with self.assertRaisesRegex(RuntimeError, reason):
                        course_io.save_native(self.ctx, "blocked")
                    play.assert_not_called()
                    if live:
                        [(path, raw)] = live.items()
                        protect.assert_called_once_with(self.ctx.row_dir, path, course_io.digest(raw))
                    else:
                        protect.assert_not_called()
                self.assertEqual(course_io.ledger(self.ctx), {})
                self.assertFalse((self.ctx.row_dir / "parity-file-intents.json").exists())

    def test_default_numbering_checks_only_the_borrowed_layouts_that_can_change_it(self):
        layout = {"schema_version": 1, "name": "layout 1 · battlefield", "stage": 0, "targets": [[0, 72]]}
        for borrowed, expected in (
                (layout, "layouts/layout-3-battlefield.json"),
                ({**layout, "schema_version": 4}, None),
                ({**layout, "targets": []}, None),
                ({**layout, "schema_version": 4, "name": "Layout 9 · Battlefield"},
                 "layouts/layout-1-battlefield.json")):
            with self.subTest(borrowed=borrowed):
                files = {"layouts/borrowed.json": json.dumps(borrowed).encode()}
                self.admit_layout_inventory(files)
                owned = self.ctx.row_dir / "parity-course-cleanup.json"
                owned.unlink(missing_ok=True)
                second = "layouts/layout-2-battlefield.json"
                files[second] = json.dumps({
                    **layout, "schema_version": 4, "name": "Layout 2 · Battlefield", "paths": [{"native": True}],
                }).encode()
                course_io.mark(self.ctx, second, course_io.digest(files[second]))
                with patch.object(course_io, "file_bytes", side_effect=lambda ctx, path, **kw: files.get(path)):
                    if expected:
                        self.assertEqual(course_io.predict_save(self.ctx), expected)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "Cannot prove native default-layout numbering"):
                            course_io.predict_save(self.ctx)

    def test_interrupted_first_layout_write_archives_transient_bytes_and_restores_empty_library(self):
        from console_fixtures import checkout, inventory, restore
        from console_rows import terminal_footprint
        from eden_checkout import ProfileFiles

        self.admit_layout_inventory()
        root = self.ctx.row_dir
        disk = ProfileFiles(root / "sd", allow_missing=True)
        baseline = root / "real-checkout"
        original = checkout(disk, baseline, before_launch=True)
        self.ctx.runner.session_checks.baseline = baseline
        name = "layouts/layout-1-battlefield.json"
        tmp, _ = course_io.companions(name)
        output = root / "sd" / tmp
        partial = b"partial layout write"

        def stopped_after_dispatch(ctx, chord):
            output.parent.mkdir(parents=True)
            output.write_bytes(partial)
            raise RuntimeError("synthetic interruption after dispatch")

        with patch.object(course_io, "file_bytes", return_value=None), \
             patch.object(course_io.routes, "play", stopped_after_dispatch):
            with self.assertRaisesRegex(RuntimeError, "synthetic interruption"):
                course_io.save_native(self.ctx, "unused")
        restore(disk, baseline, terminal_footprint(baseline, root))
        self.assertEqual(inventory(disk), original)
        self.assertEqual((baseline / "terminal-removed" / tmp).read_bytes(), partial)
        archived = [row for row in json.loads((baseline / "restore.json").read_bytes()) if row["operation"] == "archived"]
        self.assertEqual([row["sha256"] for row in archived], [course_io.digest(partial)])

    def test_interrupted_layout_replacement_archives_both_recovery_paths(self):
        from console_fixtures import checkout, inventory, restore
        from console_rows import terminal_footprint
        from eden_checkout import ProfileFiles

        self.admit_layout_inventory()
        root = self.ctx.row_dir
        disk = ProfileFiles(root / "sd", allow_missing=True)
        baseline = root / "real-checkout"
        original = checkout(disk, baseline, before_launch=True)
        self.ctx.runner.session_checks.baseline = baseline
        name = "layouts/layout-1-battlefield.json"
        primary = disk.root / name
        primary.parent.mkdir(parents=True)
        old, partial = b'{"used":2,"stage":0}', b"partial recency write"
        primary.write_bytes(old)
        course_io.mark(self.ctx, name, course_io.digest(old))
        with patch.object(course_io, "file_bytes", return_value=None):
            course_io.prepare_load(self.ctx, name)
        tmp, bak = (disk.root / path for path in course_io.companions(name))
        tmp.write_bytes(partial)
        primary.rename(bak)
        from console_rows import terminal_file_claims, terminal_layout_loads
        claims = terminal_file_claims(root)
        with self.assertRaisesRegex(RuntimeError, "missing for claimed Layout"):
            restore(disk, baseline, terminal_footprint(baseline, root), claimed_files=claims)
        course_io.arm_layout_load(self.ctx, name, old)
        for _ in range(2):
            restore(disk, baseline, terminal_footprint(baseline, root), claimed_files=claims,
                    pending_loads=terminal_layout_loads(root))
        self.assertEqual(inventory(disk), original)
        archive = baseline / "terminal-removed" / "layouts"
        self.assertEqual((archive / tmp.name).read_bytes(), partial)
        self.assertEqual((archive / bak.name).read_bytes(), old)

    def test_stopped_layout_load_restores_only_exact_owned_bytes_or_its_dispatched_recency(self):
        from console_fixtures import checkout, inventory, restore
        from console_rows import terminal_file_claims, terminal_footprint, terminal_layout_loads
        from eden_checkout import ProfileFiles

        target = "layouts/layout-1-battlefield.json"
        layout = {"stage": 0, "used": 4, "targets": [1, 2], "name": "Layout 1 · Battlefield"}
        before = json.dumps(layout).encode()
        for case in ("unarmed", "wrong-targets", "changed-type", "unchanged-clock", "valid", "exact"):
            with self.subTest(case=case), TemporaryDirectory() as temp:
                root = Path(temp)
                self.ctx.runner.session_checks.directory = root
                disk = ProfileFiles(root / "sd", allow_missing=True)
                baseline = root / "checkout"
                original = checkout(disk, baseline, before_launch=True)
                file = disk.root / target
                file.parent.mkdir(parents=True)
                course_io.mark(self.ctx, target, course_io.digest(before))
                if case != "unarmed":
                    course_io.arm_layout_load(self.ctx, target, before)
                updated = {**layout, "used": 5}
                if case == "wrong-targets":
                    updated["targets"] = [2, 1]
                if case == "changed-type":
                    updated["targets"] = [True, 2]
                if case == "unchanged-clock":
                    updated["used"] = 4
                actual = before if case == "exact" else json.dumps(updated, indent=2).encode()
                file.write_bytes(actual)

                def finish():
                    restore(disk, baseline, terminal_footprint(baseline, root),
                            claimed_files=terminal_file_claims(root), pending_loads=terminal_layout_loads(root))
                if case in ("valid", "exact"):
                    finish()
                    finish()  # recover after archival and removal without a live bridge
                    self.assertEqual(inventory(disk), original)
                    self.assertEqual((baseline / "terminal-removed" / target).read_bytes(), actual)
                else:
                    closed = inventory(disk)
                    with self.assertRaisesRegex(RuntimeError, "claimed Layout"):
                        finish()
                    self.assertEqual(inventory(disk), closed)
                    self.assertFalse((baseline / "terminal-removed").exists())

    def test_dispatched_layout_write_leaves_partial_companions_for_checkout(self):
        path = "layouts/layout-1-battlefield.json"
        previous = {"name": "Layout 1 · Battlefield", "stage": 0, "used": 1}
        published = json.dumps({**previous, "used": 2}).encode()
        before = course_io.digest(json.dumps(previous).encode())
        for load in (False, True):
            with self.subTest(load=load):
                starting = before if load else "pending-native-save"
                course_io.mark(self.ctx, path, starting)
                with (patch.object(course_io, "file_bytes", side_effect=[published, b"partial"]) as obs,
                      patch.object(course_io.console_fixtures, "protect_collision", create=True) as protect):
                    with self.assertRaisesRegex(RuntimeError, "transaction path already exists"):
                        if load:
                            course_io.accept_used(self.ctx, path, previous)
                        else:
                            course_io.collected(self.ctx, path, "row")
                self.assertEqual(obs.call_args.args[1], path + ".tmp")
                protect.assert_not_called()
                self.assertEqual(course_io.ledger(self.ctx), {path: starting})

    def test_load_refuses_geometry_change_and_non_owned_courses(self):
        name="layouts/u.json"
        with self.assertRaisesRegex(RuntimeError,"run-owned"):
            course_io.accept_used(self.ctx,name,{})
        course_io.mark(self.ctx,name,"a"*64)
        previous={"used":1,"targets":[[0,72]]}
        with patch.object(course_io,"file_bytes",return_value=b'{"used":2,"targets":[]}'):
            with self.assertRaisesRegex(RuntimeError,"course content"):
                course_io.accept_used(self.ctx,name,previous)

    def test_verified_file_transfer_refuses_old_mirror_even_with_fresh_completion(self):
        name = "layouts/l.json"
        root = self.ctx.row_dir
        mirror = root/"bridge/files"/name
        mirror.parent.mkdir(parents=True)
        mirror.write_bytes(b"stale")
        fresh = b"fresh"
        reply = f"[Bridge] file_end name={name} bytes=5 sha256={course_io.digest(fresh)} result=ok mirrored=true"
        def wait(ctx,cursor,until,predicate,label):
            return predicate(reply)
        with patch.object(course_io.routes,"instance_path",return_value=root/"bridge.log"), \
             patch.object(course_io.routes,"_spool_file"), patch.object(course_io.routes,"_wait_bridge_lines",wait):
            with self.assertRaisesRegex(RuntimeError,"mirrored bytes"):
                course_io.file_bytes(self.ctx,name)
            mirror.write_bytes(fresh)
            self.assertEqual(course_io.file_bytes(self.ctx,name),fresh)

    def test_layout_sidecar_absence_requires_the_exact_native_read_refusal(self):
        name = "layouts/l.json.tmp"
        prefix = f"[Bridge] req file result=error reason=read name={name} error="
        missing = prefix + "Result code: 514 frame=42 wall=1000"
        lines = [missing]

        def wait(ctx, cursor, until, predicate, label):
            for line in lines:
                reply = predicate(line)
                if reply is not None:
                    return reply
            raise AssertionError("missing synthetic terminal reply")

        with patch.object(course_io.routes, "instance_path", return_value=self.ctx.row_dir / "bridge.log"), \
             patch.object(course_io.routes, "_spool_file"), patch.object(course_io.routes, "_wait_bridge_lines", wait):
            self.assertIsNone(course_io.file_bytes(self.ctx, name, missing_ok=True))
            lines[:] = [prefix + "Permission denied (os error 13) frame=42 wall=1000"]
            with self.assertRaisesRegex(RuntimeError, "Permission denied"):
                course_io.file_bytes(self.ctx, name, missing_ok=True)
            lines[:] = [f"[Bridge] file_data name={name}", missing]
            with self.assertRaisesRegex(RuntimeError, "Result code: 514"):
                course_io.file_bytes(self.ctx, name, missing_ok=True)

    def test_native_warp_matches_saved_slot_and_both_fighter_receipts(self):
        bodies = [{"kind":8,"x":-40.0,"y":0.0103,"lr":1},{"kind":2,"x":40.0,"y":0.0103,"lr":-1}]
        moved = [{**bodies[0],"x":-37.5},bodies[1]]
        roles = {role: {**b, "fighter_kind": b["kind"]} for role, b in zip(("player", "cpu"), bodies)}
        raw = json.dumps({role: [state] for role, state in roles.items()}).encode()
        named = json.dumps({"name": "Save 1", **roles}).encode()
        target = "saves/save-1.json"
        binding = b'{"bound_save":"save-1"}'
        replies = {"save_states.json": iter((None, None, raw, raw)),
                   "recording-index.json": iter((None, None, binding, binding)),
                   target: iter((named, named))}
        save_support = SimpleNamespace(observed_file=lambda ctx, name, **kw: next(replies[name]),
                                       reserve=Mock(), claim=Mock(return_value=course_io.digest(named)),
                                       ledger=Mock(return_value={}), reserve_numbered=Mock())
        def wait(ctx,cursor,until,read,label):
            if label=="TR Save completion":
                return read("[TrainingRooms] state saved slot=1 entry=1 (file queued)")
            for i,b in enumerate(bodies):
                result = read(f"[TrainingRooms] state placed entry={i} x={b['x']} y={b['y']} lr={b['lr']}")
            self.assertEqual(len(result),2)
            return result
        self.ctx.stick=Mock()
        with patch.dict(sys.modules, {"save_support": save_support}), \
             patch.object(smoke_common.course_io, "session", return_value={"save_inventory": {}, "file_inventory": {}}), \
             patch.object(smoke_common.routes, "_current_settings", return_value={"menu": self.fixture_chords()}), \
             patch.object(smoke_common, "native_owner", return_value={"boot": "boot"}), \
             patch.object(smoke_common.routes,"native_state",return_value={"stage":0,"scene":{"class":"training"}}), \
             patch.object(smoke_common.routes,"_switch_hw",return_value=Mock(fighters_now=Mock(side_effect=[dict(enumerate(pair)) for pair in (bodies,moved,bodies)]))), \
             patch.object(smoke_common.routes,"instance_path",return_value=self.ctx.row_dir/"bridge.log"), \
             patch.object(smoke_common.routes,"_wait_bridge_lines",wait), \
             patch.object(smoke_common.routes,"play") as play:
            def verify_reservations(ctx, macro):
                save_support.reserve.assert_called_once_with(ctx, target, transaction_files=True)
                save_support.reserve_numbered.assert_called_once_with(ctx, boot="boot")
            play.side_effect = verify_reservations
            receipt = smoke_common.fixture_warp(self.ctx)
        self.assertEqual([c.args[1] for c in play.call_args_list],["tr-save","tr-load"])
        self.assertEqual(receipt["loaded"],bodies)
        self.assertEqual(receipt["file_sha256"],course_io.digest(raw))
        self.assertEqual(receipt["named_save"], {"id":"save-1", "path": target, "sha256": course_io.digest(named)})
        save_support.claim.assert_called_once_with(self.ctx, target, named)

    @staticmethod
    def fixture_chords():
        return {"save_state_slot": [1, 0, 0, 0, 0],
                "save_state_save": [int(i in (6, 9)) for i in range(16)],
                "save_state_load": [int(i in (6, 8)) for i in range(16)]}

    def test_native_warp_refuses_inherited_numbered_or_named_save_before_any_chord(self):
        occupied = json.dumps({role: [{"fighter_kind": 8}] + [{"fighter_kind": -1}] * 4
                               for role in ("player", "cpu")}).encode()
        for data, explanation in (({"save_states.json": occupied}, "slot 1 is occupied"),
                                  ({"recording-index.json": b'{"bound_save":"inherited"}'}, "existing named binding")):
            with self.subTest(explanation=explanation):
                support = SimpleNamespace(observed_file=lambda ctx, name, **kw: data.get(name),
                                          reserve=Mock(), claim=Mock(), ledger=Mock(), reserve_numbered=Mock())
                with patch.dict(sys.modules, {"save_support": support}), \
                     patch.object(smoke_common.routes, "_current_settings", return_value={"menu": self.fixture_chords()}), \
                     patch.object(smoke_common.routes, "native_state", return_value={"stage": 0, "scene": {"class": "training"}}), \
                     patch.object(smoke_common.routes, "_switch_hw", return_value=Mock(fighters_now=Mock(return_value={0: {}, 1: {}}))), \
                     patch.object(smoke_common.routes, "instance_path", return_value=self.ctx.row_dir / "bridge.log"), \
                     patch.object(smoke_common, "native_owner", return_value={"boot": "boot"}), \
                     patch.object(smoke_common.routes, "play") as play:
                    with self.assertRaisesRegex(RuntimeError, explanation):
                        smoke_common.fixture_warp(self.ctx)
                play.assert_not_called()
                support.reserve.assert_not_called()

    def test_numbered_save_refuses_a_new_binding_after_reservation(self):
        bindings = iter((None, b'{"bound_save":"foreign"}'))
        support = SimpleNamespace(
            observed_file=lambda _, path, **kw: next(bindings) if path == "recording-index.json" else None,
            reserve=Mock(), claim=Mock(), ledger=Mock(return_value={}), reserve_numbered=Mock())
        with patch.dict(sys.modules, {"save_support": support}), \
                patch.object(course_io, "session", return_value={"file_inventory": {}, "save_inventory": {}}), \
                patch.object(smoke_common.routes, "_current_settings", return_value={"menu":self.fixture_chords()}), \
                patch.object(smoke_common.routes, "native_state", return_value={"stage":0, "scene":{"class":"training"}}), \
                patch.object(smoke_common.routes, "instance_path", return_value=self.ctx.row_dir/"bridge.log"), \
                patch.object(smoke_common.routes, "_switch_hw", return_value=Mock(fighters_now=Mock(return_value={0:{},1:{}}))), \
                patch.object(smoke_common, "native_owner", return_value={"boot": "boot"}), \
                patch.object(smoke_common.routes, "play") as play:
            with self.assertRaisesRegex(RuntimeError, "changed before dispatch"):
                smoke_common.fixture_warp(self.ctx)
        support.reserve.assert_called_once_with(self.ctx, "saves/save-1.json", transaction_files=True)
        play.assert_not_called()
        support.claim.assert_not_called()

    def test_named_fixture_reserves_in_the_admitted_checkout_and_preserves_foreign_sidecars(self):
        import importlib.util
        source = Path(smoke_common.__file__).resolve().parent.parent / "hw-saves" / "save_support.py"
        spec = importlib.util.spec_from_file_location("fixture_save_support", source)
        support = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(support)
        admitted = self.ctx.runner.session_checks.directory / "first-boot"
        admitted.mkdir()
        self.ctx.runner.session_checks.directory = admitted
        original = {"save_inventory": {}, "file_inventory": {}}
        (admitted / "parity-session.json").write_text(json.dumps(original))
        target = "saves/save-1.json"
        self.assertEqual(course_io.session(self.ctx), original)
        intent = admitted / "parity-file-intents.json"
        with (patch.object(support, "observed_file", side_effect=lambda _, path, **kw:
                           b"foreign" if path == target + ".tmp" else None),
              patch.object(support.console_fixtures, "protect_collision", create=True) as protect):
            with self.assertRaisesRegex(RuntimeError, "occupied"):
                support.reserve(self.ctx, target, transaction_files=True)
        protect.assert_called_once_with(admitted, target + ".tmp", course_io.digest(b"foreign"))
        self.assertFalse(intent.exists())
        with patch.object(support, "observed_file", return_value=None):
            support.reserve(self.ctx, target, transaction_files=True)
        entries = json.loads(intent.read_bytes())
        self.assertEqual(set(entries), {target, target + ".tmp", target + ".bak"})
        with patch.object(support, "observed_file", return_value=None) as read:
            support.reserve_numbered(self.ctx, boot="boot")
        entries = json.loads(intent.read_bytes())
        self.assertEqual(set(entries), {target, target + ".tmp", target + ".bak",
                                        "save_states.json.tmp", "save_states.json.bak"})
        self.assertTrue(all(call.kwargs["expected_boot"] == "boot" for call in read.call_args_list))
        late = "save_states.json.bak"
        with (patch.object(support, "observed_file", side_effect=lambda _, path, **kw:
                           b"late backup" if path == late else None),
              self.assertRaisesRegex(RuntimeError, "transaction path is occupied")):
            support.reserve_numbered(self.ctx, boot="boot")
        self.assertEqual(json.loads(intent.read_bytes()), entries)
        self.assertEqual(support.console_fixtures.terminal_collisions(admitted),
                         {late: [course_io.digest(b"late backup")]})
        for path, item in entries.items():
            expected = {"was_absent": True, "row": self.ctx.row_dir.name}
            if path in support.NUMBERED_COMPANIONS:
                expected["boot"] = "boot"
            self.assertEqual(item, expected, path)
        self.assertFalse((admitted.parent / intent.name).exists())

    def test_layout_menu_orders_hot_five_then_remaining_names(self):
        docs={str(i):{"name":str(i),"used":10-i,"stage":0} for i in range(7)}
        docs["5"]["name"]="Z"
        self.assertEqual(smoke_terrain.ordered_course_index("6",docs)[0],5)

    def test_recording_abort_can_close_an_owned_idle_preferences_popup(self):
        idle = {"place.phase": "idle", "place.popup": "0"}
        with patch.object(smoke_common, "menu_state", side_effect=[{**idle, "place.popup": "1"}, idle]), \
             patch.object(smoke_common.routes, "play") as play:
            self.assertEqual(shared_arrows.record_close(self.ctx), idle)
        play.assert_called_once_with(self.ctx, "tap-b1")

    def test_native_layout_confirmation_requires_fresh_file_and_action_crops(self):
        from PIL import Image

        def reference(label, title, action):
            path = self.ctx.row_dir / f"{label}.png"
            image = Image.new("RGB", (8, 8))
            image.putpixel((1, 1), (title, 255, 255))
            image.putpixel((1, 5), (action, 255, 255))
            image.save(path)
            return {"reference": str(path), "sha256": course_io.digest(path.read_bytes())}

        refs = {"frame": [8, 8], "title_roi": [0, 0, 8, 4], "action_roi": [0, 4, 8, 8],
                "load": reference("own-load", 255, 255),
                "other_title": reference("inherited-load", 63, 255),
                "other_action": reference("own-rename", 255, 63)}
        layout = {"name": "Layout 1 · Battlefield", "stage": 0, "used": 1}
        target = "layouts/layout-1-battlefield.json"
        base = self.admit_layout_inventory()
        raw = json.dumps(layout).encode()
        sha = course_io.digest(raw)
        scene = "training"
        for candidate, available, fresh, duplicate, expected in (
                ("other_title", True, True, False, ["down", "a"]),
                ("other_action", True, True, False, ["down", "a"]),
                ("load", True, False, False, ["down", "a"]),
                ("load", False, True, False, ["down", "a"]),
                ("refocused", True, True, False, ["down", "a"]),
                ("late-sidecar", True, True, False, ["down", "a"]),
                ("late-primary", True, True, False, ["down", "a"]),
                ("missing-primary", True, True, False, ["down", "a"]),
                ("load", True, True, True, []),
                ("load", True, True, False, ["down", "a", "a"])):
            with self.subTest(candidate=candidate, available=available, fresh=fresh, duplicate=duplicate):
                tap = Mock()
                source = refs["load" if candidate in ("refocused", "late-sidecar", "late-primary", "missing-primary") else candidate]
                shot = source["reference"]
                self.ctx.runner._still_record = Mock(return_value={**source, "status": "fresh", "boot": "same",
                                                                  "frame": 12 if fresh else 10})
                action = {"boot": "same", "frame": 11, "values": {"ack": "7", "editor": "Layouts"}}
                after = {**action, "frame": 13, "values": {**action["values"],
                                                           "ack": "8" if candidate == "refocused" else "7"}}
                session = {**base, "layout_load_refs": {scene: {layout["name"]: refs}}} if available else base
                inherited = layout["name"] if duplicate else "Layout 2 · Battlefield"
                docs = {target: layout, "layouts/inherited.json": {**layout, "name": inherited, "used": 2}}
                companions = course_io.companions(target)
                late = {}
                if candidate == "late-sidecar":
                    late = dict(zip(companions, (b"new temporary", b"new backup"), strict=True))
                companion_reads = {path: iter((None, late.get(path))) for path in companions}

                changed = json.dumps({**layout, "targets": ["replacement"]}).encode()
                primary = iter((raw, changed if candidate == "late-primary" else
                                None if candidate == "missing-primary" else raw))
                def read(ctx, path, **kwargs):
                    return next(primary) if path == target else next(companion_reads[path])

                with patch.object(course_io, "ledger", return_value={target: sha}), \
                     patch.object(course_io, "file_bytes", side_effect=read), \
                     patch.object(course_io, "inventory", return_value=docs), \
                     patch.object(course_io, "session", return_value=session), \
                     patch.object(course_io.console_fixtures, "protect_collision", create=True) as protect, \
                     patch.object(course_io, "accept_used") as accept:
                    def select():
                        layout_load.select_owned_course(
                            self.ctx, {"layout": layout, "path": target, "sha256": sha}, {}, Mock(),
                            stage=0, scene=scene, open_layouts=Mock(),
                            observe_layouts=Mock(side_effect=[action, action, action, after]),
                            tap=tap, capture_still=Mock(return_value=shot))
                    if expected == ["down", "a", "a"]:
                        select()
                        accept.assert_called_once_with(self.ctx, target, layout)
                    elif candidate in ("late-primary", "missing-primary"):
                        with self.assertRaisesRegex(RuntimeError, "last accepted checksum"):
                            select()
                        late[target] = changed if candidate == "late-primary" else None
                        accept.assert_not_called()
                    elif candidate == "late-sidecar":
                        with self.assertRaisesRegex(RuntimeError, "transaction path already exists"):
                            select()
                        accept.assert_not_called()
                    else:
                        with self.assertRaises(layout_load.UnconfirmedBridgeState):
                            select()
                        accept.assert_not_called()
                self.assertEqual([call.args for call in protect.call_args_list],
                                 [(self.ctx.row_dir, path, course_io.digest(body) if body is not None else None)
                                  for path, body in late.items()])
                self.assertEqual([sent.args[0] for sent in tap.call_args_list], expected)

    def test_eden_packet_imports_without_a_usb_driver(self):
        import subprocess
        driver_free = """import importlib.abc, sys
from pathlib import Path
class NoPhysicalDriver(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, *args, **kwargs):
        if fullname.split('.')[0] in {'termios', 'tty', 'usbpad', 'switch_remote', 'obsws'}:
            raise AssertionError('Eden import reached physical driver: ' + fullname)
sys.meta_path.insert(0, NoPhysicalDriver())
runner_dir = Path(sys.argv[1])
sys.path[:0] = [str(runner_dir), str(runner_dir/'library/packets/tr-smoke')]
import runner, smoke_common, smoke_terrain, smoke_hitboxes, film
pipe = runner.default_client_factory()(r'\\\\.\\pipe\\offline')
assert isinstance(pipe, runner.PipeClient)
"""
        subprocess.run([sys.executable, '-I', '-B', '-c', driver_free, str(Path(__file__).resolve().parent)],
                       check=True)

    def test_optional_gamecube_row_keeps_the_training_chain(self):
        plan = json.loads((PACKET/"rows.json").read_bytes())
        pin = plan["target"]["plugin"]
        for include in (False, True):
            bound = materialize.materialize(self.ctx.row_dir/str(include), "sw", Path("."),
                pin["commit"], pin["nro_sha256"], hardware=True, include_gamecube=include)
            rows = bound["rows"]
            self.assertEqual([r["id"] for r in rows].count("c-gamecube"), int(include))
            self.assertTrue(all(a["end"] == b["start"] for a,b in zip(rows, rows[1:])))
            if include:
                gc = next(i for i,r in enumerate(rows) if r["id"] == "c-gamecube")
                self.assertEqual(rows[gc - 1]["id"], "c-one-frame-snap")
                self.assertEqual(rows[gc]["steps"][0]["run"], "smoke_snap.py:gamecube")

    def test_every_row_hook_accepts_its_manifest_arguments(self):
        plan = json.loads((PACKET / "rows.json").read_bytes())
        for row in plan["rows"]:
            for step in row["steps"]:
                if "run" in step:
                    filename, hook = step["run"].split(":")
                    with self.subTest(row=row["id"], hook=hook):
                        module = importlib.import_module(Path(filename).stem)
                        inspect.signature(getattr(module, hook)).bind(self.ctx, **step.get("args", {}))

    def test_physical_materialization_keeps_row_implementations_and_macro_hashes(self):
        spec = json.loads((PACKET/"rows.json").read_bytes())
        plugin=spec["target"]["plugin"]
        output=Path(self.temp.name)/"flight"
        plan=materialize.materialize(output,"sw",Path(plugin["tree"]),plugin["commit"],plugin["nro_sha256"],hardware=True)
        self.assertTrue(all(row["on"]=="sw" for row in plan["rows"]))
        self.assertEqual(plan["session_recording"]["marks"],["row-start","row-end"])
        self.assertEqual([row["steps"] for row in spec["rows"]],[row["steps"] for row in plan["rows"]])
        for seg in plan["segments"].values():
            self.assertEqual(course_io.digest((output/seg["file"]).read_bytes()),seg["sha256"])


if __name__ == "__main__":
    unittest.main()
