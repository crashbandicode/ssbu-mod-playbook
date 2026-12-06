"""Safety and effect boundaries for the recording Save rows."""
import copy
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import json

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]

import record_bound_save as row


def actor(kind, x):
    return {"fighter_kind": kind, "x": x, "y": 0.0, "lr": 1.0, "situation_kind": 0}


class RecordedSaveTests(unittest.TestCase):
    def setUp(self):
        self.old = {"name": "Save 1", "version": 1, "player": actor(8, -40), "cpu": actor(2, 40)}
        self.new = {**self.old, "player": actor(8, 4), "cpu": actor(2, 12)}
        self.pair = {i: {"x": a["x"], "y": a["y"], "kind": a["fighter_kind"], "lr": a["lr"],
                         "situation": a["situation_kind"], "frame": 65}
                     for i, a in enumerate((self.new["player"], self.new["cpu"]))}

    def test_tr_menu_boot_does_not_require_native_picker_observation(self):
        from types import SimpleNamespace
        import routes
        from record_playback import playback_boot
        from native_picker import Sample
        sample = Sample({"name":"tr.menu", "boot":"0x1234", "rev":1, "values":{"scene":"training"}}, 0)
        with patch.object(routes, "BridgePickerIO") as observer:
            observer.return_value.read.return_value = sample
            self.assertEqual(playback_boot(SimpleNamespace()), "0x1234")
            observer.return_value.cursor.close.assert_called_once()

    def test_first_pass_is_bound_to_boot_both_files_and_contact(self):
        from record_playback import verify_single
        target = {"id": "macro-2", "sha256": "a", "start": "macro-2-start", "start_sha256": "b", "frames": 15}
        start = {"player": {**actor(8, 9)}, "cpu": {**actor(2, 40), "percent": 0}}
        def sample(x, dmg, play):
            return {"positions": {"0": {"x": x, "y": 0, "kind": 8, "dmg": 0},
                                  "1": {"x": 40, "y": 0, "kind": 2, "dmg": dmg}}, "playback": play}
        proof = {"boot": "boot-A", "take": target, "displaced": sample(-40, 0, ""),
                 "samples": [sample(9, 0, "player"), sample(11, 5, "")]}
        self.assertEqual(5, verify_single(proof, "boot-A", target, start))
        for boot, identity in (("boot-B", target), ("boot-A", {**target, "sha256": "x"}),
                               ("boot-A", {**target, "start_sha256": "x"})):
            with self.subTest(boot=boot, identity=identity), self.assertRaises(RuntimeError):
                verify_single(proof, boot, identity, start)
        for samples in ([sample(9, 0, "player"), sample(11, 0, "")],
                        [sample(9, 0, ""), sample(11, 5, "")],
                        [sample(7, 0, "player"), sample(11, 5, "")]):
            with self.subTest(samples=samples), self.assertRaises(RuntimeError):
                verify_single({**proof, "samples": samples}, "boot-A", target, start)

    def test_first_pass_survives_separate_interruption_and_is_write_once(self):
        import tempfile
        from types import SimpleNamespace
        from contextlib import nullcontext
        import record_playback as replay
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "player-single-pass.json"
            ctx = SimpleNamespace(row_dir=folder)
            with patch.object(replay, "training"), patch.object(replay.batch, "load", return_value={"roles":{"player":"id"}}), \
                    patch.object(replay, "index", return_value={"active":{"player":"id"}}), \
                    patch.object(replay, "take_identity", return_value=({"id":"id"}, {})), \
                    patch.object(replay, "playback_boot", return_value="boot-A"), patch.object(replay, "loop"), \
                    patch.object(replay, "take", return_value=nullcontext(lambda *a, **kw: None)), \
                    patch.object(replay, "sample_play", side_effect=[{"samples":[]}, RuntimeError("interrupt leg")]), \
                    patch.object(replay, "verify_single", return_value=5), patch.object(replay.batch, "write"), \
                    patch.object(replay.batch, "index_receipt"), self.assertRaisesRegex(RuntimeError, "interrupt leg"):
                replay.replay(ctx)
            original = path.read_bytes()
            self.assertEqual(json.loads(original)["take"], {"id":"id"})
            with self.assertRaises(FileExistsError):
                replay.write_single(path, {"boot":"another"})
            self.assertEqual(path.read_bytes(), original)

    def test_both_new_native_bodies_and_unchanged_file_identity(self):
        row.verify_write(self.old, self.new, self.pair)
        for bad in (self.old, {**self.new, "name": "foreign"},
                    {**self.new, "cpu": self.old["cpu"]}, {**self.new, "version": 0}):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                row.verify_write(self.old, bad, self.pair)

    def test_only_the_owned_target_may_be_bound_at_write(self):
        args = ("save-1", "aaa", {"saves/save-1.json": "aaa"}, {}, {"bound_save": "save-1"})
        row.verify_writer(*args)
        for actual in (("bbb", args[2], {}, args[4]), ("aaa", {}, {}, args[4]),
                       ("aaa", args[2], {"saves/save-1.json": "aaa"}, args[4]),
                       ("aaa", args[2], {}, {"bound_save": "other"})):
            with self.subTest(actual=actual), self.assertRaises(RuntimeError):
                row.verify_writer(args[0], *actual)

    def test_another_numbered_slot_or_role_cannot_be_replaced(self):
        old = {role: [actor(-1, 0), actor(kind, x)] for role, kind, x in (("player", 8, -40), ("cpu", 2, 40))}
        new = copy.deepcopy(old)
        for role in ("player", "cpu"):
            new[role][0] = self.new[role]
        row.verify_numbered_write(old, new, 0, self.new)
        new["cpu"][1]["x"] = 50
        with self.assertRaises(RuntimeError):
            row.verify_numbered_write(old, new, 0, self.new)

    def test_every_observed_record_and_play_indicator_must_stay_idle(self):
        idle = {"recording.capture.role": "", "playback.indicator": ""}
        row.idle_observation(idle)
        for bad in ({}, {**idle, "recording.capture.role": "cpu"}, {**idle, "playback.indicator": "P1"}):
            with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                row.idle_observation(bad)

    def test_one_target_substitution_refuses_before_the_chord(self):
        raw = json.dumps(self.old).encode()
        table = json.dumps({r: [self.old[r]] for r in row.ROLES}).encode()
        warp = {"slot": 1, "slot_pose": [self.old[r] for r in row.ROLES],
                "named_save": {"path": "saves/save-1.json", "sha256": row.digest(raw)},
                "file_sha256": row.digest(table)}
        for a, b in ((b"replacement", table), (raw, b"replacement")):
            with self.subTest(), patch.object(row, "qualified_controls", return_value=0), patch.object(row, "chord") as pad:
                with self.assertRaisesRegex(RuntimeError, "changed since"):
                    row.verify_current_fixture(None, warp, "save-1", a, b)
                pad.assert_not_called()

    def test_lost_ack_after_acceptance_records_only_both_verified_files_and_reraises(self):
        target = "saves/save-1.json"
        encode = lambda obj: json.dumps(obj).encode()
        table = lambda doc: {r: [doc[r]] for r in row.ROLES}
        before, after = encode(self.old), encode(self.new)
        old_table, new_table = encode(table(self.old)), encode(table(self.new))
        from contextlib import ExitStack
        with ExitStack() as stack:
            for module, name, value in (
                (row, "file_bytes", after), (row, "numbered_bytes", new_table),
                (row, "index", {"bound_save": "save-1"}), (row.batch, "originals", {}),
                (row.batch, "shared_owners", {target: row.digest(before)})):
                stack.enter_context(patch.object(module, name, return_value=value))
            marked = stack.enter_context(patch.object(row.batch, "mark_shared"))
            stack.enter_context(patch.object(row, "chord", side_effect=RuntimeError("pad ACK lost")))
            with self.assertRaisesRegex(RuntimeError, "ACK lost"):
                row.write_bound_pair(None, target, before, old_table, 0, self.pair)
            marked.assert_called_once_with(None, {target: row.digest(after)})

    def test_generic_load_cannot_upgrade_a_landing_already_observed(self):
        sample = lambda a, b: {"positions": {0: {"frame": a}, 1: {"frame": b}}}
        before, landed = sample(40, 41), sample(90, 91)
        row.check_load_interval(before, landed, 75)
        for event in (41, 91, 500):
            with self.subTest(event=event), self.assertRaisesRegex(RuntimeError, "outside"):
                row.check_load_interval(before, landed, event)

    def test_named_and_root_sidecars_block_before_write(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        target = "saves/save-2.json"
        siblings = [p + ext for p in (target, "save_states.json", "recording-index.json")
                    for ext in (".tmp", ".bak")]
        for path in siblings:
            with self.subTest(path=path):
                reader = Mock(side_effect=lambda ctx, name, allow_absent: b"foreign" if name == path else None)
                support = SimpleNamespace(observed_file=reader)
                with patch.dict(sys.modules, {"save_support": support}), patch.object(row.batch, "originals", return_value={}),                         patch.object(row.batch, "shared_owners", return_value={}):
                    with self.assertRaisesRegex(RuntimeError, "sidecar is occupied"):
                        row.require_clear_siblings(None, target, "save_states.json", "recording-index.json")

    def test_preparation_lost_ack_restores_from_the_real_post_input_binding(self):
        from contextlib import ExitStack, nullcontext
        from types import SimpleNamespace
        from unittest.mock import Mock
        live = {"bound_save": "user-save"}
        restored = []
        def restore(ctx, names, target):
            restored.append((live["bound_save"], target))
            live["bound_save"] = target
        def accept_then_lose_ack(ctx):
            live["bound_save"] = "save-2"
            raise RuntimeError("controller acknowledgement lost")
        donor = SimpleNamespace(empty_numbered_slot=lambda settings, original: 0,
                                named_fixture_save=lambda *args: "saves/save-2.json",
                                fixture_warp=accept_then_lose_ack)
        with ExitStack() as stack:
            overrides = {"smoke_common": donor, "save_support": SimpleNamespace(observed_file=Mock(), ledger=Mock()),
                         "course_io": SimpleNamespace(file_bytes=Mock()),
                         "routes": SimpleNamespace(_fetch_settings=lambda ctx: b'{"menu":{}}')}
            stack.enter_context(patch.dict(sys.modules, overrides))
            for name in ("training", "active_take", "pose", "save", "require_clear_siblings"):
                stack.enter_context(patch.object(row, name))
            stack.enter_context(patch.object(row, "index", side_effect=lambda ctx: dict(live)))
            stack.enter_context(patch.object(row, "save_names", return_value={}))
            stack.enter_context(patch.object(row, "restore_binding", side_effect=restore))
            stack.enter_context(patch.object(row, "take", return_value=nullcontext(Mock())))
            with self.assertRaisesRegex(RuntimeError, "acknowledgement lost"):
                row.run_update(Mock())
        self.assertEqual(restored, [("user-save", None), ("save-2", "user-save")])

    def test_canonical_fixture_id_must_match_posix_receipt_path(self):
        from types import SimpleNamespace
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "packets/recordings/bound-row"
            folder.mkdir(parents=True)
            intent = {"saves/save-1.json": {"row": "bound-row", "was_absent": True}}
            (root / "parity-file-intents.json").write_text(json.dumps(intent))
            ctx = SimpleNamespace(row_dir=folder, runner=SimpleNamespace(
                out=folder.parent, session_checks=SimpleNamespace(directory=root)))
            path = folder / "bound-save-fixture.json"
            for identifier, filename in (("save-2", "saves/save-1.json"), ("save-1", "saves\\save-1.json")):
                path.write_text(json.dumps({"warp":{"named_save":{"id":identifier,"path":filename}}}))
                with self.assertRaisesRegex(RuntimeError, "Malformed"):
                    row.read_fixture(ctx)
            warp = {"named_save":{"id":"save-1","path":"saves/save-1.json"}}
            path.write_text(json.dumps({"warp":warp}))
            self.assertEqual(row.read_fixture(ctx), warp)
