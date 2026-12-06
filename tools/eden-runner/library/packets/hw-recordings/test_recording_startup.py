"""Exercise first-boot index custody and fresh row entry without sending pad input."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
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
sys.path[:0] = [str(path) for path in (
    HERE, HERE.parents[2], HERE.parent / "tr-smoke", HERE.parent / "hw-roster",
    HERE.parent / "hw-cpu-vis",
)]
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
    def profile(self, *, inherited=None, owned=False, original_files=None, physical=False):
        root = Path(self.enterContext(TemporaryDirectory())).resolve()
        run = root / ("rig" if physical else "run")
        card = (run / "work/offline/user/sdmc/ultimate/TrainingRooms" if owned else root / "card")
        card.mkdir(parents=True)
        for name, contents in (original_files or {}).items():
            target = card / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents)
        if inherited:
            (card / INDEX).write_bytes(inherited)
        disk = ProfileFiles(card)
        data = root / "data"
        snap = fixtures.checkout(disk, data, before_launch=True)
        originals = {name: value["sha256"] for name, value in snap["files"].items()}
        write(run / "parity-session.json", {"file_inventory": originals})
        out = run / "out"
        log = out / "bridge-run-offline" / "bridge.log"
        log.parent.mkdir(parents=True)
        log.touch()
        row = out / "row"
        row.mkdir()
        tool = SimpleNamespace(base=HERE, out=out, boot_directory=run)
        tool.session_checks = RowChecks(data, run, None)
        ctx = SimpleNamespace(on="offline", runner=tool, row_dir=row, play=Mock(), call=Mock(), press=Mock(),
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
            routes, "BridgePickerIO", return_value=SimpleNamespace(read=lambda *_: sample(boot), cursor=SimpleNamespace(close=lambda: None)))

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
                         collisions=fixtures.terminal_collisions(p.run), recording_index_boots=(p.run,))
        self.assertFalse((p.card / INDEX).exists())
        self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), VIRGIN)

    def test_stopped_checkout_preserves_a_file_when_the_startup_observer_died(self):
        p = self.profile()
        raw = b'{"active":{"player":"foreign"}}'
        def interrupted(*_args, **_kwargs):
            (p.card / INDEX).write_bytes(raw)
            raise SystemExit("lost observation process")
        with self.assertRaises(SystemExit):
            fixtures.observe_recording_startup(p.data, p.run, p.log, sample(BOOT), interrupted,
                                               lambda: sample(BOOT))
        (p.card / "settings.json").write_bytes(b"also requires checkout")
        before = fixtures.inventory(p.disk)
        with self.assertRaisesRegex(RuntimeError, "interrupted startup observation"):
            fixtures.restore(p.disk, p.data, terminal_footprint(p.data, p.run),
                             collisions=fixtures.terminal_collisions(p.run))
        self.assertEqual(fixtures.inventory(p.disk), before)
        self.assertFalse((p.data / "terminal-removed").exists())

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

    def test_positive_native_file_receipt_with_corrupt_mirror_is_protected(self):
        from console_observe import Observations

        p = self.profile()
        (p.card / INDEX).write_bytes(VIRGIN)
        obs = Observations(p.log.parent, BOOT)
        mirror = p.log.parent / "bridge" / "files" / INDEX
        mirror.parent.mkdir(parents=True)
        mirror.write_bytes(b"contradicts native file_end")
        positive = (f"[Bridge] file_end name={INDEX} bytes={len(VIRGIN)} "
                    f"sha256={sha(VIRGIN)} result=ok mirrored=true")

        def reply(command, consume):
            self.assertEqual(command, "file " + INDEX)
            return consume(positive)

        with patch.object(obs, "request", side_effect=reply):
            with self.assertRaisesRegex(RuntimeError, "mirrored file changed"):
                fixtures.observe_recording_startup(p.data, p.run, p.log, sample(BOOT),
                                                   obs.file_digest, lambda: sample(BOOT))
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
        for paths in (TAKE, ("combos/next.json",)):
            with self.subTest(paths=paths):
                p = self.profile()
                self.reserve(p)
                first = batch.journal(p.ctx).read_bytes()
                self.publish(p)
                with self.assertRaisesRegex(RuntimeError, "changed before dispatch"):
                    self.reserve(p, paths=paths)
                self.assertEqual(batch.journal(p.ctx).read_bytes(), first)
                self.collision(p, VIRGIN)

    def eden_profile(self, *, prior_load=False, original_files=None):
        p = self.profile(owned=True, original_files=original_files)
        profile = p.run / "work" / "offline"
        control = p.run / "state/run-offline/control.jsonl"
        instance_path = p.run / "state/instances.json"
        seat = {**p.ctx.instance, "profile": str(profile), "control_log": str(control), "socket": "test-eden"}
        identity = {"profile": str(profile), "instance": "offline", "owned_pids": [{"pid": 2}],
                    "instances_path": str(instance_path)}
        write(control.parent / "run.json", {**identity, "token": "owned"})
        write(instance_path, {"offline": seat})
        method = "game.load" if prior_load else "status"
        write(control, {"event": "request", "method": method, "time": "before"})
        identity["recording_start"] = closed_recording_start(instance_path, "offline", identity)
        write(p.data / "eden.json", identity)
        write(p.run / "state/lifecycle.json", {"phase": "up", "claimed": True, "token": "owned",
                                                "instances": [{"key": "offline", "profile": str(profile), "socket": seat["socket"]}]})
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
        for case in ("first", "already-loaded", "two-loads", "bad-spool", "resume-reused",
                     "trace-already-on", "other-native-boot"):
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
                if case == "trace-already-on":
                    receipt["witness"] = "trace"
                    receipt["chord"].update(chord="already on", requalified=True, stock={"opening": True})
                    self.assertEqual(routes._bridge_on_receipt_qualifies(
                        receipt, receipt["chord"]["event"], receipt["capture"]["port"]), BOOT)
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


    def stopped_restore(self, p, backend):
        if backend == "eden":
            from eden_checkout import restore_private
            restore_private(p.run, p.root, p.ctx.on, stopped=p.card.parents[3])
        else:
            from console_session import Console
            ownership = Mock()
            session = SimpleNamespace(out=p.root, baseline=p.data, rig=ownership,
                history=[{"stage": "launched"}], sd=lambda: nullcontext(p.disk),
                done=lambda stage: stage in {"baseline", "game-closed-sd-only"})
            Console.restore(session)
            ownership._owned.assert_called_once_with()

    def terminal_profile(self, backend, before):
        raw = {"verified": VIRGIN, "absent": None, "legacy": None, "refused": b'{"foreign":1}'}[before]
        if backend == "switch":
            p = self.profile(physical=True)
            if before != "legacy":
                self.publish(p, raw)
            return p

        from console_observe import Observations
        p, control, receipt = self.eden_profile()
        if before != "legacy":
            with control.open("a") as log:
                log.write(json.dumps({"event": "request", "method": "game.load", "time": "load"}) + "\n")
            if raw is not None:
                (p.card / INDEX).write_bytes(raw)
            io = SimpleNamespace(read=lambda *_: sample(BOOT))
            with patch.object(routes, "BridgePickerIO", return_value=io), patch.object(
                    Observations, "file_digest", return_value=sha(raw) if raw is not None else None) as observed:
                p.ctx.runner.session_checks.admit_recording_startup(p.ctx, receipt)
            observed.assert_called_once_with(INDEX, allow_absent=True)
        return p

    def test_terminal_preserves_unqualified_index_before_any_reservation(self):
        foreign = json.loads(VIRGIN)
        foreign["active"]["cpu"] = "macro-foreign"
        raw = json.dumps(foreign).encode()
        for backend in ("eden", "switch"):
            for first in ("verified", "absent", "refused", "legacy"):
                with self.subTest(backend=backend, first=first):
                    p = self.terminal_profile(backend, first)
                    (p.card / INDEX).write_bytes(raw)
                    # A generic row read or preclose observation is no authority to remove it.
                    fixtures.record_owned(p.data, "unrelated:before", INDEX, sha(raw))
                    write(p.data / "preclose.json", {INDEX: sha(raw)})
                    self.assertFalse(batch.journal(p.ctx).exists())
                    refusal = "pre-dispatch collision" if first == "refused" else "unqualified closed recording index"
                    with self.assertRaisesRegex(RuntimeError, refusal):
                        self.stopped_restore(p, backend)
                    self.assertEqual((p.card / INDEX).read_bytes(), raw)
                    self.assertFalse((p.data / "terminal-removed" / INDEX).exists())

    def test_terminal_retains_unknown_index_companions_even_if_primary_matches(self):
        for backend in ("eden", "switch"):
            with self.subTest(backend=backend):
                p = self.terminal_profile(backend, "verified")
                companion = {INDEX + ".tmp": b"unqualified transaction bytes", INDEX + ".bak": VIRGIN}
                for name, raw in companion.items():
                    (p.card / name).write_bytes(raw)
                with self.assertRaisesRegex(RuntimeError, r"unqualified closed recording index.*[.]bak.*[.]tmp"):
                    self.stopped_restore(p, backend)
                self.assertEqual({name: (p.card / name).read_bytes() for name in companion}, companion)
                self.assertEqual((p.card / INDEX).read_bytes(), VIRGIN)
                self.assertFalse((p.data / "terminal-removed" / INDEX).exists())

    def accepted_edit(self, p, role, identifier, clock):
        path = p.card / INDEX
        previous = batch.index_doc(path.read_bytes() if path.exists() else None)
        changed = deepcopy(previous)
        start = identifier + "-start"
        changed["active"][role] = identifier
        changed["chord_notice_seen"] = True
        for kind, name, offset in (("save", start, 0), ("macro", identifier, 2)):
            changed["last_used"][kind][name] = clock + offset
            changed["hot"][kind].insert(0, name)
        raw = json.dumps(changed).encode()
        (p.card / INDEX).write_bytes(raw)
        batch.recorded_index(p.ctx, previous, raw, role, identifier, start)
        files, native = self.bridge(p)
        with files, native:
            batch.index_receipt(p.ctx, "record-" + role, expected=raw)
        return raw

    def test_terminal_archives_qualified_startup_or_first_native_creation(self):
        for backend in ("eden", "switch"):
            for first in ("verified", "absent"):
                with self.subTest(backend=backend, first=first):
                    p = self.terminal_profile(backend, first)
                    if first == "absent":
                        self.reserve(p)
                        expected = self.accepted_edit(p, "player", "take-player", 100)
                    else:
                        self.assertFalse(batch.journal(p.ctx).exists())
                        expected = VIRGIN
                    self.stopped_restore(p, backend)
                    self.assertFalse((p.card / INDEX).exists())
                    self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), expected)

    def test_terminal_and_next_reservation_reject_generic_index_authority(self):
        paths = ("combos/next.json",)
        for backend in ("eden", "switch"):
            for first in ("verified", "absent"):
                for qualified in (False, True):
                    with self.subTest(backend=backend, first=first, qualified=qualified):
                        p = self.terminal_profile(backend, first)
                        self.reserve(p)
                        if qualified:
                            raw = self.accepted_edit(p, "player", "take-player", 100)
                            self.reserve(p, label="later", paths=paths)
                            self.assertEqual(batch.load(p.ctx)["files"][paths[0]]["index_before_sha"], sha(raw))
                            self.stopped_restore(p, backend)
                            self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), raw)
                        else:
                            raw = b'{"active":{"player":"foreign"}}'
                            (p.card / INDEX).write_bytes(raw)
                            files, native = self.bridge(p)
                            with files, native:
                                batch.index_receipt(p.ctx, "unqualified")
                            previous = batch.journal(p.ctx).read_bytes()
                            with self.assertRaisesRegex(RuntimeError, "Recording index changed before dispatch"):
                                self.reserve(p, label="later", paths=paths)
                            self.assertEqual(batch.journal(p.ctx).read_bytes(), previous)
                            with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision"):
                                self.stopped_restore(p, backend)
                            self.assertEqual((p.card / INDEX).read_bytes(), raw)
                            self.assertFalse((p.data / "terminal-removed").exists())
                        p.ctx.play.assert_not_called()

    def test_terminal_preserves_late_startup_without_a_second_reservation(self):
        for backend in ("eden", "switch"):
            with self.subTest(backend=backend):
                p = self.terminal_profile(backend, "legacy")
                self.reserve(p)
                self.publish(p)
                with self.assertRaisesRegex(RuntimeError, "unqualified closed recording index"):
                    self.stopped_restore(p, backend)
                self.assertEqual((p.card / INDEX).read_bytes(), VIRGIN)
                self.assertFalse((p.data / fixtures.RECORDING_STARTUP).exists())
                self.assertFalse((p.data / "terminal-removed").exists())

    def test_terminal_archives_only_the_qualified_discard_notice(self):
        import session_discard as discard

        for case in ("known", "foreign-before", "companion-before", "changed-type", "duplicate-key", "new-connection"):
            with self.subTest(case=case):
                p = self.terminal_profile("eden", "verified")
                path = p.card / INDEX
                companions = {p.card / name: name.encode() for name in batch.RECORDING_INDEX_COMPANIONS}
                if case == "foreign-before":
                    path.write_bytes(b'{"active":{"player":null,"cpu":"foreign"}}')
                if case == "companion-before":
                    for companion, contents in companions.items():
                        companion.write_bytes(contents)
                after = {**json.loads(path.read_bytes()), "chord_notice_seen": True}
                if case == "changed-type":
                    after["loop"]["player"] = True
                raw = json.dumps(after).encode()
                if case == "duplicate-key":
                    raw = b'{"chord_notice_seen":false,' + raw[1:]
                p.ctx.play.side_effect = lambda *_args, **_kwargs: path.write_bytes(raw)
                p.ctx.check_stop = Mock()
                idle = {"scene": "training", "open": "0", "recording.popup.open": "0", **discard.IDLE}
                ready = discard.MenuSample(idle, (BOOT, 0, 1))
                replies = [
                    (0, idle),
                    (0, {**idle, "notice.header": "Recording", "notice.body": discard.REMINDER}),
                    (0, {**idle, "notice.body": ""}),
                    (int(case == "new-connection"), {**idle, "notice.body": ""}),
                    (0, {**idle, "notice.body": ""}),
                ]
                io = SimpleNamespace(read=Mock(side_effect=[
                    SimpleNamespace(block={"boot": BOOT, "rev": rev}, connection=connection, values=values)
                    for rev, (connection, values) in enumerate(replies, 2)]))
                files, native = self.bridge(p)
                with (files, native, patch.object(discard, "file_bytes", side_effect=lambda *a, **kw: self.raw(p, *a, **kw)),
                      patch.object(discard, "take", return_value=nullcontext(Mock())), patch.object(discard, "save")):
                    census = lambda _: {INDEX: sha(path.read_bytes())}
                    if case == "known":
                        discard.prepare_notice(p.ctx, ready, io, census)
                        p.ctx.play.assert_called_once_with("play-player", among=("play-player", "play-cpu"))
                    else:
                        with self.assertRaisesRegex(RuntimeError, {
                            "foreign-before": "differs from the baseline", "changed-type": "changed another",
                            "companion-before": "transaction path occupied", "duplicate-key": "duplicate fields",
                            "new-connection": "discontinuity",
                        }[case]):
                            discard.prepare_notice(p.ctx, ready, io, census)
                if case == "known":
                    self.stopped_restore(p, "eden")
                    self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), raw)
                    self.assertFalse(path.exists())
                else:
                    if case in ("foreign-before", "companion-before"):
                        p.ctx.play.assert_not_called()
                    with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision|unqualified closed recording index"):
                        self.stopped_restore(p, "eden")
                    self.assertTrue(path.exists())
                    self.assertFalse((p.data / "terminal-removed").exists())
                    if case == "companion-before":
                        self.assertEqual({name: name.read_bytes() for name in companions}, companions)

    def test_terminal_binds_to_latest_qualified_native_edit_on_both_backends(self):
        for backend in ("eden", "switch"):
            for closed_value in ("latest", "stale", "foreign"):
                with self.subTest(backend=backend, closed_value=closed_value):
                    p = self.terminal_profile(backend, "verified")
                    stale = self.accepted_edit(p, "player", "take-player", 100)
                    if backend == "switch":
                        cold = p.run / "boot-2"
                        cold.mkdir()
                        p.ctx.runner.session_checks = RowChecks(p.data, cold, None)
                    latest = self.accepted_edit(p, "cpu", "take-cpu", 200)
                    if closed_value == "latest":
                        self.stopped_restore(p, backend)
                        self.assertFalse((p.card / INDEX).exists())
                        self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), latest)
                    else:
                        raw = stale if closed_value == "stale" else b'{"active":{"cpu":"foreign"}}'
                        (p.card / INDEX).write_bytes(raw)
                        # A bare receipt may support a row's live observations but may never
                        # replace the exact prior terminal witness.
                        files, native = self.bridge(p)
                        with files, native:
                            batch.index_receipt(p.ctx, "unqualified")
                        with self.assertRaisesRegex(RuntimeError, "unqualified closed recording index"):
                            self.stopped_restore(p, backend)
                        self.assertEqual((p.card / INDEX).read_bytes(), raw)

    def test_terminal_retries_after_an_acknowledgement_is_lost_removing_qualified_index(self):
        p = self.terminal_profile("switch", "verified")
        latest = self.accepted_edit(p, "player", "take-player", 100)
        delete = p.disk.delete

        def lost_ack(name):
            self.assertTrue(name.endswith("/" + INDEX))
            delete(name)
            raise OSError("lost delete acknowledgement")

        with patch.object(p.disk, "delete", side_effect=lost_ack), self.assertRaisesRegex(OSError, "lost delete"):
            self.stopped_restore(p, "switch")
        self.assertFalse((p.card / INDEX).exists())
        self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), latest)
        self.stopped_restore(p, "switch")
        self.assertEqual((p.data / "terminal-removed" / INDEX).read_bytes(), latest)

    def entry_hooks(self, stack, module, profile):
        files, native = self.bridge(profile)
        stack.enter_context(files)
        stack.enter_context(native)
        if hasattr(module, "file_bytes"):
            stack.enter_context(patch.object(module, "file_bytes", batch.file_bytes))
        if hasattr(module, "training"):
            stack.enter_context(patch.object(module, "training"))
        if hasattr(module, "require_roster"):
            stack.enter_context(patch.object(module, "require_roster"))

    def pilot_entry(self, stack, module, p):
        # Use the real owned-Eden admission and pre-title index custody.
        profile = p.card.parents[3]
        seat = {"key": p.ctx.on, "profile": str(profile), "socket": "eden-owned"}
        p.ctx.instance.update(seat)
        token = "owned-pilot"
        write(p.run / "state/instances.json", {p.ctx.on: seat})
        write(p.run / "state/lifecycle.json", {
            "phase": "up", "claimed": True, "token": token, "instances": [seat],
        })
        write(p.run / "state/fixture-checkout.json", {
            "session": str(p.root), "instance": p.ctx.on, "token": token,
        })
        write(p.data / "eden.json", {"profile": str(profile), "instance": p.ctx.on})
        p.ctx.runner.session_checks = EdenRowChecks(p.ctx.runner, p.root, p.ctx.on)
        pins = {}
        for name in module.PINS:
            raw = name.encode("ascii")
            path = profile / "user/sdmc" / module.PLUGINS / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
            pins[name] = sha(raw)
        stack.enter_context(patch.object(module, "PINS", pins))
        stack.enter_context(patch.object(module, "_training_boot", return_value=BOOT))
        stack.enter_context(patch.object(module.film, "fullscreen"))
        stack.enter_context(patch.object(module.deluxe_picture, "observer",
                                         return_value=lambda: SimpleNamespace(page=module.HIDDEN)))

    def test_published_main_catalog_fresh_rows(self):
        # Empty profile plus real startup witness for each independent row probe.
        # A documented row dependency must refuse here until its actual preceding row ran.
        matrix = {
            "recordings-training": ("title-to-Training boundary", None, None),
            "recording-hot-five": ("refuses missing six-macro original", ValueError, "six original macro IDs"),
            "recording-first-reminder": ("reserves first Reminder outputs", None, "first-reminder"),
            "recording-file-active": ("refuses missing Player receipt", KeyError, "player"),
            "recording-file-indicators": ("refuses missing Player receipt", KeyError, "player"),
            "recording-missing-start": ("refuses missing stationary Player receipt", KeyError, "player"),
            "recording-popup-roles": ("enters popup capture with no recording write", None, None),
            "recording-player-take": ("reserves Player outputs", None, "record-player"),
            "recording-player-replay": ("refuses missing Player take", KeyError, "player"),
            "recording-cpu-take": ("reserves CPU outputs", None, "record-cpu"),
            "recording-mash-interrupt": ("refuses missing run-owned roles", KeyError, "player"),
            "recording-joint": ("refuses missing run-owned roles", KeyError, "player"),
            "recording-chain": ("refuses missing Player/CPU takes", KeyError, "player"),
            "recording-live-combo": ("reserves named Combo output", None, "recording-live-combo"),
            "recording-combo-grade": ("refuses missing linked Combo receipt", KeyError, "combo"),
            "recording-mismatch": ("refuses missing Player mismatch donor", KeyError, "player"),
            "recording-edit-placement": ("admits the verified index before reset", None, None),
            "recording-other-fighter": ("refuses missing pinned Mario Combo", RuntimeError, "lacks its run-owned"),
            "recording-combo-connections": ("refuses missing pinned Kirby Combo", RuntimeError, "lacks its run-owned"),
            "recording-drill-footer": ("refuses missing pinned Kirby Combo", RuntimeError, "lacks its run-owned"),
            "record-pilot-capture": ("reserves owned Pilot capture outputs", None, "record-pilot-capture"),
            "record-pilot-play-refusal": ("refuses missing same-boot Pilot capture", FileNotFoundError,
                                          "record-pilot-capture-dependency[.]json"),
        }
        rows = json.loads((HERE / "rows.json").read_bytes())["rows"]
        catalog = json.loads((HERE / "catalog.json").read_bytes())["procedures"]
        self.assertEqual({row["id"] for row in rows}, matrix.keys())
        self.assertLessEqual({entry["row"] for entry in catalog}, matrix.keys())
        for row in rows:
            name = row["id"]
            status, error, expected = matrix[name]
            with self.subTest(row=name), ExitStack() as stack:
                pilot = name in ("record-pilot-capture", "record-pilot-play-refusal")
                p = self.profile(owned=pilot)
                self.publish(p)
                step = row["steps"][0]
                module_name, action = step["run"].split(":")
                module = importlib.import_module(module_name.removesuffix(".py"))
                self.entry_hooks(stack, module, p)
                if pilot:
                    self.pilot_entry(stack, module, p)
                if name == "record-pilot-capture":
                    stack.enter_context(patch.object(module, "temporary_option", side_effect=BoundaryReached))
                if name == "recordings-training":
                    stack.enter_context(patch.object(routes, "parity_main", side_effect=BoundaryReached))
                elif name == "recording-popup-roles":
                    stack.enter_context(patch.object(module, "take", side_effect=BoundaryReached))
                elif name in ("recording-player-take", "recording-cpu-take"):
                    stack.enter_context(patch.object(routes, "_fetch_settings", side_effect=BoundaryReached))
                elif name == "recording-first-reminder":
                    stack.enter_context(patch.object(module, "training_epoch", side_effect=BoundaryReached))
                elif name in ("recording-missing-start", "recording-combo-grade"):
                    stack.enter_context(patch.object(module, "training_epoch", return_value=nullcontext()))
                    if name == "recording-combo-grade":
                        stack.enter_context(patch.object(module, "roster_checkout", return_value=nullcontext()))
                elif name == "recording-live-combo":
                    stack.enter_context(patch.object(routes, "_fetch_settings", return_value=b'{"menu":{}}'))
                    stack.enter_context(patch.object(module, "controls", side_effect=BoundaryReached))
                elif name == "recording-edit-placement":
                    stack.enter_context(patch.object(routes, "_fetch_settings", return_value=b'{"menu":{}}'))
                    stack.enter_context(patch.object(module, "take", return_value=nullcontext()))
                    anchor = SimpleNamespace(values={"place.role": "p1"})
                    stack.enter_context(patch.object(module, "picker_menu", return_value=anchor))
                    stack.enter_context(patch.object(module, "reset", side_effect=BoundaryReached))
                elif name in ("recording-mash-interrupt", "recording-joint"):
                    stack.enter_context(patch.object(module, "index", return_value=json.loads(VIRGIN)))
                run = getattr(module, action)
                if error:
                    with self.assertRaisesRegex(error, expected):
                        run(p.ctx, **step.get("args", {}))
                else:
                    with self.assertRaises(BoundaryReached):
                        run(p.ctx, **step.get("args", {}))
                actual = batch.load(p.ctx)["files"]
                if expected and error is None:
                    self.assertEqual({item["row"] for item in actual.values()}, {expected})
                    self.assertEqual(actual[INDEX]["before_sha"], sha(VIRGIN))
                    if name == "record-pilot-capture":
                        take_paths = {*TAKE, INDEX}
                        self.assertEqual(set(actual), take_paths | {
                            path + suffix for path in take_paths for suffix in (".tmp", ".bak")
                        })
                else:
                    self.assertEqual(actual, {})
                p.ctx.play.assert_not_called()
                p.ctx.press.assert_not_called()
                p.ctx.call.assert_not_called()
                print(f"fresh dry {name}: {status}", flush=True)
