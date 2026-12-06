
"""Regression cases for the shared recording packet. No emulator or pad."""
import contextlib
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
RUNNER = HERE.parents[2]
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(RUNNER)]
import hw_recordings as hw
import recording_batch as batch
import recording_inputs as inputs
import record_take
import routes
from PIL import Image


class RecordingRows(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.row = self.root / "out" / "role"
        self.row.mkdir(parents=True)
        self.ctx = SimpleNamespace(row_dir=self.row, runner=SimpleNamespace(out=self.row.parent))
        (self.root/"parity-session.json").write_text(json.dumps({"file_inventory":{}}))

    def test_split_packet_reserves_in_the_claimed_boot_before_any_bridge_witness(self):
        from console_rows import RowChecks, terminal_footprint
        from console_fixtures import checkout, restore
        from eden_checkout import ProfileFiles
        rig = self.root / "rig"
        rig.mkdir()
        packet = self.root / "packets/recordings"
        self.ctx.runner.out = packet / "out"
        sd = self.root / "card"
        sd.mkdir()
        (sd / "settings.json").write_bytes(b"original")
        disk = ProfileFiles(sd)
        data = self.root / "data"
        checkout(disk, data)
        self.ctx.runner.session_checks = RowChecks(data, rig, None)
        (rig / "parity-session.json").write_text('{"file_inventory":{}}')
        paths = ["macros/macro-1.json", "macros/macro-1.pos", "saves/macro-1-start.json",
                 "macros/chain-1.json", "combos/combo-1.json", "sequences/sequence-1.json"]
        with patch.object(batch, "file_bytes", return_value=None):
            batch.reserve(self.ctx, "first-reminder", paths, batch.originals(self.ctx))
        self.assertFalse((packet / "recording-footprint.json").exists())
        # Interrupt after the first game write, before readback or the row's after() callback.
        interrupted = ["macros/macro-1.json.tmp", "macros/macro-1.pos.bak", "saves/macro-1-start.json.tmp",
                       "macros/chain-1.json.bak", "combos/combo-1.json.tmp", "sequences/sequence-1.json.bak"]
        for relative in interrupted:
            asset = sd / relative
            asset.parent.mkdir(exist_ok=True)
            asset.write_bytes(relative.encode())
        (sd / "settings.json").write_bytes(b"changed")
        declared = terminal_footprint(data, rig)
        primaries = {*paths, "recording-index.json"}
        self.assertEqual(declared, primaries | {p + ext for p in primaries for ext in (".tmp", ".bak")})
        restore(disk, data, declared)
        for relative in interrupted:
            self.assertEqual((data / "terminal-removed" / relative).read_bytes(), relative.encode())
        self.assertEqual((sd / "settings.json").read_bytes(), b"original")
        self.assertFalse((sd / "saves").exists())

    def test_removed_start_is_absent_from_live_owners_and_kept_in_terminal_scope(self):
        from console_rows import RowChecks, terminal_footprint
        path = "saves/macro-1-start.json"
        digest = hashlib.sha256(b"start").hexdigest()
        data = self.root / "data"
        data.mkdir()
        (data / "baseline.json").write_text('{"files":{}}')
        (data / "owned.json").write_text(json.dumps({path: {"row": "first-reminder", "sha256": digest}}))
        batch.write(self.ctx, {"files": {path: {"row": "first-reminder", "state": "created",
                                              "preclose_sha": digest}}, "roles": {}})
        batch.mark_shared(self.ctx, {path: digest})
        batch.removed(self.ctx, "recording-missing-start", path, digest)
        def absent(name, *, allow_absent):
            self.assertEqual((name, allow_absent), (path, True))
        checks = RowChecks(data, self.root, SimpleNamespace(file_digest=absent))
        checks.after({"id": "recording-missing-start"}, {})
        self.assertFalse(batch.shared_owners(self.ctx))
        self.assertEqual(json.loads((data / "owned.json").read_bytes()), {})
        self.assertEqual(terminal_footprint(data, self.root), {path})

    def test_popup_role_restore_succeeds_before_any_recording_index_exists(self):
        from console_rows import RowChecks

        row = next(r for r in json.loads((HERE / "rows.json").read_bytes())["rows"]
                   if r["id"] == "recording-popup-roles")
        digest = hashlib.sha256(b"settings").hexdigest()
        (self.root / "baseline.json").write_text(json.dumps({"files": {"settings.json": {"sha256": digest}}}))
        def read_file(name, allow_absent=False):
            if name == "settings.json":
                return digest
            if allow_absent:
                return None
            raise FileNotFoundError(name)
        checks = RowChecks(self.root, self.root, SimpleNamespace(boot="boot-1", file_digest=read_file))
        receipt = {}
        checks.before(row, receipt)
        checks.after(row, receipt)
        self.assertEqual(set(receipt["preclose"]), {"settings.json"})

    def test_full_planned_batch_counts_four_assets_and_nine_paths(self):
        files = {f"macros/macro-{n}.{ext}":{"bytes":100} for n in (1,2) for ext in ("json","pos")}
        files.update({f"saves/macro-{n}-start.json":{"bytes":40} for n in (1,2)})
        files.update({"macros/chain-1.json":{"bytes":60},"combos/combo-1.json":{"bytes":70},"recording-index.json":{"bytes":200}})
        self.assertEqual(len(files),9)
        self.assertEqual(batch.asset_sizes(files),{"macros/macro-1":200,"macros/macro-2":200,"macros/chain-1":60,"combos/combo-1":70})

    def test_ninth_asset_and_existing_private_names_refused_before_input(self):
        batch.write(self.ctx,{"files":{f"combos/c-{n}.json":{"bytes":1} for n in range(8)},"roles":{}})
        with patch.object(batch,"file_bytes") as read, self.assertRaisesRegex(RuntimeError,"Eight"):
            batch.reserve(self.ctx,"r",["combos/next.json"],{})
        read.assert_not_called()
        batch.write(self.ctx,{"files":{},"roles":{}})
        with patch.object(batch,"file_bytes") as read, self.assertRaisesRegex(RuntimeError,"overlap"):
            batch.reserve(self.ctx,"r",["macros/private.json"],{"macros/private.json":"sha"})
        read.assert_not_called()

    def test_pending_reservation_and_position_sidecars_count_before_another_pad_action(self):
        files = {f"macros/macro-{i}.{ext}":{"state":"reserved"} for i in range(4) for ext in ("json","pos")}
        batch.write(self.ctx,{"files":files,"roles":{}})
        with patch.object(batch,"file_bytes") as read, self.assertRaisesRegex(RuntimeError,"Eight"):
            batch.reserve(self.ctx,"r",["combos/next.json"],{})
        read.assert_not_called()
        batch.write(self.ctx,{"files":{"macros/macro-1.json":{"state":"reserved"}},"roles":{}})
        with patch.object(batch,"file_bytes") as read, self.assertRaisesRegex(RuntimeError,"overlap"):
            batch.reserve(self.ctx,"r",["macros/macro-1.json"],{})
        read.assert_not_called()

    def test_reserved_native_sibling_refuses_inherited_or_late_bytes_without_claiming_files(self):
        path = "macros/new.pos"
        companion = path + ".tmp"
        original = {companion: "prior"}
        with patch.object(batch, "file_bytes") as read, self.assertRaisesRegex(RuntimeError, "overlap"):
            batch.reserve(self.ctx, "record-player", [path], original)
        read.assert_not_called()
        with patch.object(batch, "file_bytes", side_effect=lambda ctx, name, missing: b"prior" if name == companion else None):
            with self.assertRaisesRegex(RuntimeError, "exists before pad action"):
                batch.reserve(self.ctx, "record-player", [path], {})
        self.assertFalse(batch.journal(self.ctx).exists())
        self.assertEqual(batch.shared_owners(self.ctx), {})

    def test_invalid_last_capture_file_does_not_claim_any_output(self):
        paths = ("macros/new.json", "macros/new.pos", "saves/new-start.json")
        with patch.object(batch, "file_bytes", return_value=None):
            batch.reserve(self.ctx, "record-player", paths, {})
        saved = batch.load(self.ctx)

        def validate(payloads):
            self.assertEqual(tuple(payloads), paths)
            self.assertEqual(payloads[paths[-1]], b"changed")
            raise RuntimeError("unexpected linked save bytes")

        with patch.object(batch, "file_bytes", side_effect=[b"macro", b"track", b"changed"]):
            with self.assertRaisesRegex(RuntimeError, "unexpected linked save bytes"):
                batch.readback(self.ctx, paths, validate=validate)
        self.assertEqual(batch.load(self.ctx), saved)
        self.assertEqual(batch.shared_owners(self.ctx), {})
        self.assertFalse((self.row / "recording-counts.json").exists())

    def test_reservation_and_readback_preserve_shared_peer_and_root_index_ownership(self):
        peer = "layouts/existing-course.json"
        batch.mark_shared(self.ctx,{peer:"c"*64})
        names = ["macros/macro-1.json","macros/macro-1.pos","saves/macro-1-start.json","recording-index.json"]
        with patch.object(batch,"file_bytes",return_value=None):
            batch.reserve(self.ctx,"record-player",names,{})
        self.assertEqual(batch.shared_owners(self.ctx),{peer:"c"*64})
        with patch.object(batch,"file_bytes",side_effect=lambda ctx,name,**kw:name.encode()):
            batch.readback(self.ctx,names)
        shared=batch.shared_owners(self.ctx)
        self.assertEqual(shared[peer],"c"*64)
        self.assertNotIn("recording-index.json",shared)
        for name in names[:-1]:
            self.assertEqual(shared[name],hashlib.sha256(name.encode()).hexdigest())
        mark=batch.load(self.ctx)["files"]["recording-index.json"]
        self.assertEqual(mark["restore"],"baseline")
        self.assertEqual(mark["preclose_sha"],hashlib.sha256(b"recording-index.json").hexdigest())
        counts=json.loads((self.row/"recording-counts.json").read_bytes())
        self.assertEqual((counts["logical_assets"],counts["asset_bearing_paths"],counts["total_footprint_paths"]),(1,2,13))
        self.assertEqual(set(counts["row_created_paths"]),set(names))

    def test_name_allocation_uses_file_names_and_retained_collision_suffixes(self):
        data={"macros/renamed.json":b'{"name":"Macro 1"}',"macros/macro-2.json":b'{"name":"Old work"}'}
        paths={k:hashlib.sha256(v).hexdigest() for k,v in data.items()}
        paths["saves/macro-2-start.json.bak"]="a"*64
        with patch.object(record_take,"file_bytes",side_effect=lambda ctx,k:data[k]):
            self.assertEqual(record_take.output_ids(self.ctx,paths),("macro-2-2","macro-2-start-2"))

    def test_only_whole_not_found_reply_before_chunks_is_absence(self):
        log=self.root/"bridge.log"
        err="[Bridge] req file result=error reason=read name=macros/p.json error=Result code: 514 frame=200 wall=300"
        def read(lines):
            def reply(ctx,cursor,until,predicate,label):
                for line in lines:
                    if v:=predicate(line):return v
                raise AssertionError("No complete response")
            with patch.object(routes,"instance_path",return_value=log), patch.object(routes,"LogCursor"), patch.object(routes,"_spool_file"), patch.object(routes,"_wait_bridge_lines",side_effect=reply):
                return hw.file_bytes(self.ctx,"macros/p.json",missing=True)
        self.assertIsNone(read([err]))
        with self.assertRaises(RuntimeError):
            read([err.replace("514","516")])
        with self.assertRaises(RuntimeError):
            read(["[Bridge] file_data name=macros/p.json seq=0 b64=MTIz",err])

    def test_placement_temp_uses_scoped_read_with_exact_absence_or_verified_bytes(self):
        name = "saves/macro-1-start.json.tmp"
        log = self.root / "bridge.log"
        spool = self.root / "bridge"
        mirror = spool / "files" / name
        mirror.parent.mkdir(parents=True)
        payload = b"interrupted native save"
        mirror.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        missing = f"[Bridge] req file result=error reason=read name={name} error=Result code: 514 frame=2 wall=3"
        found = f"[Bridge] file_end name={name} bytes={len(payload)} sha256={digest} result=ok mirrored=true"
        def read(line):
            def reply(ctx, cursor, until, predicate, label):
                request = spool / "bridge-file.req"
                self.assertEqual(request.read_bytes(), (name + "\n").encode())
                request.unlink()
                return predicate(line)
            with patch.object(routes, "instance_path", return_value=log), patch.object(routes, "LogCursor"), \
                    patch.object(routes, "_wait_bridge_lines", side_effect=reply):
                return hw.file_bytes(self.ctx, name, missing=True)
        self.ctx.runner.setup_metrics = None
        self.assertIsNone(read(missing))
        self.assertEqual(read(found), payload)
        with self.assertRaisesRegex(RuntimeError, "readback differs"):
            read(found.replace(digest, "1" * 64))
        with self.assertRaises(RuntimeError):
            read(missing.replace("514", "516"))
        for unrelated in ("macros/a.pos.tmp.bak", "saves/../a.json.tmp", "saves/a.tmp"):
            with self.subTest(unrelated=unrelated), self.assertRaises(ValueError):
                hw.file_bytes(self.ctx, unrelated, missing=True)

    def test_failed_contact_setup_leaves_reserved_paths_and_no_created_outputs(self):
        closed = {"recording.popup.role": "player", "recording.popup.open": "0"}
        with patch.object(record_take, "training", return_value=closed), \
             patch.object(record_take, "require_roster"), \
             patch.object(record_take, "training_epoch", return_value=contextlib.nullcontext()), \
             patch.object(record_take, "file_bytes", return_value=None), \
             patch.object(record_take, "menu", return_value=closed), \
             patch.object(routes, "_fetch_settings", return_value=b"{}"), \
             patch.object(record_take, "contact_setup", side_effect=RuntimeError("No contact")), \
             patch.object(batch, "file_bytes", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "No contact"):
                record_take.record(self.ctx, "player")
        files = batch.load(self.ctx)["files"]
        self.assertIn("macros/macro-1.pos.tmp", files)
        self.assertIn("recording-index.json.bak", files)
        self.assertEqual({item["state"] for item in files.values()}, {"reserved"})

    def test_recording_toggle_uses_native_library_groups_before_checkbox(self):
        import record_chain
        ctx = SimpleNamespace(press=lambda button, ms: self.assertEqual((button, ms), ("a", 88)))
        data = [b'{"menu":{"fighter_prompt":[1]}}', b'{"menu":{"fighter_prompt":[0]}}']
        observe = lambda: {"open": "1", "page": "recording", "row_id": "fighter_prompt"}
        with patch.object(routes, "_fetch_settings", side_effect=data), \
             patch.object(record_chain, "focus_option") as focus, patch.object(routes, "tr_goto") as generic, \
             patch.object(record_chain, "settings_edit", return_value=contextlib.nullcontext(lambda: None)):
            record_chain.toggle(ctx, "recording", "Ask before switching fighter", "fighter_prompt", False, observe=observe)
        focus.assert_called_once_with(ctx, "fighter_prompt")
        generic.assert_not_called()

    def test_cpu_playback_motion_uses_displacement_during_grounded_turn_before_jab(self):
        from record_cpu import cpu_moved_with_recorded_stick as moved
        turn = {"x": "40.209473", "situation": "0", "status": "6", "dmg": "0"}
        self.assertTrue(moved(40.0, turn, 73, 0))
        self.assertFalse(moved(40.0, turn, -73, 0))
        self.assertFalse(moved(float(turn["x"]), turn, 73, 0))
        self.assertFalse(moved(40.0, {**turn, "status": "39"}, 73, 0))
        self.assertFalse(moved(40.0, {**turn, "situation": "1"}, 73, 0))
        self.assertFalse(moved(40.0, {**turn, "dmg": "1"}, 73, 0))

    def test_selected_film_cue_registers_a_row_still(self):
        shots = []
        marks = []
        self.ctx.shot = shots.append
        with patch.object(hw.film, "fullscreen"), \
             patch.object(hw.film, "take", return_value=contextlib.nullcontext(marks.append)), \
             patch.object(routes, "on_switch", return_value=True):
            with hw.take(self.ctx, "popup", 10) as cue:
                cue("initial")
                cue("other-role", still=True)
        self.assertEqual(marks, ["initial", "other-role"])
        self.assertEqual(shots, ["popup-other-role"])

    def test_failed_role_observation_still_restores_initial_role_and_closes_popup(self):
        live = {"recording.popup.role":"player", "recording.popup.open":"0","open":"0",
                "list": "recording/popup/8/1"}
        self.ctx.play = lambda name:live.update({"recording.popup.open":"1"})
        def press(button, ms):
            if button == "zr":
                live["recording.popup.role"] = {"player":"cpu","cpu":"player"}[live["recording.popup.role"]]
            elif button == "b":
                live["recording.popup.open"] = "0"
        self.ctx.press = press
        def observe(ctx, **expected):
            if expected.get("recording.popup.role") == "cpu":
                raise RuntimeError("Native reply lost")
            self.assertTrue(all(live[k] == v for k,v in expected.items()))
            return dict(live)
        with patch.object(hw,"training",return_value=dict(live)), patch.object(hw,"menu",side_effect=observe), \
             patch.object(inputs, "training_epoch", return_value=contextlib.nullcontext(lambda **kw: dict(live))), \
             patch.object(hw,"take",return_value=contextlib.nullcontext(lambda label:None)):
            with self.assertRaisesRegex(RuntimeError,"Native reply lost"):
                hw.popup(self.ctx)
        self.assertEqual(live["recording.popup.role"],"player")
        self.assertEqual(live["recording.popup.open"],"0")

    def test_physical_fighter_mismatch_positive_and_same_scene_negative(self):
        ref=HERE/"refs"
        metadata=json.loads((ref/"mismatch-references.json").read_bytes())
        masks={}
        for name, values in metadata["references"].items():
            path=ref/f"mismatch-{name}.png"
            self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),values["crop_sha256"])
            with Image.open(path) as im:masks[name]=routes._ink(im)
        self.assertEqual(routes.ink_mismatch(masks["present"],masks["present"]),0)
        self.assertGreater(routes.ink_mismatch(masks["present"],masks["absent"]),metadata["permitted_limit"])

    def test_active_row_accounts_for_start_momentum_and_optional_offset(self):
        # Import the family helper without materializing the independent roster donor.
        from unittest.mock import MagicMock
        with patch.dict(sys.modules, {"roster":MagicMock()}):
            from record_chain import active_row
        self.assertEqual(active_row(7,True),2)
        self.assertEqual(active_row(10,False),3)
        self.assertEqual(active_row(11,False),4)

    def test_mario_approach_uses_fenced_floor_and_the_physical_contact_gap(self):
        from recording_inputs import combo_approach_step
        def bodies(x, y, lr):
            return {0:{"x":x, "y":y, "lr":lr}, 1:{"x":40, "y":24.129, "lr":-1}}
        self.assertEqual(combo_approach_step(bodies(12.848864, .010259508, 1)), ("walk", 1))
        self.assertEqual(combo_approach_step(bodies(33.38617, .010259508, 1)), ("jump", 0))
        self.assertEqual(combo_approach_step(bodies(33.38617, 24.129, -1)), ("turn", 1))
        self.assertEqual(combo_approach_step(bodies(33.38617, 24.129, 1)), ("ready", 0))

    def test_eden_name_uses_modal_text_and_its_actual_hyphen_cell(self):
        import recording_library as lib
        self.assertEqual(lib.EDEN_KEYS[0].index("-"), 10)
        self.assertEqual(lib.KEYS[3].index("-"), 9)
        def widget(attached=True):
            return [{"id":"dialog","class":"QtSoftwareKeyboardDialog","visible":True,
                     "properties":{"isActiveWindow":{"value":True}}},
                    {"id":"edit","parent":"dialog" if attached else "other","visible":True,
                     "name":"text_edit_osk","class":"QTextEdit",
                     "properties":{"plainText":{"value":"chain-"}}}]
        self.assertEqual(lib.eden_name_text(widget()), "chain-")
        with self.assertRaises(RuntimeError):
            lib.eden_name_text(widget(False))

    def test_eden_ok_wraps_from_the_last_digit_with_space_between_pad_reports(self):
        import recording_library as lib
        from unittest.mock import Mock
        timeline = []
        ctx = Mock()
        ctx.press.side_effect = lambda b, ms: timeline.append((b,ms))
        ctx.call.return_value = []
        with patch.object(lib.routes, "on_switch", return_value=False), \
             patch.object(lib, "observe_name"), patch.object(lib, "save"), \
             patch.object(lib.time, "sleep", side_effect=lambda sec: timeline.append(("gap",sec))):
            lib.type_name(ctx,(0,0),"1")
        self.assertEqual(timeline,[("a",100),("down",90),("gap",.07),("down",90),("gap",.07),
                                   ("down",90),("gap",.07),("left",90),("gap",.07),("a",100)])

    def test_joint_position_sampling_is_armed_before_physical_chord(self):
        import record_cpu
        import threading
        from unittest.mock import Mock
        played, first_after = threading.Event(), threading.Event()
        observed = []
        ctx = Mock()
        def pair(_):
            if observed:
                self.assertTrue(played.wait(1))
                first_after.set()
                threading.Event().wait(.001)
            observed.append(played.is_set())
            return {"frame":len(observed)}
        def play(name):
            self.assertEqual(name, "play-both")
            self.assertEqual(observed,[False])
            played.set()
        ctx.play.side_effect = play
        with patch.object(record_cpu, "pair", side_effect=pair), patch.object(record_cpu, "menu", return_value={}), \
             patch.object(record_cpu, "save"), patch.object(record_cpu.time, "sleep", side_effect=lambda _: first_after.wait(1)):
            _, samples = record_cpu.observe_both(ctx,Mock())
        self.assertGreaterEqual(len(samples),2)
        self.assertTrue(observed[-1])

    def test_manifest_binds_same_report_and_timed_attacks(self):
        row_plan=json.loads((HERE/"rows.json").read_bytes())
        for name, segment in row_plan["segments"].items():
            self.assertEqual(hashlib.sha256((HERE/segment["file"]).read_bytes()).hexdigest(),segment["sha256"],name)
        raw=json.loads((HERE/row_plan["segments"]["play-both"]["file"]).read_bytes())
        self.assertEqual([(e["frame"],e["buttons"]) for e in raw["events"]],[(0,0),(1,12800),(10,0)])
        for name,word in (("a",1),("x",4),("y",8)):
            seg=json.loads((HERE/row_plan["segments"]["four-jabs-"+name]["file"]).read_bytes())
            self.assertEqual([e["frame"] for e in seg["events"] if e["buttons"]==word],[1,13,25,37])
        ids={r["id"] for r in row_plan["rows"]}
        for entry in json.loads((HERE/"catalog.json").read_bytes())["procedures"]:
            self.assertIn(entry["row"],ids)


if __name__=="__main__":
    unittest.main()
