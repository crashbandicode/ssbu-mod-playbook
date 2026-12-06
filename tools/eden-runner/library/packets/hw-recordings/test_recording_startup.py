"""Exercise first-boot index custody and fresh row entry without sending pad input."""
from contextlib import nullcontext
import hashlib
import importlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2]), str(HERE.parent / "tr-smoke")]
import console_fixtures as fixtures
from console_rows import RowChecks, terminal_footprint
from eden_checkout import EdenRowChecks, ProfileFiles, closed_recording_start
import recording_batch as batch
import routes


BOOT = "0x0123456789abcdef"
COLD_BOOT = "0x123456789abcdef0"
INDEX = batch.INDEX
KINDS = ("macro", "save", "sequence", "combo")
VIRGIN = (json.dumps({
    "schema_version": 1,
    "migrated": True,
    "last_used": {kind: {} for kind in KINDS},
    "hot": {kind: [] for kind in KINDS},
    "loop": {"player": 1, "cpu": 1},
    "active": {"player": None, "cpu": None},
    "migration": {"recordings": [], "saves": [], "loop_player": 1, "loop_cpu": 1},
}, indent=2) + "\n").encode("ascii")
TAKE = ("macros/macro-1.json", "macros/macro-1.pos", "saves/macro-1-start.json")


class BoundaryReached(Exception):
    """The next operation belongs to a live row beyond this dry entry."""


def sample(boot, connection=0):
    return SimpleNamespace(block={"boot": boot}, connection=connection)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def write(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc) + "\n")


class RecordingStartup(unittest.TestCase):
    def profile(self, *, inherited=None):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        card = root / "card"
        card.mkdir()
        if inherited:
            (card / INDEX).write_bytes(inherited)
        disk = ProfileFiles(card)
        data = root / "data"
        snap = fixtures.checkout(disk, data, before_launch=True)
        originals = {name: value["sha256"] for name, value in snap["files"].items()}
        run = root / "run"
        write(run / "parity-session.json", {"file_inventory": originals})
        out = run / "out"
        log = out / "bridge-run-offline" / "bridge.log"
        log.parent.mkdir(parents=True)
        log.touch()
        row = out / "row"
        row.mkdir()
        tool = SimpleNamespace(base=HERE, out=out, boot_directory=run)
        tool.session_checks = RowChecks(data, run, None)
        ctx = SimpleNamespace(on="offline", runner=tool, row_dir=row, play=Mock(), call=Mock(),
                              instance={"bridge_log": str(log)})
        return SimpleNamespace(root=root, card=card, disk=disk, data=data,
                               run=run, log=log, ctx=ctx, originals=originals)

    @staticmethod
    def raw(profile, ctx, path, missing=False):
        file = profile.card / path
        if missing and not file.exists():
            return None
        return file.read_bytes()

    @staticmethod
    def publish(profile, raw=VIRGIN, *, boot=BOOT, after=None):
        if raw is not None:
            (profile.card / INDEX).write_bytes(raw)

        def observe(path, *, allow_absent):
            assert path == INDEX and allow_absent
            return sha(raw) if raw is not None else None

        fixtures.observe_recording_startup(profile.data, profile.run, profile.log, sample(boot),
                                           observe, after or (lambda: sample(boot)))

    def bridge(self, profile, boot=BOOT):
        return patch.multiple(batch, file_bytes=lambda *args, **kw: self.raw(profile, *args, **kw),
                              routes=routes), patch.object(
            routes, "BridgePickerIO", return_value=SimpleNamespace(read=lambda *_: sample(boot)))

    def reserve(self, profile, *, boot=BOOT, label="record-player", paths=TAKE):
        files, connection = self.bridge(profile, boot)
        with files, connection:
            batch.reserve(profile.ctx, label, paths, profile.originals)

    def collision(self, profile, raw):
        self.assertEqual(fixtures.terminal_collisions(profile.run)[INDEX], [sha(raw) if raw else None])
        with self.assertRaisesRegex(RuntimeError, "closed TrainingRooms pre-dispatch collision"):
            fixtures.restore(profile.disk, profile.data, terminal_footprint(profile.data, profile.run),
                             collisions=fixtures.terminal_collisions(profile.run))
        if raw is not None:
            self.assertEqual((profile.card / INDEX).read_bytes(), raw)

    def test_canonical_owned_boot_can_reserve_twice_and_restore_closed(self):
        p = self.profile()
        self.assertEqual(sha(VIRGIN), fixtures.VIRGIN_RECORDING_INDEX_SHA)
        self.publish(p)
        self.reserve(p)
        self.reserve(p)
        entry = batch.load(p.ctx)["files"][INDEX]
        self.assertEqual((entry["before_sha"], entry["startup_boot"]), (sha(VIRGIN), BOOT))
        fixtures.restore(p.disk, p.data, terminal_footprint(p.data, p.run),
                         collisions=fixtures.terminal_collisions(p.run))
        self.assertFalse((p.card / INDEX).exists())
        self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), VIRGIN)

    def test_default_shaped_bytes_without_boot_creation_or_with_repackaged_proof_refuse(self):
        for repackage in (False, True):
            with self.subTest(repackage=repackage):
                p = self.profile()
                (p.card / INDEX).write_bytes(VIRGIN)
                if repackage:
                    other = self.profile()
                    self.publish(other)
                    (p.data / fixtures.RECORDING_STARTUP).write_bytes(
                        (other.data / fixtures.RECORDING_STARTUP).read_bytes())
                # A generic past row or boot claim cannot establish the producer.
                fixtures.record_owned(p.data, "startup-" + BOOT, INDEX, sha(VIRGIN))
                with self.assertRaisesRegex(RuntimeError, "differs from the baseline"):
                    self.reserve(p)
                self.collision(p, VIRGIN)
                p.ctx.play.assert_not_called()

    def test_foreign_entry_or_noncanonical_bytes_are_protected_at_startup(self):
        doc = json.loads(VIRGIN)
        doc["hot"]["macro"] = ["foreign"]
        doc["last_used"]["macro"]["foreign"] = 1
        for raw in (json.dumps(doc).encode(), VIRGIN.strip()):
            with self.subTest(raw=sha(raw)):
                p = self.profile()
                self.publish(p, raw)
                self.collision(p, raw)
                with self.assertRaisesRegex(RuntimeError, "differs from the baseline"):
                    self.reserve(p)

    def test_alternate_boot_and_changed_second_reservation(self):
        for replacement, second_boot in ((VIRGIN, COLD_BOOT), (b'{"foreign":1}', BOOT)):
            with self.subTest(boot=second_boot):
                p = self.profile()
                self.publish(p)
                self.reserve(p)
                old = batch.journal(p.ctx).read_bytes()
                (p.card / INDEX).write_bytes(replacement)
                with self.assertRaisesRegex(RuntimeError, "different native boot|changed before dispatch"):
                    self.reserve(p, boot=second_boot)
                self.assertEqual(batch.journal(p.ctx).read_bytes(), old)
                self.collision(p, replacement)

    def test_discontinuity_after_positive_file_observation_blocks_closed_checkout(self):
        for later in (sample(COLD_BOOT), sample(BOOT, connection=1)):
            with self.subTest(later=later):
                p = self.profile()
                with self.assertRaisesRegex(RuntimeError, "boot changed|connection changed"):
                    self.publish(p, after=lambda: later)
                proof = (p.data / fixtures.RECORDING_STARTUP).read_bytes()
                self.publish(p)
                self.assertEqual((p.data / fixtures.RECORDING_STARTUP).read_bytes(), proof)
                self.assertFalse(batch.journal(p.ctx).exists())
                self.collision(p, VIRGIN)

    def test_cold_start_cannot_replace_absent_first_observation(self):
        p = self.profile()
        self.publish(p, None)
        self.publish(p, boot=COLD_BOOT)
        with self.assertRaisesRegex(RuntimeError, "differs from the baseline"):
            self.reserve(p, boot=COLD_BOOT)
        self.collision(p, VIRGIN)

    def test_initial_absence_is_not_a_blank_check_for_late_creation(self):
        p = self.profile()
        self.reserve(p)
        first = batch.journal(p.ctx).read_bytes()
        self.publish(p)
        with self.assertRaisesRegex(RuntimeError, "changed before dispatch"):
            self.reserve(p)
        self.assertEqual(batch.journal(p.ctx).read_bytes(), first)
        self.collision(p, VIRGIN)

    def eden_profile(self, *, prior_load=False):
        p = self.profile()
        profile = p.run / "work" / "offline"
        profile.mkdir(parents=True)
        control = p.run / "state/run-offline/control.jsonl"
        instance_path = p.run / "state/instances.json"
        seat = {**p.ctx.instance, "profile": str(profile), "control_log": str(control)}
        identity = {"profile": str(profile), "instance": "offline", "owned_pids": [{"pid": 2}],
                    "instances_path": str(instance_path)}
        write(control.parent / "run.json", {**identity, "token": "owned"})
        write(instance_path, {"offline": seat})
        method = "game.load" if prior_load else "status"
        write(control, {"event": "request", "method": method, "time": "before"})
        identity["recording_start"] = closed_recording_start(instance_path, "offline", identity)
        write(p.data / "eden.json", identity)
        write(p.run / "state/lifecycle.json", {"phase": "up", "claimed": True, "token": "owned",
                                                "instances": [{"key": "offline", "profile": str(profile)}]})
        write(p.run / "state/fixture-checkout.json", {"session": str(p.root), "instance": "offline",
                                                     "token": "owned"})
        write(p.log.parent / "capture.json", {"pid": 9, "port": 0, "instance": "offline",
                                              "bridge_log": str(p.log)})
        p.ctx.instance = seat
        p.ctx.runner.session_checks = EdenRowChecks(p.ctx.runner, p.root, "offline")
        event = "[Bridge] toggle phase=on gen=1 reason=pad_chord source=pad_chord"
        receipt = {"reused": False, "witness": "stub-on", "hello": f"[Bridge] hello boot={BOOT}",
                   "capture": {"bridge_log": str(p.log), "port": 0, "pid": 9},
                   "chord": {"event": event, "chord": "pad", "pre_chord": {
                       "status": {"running": True, "loading_complete": True},
                       "journal": {"inputs_after_load": 0, "game_load_time": "load"},
                       "install": "toggle=off reason=boot_default", "chord_ready": "1 [Bridge] chord ready"}},
                   "title": {"matched": "prompt", "screen": "title", "focus": "title.press_any",
                             "observation.active": "yes", "rev": 1, "frame": 1, "wall": 1, "boot": BOOT}}
        return p, control, receipt

    def test_eden_exclusive_first_load_and_owned_capture_are_required(self):
        from console_observe import Observations
        for case in ("first", "already-loaded", "two-loads", "bad-spool", "resume-reused", "other-native-boot"):
            with self.subTest(case=case):
                p, control, receipt = self.eden_profile(prior_load=case == "already-loaded")
                (p.card / INDEX).write_bytes(VIRGIN)
                with control.open("a") as log:
                    log.write(json.dumps({"event": "request", "method": "game.load", "time": "load"}) + "\n")
                    if case == "two-loads":
                        log.write(json.dumps({"event": "request", "method": "game.load", "time": "later"}) + "\n")
                if case == "bad-spool":
                    receipt["capture"]["bridge_log"] += ".other"
                if case == "resume-reused":
                    receipt["reused"] = True
                boot = COLD_BOOT if case == "other-native-boot" else BOOT
                io = SimpleNamespace(read=lambda *_: sample(boot))
                with patch.object(routes, "BridgePickerIO", return_value=io), patch.object(
                        Observations, "file_digest", return_value=sha(VIRGIN)) as observe:
                    p.ctx.runner.session_checks.admit_recording_startup(p.ctx, receipt)
                if case == "first":
                    observe.assert_called_once_with(INDEX, allow_absent=True)
                    self.reserve(p)
                else:
                    observe.assert_not_called()
                    with self.assertRaisesRegex(RuntimeError, "differs from the baseline"):
                        self.reserve(p)
                    self.collision(p, VIRGIN)
