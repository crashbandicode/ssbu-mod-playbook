import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import console_fixtures as fixtures
import console_mapping
import console_rows
import console_session
from console_observe import Observations
from eden_checkout import ProfileFiles
from physical_bridge import atomic_json


def sha(value):
    return hashlib.sha256(value).hexdigest()


class SwitchPhaseTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.run = self.root / "prepared"
        self.run.mkdir()
        self.spec = {"name": "one", "manifest": str(self.root / "inputs/rows.json")}
        inputs = self.root / "inputs"
        inputs.mkdir()
        atomic_json(inputs / "rows.json", {"rows": [{"id": "first"}, {"id": "second"}]})
        (inputs / "geometry.py").write_text("fixture")
        self.config = {"rig": {}, "packets": [self.spec]}

    def test_switch_fixture_directory_belongs_to_the_admitted_boot(self):
        from types import SimpleNamespace
        import routes
        out = self.run / "packets/one/out"
        rig = self.run / "rig/boot-2"
        ctx = SimpleNamespace(instance={"socket": "switch://admitted"}, runner=SimpleNamespace(out=out))
        with self.assertRaisesRegex(RuntimeError, "checkout"):
            routes.fixture_directory(ctx)
        ctx.runner.session_checks = SimpleNamespace(directory=rig)
        self.assertEqual(routes.fixture_directory(ctx), rig)
        ctx.instance = {"socket": "/local/eden.sock"}
        ctx.runner.session_checks = None
        self.assertEqual(routes.fixture_directory(ctx), out.parent)

    def test_new_preserves_the_packet_and_its_relative_hooks(self):
        console_session.stage_rows(self.config, self.run)
        self.assertEqual(Path(self.spec["manifest"]), self.run / "rows/rows.json")
        self.assertEqual((self.run / "rows/geometry.py").read_text(), "fixture")
        self.assertTrue((self.run / "out").is_dir())

    def test_alternate_manifest_does_not_overwrite_original_via_copied_link(self):
        original = self.root / "original.json"
        original.write_bytes(b"original")
        materialized = self.run / "materialized/one"
        materialized.mkdir(parents=True)
        row_path = materialized / "rows.json"
        row_path.hardlink_to(original)
        alternative = row_path.with_name("alternate.json")
        alternative.write_bytes(b"alternate")
        self.spec["manifest"] = str(alternative)
        console_session.stage_rows(self.config, self.run)
        self.assertEqual(original.read_bytes(), b"original")
        self.assertEqual((self.run / "rows/rows.json").read_bytes(), b"alternate")

    def test_packets_with_matching_row_ids_keep_separate_receipts(self):
        other = {**self.spec, "name": "two"}
        self.config["packets"].append(other)
        console_session.stage_rows(self.config, self.run)
        for spec in self.config["packets"]:
            packet = self.run / "packets" / spec["name"]
            self.assertEqual(Path(spec["manifest"]), packet / "rows/rows.json")
            self.assertTrue((packet / "out").is_dir())

    def test_prepared_check_and_pace_do_not_instantiate_a_rig(self):
        console_session.stage_rows(self.config, self.run)
        atomic_json(self.run / "session.json", self.config)
        atomic_json(self.run / "out/first.json", {"status": "PASS"})
        atomic_json(self.run / "dry-run.json", {"packets": []})
        with patch("console_rig.RigAdapter", side_effect=AssertionError), patch.object(console_session, "validate", return_value={"packets": []}) as validate:
            self.assertEqual(console_session.eden_phase("check", self.run), 0)
            validate.assert_called_once_with(self.config, dry_run=True, session_out=self.run)
            with patch("builtins.print") as emit:
                self.assertEqual(console_session.eden_phase("pace", self.run), 0)
            self.assertEqual(json.loads(emit.call_args.args[0])["rows"], {"first": "PASS", "second": "NOT-RUN"})

    def test_changed_plan_stops_before_the_rig_is_opened(self):
        atomic_json(self.run / "session.json", self.config)
        atomic_json(self.run / "dry-run.json", {"packets": [{"sha256": "old"}]})
        with patch("console_rig.RigAdapter", side_effect=AssertionError), patch.object(
                console_session, "validate", return_value={"packets": [{"sha256": "changed"}]}):
            with self.assertRaisesRegex(RuntimeError, "changed after new"):
                console_session.eden_phase("up", self.run)

    def test_legacy_recovery_uses_the_original_split_session_owner(self):
        atomic_json(self.run / "session.json", self.config)
        (self.run / "console-owner").mkdir()
        with patch("console_phases.execute", return_value=3) as command, patch(
                "console_rig.RigAdapter", side_effect=AssertionError):
            self.assertEqual(console_session.main(["restore-from-baseline", str(self.run)]), 3)
        command.assert_called_once_with("down", self.run)

    def test_partial_up_cannot_dispatch_rows(self):
        rig = MagicMock()
        rig.state = {}
        pins = self.root / "pins"
        atomic_json(pins, {"plugins": {}})
        self.config["rig"]["pins"] = str(pins)
        session = console_session.Console(self.config, self.run, rig)
        for stage in ("claimed", "admitted", "startup-files"):
            session.mark(stage, "verified")
        with patch.object(session, "packets") as packets:
            with self.assertRaisesRegex(RuntimeError, "verified startup"):
                session.run_rows()
            packets.assert_not_called()
            session.mark("ready-for-rows", "verified")
            session.run_rows()
            packets.assert_called_once_with()


class BaselineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.sd = self.root / "sd"
        self.sd.mkdir()
        (self.sd / "settings.json").write_bytes(b"original")
        (self.sd / "events.log").write_bytes(b"initial log")
        (self.sd / "layouts").mkdir()
        (self.sd / "layouts/a.json").write_bytes(b"original layout")
        self.data = self.root / "data"
        self.disk = ProfileFiles(self.sd)
        self.baseline = fixtures.checkout(self.disk, self.data)

    def test_prelaunch_refuses_an_inherited_transaction_path_without_touching_it(self):
        for i, name in enumerate(("recording-index.json.tmp", "save_states.json.bak", "cycle_preload.ini.previous",
                                  "Settings.json.TMP", "button_config.ini.bak")):
            with self.subTest(name=name):
                path = self.sd / name
                path.write_bytes(b"inherited recovery bytes")
                baseline = self.root / f"custody-{i}"
                with self.assertRaisesRegex(RuntimeError, "already occupied"):
                    fixtures.checkout(self.disk, baseline, before_launch=True)
                self.assertFalse((baseline / "fixture-footprint.json").exists())
                self.assertEqual(path.read_bytes(), b"inherited recovery bytes")
                path.unlink()

    def test_native_orphan_catalog_backup_is_left_in_place_before_launch(self):
        for directory in ("combos", "Combos"):
            with self.subTest(directory=directory):
                (self.sd / directory).mkdir()
                backup = self.sd / directory / "Shared Combo.json.bak"
                backup.write_bytes(b"original combo")
                with self.assertRaisesRegex(RuntimeError, "unresolved backup"):
                    fixtures.checkout(self.disk, self.root / ("orphan-" + directory), before_launch=True)
                self.assertEqual(backup.read_bytes(), b"original combo")
                backup.with_suffix("").write_bytes(b"current combo")
                fixtures.checkout(self.disk, self.root / ("paired-" + directory), before_launch=True)
                self.assertEqual(backup.read_bytes(), b"original combo")

    def test_interrupted_root_write_restores_original_and_archives_exact_sidecars(self):
        baseline = self.root / "prior-to-launch"
        original = fixtures.checkout(self.disk, baseline, before_launch=True)
        output = {"recording-index.json.tmp": b"partial", "settings.json.bak": b"original",
                  "cycle_preload.ini.previous": b"prior cache", "button_config.ini": b"new defaults"}
        (self.sd / "settings.json").unlink()
        for name, data in output.items():
            (self.sd / name).write_bytes(data)
        declared = console_rows.terminal_footprint(baseline)
        self.assertTrue(output.keys() <= declared)
        other = self.sd / "unrelated.tmp"
        other.write_bytes(b"foreign")
        with self.assertRaisesRegex(RuntimeError, "unrelated.tmp"):
            fixtures.restore(self.disk, baseline, declared)
        self.assertFalse((self.sd / "settings.json").exists())
        other.unlink()
        fixtures.restore(self.disk, baseline, declared)
        self.assertEqual(fixtures.inventory(self.disk), original)
        for name, data in output.items():
            self.assertEqual((baseline / "terminal-removed" / name).read_bytes(), data)

    def test_closed_profile_uses_a_single_stateless_eden_request(self):
        import eden_checkout
        from types import SimpleNamespace

        instances = self.root / "instances.json"
        instances.write_text(json.dumps({"offline": {"profile": str(self.root), "socket": "owned",
                                        "control_log": str(self.root / "control.log")}}))
        (self.root / "run.json").write_text(json.dumps({"owned_pids": [{"pid": 123}]}))
        request = MagicMock(side_effect=[{"ok": True, "result": {"running": True}},
                                         {"ok": True, "result": {"running": False}}])
        with patch.object(eden_checkout.runner, "default_client_factory",
                          return_value=lambda endpoint: SimpleNamespace(request=request)):
            with self.assertRaisesRegex(RuntimeError, "closed"):
                eden_checkout.closed_profile(instances, "offline")
            files, identity = eden_checkout.closed_profile(instances, "offline")
        self.assertEqual(request.call_args_list, [unittest.mock.call("status", {})] * 2)
        self.assertEqual(identity["profile"], str(self.root))
        self.assertEqual(files.root, self.root / "user/sdmc/ultimate/TrainingRooms")

    def test_after_down_restores_the_completed_seat_and_preserves_its_original_output(self):
        import eden_checkout
        run = self.root / "run"
        state = run / "state"
        state.mkdir(parents=True)
        profile = run / "work/profiles/profile-offline"
        # The reset profile is deliberately absent. The stopped guest is here.
        stopped = state / "post-run-offline"
        output = stopped / "user/sdmc/ultimate/TrainingRooms"
        output.mkdir(parents=True)
        (output / "settings.json").write_bytes(b"edited in game")
        outputs = ("cycle_preload.ini", "events.log", "practice-diagnostics.log", "practice-gates.log",
                   "recording-index.json", "replay_capture.ini", "practice-diagnostics.previous.log")
        for name in outputs:
            (output / name).write_bytes(name.encode())
        session = self.root / "fixture"
        data = session / "data"
        original = self.root / "original"
        original.mkdir()
        (original / "settings.json").write_bytes(b"before")
        fixtures.checkout(ProfileFiles(original), data)
        atomic_json(data / "eden.json", {"profile":str(profile),"instance":"offline","root_absent":False})
        atomic_json(state / "instances.json", {"offline":{"profile":str(profile)}})
        atomic_json(state / "fixture-checkout.json", {"token":"held","session":str(session),"instance":"offline"})
        journal = {"token":"held","phase":"down","released":True,"instances":[{
            "key":"offline", "profile":str(profile),"snapshot":str(state / "snapshot-offline"),
            "restored":True,"verified":True}]}
        atomic_json(state / "lifecycle.json", journal)
        name = "saves/save-1.json"
        (output / "saves").mkdir()
        (output / name).write_bytes(b"changed on close")
        atomic_json(run / "parity-file-intents.json", {name: {"row": "load", "was_absent": True}})
        atomic_json(run / "parity-owned-files.json", {name: sha(b"claimed Save")})
        with self.assertRaisesRegex(RuntimeError, "claimed Save digest.*saves/save-1.json"):
            eden_checkout.restore_after_down(run)
        self.assertEqual((output / "settings.json").read_bytes(), b"edited in game")
        self.assertEqual((output / name).read_bytes(), b"changed on close")
        (output / name).write_bytes(b"claimed Save")

        track = "macros/macro-1.pos"
        (output / "macros").mkdir()
        (output / track).write_bytes(b"altered track")
        atomic_json(run / "recording-footprint.json", {"files": {
            track: {"row": "record", "state": "created", "restore": "remove-owned",
                    "preclose_sha": sha(b"native track")}}})
        with self.assertRaisesRegex(RuntimeError, "claimed recording digest.*macros/macro-1.pos"):
            eden_checkout.restore_after_down(run)
        self.assertEqual((output / name).read_bytes(), b"claimed Save")
        self.assertEqual((output / track).read_bytes(), b"altered track")
        self.assertFalse((data / "terminal-removed").exists())
        (output / track).write_bytes(b"native track")

        eden_checkout.restore_after_down(run)
        self.assertFalse((output / track).exists())
        self.assertEqual((data / "terminal-removed" / track).read_bytes(), b"native track")
        self.assertEqual((output / "settings.json").read_bytes(), b"before")
        self.assertFalse((output / name).exists())
        self.assertEqual((data / "terminal-removed" / name).read_bytes(), b"claimed Save")
        self.assertEqual((data / "terminal-output/contents/settings.json").read_bytes(), b"edited in game")
        for name in outputs:
            self.assertFalse((output / name).exists())
            self.assertEqual((data / "terminal-removed" / name).read_bytes(), name.encode())
        self.assertFalse((data / "startup-boot.json").exists())
        self.assertFalse((data / "native-diagnostics.json").exists())
        self.assertFalse(profile.exists())
        self.assertEqual(json.loads((data / "restored-profile.json").read_bytes())["terminal_profile"], str(stopped))

    def test_eden_down_retains_protected_sidecar_and_resumes_when_it_is_absent(self):
        import eden_checkout

        run = self.root / "run"
        state = run / "state"
        profile = run / "work/profiles/profile-offline"
        stopped = state / "post-run-offline"
        output = stopped / "user/sdmc/ultimate/TrainingRooms"
        (output / "macros").mkdir(parents=True)
        (output / "layouts").mkdir()
        (output / "layouts/a.json").write_bytes(b"original layout")
        (output / "settings.json").write_bytes(b"edited settings")
        (output / "events.log").write_bytes(b"initial log")
        collision = "macros/run.pos.bak"
        partial = "macros/run.json.tmp"
        (output / collision).write_bytes(b"foreign sidecar")
        (output / partial).write_bytes(b"run-generated after dispatch")
        atomic_json(self.data / "eden.json", {"profile": str(profile), "instance": "offline"})
        atomic_json(state / "instances.json", {"offline": {"profile": str(profile)}})
        atomic_json(state / "fixture-checkout.json", {"token": "held", "session": str(self.root), "instance": "offline"})
        atomic_json(state / "lifecycle.json", {"token": "held", "phase": "down", "released": True,
                    "instances": [{"key": "offline", "profile": str(profile), "snapshot": str(state / "snapshot-offline"),
                                  "restored": True, "verified": True}]})
        atomic_json(run / "recording-footprint.json", {"files": {
            name: {"state": "reserved", "restore": "remove-owned"} for name in (collision, partial)}})
        atomic_json(run / "pre-dispatch-collisions.json", {collision: [sha(b"foreign sidecar")]})

        with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision.*run.pos.bak"):
            eden_checkout.restore_after_down(run)
        self.assertEqual((output / collision).read_bytes(), b"foreign sidecar")
        self.assertEqual((output / partial).read_bytes(), b"run-generated after dispatch")
        self.assertEqual((output / "settings.json").read_bytes(), b"edited settings")
        self.assertFalse((self.data / "terminal-removed").exists())
        self.assertFalse((self.data / "restored-profile.json").exists())

        (output / collision).unlink()
        eden_checkout.restore_after_down(run)
        self.assertEqual(fixtures.inventory(ProfileFiles(output)), self.baseline)
        self.assertEqual((self.data / "terminal-removed" / partial).read_bytes(), b"run-generated after dispatch")
        self.assertFalse((self.data / "terminal-removed" / collision).exists())

    def test_full_card_checkout_including_log_and_identical_tree_after_restore(self):
        (self.sd / "settings.json").write_bytes(b"row change")
        (self.sd / "events.log").write_bytes(b"native close")
        (self.sd / "layouts/b.json").write_bytes(b"owned")
        fixtures.record_owned(self.data, "save", "layouts/b.json", sha(b"owned"))
        fixtures.restore(self.disk, self.data, {"layouts/b.json"})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)
        journal = json.loads((self.data / "restore.json").read_bytes())
        self.assertEqual(journal[-1]["operation"], "verified")
        op = next(e for e in journal if e["path"] == "events.log" and e["operation"] == "restoring")
        self.assertEqual((op["before"], op["after"]), (sha(b"native close"), sha(b"initial log")))

    def test_terminal_restoration_keeps_unwitnessed_closed_log_bytes(self):
        (self.sd / "events.log").unlink()
        data = self.root / "cold-empty"
        original = fixtures.checkout(self.disk, data)
        log = self.sd / "events.log"
        log.write_bytes(b"first boot")
        def observe(name, allow_absent):
            path = self.sd / name
            return sha(path.read_bytes()) if path.exists() else None
        fixtures.startup_files(data, "first", observe)
        self.assertEqual(set(json.loads((data / "owned.json").read_bytes())), {"events.log"})
        preclose = {"events.log": sha(log.read_bytes())}
        fixtures.preclose_log(data, "events.log", log, preclose["events.log"])
        log.write_bytes(b"other boot, unrelated bytes")
        fixtures.restore(self.disk, data)
        self.assertEqual(fixtures.inventory(self.disk), original)
        self.assertEqual((data / "terminal-removed/events.log").read_bytes(), b"other boot, unrelated bytes")

    def test_live_append_measurements_preserve_first_observed_prefix(self):
        log = self.root / "events.log"
        data = self.root / "new-session"
        self.sd.joinpath("events.log").unlink()
        fixtures.checkout(self.disk, data)
        for contents in (b"first", b"first plus"):
            log.write_bytes(contents)
            fixtures.preclose_log(data, "events.log", log, sha(contents))
        log.write_bytes(b"replaced!")
        with self.assertRaisesRegex(RuntimeError, "append boundary"):
            fixtures.preclose_log(data, "events.log", log, sha(log.read_bytes()))
        self.assertEqual(json.loads((data / "log-prefixes.json").read_bytes())["events.log"],
                         {"bytes": 10, "sha256": sha(b"first plus")})

    def test_game_rotation_carries_old_prefix_and_closed_current_is_owned(self):
        current, previous, gate = (self.sd / name for name in (fixtures.DIAGNOSTIC, fixtures.PREVIOUS, fixtures.GATES))
        current.write_bytes(b"first chunk")
        gate.write_bytes(b"")
        def observe(boot):
            def get(name):
                path = self.sd / name
                return path.read_bytes() if path.exists() else None
            fixtures.observe_native_outputs(self.data, boot, get)
        observe("boot1")
        current.write_bytes(b"first chunk finished")
        current.rename(previous)
        current.write_bytes(b"second chunk")
        gate.write_bytes(b"first gate")
        observe("boot1")
        native = console_rows.read(self.data / "owned.json")
        self.assertEqual(native[fixtures.PREVIOUS]["sha256"], sha(b"first chunk finished"))
        self.assertTrue(console_rows.read(self.data / "native-diagnostics.json")["rotated"])
        fixtures.restore(self.disk, self.data)
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)

    def test_missing_rotation_witness_and_gate_replacement_refuse_custody(self):
        data = {fixtures.DIAGNOSTIC:b"old", fixtures.GATES:b"first"}
        fixtures.observe_native_outputs(self.data, "first", data.get)
        data[fixtures.DIAGNOSTIC] = b"new"
        data[fixtures.PREVIOUS] = b"another writer"
        with self.assertRaisesRegex(RuntimeError, "neither diagnostic"):
            fixtures.observe_native_outputs(self.data, "first", data.get)
        data[fixtures.PREVIOUS] = b"old and its tail"
        data[fixtures.GATES] = b"second"
        with self.assertRaisesRegex(RuntimeError, "boot-local prefix"):
            fixtures.observe_native_outputs(self.data, "first", data.get)
        fixtures.observe_native_outputs(self.data, "new-boot", data.get)
        data[fixtures.MIGRATION] = b'{"files":[]}'
        with self.assertRaisesRegex(RuntimeError, "migration marker"):
            fixtures.observe_native_outputs(self.data, "new-boot", data.get)

    def test_terminal_restore_reports_outside_changes_and_leaves_all_bytes_untouched(self):
        (self.sd / "settings.json").write_bytes(b"authorised")
        (self.sd / "layouts/a.json").write_bytes(b"outside a declared row")
        outside = self.sd / "outside.json"
        outside.write_bytes(b"never owned")
        with self.assertRaisesRegex(RuntimeError, "outside.*footprint"):
            fixtures.restore(self.disk, self.data, {})
        self.assertEqual((self.sd / "settings.json").read_bytes(), b"authorised")
        self.assertEqual((self.sd / "layouts/a.json").read_bytes(), b"outside a declared row")
        self.assertEqual(outside.read_bytes(), b"never owned")
        journal = console_rows.read(self.data / "restore.json")
        self.assertEqual({e["path"] for e in journal[-1]["entries"]}, {"layouts/a.json", "outside.json"})

    def test_terminal_restore_resumes_after_delete_ack_is_lost(self):
        for name in ("events.log", "recording-index.json", "replay_capture.ini"):
            (self.sd / name).write_bytes(name.encode())
        delete = self.disk.delete

        def lost_ack(name):
            delete(name)
            raise OSError("lost delete acknowledgement")

        with patch.object(self.disk, "delete", side_effect=lost_ack), \
             self.assertRaisesRegex(OSError, "lost delete"):
            fixtures.restore(self.disk, self.data, {})
        self.assertFalse((self.sd / "recording-index.json").exists())
        self.assertEqual((self.data / "terminal-removed/recording-index.json").read_bytes(),
                         b"recording-index.json")
        fixtures.restore(self.disk, self.data, {})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)
        self.assertEqual((self.data / "terminal-removed/replay_capture.ini").read_bytes(), b"replay_capture.ini")

    def test_terminal_restore_resumes_after_a_partial_original_write(self):
        (self.sd / "settings.json").write_bytes(b"new settings")
        created = self.sd / "cycle_preload.ini"
        created.write_bytes(b"first-boot file")

        def partial(command, _copy):
            self.assertEqual(command, "STOR " + fixtures.ROOT + "/settings.json")
            (self.sd / "settings.json").write_bytes(b"orig")
            raise OSError("transfer ended halfway")

        with patch.object(self.disk, "storbinary", side_effect=partial), \
             self.assertRaisesRegex(OSError, "halfway"):
            fixtures.restore(self.disk, self.data)
        self.assertTrue(created.is_file())
        self.assertEqual((self.data / "terminal-removed/cycle_preload.ini").read_bytes(), b"first-boot file")
        fixtures.restore(self.disk, self.data)
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)

    def test_declared_directory_recreation_keeps_exact_baseline(self):
        (self.sd / "layouts/a.json").unlink()
        (self.sd / "layouts").rmdir()
        fixtures.restore(self.disk, self.data, {"layouts/a.json"})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)

    def test_terminal_footprint_combines_only_row_declarations_and_prewrite_reservations(self):
        obs = MagicMock()
        checks = console_rows.RowChecks(self.data, self.root, obs)
        row = {"id":"attempt", "footprint":[
            {"path":"layouts/a.json", "restore":"baseline"},
            {"path":"layouts/b.json", "restore":"remove-owned"}]}
        checks.before(row, {})
        atomic_json(self.root / "parity-file-intents.json", {"saves/save-1.json": {"row":"attempt", "was_absent":True}})
        atomic_json(self.root / "parity-course-cleanup.json", {"layouts/c.json":"pending-native-save"})
        atomic_json(self.root / "recording-footprint.json", {"files":{"macros/started.json":{"state":"reserved"}}})
        fixtures.record_owned(self.data, "witness-only", "macros/undeclared.json", sha(b"not declared"))
        self.assertEqual(console_rows.terminal_footprint(self.data, self.root), {
            "layouts/a.json", "layouts/b.json", "layouts/c.json", "saves/save-1.json", "macros/started.json"})
        obs.file_digest.assert_not_called()

    def test_unexplained_extra_prevents_all_writes(self):
        (self.sd / "settings.json").write_bytes(b"changed")
        (self.sd / "unclaimed.json").write_bytes(b"leave me")
        with self.assertRaisesRegex(RuntimeError, "outside the declared footprint"):
            fixtures.restore(self.disk, self.data, {})
        self.assertEqual((self.sd / "settings.json").read_bytes(), b"changed")

    def test_declared_layout_requires_its_last_confirmed_digest_before_any_write(self):
        (self.sd / "layouts/b.json").write_bytes(b"replacement")
        fixtures.record_owned(self.data, "save", "layouts/b.json", sha(b"closed bytes"))
        (self.sd / "layouts/a.json").unlink()
        before = fixtures.inventory(self.disk)
        with self.assertRaisesRegex(RuntimeError, "claimed Layout digest"):
            fixtures.restore(self.disk, self.data, {"layouts/a.json", "layouts/b.json"})
        self.assertEqual(fixtures.inventory(self.disk), before)
        (self.sd / "layouts/b.json").write_bytes(b"closed bytes")
        fixtures.restore(self.disk, self.data, {"layouts/a.json", "layouts/b.json"})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)
        self.assertEqual((self.data / "terminal-removed/layouts/b.json").read_bytes(), b"closed bytes")

    def test_terminal_restore_stops_before_writes_if_an_immutable_save_claim_drifted(self):
        from contextlib import nullcontext

        name = "saves/save-1.json"
        (self.sd / "saves").mkdir()
        (self.sd / name).write_bytes(b"changed at close")
        (self.sd / "settings.json").write_bytes(b"edited settings")
        rig = self.root / "rig"
        rig.mkdir()
        atomic_json(rig / "parity-file-intents.json", {name: {"row": "save", "was_absent": True}})
        atomic_json(rig / "parity-owned-files.json", {name: sha(b"accepted Save")})
        before = fixtures.inventory(self.disk)
        session = MagicMock()
        session.baseline, session.out = self.data, self.root
        session.history = []
        session.sd.return_value = nullcontext(self.disk)

        with self.assertRaisesRegex(RuntimeError, "claimed Save digest.*saves/save-1.json"):
            console_session.Console.restore(session)
        self.assertEqual(fixtures.inventory(self.disk), before)
        self.assertFalse((self.data / "terminal-removed").exists())

    def test_terminal_restore_checks_every_completed_recording_before_writes(self):
        from contextlib import nullcontext

        paths = ("macros/run.json", "macros/run.pos", "sequences/run.json", "combos/run.json")
        rig = self.root / "rig"
        rig.mkdir()
        for name in paths:
            (self.sd / name).parent.mkdir(exist_ok=True)
            (self.sd / name).write_bytes(b"accepted")
        (self.sd / "settings.json").write_bytes(b"edited settings")
        atomic_json(rig / "recording-footprint.json", {"files": {
            name: {"row": "record", "state": "created", "restore": "remove-owned",
                   "preclose_sha": sha(b"accepted")} for name in paths}})
        # The copied/canonical native ledger and batch ledger agree. A closed tree may differ from both.
        atomic_json(rig / "parity-owned-files.json", {name: sha(b"accepted") for name in paths})
        session = MagicMock()
        session.baseline, session.out = self.data, self.root
        session.history = []
        session.sd.return_value = nullcontext(self.disk)
        for name in paths:
            with self.subTest(name=name):
                (self.sd / name).write_bytes(b"changed!")
                before = fixtures.inventory(self.disk)
                with self.assertRaisesRegex(RuntimeError, "claimed recording digest"):
                    console_session.Console.restore(session)
                self.assertEqual(fixtures.inventory(self.disk), before)
                self.assertFalse((self.data / "terminal-removed").exists())
                (self.sd / name).write_bytes(b"accepted")

        console_session.Console.restore(session)
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)
        for name in paths:
            self.assertEqual((self.data / "terminal-removed" / name).read_bytes(), b"accepted")

    def test_aborted_recording_reservations_restore_without_a_bridge_receipt(self):
        from contextlib import nullcontext

        paths = ("macros/started.json", "macros/started.pos.tmp", "sequences/run.json.bak")
        rig = self.root / "rig"
        rig.mkdir()
        for name in paths:
            (self.sd / name).parent.mkdir(exist_ok=True)
            (self.sd / name).write_bytes(b"native partial output")
        (self.sd / "recording-index.json").write_bytes(b"changed index")
        atomic_json(rig / "recording-footprint.json", {"files": {
            **{name: {"row": "record", "state": "reserved", "restore": "remove-owned"} for name in paths},
            "recording-index.json": {"row": "record", "state": "reserved", "restore": "baseline",
                                     "preclose_sha": sha(b"older mutable index")},
        }})
        session = MagicMock()
        session.baseline, session.out = self.data, self.root
        session.history = []
        session.sd.return_value = nullcontext(self.disk)

        console_session.Console.restore(session)
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)
        for name in paths:
            self.assertEqual((self.data / "terminal-removed" / name).read_bytes(), b"native partial output")

    def test_recording_digest_survives_loss_of_the_per_boot_ledger(self):
        name = "macros/run.pos"
        (self.sd / "macros").mkdir()
        (self.sd / name).write_bytes(b"replacement")
        atomic_json(self.data / "owned.json", {name: {"row": "record", "sha256": sha(b"accepted")}})
        atomic_json(self.data / "preclose.json", {name: sha(b"accepted")})
        before = fixtures.inventory(self.disk)
        with self.assertRaisesRegex(RuntimeError, "claimed recording digest"):
            fixtures.restore(self.disk, self.data, {name})
        self.assertEqual(fixtures.inventory(self.disk), before)
        self.assertFalse((self.data / "terminal-removed").exists())

    def test_missing_claimed_recording_requires_a_verified_terminal_removal(self):
        name = "sequences/run.json"
        raw = b"recorded sequence"
        (self.sd / "sequences").mkdir()
        (self.sd / "settings.json").write_bytes(b"edited settings")
        fixtures.record_owned(self.data, "record", name, sha(raw))

        with self.assertRaisesRegex(RuntimeError, "missing for claimed recording digest"):
            fixtures.restore(self.disk, self.data, {name})
        self.assertEqual((self.sd / "settings.json").read_bytes(), b"edited settings")

        (self.sd / name).write_bytes(raw)
        remove = self.disk.delete

        def lose_reply(path):
            remove(path)
            raise OSError("delete reply lost")

        with (patch.object(self.disk, "delete", side_effect=lose_reply),
              self.assertRaisesRegex(OSError, "reply lost")):
            fixtures.restore(self.disk, self.data, {name})
        self.assertFalse((self.sd / name).exists())
        self.assertEqual((self.data / "terminal-removed" / name).read_bytes(), raw)

        fixtures.restore(self.disk, self.data, {name})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)

    def test_native_claim_survives_loss_of_boot_ledger(self):
        name = "saves/save-1.json"
        (self.sd / "saves").mkdir()
        (self.sd / name).write_bytes(b"replacement")
        atomic_json(self.data / "owned.json", {name: {"row": "load", "sha256": sha(b"accepted")}})
        atomic_json(self.data / "preclose.json", {name: sha(b"accepted")})
        before = fixtures.inventory(self.disk)
        with self.assertRaisesRegex(RuntimeError, "claimed Save digest"):
            fixtures.restore(self.disk, self.data, {name})
        self.assertEqual(fixtures.inventory(self.disk), before)
        self.assertFalse((self.data / "terminal-removed").exists())

    def test_terminal_restore_archives_matching_claim_and_receipt_free_intent(self):
        from contextlib import nullcontext

        claimed = "saves/save-1.json"
        reserved = "saves/save-2.json"
        (self.sd / "saves").mkdir()
        (self.sd / claimed).write_bytes(b"accepted Save")
        (self.sd / reserved).write_bytes(b"output from an interrupted row")
        (self.sd / "events.log").write_bytes(b"appended on close")
        rig = self.root / "rig"
        boot = rig / "boot-2"
        boot.mkdir(parents=True)
        atomic_json(rig / "parity-file-intents.json", {claimed: {"row": "first", "was_absent": True}})
        atomic_json(boot / "parity-file-intents.json", {reserved: {"row": "second", "was_absent": True}})
        atomic_json(rig / "parity-owned-files.json", {
            claimed: sha(b"accepted Save"), "events.log": sha(b"preclose prefix"),
        })
        session = MagicMock()
        session.baseline, session.out = self.data, self.root
        session.history = []
        session.sd.return_value = nullcontext(self.disk)

        console_session.Console.restore(session)
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)
        self.assertEqual((self.data / "terminal-removed" / claimed).read_bytes(), b"accepted Save")
        self.assertEqual((self.data / "terminal-removed" / reserved).read_bytes(), b"output from an interrupted row")

    def test_run_created_index_and_directory_restored_to_absence(self):
        (self.sd / "macros").mkdir()
        for name in ("macros/first.json", "recording-index.json"):
            (self.sd / name).write_bytes(b"owned")
            fixtures.record_owned(self.data, "first", name, sha(b"owned"))
        (self.sd / "macros/foreign.json").touch()
        owned = {"macros/first.json"}
        with self.assertRaisesRegex(RuntimeError, "outside the declared footprint"):
            fixtures.restore(self.disk, self.data, owned)
        (self.sd / "macros/foreign.json").unlink()
        fixtures.restore(self.disk, self.data, owned)
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)

    def test_first_native_boot_creates_settings_before_row(self):
        (self.sd / "settings.json").unlink()
        data = self.root / "cold"
        baseline = fixtures.checkout(self.disk, data)
        observer = MagicMock()
        observer.boot = "one"
        hooks = console_rows.RowChecks(data, self.root, observer)
        row = {"id":"cold-set", "footprint":[{"path":"settings.json", "restore":"baseline"}]}
        receipt = {}
        observer.file_digest.return_value = sha(b"boot")
        hooks.before(row, receipt)
        self.assertEqual(receipt["absent_at_checkout"], {"settings.json":sha(b"boot")})
        observer.file_digest.return_value = sha(b"set")
        hooks.after(row, receipt)
        (self.sd / "settings.json").write_bytes(b"set")
        fixtures.restore(self.disk, data)
        self.assertEqual(fixtures.inventory(self.disk), baseline)

    def test_optional_index_absent_before_and_after_is_not_a_cold_hash(self):
        obs = MagicMock(boot="first")
        obs.file_digest.return_value = None
        hooks = console_rows.RowChecks(self.data, self.root, obs)
        row = {"id":"setter", "footprint":[{"path":"recording-index.json","restore":"baseline"}]}
        receipt = {}
        hooks.before(row, receipt)
        hooks.after(row, receipt)
        entry = receipt["preclose"]["recording-index.json"]
        self.assertEqual((entry["checkout"], entry["observed"], entry["preclose_sha"]), ("absent", "absent", None))
        obs.boot = "second"
        with self.assertRaisesRegex(Exception, "preclose hash differs"):
            hooks.before({"id":"reader", "footprint":[{"path":"recording-index.json","requires_preclose":"setter"}]}, {})

    def test_frontend_observes_absence_without_requesting_a_bridge(self):
        import eden_checkout
        atomic_json(self.data / "eden.json", {"profile":"/profile", "instance":"offline"})
        tool = MagicMock()
        tool.instances = {"offline":{"profile":"/profile"}}
        tool.out = self.root / "out"
        checks = eden_checkout.EdenRowChecks(tool, self.root, "offline")
        row = {"id":"training","footprint":[{"path":"recording-index.json","restore":"baseline"}]}
        receipt = {}
        with patch.object(eden_checkout, "closed_profile", return_value=(self.disk, {"profile":"/profile"})), \
                patch.object(checks, "checks", side_effect=AssertionError("bridge requested before load")):
            checks.before(row, receipt)
        self.assertEqual(receipt["closed_fixture_before"], {"profile":"/profile"})
        self.assertIsNone(receipt["absent_at_checkout"]["recording-index.json"])

    def test_local_backup_altered_stops_before_restore(self):
        (self.data / "contents/events.log").write_bytes(b"changed")
        with self.assertRaisesRegex(RuntimeError, "baseline changed"):
            fixtures.restore(self.disk, self.data, {})

    def test_interrupted_delete_resumes_by_verified_journal(self):
        name = "layouts/b.json"
        (self.sd / name).write_bytes(b"owned")
        fixtures.record_owned(self.data, "save", name, sha(b"owned"))
        delete = self.disk.delete
        def interrupted(path):
            delete(path)
            raise OSError("lost FTP reply")
        with patch.object(self.disk, "delete", interrupted), self.assertRaisesRegex(OSError, "lost FTP"):
            fixtures.restore(self.disk, self.data, {name})
        fixtures.restore(self.disk, self.data, {name})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)

    def test_no_traversal_or_claiming_a_preexisting_name(self):
        for name in ["../settings.json", "saves/../x", "layouts/a.json", "layouts/a/b", "install/other.nro"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                fixtures.record_owned(self.data, "row", name, "0"*64)
        (self.sd / "layouts/out").symlink_to(self.root)
        with self.assertRaisesRegex(ValueError, "indirect"):
            fixtures.inventory(self.disk)

    def test_set_read_pair_requires_new_boot_and_exact_preclose_sha(self):
        observer = MagicMock()
        observer.boot = "first"
        observer.file_digest.return_value = sha(b"changed")
        hooks = console_rows.RowChecks(self.data, self.root, observer)
        row = {"id": "set", "footprint": [{"path": "settings.json", "restore":"baseline"}]}
        hooks.before(row, {})
        hooks.after(row, {})
        later = {"id":"cold", "footprint":[{"path":"settings.json", "requires_preclose":"set"}]}
        with self.assertRaisesRegex(Exception, "cold boot"):
            hooks.before(later, {})
        observer.boot = "second"
        hooks.before(later, {})
        observer.file_digest.return_value = sha(b"different")
        with self.assertRaisesRegex(Exception, "hash differs"):
            hooks.before(later, {})


class ObservationsTests(unittest.TestCase):
    def test_fence_callback_is_armed_before_step_even_when_frames_differ(self):
        events = []
        obs = Observations(".", "test")
        def respond(cmd, read):
            self.assertEqual(cmd, "pos")
            self.assertIsNone(read("[TrainingRooms] state pos entry=0 frame=8"))
            self.assertIsNone(read("[Bridge] req pos result=ok entries=0x3 frame=10"))
            self.assertEqual(events, ["stepped"])
            self.assertIsNone(read("[TrainingRooms] state pos entry=1 frame=9"))
            self.assertIsNone(read("[TrainingRooms] state pos entry=0 frame=10"))
            return read("[TrainingRooms] state pos entry=1 frame=11")
        with patch.object(obs, "request", respond):
            result = obs.positions(after_arm=lambda: events.append("stepped"))
        self.assertEqual(result["bodies"][1]["frame"], "11")

    def test_file_mirror_not_payload_in_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            obs = Observations(tmp, "test")
            path = Path(tmp) / "bridge/files/settings.json"
            path.parent.mkdir(parents=True)
            path.write_bytes(b"abc")
            def reply(cmd, read):
                return read(f"[Bridge] file_end name=settings.json bytes=3 sha256={sha(b'abc')} result=ok mirrored=true")
            with patch.object(obs, "request", reply):
                self.assertEqual(obs.file_digest("settings.json"), sha(b"abc"))
                path.write_bytes(b"xyz")
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    obs.file_digest("settings.json")

    def test_paired_control_mapping_checks_the_owned_room_before_tapping(self):
        observer = MagicMock()
        observer.state.side_effect = lambda provider: {"values": ({
            "screen":"ldn.waiting", "ldn.role":"guest", "ldn.net.nodes":"2/8",
            "observation.active":"yes", "pause.open":"no"} if provider == "ssbu.ui" else
            {"open":"0", "phase":"idle"})}
        tap = MagicMock()
        with self.assertRaisesRegex(RuntimeError, "admitted solo"):
            console_mapping.measure(observer, tap, Path("unused"))
        with self.assertRaisesRegex(RuntimeError, "other room"):
            console_mapping.measure(observer, tap, Path("unused"),
                                    joined_guest=MagicMock(side_effect=RuntimeError("other room")))
        tap.assert_not_called()

    def test_one_status_and_positive_travel_for_jump(self):
        self.assertEqual(console_mapping.classify([{"status":11,"y":0},{"status":11,"y":0}])["action"],"unresolved")
        self.assertEqual(console_mapping.classify([{"status":0,"y":0},{"status":11,"y":2}])["action"],"jump")
        with self.assertRaisesRegex(RuntimeError,"ambiguous"):
            console_mapping.classify([{"status":39,"y":0},{"status":27,"y":0}])


class OrderedRoomLeaveTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.boot = "0xb213956fd41fdecf"
        self.owner = {"boot": self.boot, "ldn.net.key": "cef1fac9", "ldn.net.bssid": "0200c0a800de",
                      "ldn.net.session": "c17457bf02167b9c6a8eef7a2445ce6f"}
        self.waiting = {"screen": "ldn.waiting", "observation.active": "yes", "ldn.role": "guest",
                        "ldn.net.nodes": "2/8", "input.owner": "unknown", "input.ready": "unknown",
                        "dialog": "unknown", **{k: self.owner[k] for k in console_rows.ROOM_FIELDS}}
        self.ctx = MagicMock(on="sw", row_dir=self.directory)
        self.rig = MagicMock(state={})

    def block(self, provider, values, boot=None):
        return {"name": provider, "filtered": False, "boot": boot or self.boot, "values": values}

    def run_leave(self, listing="ldn.room_list", waiting=None, nav_effect=None):
        states = [
            self.block("tr.menu", {"scene": "lobby", "open": "0"}),
            self.block("tr.practice", {"game": "none", "phase": "idle"}),
            self.block("ssbu.ui", self.waiting if waiting is None else waiting),
            self.block("ssbu.ui", {"screen": listing, "observation.active": "yes"}),
            self.block("ssbu.ui", {"screen": "main_menu", "observation.active": "yes"}),
        ]
        self.rig.dismiss_dialog.side_effect = nav_effect
        self.rig.dismiss_dialog.return_value = {"state": "observed"}
        with patch("routes.on_switch", return_value=True), patch("routes.BridgePickerIO") as bridge:
            bridge.return_value.read.side_effect = [MagicMock(block=block) for block in states]
            return console_rows.ordered_room_leave(self.ctx, self.rig, self.boot, "guest", self.owner)

    def test_reads_list_before_its_back_action_and_retains_mismatch(self):
        with self.assertRaisesRegex(RuntimeError, "Rooms List"):
            self.run_leave(listing="main_menu")
        self.ctx.press.assert_called_once_with("plus", 88)
        self.rig.dismiss_dialog.assert_called_once_with("leave-guest", context="ordered-leave")
        saved = console_rows.read(self.directory / "ordered-native-leave.json")
        self.assertEqual(saved["rooms_list"]["values"]["screen"], "main_menu")
        self.assertIn("error", saved)
        self.rig.dismiss_dialog.reset_mock()
        result = self.run_leave()
        self.assertEqual([c.args[0] for c in self.rig.dismiss_dialog.call_args_list],
                         ["leave-guest", "leave-list-back"])
        self.assertEqual(result["main"]["values"]["screen"], "main_menu")

    def test_wrong_waiting_room_refuses_plus(self):
        with self.assertRaisesRegex(RuntimeError, "identity"):
            self.run_leave(waiting={**self.waiting, "ldn.net.key": "88888888"})
        self.ctx.press.assert_not_called()
        self.rig.dismiss_dialog.assert_not_called()

    def test_play_packet_orders_leave_only_after_explicit_done(self):
        atomic_json(self.directory / "instances.json", {"sw": {"socket": "native"}})
        atomic_json(self.directory / "journal.json", {"physical_identity": {"boot": self.boot}})
        self.rig.run = self.directory
        self.rig.peer.endpoint = "managed-peer"
        spec = {"manifest": self.directory / "rows.json", "managed_peer": True, "ordered_leave": True}
        output = self.directory / "out"
        gate = {"errors": [], "packet_gate": {}, "manifest_sha256": "manifest"}
        tool = MagicMock()
        with (patch.object(console_rows.runner, "up_check", return_value=gate),
              patch.object(console_rows.runner, "Runner", return_value=tool),
              patch.object(console_rows, "Observations", return_value=MagicMock(boot=self.boot)),
              patch.object(console_rows, "RowChecks"),
              patch.object(console_rows, "postmatch_owner", return_value=self.owner) as owner,
              patch.object(console_rows, "ordered_room_leave") as leave):
            for result in ("FAILED", "REVIEW"):
                tool.run.return_value = result
                self.assertEqual(console_rows.play_packet(spec, self.rig, self.directory, output), result)
            tool.run.return_value = "DONE"
            self.assertEqual(console_rows.play_packet(spec | {"ordered_leave": False}, self.rig,
                                                       self.directory, output), "DONE")
            owner.assert_not_called()
            leave.assert_not_called()
            self.assertEqual(console_rows.play_packet(spec, self.rig, self.directory, output), "DONE")
            owner.assert_called_once_with(tool, output, self.boot)
            ctx, rig, boot, role, expected = leave.call_args.args
            self.assertEqual((ctx.on, ctx.row_dir), ("sw", output))
            self.assertEqual((rig, boot, role, expected), (self.rig, self.boot, "guest", self.owner))

    def test_postmatch_requires_current_invocation_and_successful_native_gates(self):
        packet = console_rows.PAIRED_MATCH
        peer_row = self.directory / packet
        peer_row.mkdir()
        atomic_json(peer_row / "paired-native.json", {"effects": {"returned": {"members": {
            "guest": self.block("ssbu.ui", self.waiting)}}}})
        row_path = self.directory / (packet + ".json")
        atomic_json(row_path, {"status": "RAN-UNVERIFIED", "gates_status": "PASS"})
        self.assertEqual(console_rows.postmatch_owner(MagicMock(executed_rows=[packet]), self.directory, self.boot),
                         self.owner)
        with self.assertRaisesRegex(RuntimeError, "invocation"):
            console_rows.postmatch_owner(MagicMock(executed_rows=[]), self.directory, self.boot)
        atomic_json(row_path, {"status": "RAN-UNVERIFIED", "gates_status": "FAIL"})
        with self.assertRaisesRegex(RuntimeError, "successful native gates"):
            console_rows.postmatch_owner(MagicMock(executed_rows=[packet]), self.directory, self.boot)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.pins = self.out / "pins.json"
        atomic_json(self.pins, {"plugins":{}})
        self.rig = MagicMock()
        self.rig.config = {}
        self.rig.state = {}
        self.session = console_session.Console({"rig":{"pins":str(self.pins)}}, self.out, self.rig)

    def test_flow_on_success_or_failed_row(self):
        for fail in (True, False):
            self.session.history = []
            timeline = []
            stack = __import__("contextlib").ExitStack()
            for name in ("claim","start_obs","open_dbi","launch","admit","down","close_to_dbi","finish_home","stop_obs","release"):
                getattr(self.rig,name).side_effect = lambda *a,n=name: timeline.append(n)
            startup = stack.enter_context(patch.object(self.session, "startup_files",
                                                       side_effect=lambda **kwargs: timeline.append("startup_files")))
            for name in ("checkout","preclose","restore"):
                stack.enter_context(patch.object(self.session,name,side_effect=lambda n=name: timeline.append(n)))
            stack.enter_context(patch.object(self.session,"transaction",side_effect=lambda mode: timeline.append(mode)))
            stack.enter_context(patch.object(self.session,"admission_config",return_value={}))
            def run_rows():
                timeline.append("rows")
                if fail:
                    raise RuntimeError("effect failed")
            stack.enter_context(patch.object(self.session,"packets",side_effect=run_rows))
            with stack:
                if fail:
                    with self.assertRaisesRegex(RuntimeError,"effect failed"):
                        self.session.run()
                else:
                    self.session.run()
            startup.assert_called_once_with(first_launch=True)
            self.assertEqual(timeline, ["claim","start_obs","open_dbi","checkout","add","launch","admit","startup_files","rows",
                                        "down","close_to_dbi","restore","remove","finish_home","stop_obs","release"])

    def test_recovery_before_install_verifies_unchanged_inventory_without_install(self):
        import contextlib
        self.session.baseline.mkdir()
        baseline = {"files": {}, "directories": {"": []}}
        atomic_json(self.session.baseline / "baseline.json", baseline)
        plugins = self.out / "original-plugins.json"
        atomic_json(plugins, {"files":{"original.nro":{"bytes":1,"sha256":sha(b"x")}}})
        self.session.config["ftp"] = {"baseline":str(plugins)}
        for name in ("sd-only","baseline"):
            self.session.mark(name, "verified")
        with patch.object(self.session, "sd", side_effect=lambda: contextlib.nullcontext("ftp")), patch.object(
                console_session.parity_ftp, "verify_inventory") as verify, patch.object(
                fixtures, "inventory", return_value=baseline), patch.object(self.session, "restore"), patch.object(
                self.session, "transaction", side_effect=AssertionError("unexpected plugin mutation")):
            self.session.recover()
        verify.assert_called_once()
        self.assertTrue(self.session.done("released"))
        self.rig._navigate.assert_called_once_with("verify_sd", "observe-active-ftp")

    def test_terminal_restore_without_admission_removes_and_archives_exact_startup_files(self):
        from contextlib import nullcontext
        sd = self.out / "sd"
        sd.mkdir()
        (sd / "settings.json").write_bytes(b"before title")
        (sd / "migration.json").write_bytes(b"original migration")
        disk = ProfileFiles(sd)
        original = fixtures.checkout(disk, self.session.baseline)
        names = ("cycle_preload.ini", "events.log", "practice-diagnostics.log",
                 "practice-gates.log", "recording-index.json", "replay_capture.ini")
        for name in names:
            (sd / name).write_bytes(name.encode())
        (sd / "settings.json").write_bytes(b"title writer")
        for name in ("sd-only", "baseline", "bridge-added", "launched"):
            self.session.mark(name, "verified")
        with patch.object(self.session, "sd", return_value=nullcontext(disk)), \
             patch.object(self.session, "transaction"):
            self.session.recover()
        self.assertFalse(self.session.done("admitted"))
        self.assertTrue(self.session.done("released"))
        self.assertEqual(fixtures.inventory(disk), original)
        for name in names:
            self.assertEqual((self.session.baseline / "terminal-removed" / name).read_bytes(), name.encode())
        journal = console_rows.read(self.session.baseline / "restore.json")
        for name in names:
            copied = next(i for i, op in enumerate(journal) if op["path"] == name and op["operation"] == "archived")
            removed = next(i for i, op in enumerate(journal) if op["path"] == name and op["operation"] == "removing")
            self.assertLess(copied, removed)
            self.assertEqual(journal[copied]["sha256"], sha(name.encode()))
        self.assertFalse(console_rows.read(self.session.baseline / "owned.json"))
        self.rig._owned.assert_called_once()

    def test_recovery_after_failed_admission_preserves_unowned_file(self):
        from contextlib import nullcontext
        sd = self.out / "sd"
        sd.mkdir()
        disk = ProfileFiles(sd)
        fixtures.checkout(disk, self.session.baseline)
        foreign = sd / "foreign"
        foreign.write_bytes(b"leave this alone")
        for name in ("sd-only", "baseline", "bridge-added", "launched"):
            self.session.mark(name, "verified")
        with patch.object(self.session, "sd", return_value=nullcontext(disk)), \
             self.assertRaisesRegex(RuntimeError, "outside the declared footprint: foreign"):
            self.session.recover()
        self.assertEqual(foreign.read_bytes(), b"leave this alone")
        self.rig.close_to_dbi.assert_called_once()
        self.rig.release.assert_not_called()

    def test_started_terminal_down_forbids_any_further_rows(self):
        self.session.mark("ready-for-rows", "verified")
        self.session.mark("down", "started")
        self.rig.state = {}
        with patch.object(self.session, "packets") as packets, self.assertRaisesRegex(RuntimeError, "checkout"):
            self.session.run_rows()
        packets.assert_not_called()

    def test_terminal_restore_requires_recorded_close_before_any_sd_read(self):
        self.session.mark("baseline", "verified")
        self.session.mark("launched", "started")
        with patch.object(self.session, "sd") as sd, self.assertRaisesRegex(RuntimeError, "witnessed"):
            self.session.restore()
        sd.assert_not_called()

    def test_lost_live_provider_reconciles_only_the_named_native_write(self):
        from contextlib import nullcontext
        sd = self.out / "sd"
        sd.mkdir()
        (sd / "layouts").mkdir()
        disk = ProfileFiles(sd)
        original = fixtures.checkout(disk, self.session.baseline)
        self.rig.run = self.out / "rig/boot-1"
        self.rig.run.mkdir(parents=True)
        relative = "layouts/course.json"
        (sd / relative).write_bytes(b"game-created course")
        atomic_json(self.rig.run / "parity-file-intents.json", {
            relative: {"row":"native-course", "was_absent":True}})
        self.session.mark("baseline", "verified")
        self.session.mark("launched", "verified")
        self.session.mark("game-closed-sd-only", "verified")
        with patch.object(self.session, "sd", side_effect=lambda: nullcontext(disk)):
            unknown = sd / "layouts/another.json"
            unknown.write_bytes(b"unclaimed")
            with self.assertRaisesRegex(RuntimeError, "outside the declared footprint"):
                self.session.restore()
            self.assertEqual((sd / relative).read_bytes(), b"game-created course")
            self.assertEqual(unknown.read_bytes(), b"unclaimed")
            unknown.unlink()
            self.session.restore()
        self.assertEqual(fixtures.inventory(disk), original)
        self.assertEqual((self.session.baseline / "terminal-removed" / relative).read_bytes(), b"game-created course")

    def test_cold_boot_preserves_distinct_file_ownership_and_verifies_hashes(self):
        self.session.baseline.mkdir()
        self.session.config["rig"]["parity_session"] = {}
        previous = self.out / "old"
        current = self.out / "new"
        previous.mkdir()
        current.mkdir()
        self.rig.run = previous
        name = "layouts/new.json"
        atomic_json(self.session.baseline / "baseline.json", {"files":{}})
        atomic_json(previous / "parity-course-cleanup.json", {name:sha(b"new")})
        atomic_json(self.session.baseline / "owned.json", {name:{"sha256":sha(b"new")}})
        atomic_json(self.session.baseline / "preclose.json", {name:sha(b"wrong")})
        with self.assertRaisesRegex(RuntimeError,"verified ownership"):
            self.session.cold_restart()
        self.rig.cold_restart.assert_not_called()
        atomic_json(self.session.baseline / "preclose.json", {name:sha(b"new")})
        self.rig.cold_restart.side_effect = lambda **kwargs:setattr(self.rig,"run",current)
        self.session.cold_restart()
        self.assertEqual(console_rows.native_owned(current), {name:sha(b"new")})
        self.assertEqual(self.session.admission_config()["layout_inventory"], {})

    def test_unresolved_mutation_does_not_run_again(self):
        with self.assertRaises(OSError):
            self.session.stage("move",lambda: (_ for _ in ()).throw(OSError("lost reply")))
        with self.assertRaisesRegex(RuntimeError,"interrupted"):
            self.session.stage("move",self.fail)


if __name__ == "__main__":
    unittest.main()
