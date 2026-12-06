from contextlib import ExitStack, contextmanager, nullcontext
import json
import struct
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "library/packets/hw-cpu-vis"))
sys.path.insert(0, str(HERE / "library/packets/hw-recordings"))
sys.path.insert(0, str(HERE))

import console_fixtures
from console_rows import terminal_footprint
from eden_checkout import ProfileFiles
import record_pilot_b4 as rows


def frame(buttons=0, x=0):
    return dict(buttons=buttons, lstick_x=x, lstick_y=0, rstick_x=0, rstick_y=0)


def pair(frame_number, x):
    return {"frame": frame_number - 1, "positions": {
        0: {"frame": str(frame_number), "kind": "0", "x": str(x), "y": "0", "status": "0"},
        1: {"frame": str(frame_number), "kind": "2", "x": "20", "y": "0", "status": "0"},
    }}


class PilotCaptureTests(TestCase):
    def exercise_capture_custody(self, *, corrupt=None, lost_start=False, lost_stop=False, broken_handback=False):
        with tempfile.TemporaryDirectory() as temp, ExitStack() as mocks:
            root = Path(temp)
            chord = root / "segments/record-player.edenmacro.json"
            chord.parent.mkdir()
            chord.write_text('{"duration_frames":1}')
            ctx = SimpleNamespace(runner=SimpleNamespace(boot_directory=root, base=root, out=root / "out"),
                                  row_dir=root)
            key, start = "macro-1", "macro-1-start"
            paths = rows._asset_paths(key, start)
            files, calls = {}, []
            sd = root / "user/sdmc" / rows.RECORDING_ROOT
            for folder in ("macros", "saves"):
                (sd / folder).mkdir(parents=True)
            # Release positions.rs FNV bindings for "macro-1" and these three mapped frames.
            track = struct.pack("<4sHBBIIQQBB6x", b"TRPS", 2, 2, 44, 3, 3,
                                0x8e377aa2b3d52571, 0x32d42a0eed270ac4, 1, 1) + bytes(3 * 88)
            index = {"active": {"player": key}, "chord_notice_seen": True,
                     "last_used": {"macro": {key: 102}, "save": {start: 100}},
                     "hot": {"macro": [key], "save": [start]}}
            committed = {
                paths[0]: json.dumps({"schema_version": 1, "name": "Macro 1", "game_version": "13.0.5",
                                      "start_save": start, "start": {"fighter_kind": 0, "facing": 1.0,
                                                                      "situation": 0},
                                      "frames": [frame(), frame(1), frame()]}).encode(),
                paths[1]: track,
                paths[2]: json.dumps({"schema_version": 1, "name": "Macro 1 · start",
                                      "player": {"fighter_kind": 0, "lr": 1.0, "situation_kind": 0,
                                                 "x": -10.0, "y": 0.0},
                                      "cpu": {"fighter_kind": 2, "x": 20.0, "y": 0.0}}).encode(),
                rows.RECORDING_INDEX: json.dumps(index).encode(),
            }
            if corrupt == "index":
                index["loop"] = {"cpu": 2}
                committed[rows.RECORDING_INDEX] = json.dumps(index).encode()
            elif corrupt == "track-binding":
                changed = bytearray(track)
                changed[24] ^= 1
                committed[paths[1]] = bytes(changed)
            elif corrupt == "save-fighter":
                changed = json.loads(committed[paths[2]])
                changed["cpu"]["fighter_kind"] = 3
                committed[paths[2]] = json.dumps(changed).encode()
            elif corrupt == "save-facing":
                changed = json.loads(committed[paths[2]])
                changed["player"]["lr"] = -1.0
                committed[paths[2]] = json.dumps(changed).encode()
            elif corrupt is not None:
                committed[paths[corrupt]] = b"unrelated output"

            def play(segment):
                calls.append(segment)
                if len(calls) == 1 and lost_start:
                    raise RuntimeError("lost Record Start acknowledgement")
                if len(calls) == 2:
                    files.update(committed)
                    for path, raw in files.items():
                        (sd / path).write_bytes(raw)
                    if lost_stop:
                        raise RuntimeError("lost Record Stop acknowledgement")

            def observe_menu(ctx, **expected):
                role = "player" if len(calls) == 1 else ""
                return {"recording.capture.role": role, "recording.indicator": role, **expected}

            def reserve(ctx, profile, owner, names, originals, first_index):
                outputs = [*names, rows.RECORDING_INDEX]
                rows.batch.reserve(ctx, rows.CAPTURE, outputs, originals)
                return outputs

            def fake(module, name, **kwargs):
                mocks.enter_context(patch.object(module, name, **kwargs))

            ctx.play = play
            fake(rows, "_admit", return_value=(root, "fixture", "same"))
            fake(rows, "_owned_profile", return_value=(root, "fixture"))
            fake(rows, "_training_boot", return_value="same")
            fake(rows.batch, "originals", return_value={})
            for module in (rows, rows.batch):
                fake(module, "file_bytes", side_effect=lambda ctx, path, missing=False: files.get(path))
            fake(rows, "output_ids", return_value=(key, start))
            fake(rows, "_reserve_capture", side_effect=reserve)
            fake(rows, "temporary_option", side_effect=lambda *args: nullcontext())
            fake(rows, "set_popup_role", return_value="cpu")
            fake(rows, "take", return_value=nullcontext(MagicMock()))
            fake(rows, "_pilot_control", return_value=nullcontext({"no_pad_pair": [pair(8, -1)]}))
            fake(rows, "menu", side_effect=observe_menu)
            fake(rows, "pair", side_effect=[pair(10, 0), pair(20, 1)])
            fake(rows.time, "sleep")
            if broken_handback:
                fake(rows, "_restore_role", side_effect=RuntimeError("role handback failed"))
            else:
                fake(rows, "_restore_role")
            if broken_handback or lost_start or lost_stop:
                error = ("role handback failed" if broken_handback else
                         f"lost Record {'Start' if lost_start else 'Stop'} acknowledgement")
                with self.assertRaisesRegex(RuntimeError, error):
                    rows.capture(ctx)
            elif corrupt is not None:
                with self.assertRaises((ValueError, RuntimeError)):
                    rows.capture(ctx)
            else:
                self.assertEqual(rows.capture(ctx)["id"], key)
            self.assertEqual(calls, ["record-player", "record-player"])
            self.assertEqual(files, committed)
            entries = rows.batch.load(ctx)["files"]
            valid = corrupt is None
            self.assertEqual(set(rows.batch.shared_owners(ctx)), set(paths) if valid else set())
            self.assertEqual({path: entries[path].get("preclose_sha") for path in committed},
                             {path: rows._digest(raw) if valid else None for path, raw in committed.items()})
            collisions = console_fixtures.terminal_collisions(root)
            self.assertEqual(collisions, {} if valid else
                             {path: [rows._digest(raw)] for path, raw in committed.items()})
            self.assertEqual(rows._capture_dependency(ctx).exists(),
                             valid and not broken_handback and not lost_start and not lost_stop)
    def test_capture_claims_no_member_of_an_unproved_native_transaction(self):
        for member in (0, 1, 2, "track-binding", "save-fighter", "save-facing", "index"):
            with self.subTest(member=member):
                self.exercise_capture_custody(corrupt=member)

    def test_capture_reconciles_committed_outputs_before_failed_role_handback(self):
        self.exercise_capture_custody(broken_handback=True)

    def test_capture_reconciles_committed_outputs_after_lost_stop_ack(self):
        self.exercise_capture_custody(lost_stop=True)

    def test_capture_reconciles_ackless_start_only_after_observing_record_active(self):
        self.exercise_capture_custody(lost_start=True)

    def test_capture_creates_dependency_for_a_complete_successful_take(self):
        self.exercise_capture_custody()

    def test_only_present_interior_inputs_count(self):
        activity = rows._mapped_activity([frame(4), frame(), frame(x=80), frame(1), frame(1),
                                          frame(), frame(4), frame()], 2)
        self.assertEqual(activity, {"total_samples": 8, "excluded_each_edge": 2,
                                    "eligible_samples": 4, "active_samples": 3,
                                    "first_active": 2, "last_active": 4,
                                    "distinct_active_samples": 2, "active_stick_samples": 1,
                                    "peak_abs_stick": dict(zip(rows.INPUT_AXES, (80, 0, 0, 0)))})
        with self.assertRaisesRegex(RuntimeError, "outside the Record chords"):
            rows._mapped_activity([frame(4), frame(), frame(), frame(), frame(), frame(4)], 2)

    def test_fenced_pair_has_two_matching_native_frames_and_unchanged_fighters(self):
        start, second = pair(10, 1), pair(20, 2)
        rows._same_pair(start, second)
        second["positions"][1]["frame"] = "21"
        with self.assertRaisesRegex(RuntimeError, "same-frame"):
            rows._same_pair(start, second)
        second["positions"][1]["frame"] = "20"
        second["positions"][1]["kind"] = "1"
        with self.assertRaisesRegex(RuntimeError, "lost the fenced fighter pair"):
            rows._same_pair(start, second)

    def test_play_refuses_a_replaced_track_after_pilot_takeover(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ctx = SimpleNamespace(runner=SimpleNamespace(boot_directory=root, out=root / "other" / "out"),
                                  play=MagicMock())
            key, start = "macro-1", "macro-1-start"
            macro, track, pose = rows._asset_paths(key, start)
            files = {macro: b"recording", track: b"original track", pose: b"pose",
                     rows.RECORDING_INDEX: json.dumps({"active": {"player": key}}).encode()}
            proof = {"row": rows.CAPTURE, "id": key, "start_id": start, "boot": "same",
                     "paths": rows._fingerprints(files)}
            rows.batch.write(ctx, {"files": {p: {"row": rows.CAPTURE, "state": "created",
                                                 "preclose_sha": rows._digest(files[p])}
                                             for p in (macro, track, pose)}})
            dependency = root / (rows.CAPTURE + "-dependency.json")
            rows.physical_bridge.atomic_json(dependency, proof)

            @contextmanager
            def takeover(*args):
                files[track] = b"replaced while navigating the Pilot page"
                yield

            with (patch.object(rows, "_admit", return_value=(root, "owned", "same")),
                  patch.object(rows, "take", return_value=nullcontext(MagicMock())),
                  patch.object(rows, "_pilot_control", takeover),
                  patch.object(rows, "menu", return_value={}),
                  patch.object(rows, "file_bytes", side_effect=lambda ctx, name: files[name]),
                  self.assertRaisesRegex(RuntimeError, "changed from the exact row-owned dependency")):
                rows.play_refusal(ctx)
            ctx.play.assert_not_called()
            self.assertEqual(rows._capture_dependency(ctx), dependency)

    def test_non_eden_is_refused_before_game_input(self):
        for fn in (rows.capture, rows.play_refusal):
            ctx = SimpleNamespace(instance={"socket": "switch://local"})
            with self.assertRaisesRegex(RuntimeError, "Switch is unavailable"):
                fn(ctx)

    def test_unchanged_active_player_asset_requires_exact_index_and_owned_outputs(self):
        ctx = object()
        index = "recording-index.json"
        files = {"macros/macro-1.json": b"recording", "macros/macro-1.pos": b"track",
                 "saves/macro-1-start.json": b"starting pose",
                 index: json.dumps({"active": {"player": "macro-1", "cpu": "macro-2"}}).encode()}
        witness = {"row": rows.CAPTURE, "id": "macro-1", "start_id": "macro-1-start",
                   "boot": "native-boot", "paths": rows._fingerprints(files)}
        reserved = {name: {"row": rows.CAPTURE, "state": "created", "preclose_sha": rows._digest(raw)}
                    for name, raw in files.items() if name != index}
        with patch.object(rows.batch, "load", return_value={"files": reserved}), \
                patch.object(rows, "file_bytes", side_effect=lambda ctx, name: files[name]):
            self.assertEqual(rows._verify_asset(ctx, witness, "native-boot"), witness["paths"])
            with self.assertRaisesRegex(RuntimeError, "does not belong"):
                rows._verify_asset(ctx, witness, "stale-boot")
            files["macros/macro-1.pos"] = b"replacement"
            with self.assertRaisesRegex(RuntimeError, "changed"):
                rows._verify_asset(ctx, witness, "native-boot")
            files["macros/macro-1.pos"] = b"track"
            reserved["macros/macro-1.pos"]["row"] = "foreign-row"
            with self.assertRaisesRegex(RuntimeError, "custody"):
                rows._verify_asset(ctx, witness, "native-boot")


class PilotRecordingFootprintTests(TestCase):
    paths = ["macros/macro-1.json", "macros/macro-1.pos", "saves/macro-1-start.json"]
    auxiliaries = (
        "macros/macro-1.json.tmp", "macros/macro-1.json.bak",
        "macros/macro-1.pos.tmp", "macros/macro-1.pos.bak",
        "saves/macro-1-start.json.tmp", "saves/macro-1-start.json.bak",
        "recording-index.json.tmp", "recording-index.json.bak",
    )

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.run = Path(temp.name).resolve()
        self.profile = self.run / "work" / "profile"
        self.sd = self.profile / "user/sdmc/ultimate/TrainingRooms"
        for name in ("macros", "saves"):
            (self.sd / name).mkdir(parents=True, exist_ok=True)
        (self.run / "state").mkdir()
        self.session = self.run / "checkout"
        (self.session / "data").mkdir(parents=True)
        self.ctx = SimpleNamespace(
            on="offline", runner=SimpleNamespace(
                out=self.run / "out", session_checks=SimpleNamespace(session=self.session),
            ),
        )
        (self.run / "state/fixture-checkout.json").write_text(json.dumps({
            "session": str(self.session), "instance": "offline", "token": "owned-token",
        }))
        (self.session / "data/eden.json").write_text(json.dumps({
            "profile": str(self.profile), "instance": "offline",
        }))
        self.baseline()
        file_bytes = patch.object(rows.batch, "file_bytes", side_effect=self.file_bytes)
        file_bytes.start()
        self.addCleanup(file_bytes.stop)

    def baseline(self, originals=None):
        originals = {} if originals is None else originals
        inventory = {name: rows._digest(raw) for name, raw in originals.items()}
        (self.session / "data/baseline.json").write_text(json.dumps({
            "files": {name: {"sha256": digest} for name, digest in inventory.items()},
        }))
        (self.run / "parity-session.json").write_text(json.dumps({"file_inventory": inventory}))

    def file_bytes(self, ctx, path, missing=False):
        self.assertIs(ctx, self.ctx)
        try:
            return (self.sd / path).read_bytes()
        except FileNotFoundError:
            if not missing:
                raise
            return None

    def reserve(self, first_index=None, token="owned-token"):
        return rows._reserve_capture(
            self.ctx, self.profile, token, self.paths, rows.batch.originals(self.ctx), first_index,
        )

    def test_declares_exact_transaction_siblings_before_record(self):
        index = b'{"active":{}}'
        self.baseline({"recording-index.json": index})
        (self.sd / "recording-index.json").write_bytes(index)
        self.assertEqual(self.reserve(index), self.paths)
        declared = rows.batch.load(self.ctx)["files"]
        self.assertEqual(set(declared), {*self.paths, "recording-index.json", *self.auxiliaries})
        for path in self.auxiliaries:
            self.assertEqual(declared[path], {
                "row": rows.CAPTURE, "state": "reserved", "restore": "remove-owned",
            })
            self.assertFalse((self.sd / path).exists())
        self.assertEqual(declared["recording-index.json"]["restore"], "baseline")

    def test_absent_index_is_a_native_output_but_auxiliaries_are_not_readback_targets(self):
        disk = ProfileFiles(self.sd)
        baseline = self.run / "terminal-baseline"
        console_fixtures.checkout(disk, baseline)
        outputs = self.reserve()
        self.assertEqual(outputs, [*self.paths, "recording-index.json"])
        # Stop halfway through a transaction, before any native readback.
        interrupted = {"saves/macro-1-start.json.tmp": b"partial start",
                       "recording-index.json.bak": b"previous index"}
        for relative, raw in interrupted.items():
            (self.sd / relative).write_bytes(raw)
        declared = terminal_footprint(baseline, self.run)
        self.assertEqual(declared, {*outputs, *self.auxiliaries})
        with self.assertRaisesRegex(RuntimeError, r"unqualified closed recording index files: recording-index\.json\.bak"):
            console_fixtures.restore(disk, baseline, declared)
        for relative, raw in interrupted.items():
            self.assertEqual((self.sd / relative).read_bytes(), raw)
            self.assertFalse((baseline / "terminal-removed" / relative).exists())

        # Withdraw the independently seeded index backup before retrying cleanup.
        (self.sd / "recording-index.json.bak").unlink()
        console_fixtures.restore(disk, baseline, declared)
        relative = "saves/macro-1-start.json.tmp"
        self.assertFalse((self.sd / relative).exists())
        self.assertEqual((baseline / "terminal-removed" / relative).read_bytes(), interrupted[relative])

    def test_each_live_auxiliary_blocks_before_any_reservation(self):
        for path in self.auxiliaries:
            with self.subTest(path=path):
                aux = self.sd / path
                aux.write_bytes(b"inherited live bytes")
                try:
                    with self.assertRaisesRegex(RuntimeError, "exists before pad action|Native recording names differ"):
                        self.reserve()
                    self.assertFalse(rows.batch.journal(self.ctx).exists())
                    self.assertEqual(aux.read_bytes(), b"inherited live bytes")
                finally:
                    aux.unlink()

    def test_pre_title_auxiliary_blocks_even_if_it_disappeared_after_boot(self):
        for path in self.auxiliaries:
            with self.subTest(path=path):
                self.baseline({path: b"original bytes"})
                with self.assertRaisesRegex(RuntimeError, "inherited or previously reserved|Native recording names differ"):
                    self.reserve()
                self.assertFalse(rows.batch.journal(self.ctx).exists())

    def test_unowned_live_catalog_entry_cannot_change_the_native_name_prediction(self):
        unexpected = self.sd / "macros/manual-name.json"
        unexpected.write_bytes(b'{"name":"Macro 1"}')
        with self.assertRaisesRegex(RuntimeError, "Native recording names differ"):
            self.reserve()
        self.assertFalse(rows.batch.journal(self.ctx).exists())
        self.assertTrue(unexpected.is_file())

    def test_pilot_does_not_adopt_an_index_created_after_checkout(self):
        index = b'{"active":{}}'
        (self.sd / "recording-index.json").write_bytes(index)
        with self.assertRaisesRegex(RuntimeError, "differs from the baseline"):
            self.reserve(index)
        self.assertFalse(rows.batch.journal(self.ctx).exists())
        self.assertEqual((self.sd / "recording-index.json").read_bytes(), index)

    def test_an_unrelated_inherited_macro_backup_cannot_be_recovered_by_record(self):
        path = "macros/another-macro.json.bak"
        (self.sd / path).write_bytes(b"orphan")
        self.baseline({path: b"orphan"})
        with self.assertRaisesRegex(RuntimeError, "orphaned macro backup"):
            self.reserve()
        self.assertFalse(rows.batch.journal(self.ctx).exists())
        self.assertEqual((self.sd / path).read_bytes(), b"orphan")

    def test_rejects_other_checkout_and_changed_live_index_before_reservation(self):
        with self.assertRaisesRegex(RuntimeError, "checkout"):
            self.reserve(token="foreign-token")
        (self.sd / "recording-index.json").write_bytes(b"later value")
        with self.assertRaisesRegex(RuntimeError, "index changed before Record"):
            self.reserve(b"first value")
        self.assertFalse(rows.batch.journal(self.ctx).exists())


class PilotCustodyTests(TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.profile = Path(temp.name).resolve() / "profile"
        self.sd = self.profile / "user/sdmc"
        self.ini = self.sd / rows.PILOT_INI
        self.ini.parent.mkdir(parents=True)
        self.initial = b"# original comment\r\np1 = player\r\nlevel=3\r\n"
        self.ini.write_bytes(self.initial)

    def test_owned_path_rejects_symlinked_file_and_traversal(self):
        self.assertEqual(rows._sd_file(self.profile, rows.PILOT_INI), self.ini)
        target = self.sd / "actual.ini"
        self.ini.rename(target)
        try:
            self.ini.symlink_to(target)
        except (NotImplementedError, OSError):
            self.skipTest("creating symlinks is unavailable")
        with self.assertRaisesRegex(RuntimeError, "Indirect"):
            rows._sd_file(self.profile, rows.PILOT_INI)
        with self.assertRaisesRegex(RuntimeError, "out-of-profile"):
            rows._sd_file(self.profile, "../elsewhere")

    def exercise(self, *, body_fails=False, deny_cpu_page=False, deny_player_page=False, receipt_error=None):
        ctx, cue = MagicMock(), MagicMock()
        events = []
        cpu_page_reads = 0

        def play(name):
            events.append(name)
            choice = {"record-popup": b"cpu", "play-player": b"player"}[name]
            self.ini.write_bytes(b"p1=" + choice + b"\nlevel=3\n")

        def page(ctx, state, view):
            nonlocal cpu_page_reads
            events.append(state)
            if state == "CPU":
                cpu_page_reads += 1
                if deny_cpu_page:
                    raise RuntimeError("wrong native CPU focus")
            if state == "Player" and deny_player_page:
                raise RuntimeError("wrong native Player focus")

        ctx.play.side_effect = play
        positions = [pair(10, -5), pair(20, -4), pair(30, -3), pair(40, -2), pair(50, -1)]
        with patch.object(rows, "_owned_profile", return_value=(self.profile, "own")), \
                patch.object(rows, "_training_boot", return_value="same-boot"), \
                patch.object(rows.deluxe_picture, "observer",
                             return_value=lambda: SimpleNamespace(page=rows.HIDDEN)), \
                patch.object(rows, "_navigate", side_effect=lambda ctx, read, target, **kw: target), \
                patch.object(rows, "_closed_play"), patch.object(rows, "menu"), \
                patch.object(rows, "pair", side_effect=positions), patch.object(rows.time, "sleep"), \
                patch.object(rows.pilot_picture_b4, "require_page", side_effect=page), \
                patch.object(rows, "save", side_effect=receipt_error) as save:
            if deny_player_page:
                expect = self.assertRaisesRegex(RuntimeError, "wrong native Player focus")
            elif deny_cpu_page:
                expect = self.assertRaisesRegex(RuntimeError, "CPU PILOT RESTORATION FAILED")
            elif body_fails:
                expect = self.assertRaisesRegex(ValueError, "test body failed")
            else:
                from contextlib import nullcontext
                expect = nullcontext()
            with expect:
                with rows._pilot_control(ctx, cue, self.profile, "own", rows.CAPTURE, "same-boot"):
                    events.append("body")
                    if body_fails:
                        raise ValueError("test body failed")
            receipt = save.call_args.args[-1]
        return ctx, events, receipt, cpu_page_reads

    def test_restores_exact_noncanonical_bytes_after_body_failure(self):
        ctx, events, receipt, _ = self.exercise(body_fails=True)
        self.assertEqual(events, ["Player", "record-popup", "CPU", "body", "CPU", "play-player", "Player"])
        self.assertEqual(self.ini.read_bytes(), self.initial)
        self.assertEqual(receipt["restored"], receipt["original"])
        self.assertIn("handback", receipt)
        self.assertFalse(receipt["restoration_errors"])
        ctx.runner.stop_input.assert_not_called()

    def test_player_focus_is_required_before_mutating(self):
        ctx, events, receipt, _ = self.exercise(deny_player_page=True)
        self.assertEqual(events, ["Player"])
        ctx.play.assert_not_called()
        self.assertEqual(receipt["restored"], receipt["original"])

    def test_refuses_blind_release_but_restores_bytes_and_stops_later_input(self):
        ctx, events, receipt, reads = self.exercise(deny_cpu_page=True)
        self.assertEqual(reads, 2)
        self.assertNotIn("play-player", events)
        self.assertEqual(self.ini.read_bytes(), self.initial)
        self.assertEqual(receipt["restored"], receipt["original"])
        self.assertIn("wrong native CPU focus", receipt["restoration_errors"][0])
        ctx.runner.stop_input.assert_called_once()

    def test_failed_handback_stops_input_even_when_the_receipt_cannot_be_written(self):
        ctx, _, _, _ = self.exercise(deny_cpu_page=True, receipt_error=OSError("disk full"))
        ctx.runner.stop_input.assert_called_once()
        self.assertEqual(self.ini.read_bytes(), self.initial)

    def test_preserves_verified_absence_after_successful_live_handback(self):
        self.ini.unlink()
        _, _, receipt, _ = self.exercise()
        self.assertFalse(self.ini.exists())
        self.assertEqual(receipt["restored"], {"present": False, "bytes": 0, "sha256": None})


class PilotDeluxeNavigationTests(TestCase):
    @staticmethod
    def views(*pages):
        return MagicMock(side_effect=[SimpleNamespace(page=page) for page in pages])

    def test_stage_counterpick_and_cpu_pilot_are_distinct_native_steps(self):
        ctx = MagicMock()
        observe = self.views("hidden", "settings", "plugins", "stages-counterpick", "cpu-pilot")
        self.assertEqual(rows._navigate(ctx, observe, rows.PILOT_PAGE).page, "cpu-pilot")
        self.assertEqual([call.args for call in ctx.play.call_args_list], [("pilot-page-step",)] * 4)

    def test_restore_uses_positive_observation_after_lost_ack(self):
        ctx = MagicMock()
        ctx.play.side_effect = [OSError("lost page acknowledgement"), None, None]
        observe = self.views("cpu-pilot", "performance", "window-options", "hidden")
        with patch.object(rows.time, "sleep"):
            self.assertEqual(rows._navigate(ctx, observe, rows.HIDDEN, restoring=True).page, "hidden")
        self.assertEqual(ctx.play.call_count, 3)

    def test_restore_never_repeats_an_unobserved_step(self):
        ctx = MagicMock()
        ctx.play.side_effect = OSError("lost page acknowledgement")
        observe = self.views("stages-counterpick", "stages-counterpick")
        with patch.object(rows.time, "sleep"), self.assertRaisesRegex(RuntimeError, "No fresh"):
            rows._navigate(ctx, observe, rows.HIDDEN, restoring=True)
        self.assertEqual(ctx.play.call_count, 1)

    def test_shared_observer_refuses_wrong_boot_seat_stale_and_ambiguous_pictures(self):
        picture = rows.deluxe_picture
        tool = SimpleNamespace(
            plan=json.loads((Path(picture.__file__).parent / "rows.json").read_bytes()),
            base=Path(picture.__file__).parent,
            image_scale=MagicMock(return_value=False),
            compare_region=MagicMock(side_effect=lambda shot, ref, *_:
                (0 if ref.stem.endswith("stages-counterpick") else 60, {})),
        )
        ctx = SimpleNamespace(on="offline", instance={"socket": "eden"}, runner=tool)
        screenshot = tool.base / "refs/deluxe-b3-eden-stages-counterpick.png"
        ctx.shot = MagicMock(return_value=screenshot)
        match = {"boot": "own", "on": "offline", "frame": 14, "status": "fresh",
                 "sha256": picture.digest(screenshot)}
        tool._still_record = MagicMock(return_value=match)
        native = SimpleNamespace(values=picture.TRAINING, block={"boot": "own", "frame": 14})
        read = picture.observer(ctx, "own")
        with patch.object(picture.routes, "BridgePickerIO") as bridge:
            bridge.return_value.read.return_value = native
            self.assertEqual(read().page, "stages-counterpick")
            native.block["boot"] = "foreign"
            with self.assertRaisesRegex(RuntimeError, "owned Training boot"):
                read()
            native.block["boot"] = "own"
            for key, value in (("on", "other"), ("boot", "foreign"), ("frame", 13), ("sha256", "other")):
                with self.subTest(key=key):
                    tool._still_record.return_value = {**match, key: value}
                    with self.assertRaisesRegex(RuntimeError, "fresh owned native picture"):
                        read()
            tool._still_record.return_value = match
            tool.compare_region.side_effect = lambda shot, ref, *_: (
                0 if ref.stem.endswith(("cpu-pilot", "stages-counterpick")) else 60, {})
            with self.assertRaisesRegex(RuntimeError, "ambiguous"):
                read()
