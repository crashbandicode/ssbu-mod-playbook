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

    def test_full_card_checkout_including_log_and_identical_tree_after_restore(self):
        (self.sd / "settings.json").write_bytes(b"row change")
        (self.sd / "events.log").write_bytes(b"native close")
        (self.sd / "layouts/b.json").write_bytes(b"owned")
        fixtures.record_owned(self.data, "save", "layouts/b.json", sha(b"owned"))
        fixtures.restore(self.disk, self.data, {"layouts/b.json": sha(b"owned"), "settings.json": sha(b"row change")})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)
        journal = json.loads((self.data / "restore.json").read_bytes())
        self.assertEqual(journal[-1]["operation"], "verified")
        op = next(e for e in journal if e["path"] == "events.log" and e["operation"] == "restoring")
        self.assertEqual((op["before"], op["after"]), (sha(b"native close"), sha(b"initial log")))

    def test_startup_files_with_native_close_append_and_prefix_replacement(self):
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
        with self.assertRaisesRegex(RuntimeError, "append boundary"):
            fixtures.restore(self.disk, data, preclose)
        self.assertTrue(log.exists())
        log.write_bytes(b"first boot plus game close")
        fixtures.restore(self.disk, data, preclose)
        self.assertEqual(fixtures.inventory(self.disk), original)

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
        preclose = fixtures.closed_native_outputs(self.disk, self.data, "boot1", {})
        self.assertEqual(preclose[fixtures.PREVIOUS], sha(b"first chunk finished"))
        self.assertTrue(json.loads((self.data / "native-diagnostics.json").read_bytes())["rotated"])
        fixtures.restore(self.disk, self.data, preclose)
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

    def test_unexplained_extra_prevents_all_writes(self):
        (self.sd / "settings.json").write_bytes(b"changed")
        (self.sd / "unclaimed.json").write_bytes(b"leave me")
        with self.assertRaisesRegex(RuntimeError, "unaccounted"):
            fixtures.restore(self.disk, self.data, {})
        self.assertEqual((self.sd / "settings.json").read_bytes(), b"changed")

    def test_missing_original_restored_and_changed_owned_file_refused(self):
        (self.sd / "layouts/b.json").write_bytes(b"alien")
        fixtures.record_owned(self.data, "save", "layouts/b.json", sha(b"owned"))
        with self.assertRaisesRegex(RuntimeError, "digest changed"):
            fixtures.restore(self.disk, self.data, {"layouts/b.json": sha(b"owned")})
        (self.sd / "layouts/b.json").write_bytes(b"owned")
        (self.sd / "layouts/a.json").unlink()
        fixtures.restore(self.disk, self.data, {"layouts/b.json": sha(b"owned")})
        self.assertEqual(fixtures.inventory(self.disk), self.baseline)

    def test_run_created_index_and_directory_restored_to_absence(self):
        (self.sd / "macros").mkdir()
        for name in ("macros/first.json", "recording-index.json"):
            (self.sd / name).write_bytes(b"owned")
            fixtures.record_owned(self.data, "first", name, sha(b"owned"))
        (self.sd / "macros/foreign.json").touch()
        owned = {name: sha(b"owned") for name in ("macros/first.json", "recording-index.json")}
        with self.assertRaisesRegex(RuntimeError, "unaccounted"):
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
        fixtures.restore(self.disk, data, {"settings.json": sha(b"set")})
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
            fixtures.restore(self.disk, self.data, {name: sha(b"owned")})
        fixtures.restore(self.disk, self.data, {name: sha(b"owned")})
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

    def test_one_status_and_positive_travel_for_jump(self):
        self.assertEqual(console_mapping.classify([{"status":11,"y":0},{"status":11,"y":0}])["action"],"unresolved")
        self.assertEqual(console_mapping.classify([{"status":0,"y":0},{"status":11,"y":2}])["action"],"jump")
        with self.assertRaisesRegex(RuntimeError,"ambiguous"):
            console_mapping.classify([{"status":39,"y":0},{"status":27,"y":0}])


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
            for name in ("checkout","startup_files","preclose","restore"):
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
            self.assertEqual(timeline, ["claim","start_obs","open_dbi","checkout","add","launch","admit","startup_files","rows","preclose",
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

    def test_recovery_after_failed_admission_preserves_unowned_file(self):
        import contextlib
        self.session.baseline.mkdir()
        atomic_json(self.session.baseline / "baseline.json", {"files":{},"directories":{"":[]}})
        for name in ("sd-only","baseline","bridge-added","launched"):
            self.session.mark(name, "verified")
        with patch.object(self.session,"sd", side_effect=lambda:contextlib.nullcontext("ftp")), patch.object(
                fixtures,"inventory",return_value={"files":{"foreign":{}},"directories":{"":["foreign"]}}), patch.object(
                self.session,"restore") as restore, self.assertRaisesRegex(RuntimeError,"unknown files"):
            self.session.recover()
        restore.assert_not_called()
        self.rig.close_to_dbi.assert_called_once()

    def test_closed_custody_requires_recorded_close_before_any_sd_read(self):
        with patch.object(self.session, "sd") as sd, self.assertRaisesRegex(RuntimeError, "witnessed"):
            self.session.closed_file_custody()
        sd.assert_not_called()

    def test_lost_live_provider_reconciles_only_the_named_native_write(self):
        from contextlib import nullcontext
        sd = self.out / "sd"
        sd.mkdir()
        (sd / "layouts").mkdir()
        disk = ProfileFiles(sd)
        original = fixtures.checkout(disk, self.session.baseline)
        self.rig.run = self.out / "boot"
        self.rig.run.mkdir()
        relative = "layouts/course.json"
        (sd / relative).write_bytes(b"game-created course")
        atomic_json(self.rig.run / "parity-file-intents.json", {
            relative: {"row":"native-course", "was_absent":True}})
        self.session.mark("game-closed-sd-only", "verified")
        with patch.object(self.session, "sd", side_effect=lambda: nullcontext(disk)):
            self.session.closed_file_custody()
            unknown = sd / "layouts/another.json"
            unknown.write_bytes(b"unclaimed")
            with self.assertRaisesRegex(RuntimeError, "unaccounted"):
                self.session.restore()
            self.assertEqual((sd / relative).read_bytes(), b"game-created course")
            self.assertEqual(unknown.read_bytes(), b"unclaimed")
            unknown.unlink()
            self.session.restore()
        self.assertEqual(fixtures.inventory(disk), original)
        self.assertTrue((self.session.baseline / "closed-custody.json").exists())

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
