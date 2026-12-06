import copy
from contextlib import ExitStack, nullcontext
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

PACKETS = Path(__file__).resolve().parent / "library/packets"
sys.path[:0] = [str(PACKETS/p) for p in ("hw-saves","hw-cpu-vis","tr-smoke")]
import cloud
import console_fixtures
import console_rows
from eden_checkout import ProfileFiles
import named_setup
from runner import StepContext
import save_controls as controls
import save_support


class NumberedSaveTransactions(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.live = self.root / "profile"
        self.live.mkdir()
        self.boot_directory = self.root / "boot"
        self.boot_directory.mkdir()
        self.baseline = self.root / "data"
        self.disk = ProfileFiles(self.live)
        self.intents = self.boot_directory / "parity-file-intents.json"
        self.ctx = SimpleNamespace(row_dir=self.root / "first",
            runner=SimpleNamespace(out=self.root / "out",
                session_checks=SimpleNamespace(directory=self.boot_directory, baseline=self.baseline)))

    def checkout(self):
        primary = self.live / cloud.NUMBERED_PATH
        primary.write_bytes(b"original numbered table")
        (self.live / "unrelated.tmp").write_bytes(b"unrelated original")
        manifest = console_fixtures.checkout(self.disk, self.baseline)
        session = {"file_inventory": {path: item["sha256"] for path, item in manifest["files"].items()}}
        (self.boot_directory / "parity-session.json").write_text(json.dumps(session))
        return manifest

    def observe(self, ctx, name, *, allow_absent, expected_boot, until):
        self.assertIs(ctx, self.ctx)
        self.assertTrue(allow_absent)
        self.assertEqual(expected_boot, "first-boot")
        path = self.live / name
        return path.read_bytes() if path.exists() else None

    def test_inherited_alias_file_blocks_before_any_live_read(self):
        inherited = self.live / "Save_States.json.TMP"
        inherited.write_bytes(b"original temporary bytes")
        original = self.checkout()
        with (patch.object(save_support, "observed_file") as read,
              self.assertRaisesRegex(RuntimeError, r"inherited: save_states\.json\.tmp")):
            save_support.reserve_numbered(self.ctx, boot="first-boot")
        read.assert_not_called()
        self.assertFalse(self.intents.exists())
        self.assertEqual(console_fixtures.inventory(self.disk), original)

    def test_inherited_backup_directory_blocks_before_any_live_read(self):
        companion = self.live / "save_states.json.bak"
        companion.mkdir()
        original = self.checkout()
        with (patch.object(save_support, "observed_file") as read,
              self.assertRaisesRegex(RuntimeError, r"inherited: save_states\.json\.bak")):
            save_support.reserve_numbered(self.ctx, boot="first-boot")
        read.assert_not_called()
        self.assertFalse(self.intents.exists())
        self.assertEqual(console_fixtures.inventory(self.disk), original)

    def test_fresh_checks_reuse_intents_in_one_boot_and_protect_a_late_companion(self):
        self.checkout()
        with patch.object(save_support, "observed_file", side_effect=self.observe) as read:
            save_support.reserve_numbered(self.ctx, boot="first-boot")
            first = self.intents.read_bytes()
            self.ctx.row_dir = self.root / "second"
            save_support.reserve_numbered(self.ctx, boot="first-boot")
            self.assertEqual(self.intents.read_bytes(), first)
            with self.assertRaisesRegex(RuntimeError, "conflicting intent"):
                save_support.reserve_numbered(self.ctx, boot="other-boot")
            late = self.live / "save_states.json.bak"
            late.write_bytes(b"")
            with self.assertRaisesRegex(RuntimeError, r"occupied: save_states\.json\.bak"):
                save_support.reserve_numbered(self.ctx, boot="first-boot")
            self.assertEqual([call.args[1] for call in read.call_args_list],
                             list(save_support.NUMBERED_COMPANIONS) * 3)
        self.assertEqual(self.intents.read_bytes(), first)
        collisions = console_fixtures.terminal_collisions(self.boot_directory)
        self.assertEqual(collisions, {late.name: [hashlib.sha256(b"").hexdigest()]})
        footprint = console_rows.terminal_footprint(self.baseline, self.boot_directory)
        before = console_fixtures.inventory(self.disk)
        with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision"):
            console_fixtures.restore(self.disk, self.baseline, footprint, collisions=collisions)
        self.assertEqual(console_fixtures.inventory(self.disk), before)
        self.assertFalse((self.baseline / "terminal-removed").exists())

    def test_cloud_refuses_a_numbered_companion_created_during_preparation(self):
        self.checkout()
        late = self.live / "save_states.json.tmp"
        with (patch.object(cloud, "reserve"), patch.object(cloud, "index", return_value={}),
              patch.object(cloud, "numbered_target", return_value=("first-boot", 0, None)),
              patch.object(save_support, "observed_file", side_effect=self.observe),
              patch.object(cloud, "chord") as chord,
              self.assertRaisesRegex(RuntimeError, r"occupied: save_states\.json\.tmp")):
            with cloud.numbered_save(self.ctx, {}, None, prepare=lambda: late.write_bytes(b"foreign")):
                self.fail("Unexpected Save")
        chord.assert_not_called()
        self.assertEqual(json.loads(self.intents.read_bytes()), {
            name: {"boot": "first-boot", "row": "first", "was_absent": True}
            for name in save_support.NUMBERED_COMPANIONS
        })
        self.assertEqual(late.read_bytes(), b"foreign")

    def test_cloud_refuses_an_inherited_companion_before_unbind_or_preparation(self):
        companion = self.live / "save_states.json.bak"
        companion.write_bytes(b"inherited")
        self.checkout()
        records = {"original": {"name": "Original"}}
        prepare = Mock()
        with (patch.object(cloud, "reserve"), patch.object(cloud, "index", return_value={"bound_save": "original"}),
              patch.object(cloud, "numbered_target", return_value=("first-boot", 0, None)),
              patch.object(save_support, "observed_file") as read,
              patch.object(cloud, "binding") as bind, patch.object(cloud, "chord") as chord,
              self.assertRaisesRegex(RuntimeError, r"inherited: save_states\.json\.bak")):
            with cloud.numbered_save(self.ctx, records, "original", prepare=prepare):
                self.fail("Unexpected Save")
        read.assert_not_called()
        bind.assert_not_called()
        prepare.assert_not_called()
        chord.assert_not_called()
        self.assertFalse(self.intents.exists())

    def test_numbered_save_rows_refuse_before_changing_their_settings_or_fighter(self):
        for run in (cloud.run, controls.mirroring, controls.damage, controls.auto_load):
            with (self.subTest(run=run.__name__), patch.object(cloud.native, "roles"),
                  patch.object(cloud, "reserve_numbered", side_effect=RuntimeError("inherited temporary")),
                  patch.object(controls, "reserve_numbered", side_effect=RuntimeError("inherited temporary")),
                  patch.object(cloud.native, "taking") as take, patch.object(cloud.native, "restoring") as settings,
                  patch.object(cloud.routes, "reach_training") as selection,
                  self.assertRaisesRegex(RuntimeError, "inherited temporary")):
                run(self.ctx)
            take.assert_not_called()
            settings.assert_not_called()
            selection.assert_not_called()

    def test_aborted_numbered_save_archives_final_companions_and_restores_primary(self):
        original = self.checkout()
        with patch.object(save_support, "observed_file", side_effect=self.observe):
            save_support.reserve_numbered(self.ctx, boot="first-boot")
        output = {"save_states.json.tmp": b"unflushed new numbered table",
                  "save_states.json.bak": b"old numbered table from rename"}
        (self.live / cloud.NUMBERED_PATH).write_bytes(b"partly published")
        for name, data in output.items():
            (self.live / name).write_bytes(data)
        observer = Mock(boot="first-boot")
        console_rows.reconcile_file_intents(self.baseline, self.boot_directory, observer)
        observer.file_digest.assert_not_called()
        self.assertEqual(console_fixtures.inventory(self.disk)["files"].keys() - original["files"].keys(),
                         output.keys())
        footprint = console_rows.terminal_footprint(self.baseline, self.boot_directory)
        self.assertEqual(footprint, output.keys())
        console_fixtures.restore(self.disk, self.baseline, footprint)
        self.assertEqual(console_fixtures.inventory(self.disk), original)
        for name, data in output.items():
            self.assertEqual((self.baseline / "terminal-removed" / name).read_bytes(), data)
        journal = json.loads((self.baseline / "restore.json").read_bytes())
        order = [(entry["operation"], entry["path"]) for entry in journal]
        for name in output:
            self.assertLess(order.index(("archived", name)), order.index(("removing", name)))


class StockSaves(unittest.TestCase):

    def test_both_backends_grade_only_complete_save_effects_by_hook(self):
        import importlib.util
        from unittest.mock import MagicMock
        import runner

        packet = PACKETS / "hw-saves"
        spec = importlib.util.spec_from_file_location("saves_materializer", packet / "materialize.py")
        maker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(maker)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pins = root / "pins.json"
            cpu_spec = importlib.util.spec_from_file_location("cpu_pins", PACKETS / "hw-cpu-vis/materialize.py")
            cpu = importlib.util.module_from_spec(cpu_spec)
            cpu_spec.loader.exec_module(cpu)
            plugins = {f"fixture{i}.nro": "0" * 64 for i in range(19)}
            plugins.update({"libtraining_rooms.nro": cpu.TRAINING, "libssbu_hw_bridge.nro": cpu.BRIDGE})
            pins.write_text(json.dumps({"plugins": plugins}))
            for instance, physical in (("offline", False), ("sw", True)):
                dest = root / instance
                plan = maker.materialize(dest, instance, root, root, pins, physical)
                for row in plan["rows"]:
                    if row["role"] != "test":
                        continue
                    with self.subTest(backend=instance, row=row["id"]):
                        if row["id"] in ("v051-EF-SAV-03", "EF-SAV-06"):
                            self.assertEqual(row["outcome"], "visual")
                            continue
                        engine = runner.Runner(dest / "rows.json", {instance: {"socket": "fake"}},
                                               root / f"out-{instance}-{row['id']}", 10,
                                               client_factory=lambda _: MagicMock())
                        engine.current_row = row
                        step, = row["steps"]
                        with patch("runner.load_step", return_value=MagicMock(side_effect=ValueError("pose differs"))):
                            with self.assertRaisesRegex(ValueError, "pose differs"):
                                engine._step_run(instance, step)
                        self.assertEqual(engine.effects_passed, [])
                        with patch("runner.load_step", return_value=lambda ctx: {"samples": {"P1": 4, "CPU": 8}}):
                            engine._step_run(instance, step)
                        self.assertEqual(engine.passed_status({}), "PASS")
                        self.assertEqual(engine.effects_passed, ["run:" + step["run"]])

    def test_numeric_taps_leave_a_neutral_interval_after_acknowledgement(self):
        times = []
        clock = [0.0]
        ctx = SimpleNamespace(call=lambda *_: times.append(clock[0]))
        ctx.press = lambda button, ms: StepContext.press(ctx, button, ms)
        def menu(ack):
            return SimpleNamespace(block={"boot": "same"}, values={
                "open": "1", "ack": str(ack), "ack.result": "handled"})
        with patch.object(cloud.routes, "BridgePickerIO") as io, \
             patch("runner.time.sleep", side_effect=lambda sec: clock.__setitem__(0, clock[0] + sec)):
            io.return_value.read.side_effect = [menu(2), menu(3)]
            after = cloud.press(ctx, menu(1), "up")
            cloud.press(ctx, after, "up")
        self.assertGreater(times[1] - times[0], .088)

    def test_numbered_chord_holds_zl_until_the_entire_tap_is_done(self):
        for direction in ("down", "up"):
            with self.subTest(direction=direction):
                clock = [0.0]
                events = []
                def call(method, params):
                    self.assertEqual(method, "input.button")
                    events.append((clock[0], params))
                ctx = SimpleNamespace(call=call)
                ctx.press = lambda button, ms: StepContext.press(ctx, button, ms)
                with patch("runner.time.sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)):
                    cloud.chord(ctx, direction)
                armed, tap, released = events
                self.assertEqual((armed[1]["button"], armed[1]["state"]), ("zl", "press"))
                self.assertEqual((tap[1]["button"], tap[1]["state"], tap[1]["duration_ms"]),
                                 (direction, "tap", 120))
                self.assertEqual((released[1]["button"], released[1]["state"]), ("zl", "release"))
                self.assertGreaterEqual(tap[0], armed[0])
                self.assertGreaterEqual(released[0] - tap[0], 0.120)
                self.assertLess(released[0] - armed[0], armed[1]["lease_ms"] / 1000)


    def test_unchanged_absence_intent_can_be_replayed_only_by_its_own_row(self):
        with TemporaryDirectory() as base:
            root = Path(base)
            file = "saves/save-1.json"
            own = root / "parity-file-intents.json"
            (root / "parity-session.json").write_text('{"file_inventory":{}}')
            own.write_text(json.dumps({file: {"row": "original", "was_absent": True}}))
            ctx = SimpleNamespace(row_dir=root / "out/original", runner=SimpleNamespace(out=root / "out"))
            with patch.object(save_support, "observed_file", return_value=None) as live:
                save_support.reserve(ctx, file)
                live.assert_called_once_with(ctx, file, allow_absent=True)
                ctx.row_dir = root / "out/different"
                with self.assertRaisesRegex(RuntimeError, "already occupied"):
                    save_support.reserve(ctx, file)
            ctx.row_dir = root / "out/original"
            raw = b"newly present"
            with (patch.object(save_support, "observed_file", return_value=raw),
                  patch.object(save_support.console_fixtures, "protect_collision", create=True) as protect):
                with self.assertRaisesRegex(RuntimeError, "already occupied"):
                    save_support.reserve(ctx, file)
            protect.assert_called_once_with(root, file, hashlib.sha256(raw).hexdigest())
            self.assertFalse((root / "parity-owned-files.json").exists())

    def test_physical_reservations_follow_the_active_custody_boot(self):
        with TemporaryDirectory() as base:
            root = Path(base)
            baseline = root / "baseline"
            directory = root / "rig/boot-2"
            baseline.mkdir()
            directory.mkdir(parents=True)
            original = "saves/operator.json"
            disposable = "saves/save-1.json"
            inventory = {original: "original-digest"}
            (baseline / "baseline.json").write_text(json.dumps(
                {"files": {original: {"sha256": inventory[original], "bytes": 64}}, "directories": {"": ["saves"], "saves": ["operator.json"]}}))
            (directory / "parity-session.json").write_text(json.dumps({"file_inventory": inventory}))
            checks = console_rows.RowChecks(baseline, directory, Mock())
            out = root / "packets/hw-saves/out"
            ctx = SimpleNamespace(runner=SimpleNamespace(out=out, session_checks=checks),
                                  row_dir=out / "EF-SAV-01")
            with patch.object(save_support, "observed_file", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "already occupied"):
                    save_support.reserve(ctx, original)
                save_support.reserve(ctx, disposable)
            self.assertEqual(console_rows.terminal_footprint(baseline, root / "rig", directory), {disposable})
            self.assertFalse((directory / "parity-owned-files.json").exists())
            raw = b'{"name":"Save 1"}'
            with patch.object(save_support, "observed_file", return_value=raw):
                digest = save_support.claim(ctx, disposable, raw)
            self.assertEqual(console_rows.native_owned(directory), {disposable: digest})
            self.assertFalse((out.parent / "parity-file-intents.json").exists())

    def test_disposable_save_refuses_an_existing_binding_at_dispatch(self):
        ctx = Mock()
        with (patch.object(controls.cloud, "saves", return_value={}),
              patch.object(controls.cloud, "index", side_effect=[{}, {"bound_save": "operator"}]),
              patch.object(cloud, "reserve"), patch.object(controls.cloud, "chord") as chord,
              patch.object(controls.cloud, "binding") as binding):
            with self.assertRaisesRegex(ValueError, "still bound"), controls.disposable(ctx, {}):
                self.fail("numbered Save accepted a live binding")
        chord.assert_not_called()
        binding.assert_not_called()

    def test_unread_scratch_restores_original_or_empty_binding_after_save(self):
        for entry in ("controls", "named", "cloud"):
            for initially_bound in ((False,) if entry == "named" else (False, True)):
                for failure in ("read", "claim", "parse"):
                    with self.subTest(entry=entry, initially_bound=initially_bound, failure=failure):
                        self.unfinished_save(entry, failure, initially_bound=initially_bound)

    def test_ack_lost_numbered_save_waits_for_native_publication_then_restores_binding(self):
        for entry, initially_bound in (("controls", False), ("controls", True), ("named", False), ("cloud", True)):
            with self.subTest(entry=entry, initially_bound=initially_bound):
                self.unfinished_save(entry, "delayed", initially_bound=initially_bound)

    def test_unsettled_numbered_save_marks_terminal_recovery_at_deadline(self):
        for initially_bound in (False, True):
            with self.subTest(initially_bound=initially_bound):
                self.unfinished_save("controls", "unsettled", initially_bound=initially_bound)

    def test_failed_zl_before_down_never_waits_for_a_save(self):
        for initially_bound in (False, True):
            with self.subTest(initially_bound=initially_bound):
                self.unfinished_save("controls", "before-down", initially_bound=initially_bound)

    def test_numbered_binding_observation_shares_deadline_with_same_boot_file_read(self):
        clock = [0.]
        io = Mock()
        log = Path("/unused/bridge.log")

        def read_boot(provider, cap):
            self.assertEqual((provider, cap), ("ssbu.ui", 6))
            clock[0] = 5.5
            return SimpleNamespace(block={"boot": boot})

        io.read.side_effect = read_boot
        with (patch.object(save_support.time, "monotonic", side_effect=lambda: clock[0]),
              patch.object(save_support.routes, "instance_path", return_value=log),
              patch.object(save_support.routes, "BridgePickerIO", return_value=io),
              patch.object(save_support, "Observations") as observations):
            observations.return_value.file_digest.return_value = None
            boot = "same"
            self.assertEqual(cloud.index(Mock(), expected_boot="same", until=8.), {})
            observations.assert_called_once_with(log.parent, "same", cap=2.5)
            observations.return_value.file_digest.assert_called_once_with("recording-index.json", allow_absent=True)
            observations.reset_mock()
            boot = "another"
            clock[0] = 0.
            with self.assertRaisesRegex(RuntimeError, "Training boot changed"):
                cloud.index(Mock(), expected_boot="same", until=8.)
            observations.assert_not_called()
        self.assertEqual(io.cursor.close.call_count, 2)

    def test_failed_notice_callback_after_down_waits_before_binding_cleanup(self):
        self.unfinished_save("notice", "notice-failed", initially_bound=False)

    def test_foreign_native_binding_is_never_toggled_after_the_save_chord(self):
        for entry in ("controls", "named", "cloud"):
            with self.subTest(entry=entry):
                self.unfinished_save(entry, "foreign", initially_bound=False)

    def test_native_save_order_deduplicates_hot_and_sorts_cold_by_visible_case(self):
        records = {key: {"name": name} for key, name in (
            ("top", "Zebra"), ("b", "apple"), ("a", "apple"), ("upper", "Apple"), ("middle", "Lime"))}
        self.assertEqual(cloud.order(records, ["missing", "top", "top"]),
                         ["top", "upper", "middle", "a", "b"])

    def test_duplicate_original_title_refuses_before_unbinding_or_saving(self):
        records = {"old": {"name": "My Save"}, "other": {"name": "my  save"}}
        with (patch.object(cloud, "reserve"), patch.object(cloud, "index", return_value={"bound_save":"old"}),
              patch.object(cloud, "numbered_target", return_value=("test", 0, None)),
              patch.object(cloud, "binding") as bind, patch.object(cloud, "chord") as chord):
            with self.assertRaisesRegex(ValueError, "identify the original Save"), cloud.numbered_save(Mock(), records, "old"):
                self.fail("Ambiguous original acquired a scratch Save")
        bind.assert_not_called()
        chord.assert_not_called()

    def test_reserved_save_refuses_occupied_parent_or_transaction_sidecar_before_pad(self):
        for extension in ("", ".bak", ".tmp"):
            for known in (False, True):
                with self.subTest(extension=extension, known=known), TemporaryDirectory() as base:
                    root = Path(base)
                    occupied = "saves/save-1.json" + extension
                    session = {"file_inventory": {occupied: "original-digest"} if known else {}}
                    (root / "parity-session.json").write_text(json.dumps(session))
                    ctx = SimpleNamespace(row_dir=root / "out/save-row", runner=SimpleNamespace(out=root / "out"))
                    with (patch.object(save_support, "observed_file", side_effect=lambda _, path, **kw:
                                       b"" if not known and path == occupied else None),
                          patch.object(save_support.console_fixtures, "protect_collision", create=True) as protect,
                          patch.object(cloud, "index") as index, patch.object(cloud, "chord") as chord):
                        with self.assertRaisesRegex(RuntimeError, "already occupied"), cloud.numbered_save(ctx, {}, None):
                            self.fail("Occupied slot acquired a scratch Save")
                    index.assert_not_called()
                    chord.assert_not_called()
                    self.assertFalse((root / "parity-file-intents.json").exists())
                    if known:
                        protect.assert_not_called()
                    else:
                        protect.assert_called_once_with(root, occupied, hashlib.sha256(b"").hexdigest())

    def test_reserved_save_checks_again_after_native_preparation(self):
        with TemporaryDirectory() as base:
            root = Path(base)
            (root / "parity-session.json").write_text('{"file_inventory": {}}')
            ctx = SimpleNamespace(row_dir=root / "out/save-row", runner=SimpleNamespace(out=root / "out"))
            target = "saves/save-1.json"
            expected = (target, target + ".tmp", target + ".bak")
            live = {}

            tmp, bak = expected[1:]
            new_tmp, new_bak = b"new foreign temporary", b"new foreign backup"

            def prepare():
                self.assertEqual(set(save_support.ledger(ctx, "parity-file-intents.json")),
                                 set(expected + save_support.NUMBERED_COMPANIONS))
                live.update({tmp: new_tmp, bak: new_bak})

            def read(_, path, **kw):
                if path == bak and live:
                    protect.assert_called_once_with(root, tmp, hashlib.sha256(new_tmp).hexdigest())
                    del live[tmp]
                return live.get(path)

            with (patch.object(save_support, "observed_file", side_effect=read) as observed,
                  patch.object(save_support.console_fixtures, "protect_collision", create=True) as protect,
                  patch.object(cloud, "index", return_value={"bound_save": None}),
                  patch.object(cloud, "numbered_target", return_value=("same", 0, None)),
                  patch.object(cloud, "chord") as chord, patch.object(cloud, "claim") as claim):
                with self.assertRaisesRegex(RuntimeError, r"already occupied: .*\.tmp, .*\.bak"):
                    with cloud.numbered_save(ctx, {}, None, prepare=prepare):
                        self.fail("Newly occupied Save transaction paths reached dispatch")
            self.assertEqual([call.args[1] for call in observed.call_args_list],
                             list(expected + save_support.NUMBERED_COMPANIONS + expected))
            self.assertEqual([call.args for call in protect.call_args_list], [
                (root, tmp, hashlib.sha256(new_tmp).hexdigest()),
                (root, bak, hashlib.sha256(new_bak).hexdigest()),
            ])
            chord.assert_not_called()
            claim.assert_not_called()

    def test_reserved_save_checks_closed_directory_and_other_recording_intents_case_insensitively(self):
        for source in ("directory", "recording", "alias"):
            with self.subTest(source=source), TemporaryDirectory() as base:
                root = Path(base)
                original = {}
                (root / "parity-session.json").write_text(json.dumps({"file_inventory": original}))
                dirs = {"": []}
                name = "saves/save-1.json"
                if source == "directory":
                    dirs[name.upper() + ".TMP"] = []
                elif source == "recording":
                    (root / "recording-footprint.json").write_text(json.dumps(
                        {"files": {name.upper() + ".BAK": {"state": "reserved", "row": "peer"}}}))
                else:
                    (root / "parity-file-intents.json").write_text(json.dumps(
                        {name.upper(): {"was_absent": True, "row": "own"}}))
                (root / "baseline.json").write_text(json.dumps({"files": {}, "directories": dirs}))
                checks = SimpleNamespace(baseline=root, directory=root)
                ctx = SimpleNamespace(row_dir=root / "out/own", runner=SimpleNamespace(session_checks=checks))
                with patch.object(save_support, "observed_file", return_value=None):
                    with self.assertRaisesRegex(RuntimeError, "already occupied"):
                        save_support.reserve(ctx, name, transaction_files=True)
                self.assertNotIn(name, save_support.ledger(ctx, "parity-file-intents.json"))

    @staticmethod
    def legacy_settings(slot):
        return {"save_state_slot": [int(i == slot) for i in range(5)],
                "save_state_save": [int(i in (6, 9)) for i in range(16)],
                "save_state_load": [int(i in (6, 8)) for i in range(16)]}

    def test_numbered_save_refuses_an_inherited_occupied_slot_for_either_role(self):
        for role in cloud.NUMBERED_ROLES:
            with self.subTest(role=role):
                slot = 2
                table = {seat: [{"fighter_kind": -1} for _ in range(5)] for seat in cloud.NUMBERED_ROLES}
                table[role][slot] = {"fighter_kind": 8}
                raw = json.dumps(table).encode()
                admitted = {cloud.NUMBERED_PATH: hashlib.sha256(raw).hexdigest()}
                with (patch.object(cloud, "index", return_value={}), patch.object(cloud, "reserve"),
                      patch.object(cloud, "chord") as chord,
                      patch.object(cloud.native, "menu", return_value=SimpleNamespace(block={"boot": "boot"})),
                      patch.object(cloud.native, "settings", return_value=self.legacy_settings(slot)),
                      patch.object(cloud, "observed_file", return_value=raw),
                      patch.object(cloud, "ledger", side_effect=lambda _, name:
                                   {"file_inventory": admitted} if name == "parity-session.json" else {})):
                    with self.assertRaisesRegex(RuntimeError, f"slot 3 is occupied for {role}"):
                        with cloud.numbered_save(Mock(), {}, None):
                            self.fail("An inherited slot was overwritten")
                chord.assert_not_called()

    def test_numbered_target_protects_unadmitted_root_bytes(self):
        for original in (None, b"original"):
            with self.subTest(original=original), TemporaryDirectory() as base:
                root = Path(base)
                boot = root / "boot"
                boot.mkdir()
                path = cloud.NUMBERED_PATH
                inventory = {path: hashlib.sha256(original).hexdigest()} if original is not None else {}
                (boot / "parity-session.json").write_text(json.dumps({"file_inventory": inventory}))
                ctx = SimpleNamespace(runner=SimpleNamespace(out=root / "suite/out", boot_directory=boot))
                raw = b""
                with (patch.object(cloud.native, "menu", return_value=SimpleNamespace(block={"boot": "first"})),
                      patch.object(cloud.native, "settings", return_value=self.legacy_settings(0)),
                      patch.object(cloud, "observed_file", return_value=raw),
                      patch.object(cloud.console_fixtures, "protect_collision", create=True) as protect):
                    with self.assertRaisesRegex(RuntimeError, "changed outside this boot"):
                        cloud.numbered_target(ctx)
                protect.assert_called_once_with(boot, path, hashlib.sha256(raw).hexdigest())
                self.assertFalse((boot / cloud.NUMBERED_RECEIPT).exists())

    def test_numbered_save_reuses_only_current_same_boot_captures(self):
        with TemporaryDirectory() as base:
            root = Path(base)
            (root / "parity-session.json").write_text('{"file_inventory":{}}')
            ctx = Mock(instance={}, row_dir=root / "out/save-row", runner=SimpleNamespace(out=root / "out"))
            table = {role: [{"fighter_kind": -1} for _ in range(5)] for role in cloud.NUMBERED_ROLES}
            named = {}
            records = {}
            active = {"bound_save": None}
            boot = "boot-1"
            present = False
            created = 0
            slot = 2

            def raw_table():
                return json.dumps(table).encode()

            def observed(_, path, **_options):
                if path == cloud.NUMBERED_PATH:
                    return raw_table() if present else None
                return named.get(path)

            def send(_, direction, *, before_direction):
                nonlocal created, present
                self.assertEqual(direction, "down")
                before_direction()
                created += 1
                present = True
                key = f"save-{created}"
                named_roles = {role: {"fighter_kind": kind, "x": created}
                               for role, kind in (("player", 8), ("cpu", 2))}
                named[f"saves/{key}.json"] = json.dumps({"name": f"Save {created}", **named_roles}).encode()
                for role, record in named_roles.items():
                    table[role][slot] = record
                active["bound_save"] = key

            def unbind(_, _records, key, enable, **_options):
                self.assertFalse(enable)
                self.assertEqual(active["bound_save"], key)
                active["bound_save"] = None

            with (patch.object(cloud, "index", side_effect=lambda _, **_options: dict(active)),
                  patch.object(cloud, "reserve"), patch.object(cloud, "binding", side_effect=unbind),
                  patch.object(cloud, "observed_file", side_effect=observed),
                  patch.object(save_support, "observed_file", side_effect=observed),
                  patch.object(cloud.console_fixtures, "protect_collision", create=True) as protect,
                  patch.object(cloud, "claim", side_effect=lambda _ctx, _path, raw: hashlib.sha256(raw).hexdigest()),
                  patch.object(cloud.native, "menu", side_effect=lambda _: SimpleNamespace(block={"boot": boot})),
                  patch.object(cloud.native, "settings", return_value=self.legacy_settings(slot)),
                  patch.object(cloud, "chord", side_effect=send) as chord):
                for i in (1, 2):
                    with cloud.numbered_save(ctx, records, None) as (name, digest):
                        self.assertEqual(name, f"save-{i}")
                        self.assertEqual(digest, hashlib.sha256(named[f"saves/{name}.json"]).hexdigest())
                    self.assertIsNone(active["bound_save"])
                    self.assertEqual(cloud.ledger(ctx, cloud.NUMBERED_RECEIPT),
                                     {"boot": boot, "slot": slot, "sha256": hashlib.sha256(raw_table()).hexdigest()})
                original = table["cpu"][slot]
                table["cpu"][slot] = {**original, "x": 99}
                changed_digest = hashlib.sha256(raw_table()).hexdigest()

                with self.assertRaisesRegex(RuntimeError, "changed outside this boot"):
                    with cloud.numbered_save(ctx, records, None):
                        self.fail("A changed numbered slot was overwritten")
                table["cpu"][slot] = original
                present = False
                with self.assertRaisesRegex(RuntimeError, "changed outside this boot"):
                    with cloud.numbered_save(ctx, records, None):
                        self.fail("A missing post-capture slot table was accepted as the empty baseline")
                present = True
                boot = "boot-2"
                with self.assertRaisesRegex(RuntimeError, "changed outside this boot"):
                    with cloud.numbered_save(ctx, records, None):
                        self.fail("A prior boot's occupied slot was overwritten")
                self.assertEqual(chord.call_count, 2)
                self.assertEqual(set(records), {"save-1", "save-2"})
                protect.assert_called_once_with(root, cloud.NUMBERED_PATH, changed_digest)

    def test_mismatching_native_breadcrumb_never_rebinds_an_off_file(self):
        self.unfinished_save("controls", "wrong-title", initially_bound=True)

    def unfinished_save(self, entry, failure, *, initially_bound):
        row_dir = Path(self.enterContext(TemporaryDirectory()))
        ctx = Mock(row_dir=row_dir)
        prior = "operator" if initially_bound else None
        names = {"operator": "Operator", "kiwi": "Kiwi", "zebra": "Zebra", "apple": "apple", "crab": "Crab",
                 "date": "date", "acorn": "acorn", "mango": "Mango"}
        records = {identifier: {"name": title} for identifier, title in names.items()}
        live = {"bound_save": prior, "hot": {"save": ["zebra", "date", "crab", "kiwi", "apple"]}}
        scratch = "save-1"
        layer = "closed"
        cursor = ack = 0
        selected = None
        actions = []
        clock = [0.]
        wait_reads = []

        def ids():
            hot = live["hot"]["save"]
            titles = {**names, scratch: "Save 1", "foreign": "Foreign"}
            tail = set(names) - set(hot)
            return hot + sorted(tail, key=titles.__getitem__)

        def state(_):
            value = {"ack": str(ack), "open": str(int(layer != "closed"))}
            if layer == "page":
                value.update({"list": "recording/page/8/0", "list.count": str(len(ids())),
                              "list.index": str(cursor)})
            if layer == "file":
                value.update({"list": "recording/file", "list.index": "0", "list.count": "5",
                              "list.value": "On" if live["bound_save"] == selected else "Off"})
            return SimpleNamespace(values=value, block={"boot": "boot-1"})

        def open_menu(_, page):
            nonlocal layer, cursor
            self.assertEqual((page, layer), ("recording", "closed"))
            layer, cursor = "page", 0

        def close_menu(_):
            nonlocal layer
            self.assertEqual(layer, "file")
            layer = "closed"

        def tap(_, before, button):
            nonlocal layer, cursor, selected, ack
            self.assertEqual(before.values, state(ctx).values)
            ack += 1
            if button == "tap-a1":
                selected = ids()[cursor]
                layer = "file"
            elif button == "main-menu-down":
                cursor += 1
            elif button == "main-menu-left":
                self.assertEqual((layer, selected), ("file", live["bound_save"]))
                actions.append(("unbind", selected))
                live["bound_save"] = None
            elif button == "main-menu-right":
                self.assertEqual((layer, selected, live["bound_save"]), ("file", prior, None))
                actions.append(("bind", selected))
                live["bound_save"] = selected
            else:
                self.fail(f"Unexpected native input {button}")
            return state(ctx)

        def publish(key):
            live["bound_save"] = key
            live["hot"]["save"] = [key, *live["hot"]["save"][:4]]

        def modifier(method, params):
            self.assertEqual((method, params["button"]), ("input.button", "zl"))
            if failure == "before-down" and params["state"] == "press":
                raise RuntimeError("ZL refused before Down")

        def send(direction, duration):
            self.assertEqual((direction, duration), ("down", 120))
            self.assertEqual(actions[0], ("reserve", f"saves/{scratch}.json"))
            self.assertIsNone(live["bound_save"])
            actions.append(("save", scratch))
            if failure in ("delayed", "unsettled"):
                raise RuntimeError("lost Down reply")
            if failure != "notice-failed":
                publish("foreign" if failure == "foreign" else scratch)

        delayed_published = False

        def read_index(_, *, expected_boot=None, until=None):
            nonlocal delayed_published
            if until is not None:
                self.assertEqual((expected_boot, until), ("boot-1", 8.))
                wait_reads.append(clock[0])
            if (not delayed_published and failure in ("delayed", "notice-failed") and clock[0] >= .16
                    and actions[-1] == ("save", scratch)):
                publish(scratch)
                delayed_published = True
            return copy.deepcopy(live)

        ctx.call.side_effect = modifier
        ctx.press.side_effect = send

        def read(_, path):
            self.assertEqual(path, f"saves/{scratch}.json")
            if failure in ("read", "wrong-title"):
                raise RuntimeError("lost file reply")
            return b"partial" if failure == "parse" else b'{"name":"Save 1"}'

        def claim(_, path, raw):
            if failure == "claim":
                raise RuntimeError("lost claim reply")
            return "digest"

        def crumb(_, menu, label):
            if label == "original-save-before-rebind" and failure == "wrong-title":
                return ["Wrong Save"]
            self.assertEqual(selected, prior)
            self.assertEqual(menu.values["list.value"], "On" if label == "original-bound-save-title" else "Off")
            return [names[selected]]

        def reserve(_, path, *, transaction_files):
            self.assertTrue(transaction_files)
            actions.append(("reserve", path))

        with ExitStack() as stack:
            for obj, key, options in (
                (cloud, "saves", {"return_value": records}),
                (named_setup, "saves", {"return_value": records}),
                (cloud, "index", {"side_effect": read_index}),
                (cloud, "reserve", {"side_effect": reserve}),
                (cloud, "reserve_numbered", {}),
                (cloud, "numbered_target", {"return_value": ("boot-1", 0, None)}),
                (cloud.time, "monotonic", {"side_effect": lambda: clock[0]}),
                (cloud.time, "sleep", {"side_effect": lambda delay: clock.__setitem__(0, clock[0] + delay)}),
                (cloud, "save_crumb", {"side_effect": crumb}),
                (cloud, "observed_file", {"side_effect": read}),
                (cloud, "claim", {"side_effect": claim}),
                (cloud.native, "menu", {"side_effect": state}),
                (cloud.native, "tap_menu", {"side_effect": tap}),
                (cloud.routes, "tr_open", {"side_effect": open_menu}),
                (cloud.routes, "tr_close", {"side_effect": close_menu}),
            ):
                stack.enter_context(patch.object(obj, key, **options))
            if entry == "cloud":
                for key in ("roles", "state", "set_option"):
                    stack.enter_context(patch.object(cloud.native, key))
                stack.enter_context(patch.object(cloud.native, "settings", return_value={
                    "player_character": [], "save_state_enable": [1, 0], "save_state_mirroring": [1, 0, 0],
                }))
                stack.enter_context(patch.object(cloud.native, "taking", return_value=nullcontext(({}, Mock()))))
                stack.enter_context(patch.object(cloud, "cloud_value"))
                stack.enter_context(patch.object(cloud.routes, "reach_training"))
                stack.enter_context(patch.object(cloud.routes, "_roster_value"))

            message = {"read": "lost file reply", "claim": "lost claim reply", "parse": "Expecting value",
                       "foreign": "did not bind the reserved name", "wrong-title": "lost file reply",
                       "delayed": "lost Down reply", "unsettled": "lost Down reply",
                       "before-down": "ZL refused before Down", "notice-failed": "lost Save notice"}[failure]
            with self.assertRaisesRegex((ValueError, RuntimeError), message) as error:
                if entry == "cloud":
                    cloud.run(ctx)
                else:
                    if entry == "controls":
                        control = controls.disposable(ctx, {})
                    elif entry == "named":
                        control = named_setup.binding_control(ctx, None, {}, Mock())
                    else:
                        control = cloud.numbered_save(
                            ctx, records, prior, after_chord=Mock(side_effect=RuntimeError(message)))
                    with control:
                        self.fail("An unfinished Save reached the row body")
            cleanup_failure = {"foreign": "another Save owns", "wrong-title": "identify the original Save",
                               "unsettled": "within eight seconds"}.get(failure)
            recovery = row_dir / "numbered-save-terminal-recovery.json"
            if cleanup_failure is not None:
                self.assertIn(cleanup_failure, error.exception.__notes__[0])
                receipt = json.loads(recovery.read_bytes())
                self.assertEqual((receipt["status"], receipt["boot"], receipt["path"], receipt["original_binding"]),
                                 ("required", "boot-1", f"saves/{scratch}.json", prior))
                self.assertIn(cleanup_failure, receipt["reason"])
            else:
                self.assertFalse(recovery.exists())

        reservation = ("reserve", f"saves/{scratch}.json")
        expected = [reservation]
        if prior is not None:
            expected.extend((("unbind", prior), reservation))
        if failure == "before-down":
            ctx.press.assert_not_called()
            self.assertEqual(wait_reads, [])
        else:
            ctx.press.assert_called_once_with("down", 120)
            expected.append(("save", scratch))
            if failure not in ("foreign", "unsettled"):
                expected.append(("unbind", scratch))
        if prior is not None and failure not in ("foreign", "unsettled", "wrong-title"):
            expected.append(("bind", prior))
        if failure in ("delayed", "notice-failed"):
            self.assertEqual(wait_reads, [0., .08, .16])
        elif failure == "unsettled":
            self.assertEqual(clock[0], 8.)
            self.assertTrue(wait_reads and wait_reads[0] == 0. and wait_reads[-1] < 8.)
        self.assertEqual(actions, expected)
        self.assertEqual(live["bound_save"],
                         {"foreign": "foreign", "unsettled": None, "wrong-title": None}.get(failure, prior))
        self.assertNotIn(scratch, records)

    def test_load_damage_ignores_matching_positions_from_before_the_load(self):
        player = {"kind": 8, "x": 10., "y": 0., "lr": 1., "situation": 0, "dmg": 0.}
        cpu = dict(player, kind=2, x=20., dmg=80.)
        pair = [player, cpu]
        expected = [{"fighter_kind": actor["kind"], "situation_kind": 0,
                     "x": actor["x"], "y": actor["y"], "lr": actor["lr"]} for actor in pair]
        with TemporaryDirectory() as base:
            log = Path(base) / "bridge.log"
            log.write_text("[TrainingRooms] save_state loaded ledge=none frame=100\n")

            def chord(ctx, direction):
                self.assertEqual(direction, "up")
                with log.open("a") as file:
                    file.write("[TrainingRooms] save_state loaded ledge=none frame=130\n")

            stale = [dict(actor, frame=130) for actor in pair]
            fresh = [dict(player, frame=131), dict(cpu, frame=131, dmg=83.)]
            with (patch.object(controls.routes, "instance_path", return_value=log),
                  patch.object(controls.cloud, "chord", side_effect=chord),
                  patch.object(controls.native, "roles", side_effect=[stale, fresh]) as read):
                proof = controls.load_pair(Mock(), expected)
            self.assertEqual(proof["loaded_frame"], 130)
            self.assertEqual(proof["bodies"][1]["dmg"], 83.)
            self.assertEqual(read.call_count, 2)

    def test_first_free_number_and_stem_collision(self):
        data = {"save-2":{"name":"Renamed"}, "saved":{"name":"Save 1"}, "save-2-2":{"name":"Other"}}
        self.assertEqual(cloud.next_save(data), "save-2-3")
        self.assertEqual(cloud.order(data, ["unknown","saved","saved"]), ["saved","save-2-2","save-2"])

    def test_cloud_natural_reads_absent_and_short_role_arrays(self):
        self.assertEqual(cloud.cloud_code({}), 0)
        self.assertEqual(cloud.cloud_code({"player_buffs":[2]}), 0)
        self.assertEqual(cloud.cloud_code({"player_buffs":[0]*6+[101]}), 101)

    def test_native_limit_steps_from_and_back_to_natural(self):
        get_menu = lambda value: {"menu":{"player_buffs":[0]*6 + [value]+[0]*64,"unrelated":[2]}}
        for old,new in ((0,1),(1,101),(101,0)):
            with self.subTest(old=old,new=new):
                menu = SimpleNamespace(values={"editor.sel":"1"})
                with patch.object(cloud,"observed_file",side_effect=[json.dumps(get_menu(v)).encode() for v in (old,new)]), \
                     patch.object(cloud.routes,"tr_goto"), patch.object(cloud.routes,"tr_close"), \
                     patch.object(cloud.routes,"fighter_entry",return_value={"tile":1}), \
                     patch.object(cloud.native,"menu",return_value=menu), \
                     patch.object(cloud.native,"tap_menu",return_value=menu), patch.object(cloud,"press",return_value=menu) as press:
                    cloud.cloud_value(None,new)
                self.assertEqual([call.args[2] for call in press.call_args_list],
                                 ["up" if new>old else "down"]*abs(new-old))

    def test_original_mirror_coordinates_and_half_percent_native_range(self):
        body = {"x":32,"y":24.129,"lr":-1}
        saved = {"player":body,"cpu":dict(body,x=-40,lr=1)}
        before = copy.deepcopy(saved)
        self.assertEqual([p["x"] for p in controls.expected_pair(saved,True)],[-32,40])
        self.assertEqual([p["lr"] for p in controls.expected_pair(saved,True)],[1,-1])
        self.assertEqual(controls.units([80,86,1,0]), [161,172])
        self.assertEqual(controls.units([80,86]), [160,172])
        self.assertEqual(saved,before)

    def test_cpu_damage_range_backs_out_of_both_numeric_handles_before_closing(self):
        key = "save_damage_limits_cpu"
        state = [0, 150]
        events = []
        screen = ["page"]
        side = [0]

        def values():
            return SimpleNamespace(values={"open": "1", "page": "saves", "row_id": key, "action": key,
                                           "depth": "0" if screen[0] == "page" else "1"})

        def go(ctx, *, page, path):
            self.assertEqual((page, path, screen[0]), ("saves", [key], "page"))
            side[0] = 0

        def tap(ctx, menu, button):
            events.append(button)
            if button == "tap-a1":
                screen[0] = {"page": "hover", "hover": "editing"}[screen[0]]
            elif button == "main-menu-down":
                self.assertEqual(screen[0], "hover")
                side[0] = 1
            elif button == "tap-b1":
                self.assertEqual(screen[0], "editing")
                screen[0] = "hover"
            return values()

        def adjust(ctx, menu, direction):
            self.assertEqual(screen[0], "editing")
            events.append(direction)
            state[side[0]] += 1 if direction == "up" else -1
            return values()

        def close(ctx):
            self.assertEqual(screen[0], "hover", "Back on the numeric editor keeps depth at one")
            events.append("close")
            screen[0] = "page"

        with patch.object(controls.native, "settings", side_effect=lambda ctx: {
                key: [state[0] // 2, state[1] // 2, state[0] % 2, state[1] % 2]}), \
             patch.object(controls.native, "menu", side_effect=lambda ctx: values()), \
             patch.object(controls.native, "tap_menu", side_effect=tap), \
             patch.object(controls.cloud, "press", side_effect=adjust), \
             patch.object(controls.routes, "tr_goto", side_effect=go), \
             patch.object(controls.routes, "tr_close", side_effect=close):
            controls.set_range(None, [1, 149])

        self.assertEqual(state, [1, 149])
        self.assertEqual(events, ["tap-a1", "tap-a1", "up", "tap-b1", "close",
                                  "tap-a1", "main-menu-down", "tap-a1", "down", "tap-b1", "close"])

    def test_cpu_damage_range_refuses_generic_back_when_the_slider_was_already_popped(self):
        key = "save_damage_limits_cpu"
        def view(depth):
            return SimpleNamespace(values={"open": "1", "page": "saves", "row_id": key, "depth": str(depth)})

        with patch.object(controls.native, "settings", return_value={key: [0, 150]}), \
             patch.object(controls.native, "menu", return_value=view(0)), \
             patch.object(controls.native, "tap_menu", side_effect=[view(1), view(1), view(0)]), \
             patch.object(controls.cloud, "press", return_value=view(1)), \
             patch.object(controls.routes, "tr_goto"), \
             patch.object(controls.routes, "tr_close") as close:
            with self.assertRaisesRegex(ValueError, "did not return to slider hover"):
                controls.set_range(None, [1, 300])
        close.assert_not_called()

    def test_ko_requires_native_respawn_and_separates_binding_control(self):
        p = {"kind":8,"x":31.46796,"y":24.129,"lr":1,"situation":0,"status":0}
        cpu = dict(p,kind=2,x=40,lr=-1)
        saved = {role: {"fighter_kind":a["kind"],"situation_kind":0,"lr":a["lr"],
                        "x":a["x"],"y":a["y"]} for role,a in (("player",p),("cpu",cpu))}
        trace = [(dict(p,x=-168.39375,y=-145.30588,status=181),cpu),(dict(p,x=0,y=170,status=182),cpu)]
        fall = dict(p, x=-158.00078, y=-126.70585, frame=60351, situation=2, status=14)
        recovered = dict(p, frame=60378)
        dead = dict(fall, y=-145.30588, frame=60364, situation=0, status=181)
        bound_trace = [(fall,cpu),(dead,cpu),(recovered,cpu)]
        proof = controls.ko_effect(bound_trace, saved, True, [60369])
        self.assertEqual((proof["fall"], proof["dead"], proof["settled"]), (fall, dead, recovered))
        with self.assertRaisesRegex(ValueError, "no native DEAD"):
            controls.ko_effect([(fall, cpu), (recovered, cpu)], saved, True, [60369])
        with self.assertRaisesRegex(ValueError, "no airborne fall"):
            controls.ko_effect([(dead, cpu), (recovered, cpu)], saved, True, [60369])
        for loads in ([], [60350], [60379], [60369,60370]):
            with self.subTest(loads=loads), self.assertRaises(ValueError):
                controls.ko_effect(bound_trace,saved,True,loads)
        self.assertEqual(controls.ko_effect(trace+[(dict(p,x=0,y=47.199),cpu)],saved,False)["settled"]["x"],0)
        with self.assertRaises(ValueError):
            controls.ko_effect(trace+[(p,cpu)],saved,False)
        with self.assertRaises(ValueError):
            controls.ko_effect([(p,cpu)],saved,True)

    def test_auto_load_requires_dead_strictly_before_the_selected_load(self):
        player = {"kind": 8, "x": 31., "y": 24., "lr": 1., "situation": 0, "status": 0, "frame": 125}
        cpu = dict(player, kind=2, x=40., lr=-1.)
        saved = {role: {"fighter_kind": actor["kind"], "situation_kind": 0, "lr": actor["lr"],
                        "x": actor["x"], "y": actor["y"]} for role, actor in (("player", player), ("cpu", cpu))}
        airborne = dict(player, y=-10., situation=2, status=14, frame=90)
        for dead_frame in (100, 110):
            with self.subTest(dead_frame=dead_frame), self.assertRaisesRegex(ValueError, "DEAD.*before Load"):
                trace = [(airborne, cpu), (dict(airborne, status=181, frame=dead_frame), cpu), (player, cpu)]
                controls.ko_effect(trace, saved, True, [100])
        trace = [(airborne, cpu), (dict(airborne, status=181, frame=95), cpu), (player, cpu)]
        self.assertEqual(controls.ko_effect(trace, saved, True, [100])["dead"]["frame"], 95)
