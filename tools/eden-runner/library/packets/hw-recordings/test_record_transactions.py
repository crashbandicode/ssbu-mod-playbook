"""Reservation and stopped-checkout regression cases for native recording transactions."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]
import console_fixtures as fixtures
from console_rows import terminal_footprint
from eden_checkout import ProfileFiles
import record_drills
import record_notices
import record_placement
import record_take
import recording_batch as batch


INDEX = "recording-index.json"
INDEX_BYTES = b'{"active":{"player":"original","cpu":null}}'
TAKE = ("macros/macro-1.json", "macros/macro-1.pos", "saves/macro-1-start.json")


def companions(path):
    return {path + ".tmp", path + ".bak"}


class RecordingTransactions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.card = self.root / "card"
        self.card.mkdir()
        self.disk = ProfileFiles(self.card)
        self.boot = self.root / "boot"
        self.boot.mkdir()
        self.data = self.root / "baseline"
        self.log = self.root / "bridge.log"
        row_dir = self.root / "packet/out/row"
        row_dir.mkdir(parents=True)
        self.ctx = SimpleNamespace(
            runner=SimpleNamespace(out=row_dir.parent, boot_directory=self.boot),
            row_dir=row_dir, instance={"bridge_log": str(self.log)}, check_stop=lambda: None,
            play=Mock(),
        )
        self.requests = self.enterContext(patch.object(
            record_take.routes, "_spool_file", side_effect=self.reply))

    def reply(self, ctx, request, payload):
        self.assertIs(ctx, self.ctx)
        self.assertEqual(request, "bridge-file.req")
        name = payload.decode("ascii").removesuffix("\n")
        path = self.card / name
        if path.is_file():
            raw = path.read_bytes()
            mirror = self.root / "bridge/files" / name
            mirror.parent.mkdir(parents=True, exist_ok=True)
            mirror.write_bytes(raw)
            line = (f"[Bridge] file_end name={name} bytes={len(raw)} "
                    f"sha256={hashlib.sha256(raw).hexdigest()} result=ok mirrored=true")
        else:
            line = f"[Bridge] req file result=error reason=read name={name} error=Result code: 514"
        with self.log.open("a", encoding="utf-8") as output:
            output.write(line + " frame=1 wall=1\n")

    def put(self, path, raw):
        target = self.card / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(raw)

    def admit(self):
        snapshot = fixtures.checkout(self.disk, self.data)
        originals = {path: info["sha256"] for path, info in snapshot["files"].items()}
        (self.boot / "parity-session.json").write_text(json.dumps({"file_inventory": originals}))
        return originals

    def files(self):
        return batch.load(self.ctx)["files"]

    def test_rejected_record_index_blocks_stopped_checkout_before_payload_removal(self):
        from console_session import Console

        self.boot = self.root / "rig"
        self.boot.mkdir()
        self.ctx.runner.boot_directory = self.boot

        self.put(INDEX, INDEX_BYTES)
        originals = self.admit()
        batch.reserve(self.ctx, "first-reminder", TAKE, originals)
        before = batch.index_doc(INDEX_BYTES)
        for path in TAKE:
            self.put(path, b"unclaimed native output")
        rejected = json.dumps({"active": {"player": "macro-1"}, "chord_notice_seen": True,
                               "hot": {"save": ["macro-1-start"], "macro": ["macro-1"]},
                               "last_used": {"save": {"macro-1-start": 100}, "macro": {"macro-1": 101}}}).encode()
        for raw, error in ((rejected, "native use timestamps"), (b"not JSON", "Expecting value"),
                           (b'{"last_used":[]}', "Invalid recording index last_used")):
            with self.subTest(error=error):
                self.put(INDEX, raw)
                with self.assertRaisesRegex((RuntimeError, ValueError), error):
                    batch.recorded_index(self.ctx, before, raw, "player", "macro-1", "macro-1-start")
                state = fixtures.inventory(self.disk)
                session = Mock(out=self.root, baseline=self.data, history=[])
                session.sd.return_value = nullcontext(self.disk)
                with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision"):
                    Console.restore(session)
                self.assertIn(hashlib.sha256(raw).hexdigest(), fixtures.terminal_collisions(self.boot)[INDEX])
                self.assertEqual(fixtures.inventory(self.disk), state)
                self.assertFalse((self.data / "terminal-removed").exists())
                self.assertEqual({entry["state"] for entry in self.files().values()}, {"reserved"})
                self.assertEqual(batch.shared_owners(self.ctx), {})

    def test_reserve_all_named_outputs_and_companions(self):
        paths = (*TAKE, "combos/combo-1.json", "sequences/sequence-1.json", INDEX)
        batch.reserve(self.ctx, "first", paths[:-1], self.admit())
        expected = set(paths).union(*(companions(path) for path in paths))
        self.assertEqual(set(self.files()), expected)
        self.assertEqual({item["state"] for item in self.files().values()}, {"reserved"})
        self.assertEqual({call.args[2].decode().strip() for call in self.requests.call_args_list},
                         expected)
        self.assertEqual(terminal_footprint(self.data, self.boot), expected)

    def test_sidecar_conflict_rejects_entire_batch_before_journaling(self):
        inherited = "macros/inherited.pos.bak"
        self.put(inherited, b"inherited")
        originals = self.admit()
        (self.card / inherited).unlink()
        live = "saves/live.json.tmp"
        self.put(live, b"foreign native output")
        claimed = "combos/claimed.json.bak"
        batch.mark_shared(self.ctx, {claimed: hashlib.sha256(b"peer").hexdigest()})
        reserved = "sequences/elsewhere.json.tmp"
        batch.write(self.ctx, {"files": {reserved: {"row": "peer", "state": "reserved",
                                                    "restore": "remove-owned"}}, "roles": {}})
        original_journal = batch.journal(self.ctx).read_bytes()
        for sidecar in (inherited, live, claimed, reserved):
            with self.subTest(sidecar=sidecar):
                primary = sidecar.rsplit(".", 1)[0]
                with self.assertRaisesRegex(RuntimeError, re.escape(sidecar)):
                    batch.reserve(self.ctx, "blocked", (TAKE[0], primary), originals)
                self.assertEqual(batch.journal(self.ctx).read_bytes(), original_journal)
        self.assertEqual((self.card / live).read_bytes(), b"foreign native output")

    def test_unreserved_live_root_index_cannot_be_adopted_on_first_use(self):
        originals = self.admit()
        self.put(INDEX, INDEX_BYTES)
        with self.assertRaisesRegex(RuntimeError, "differs from the baseline"):
            batch.reserve(self.ctx, "first", TAKE, originals)
        self.assertFalse(batch.journal(self.ctx).exists())
        self.assertEqual((self.card / INDEX).read_bytes(), INDEX_BYTES)

    def test_competing_intent_and_case_aliases_refuse_before_reservation(self):
        self.put(INDEX, INDEX_BYTES)
        originals = self.admit()
        intent = self.boot / "parity-file-intents.json"
        for path in (INDEX.upper(), TAKE[0].upper() + ".TMP"):
            with self.subTest(path=path):
                intent.write_text(json.dumps({path: {"row": "peer"}}))
                with self.assertRaisesRegex(RuntimeError, "conflicting|overlap"):
                    batch.reserve(self.ctx, "record-player", TAKE, originals)
                self.assertFalse(batch.journal(self.ctx).exists())
        intent.unlink()
        alias = TAKE[0].upper() + ".BAK"
        batch.write(self.ctx, {"files": {alias: {"row": "other", "state": "reserved"}}})
        saved = batch.journal(self.ctx).read_bytes()
        with self.assertRaisesRegex(RuntimeError, "differently cased reservation"):
            batch.reserve(self.ctx, "record-player", TAKE, originals)
        self.assertEqual(batch.journal(self.ctx).read_bytes(), saved)

    def test_successive_rows_can_reuse_clean_root_companions(self):
        self.put(INDEX, INDEX_BYTES)
        originals = self.admit()
        for row, primary in (("first", TAKE[0]), ("second", "combos/combo-1.json")):
            with self.subTest(row=row):
                batch.reserve(self.ctx, row, (primary,), originals)
        primaries = (TAKE[0], "combos/combo-1.json", INDEX)
        expected = set(primaries).union(*(companions(path) for path in primaries))
        self.assertEqual(set(self.files()), expected)
        self.assertEqual((self.card / INDEX).read_bytes(), INDEX_BYTES)

        sidecar = INDEX + ".tmp"
        self.put(sidecar, b"still in use")
        previous = batch.journal(self.ctx).read_bytes()
        with self.assertRaisesRegex(RuntimeError, re.escape(sidecar)):
            batch.reserve(self.ctx, "third", ("sequences/sequence-1.json",), originals)
        self.assertEqual(batch.journal(self.ctx).read_bytes(), previous)

    def training_menu(self, _io, _until):
        return record_take.routes.native_picker.Sample({
            "name": "tr.menu", "schema": "tr.menu/1", "rev": 1,
            "filtered": False, "boot": "recording-test", "values": {
                "scene": "training", "open": "0", "keyboard": "0", "place.phase": "idle",
                "recording.capture.role": "", "recording.popup.open": "0",
                "recording.popup.role": "player", "playback.indicator": "",
            },
        }, 0)

    def qualify_early_take_reservation(self):
        paths = (*TAKE, INDEX)
        self.assertEqual(set(self.files()), set(paths).union(*(companions(path) for path in paths)))
        self.assertEqual({entry["state"] for entry in self.files().values()}, {"reserved"})

    @contextmanager
    def record_context(self, cue, *, after_setup=None):
        def setup(*_):
            self.qualify_early_take_reservation()
            if after_setup is not None:
                after_setup()

        def read_menu(provider, _timeout):
            self.assertEqual(provider, "tr.menu")
            return self.training_menu(None, None)

        io = Mock(ctx=self.ctx)
        io.read.side_effect = read_menu
        with (patch.object(record_take, "training"),
              patch.object(record_take, "require_roster", return_value=(8, 2)),
              patch.object(record_take, "contact_setup", side_effect=setup),
              patch.object(record_take, "controls", return_value={"attack": "a"}),
              patch.object(record_take, "temporary_record_role", return_value=nullcontext("player")),
              patch.object(record_take.routes, "BridgePickerIO", return_value=io),
              patch.object(record_take, "take", return_value=nullcontext(cue)),
              patch.object(record_take.routes, "_fetch_settings", return_value=b"settings"),
              patch.object(record_take, "save")):
            yield io

    def record_until_chord(self):
        def observe_at_dispatch(chord, **_):
            self.assertEqual(chord, "record-player")
            self.at_dispatch = self.files()
            self.index_at_dispatch = ((self.card / INDEX).read_bytes()
                                      if (self.card / INDEX).exists() else None)
            raise InterruptedError("interrupted at Record")

        self.ctx.play.side_effect = observe_at_dispatch
        with self.record_context(Mock()), self.assertRaisesRegex(InterruptedError, "interrupted at Record"):
            record_take.record(self.ctx, "player")
        self.ctx.play.assert_called_once()

    def test_record_keeps_inherited_index_and_reserves_its_companions_before_chord(self):
        self.put(INDEX, INDEX_BYTES)
        self.admit()
        self.record_until_chord()
        self.assertEqual(self.index_at_dispatch, INDEX_BYTES)
        self.assertLessEqual(companions(INDEX), self.at_dispatch.keys())
        self.assertEqual(self.at_dispatch[INDEX]["restore"], "baseline")
        self.assertEqual(self.at_dispatch[INDEX]["before_sha"], hashlib.sha256(INDEX_BYTES).hexdigest())
        self.assertNotIn(INDEX, batch.shared_owners(self.ctx))

    def test_output_readback_keeps_index_receipt_for_the_next_reservation(self):
        originals = self.admit()
        batch.reserve(self.ctx, "record-player", TAKE, originals)
        index = b'{"active":{"player":"take"}}'
        self.put(INDEX, index)
        for path in TAKE:
            self.put(path, b"owned")
        batch.readback(self.ctx, TAKE, validate=lambda _: batch.index_receipt(
            self.ctx, "record-player", expected=index))
        expected = hashlib.sha256(index).hexdigest()
        self.assertEqual(self.files()[INDEX]["preclose_sha"], expected)
        batch.reserve(self.ctx, "next", ["macros/next.json"], originals)
        self.assertEqual(self.files()["macros/next.json"]["index_before_sha"], expected)

    def test_record_reserves_missing_index_and_its_companions_before_chord(self):
        self.admit()
        self.record_until_chord()
        self.assertIsNone(self.index_at_dispatch)
        self.assertLessEqual(companions(INDEX), self.at_dispatch.keys())
        self.assertEqual(self.at_dispatch[INDEX]["restore"], "baseline")
        self.assertIsNone(self.at_dispatch[INDEX]["before_sha"])

    def test_record_rechecks_reservation_after_the_film_cue(self):
        self.admit()
        sidecar = TAKE[1] + ".bak"

        def cue(_label):
            self.put(sidecar, b"unexplained bytes")

        with self.record_context(cue), self.assertRaisesRegex(RuntimeError, re.escape(sidecar)):
            record_take.record(self.ctx, "player")
        self.ctx.play.assert_not_called()
        self.assertEqual((self.card / sidecar).read_bytes(), b"unexplained bytes")

    def test_first_reminder_reserves_before_crop_and_rechecks_before_record(self):
        self.admit()
        sidecar = TAKE[2] + ".tmp"

        def crop(*_):
            self.qualify_early_take_reservation()
            return nullcontext()

        def cue(_label):
            self.put(sidecar, b"unexplained bytes")

        with (patch.object(record_notices, "training"),
              patch.object(record_notices, "require_roster", return_value=(8, 2)),
              patch.object(record_notices.routes, "BridgePickerIO"),
              patch.object(record_notices.routes, "_tr_current", side_effect=self.training_menu),
              patch.object(record_notices, "temporary_option", side_effect=crop),
              patch.object(record_notices, "contact_setup"),
              patch.object(record_notices, "temporary_record_role", return_value=nullcontext("player")),
              patch.object(record_notices, "take", return_value=nullcontext(cue)),
              self.assertRaisesRegex(RuntimeError, re.escape(sidecar))):
            record_notices.first_reminder(self.ctx)
        self.ctx.play.assert_not_called()
        self.assertEqual((self.card / sidecar).read_bytes(), b"unexplained bytes")

    def test_live_combo_reserves_before_setup_and_rechecks_before_the_applet(self):
        self.admit()
        self.ctx.press = Mock()
        output = "combos/combo-1.json"
        sidecar = output + ".tmp"

        def option(*_):
            self.assertEqual(set(self.files()), {output, INDEX} | companions(output) | companions(INDEX))
            return nullcontext()

        def focus(*_):
            self.put(sidecar, b"unexplained bytes")

        with (patch.object(record_drills, "training"),
              patch.object(record_drills, "require_roster", return_value=(8, 2)),
              patch.object(record_drills, "new_name", return_value="combo-1"),
              patch.object(record_drills, "controls", return_value={"attack": "a"}),
              patch.object(record_drills.routes, "BridgePickerIO"),
              patch.object(record_drills.routes, "_tr_current", side_effect=self.training_menu),
              patch.object(record_drills, "roster_checkout", return_value=nullcontext()),
              patch.object(record_drills, "temporary_option", side_effect=option),
              patch.object(record_drills, "change"),
              patch.object(record_drills, "positive_contact"),
              patch.object(record_drills, "section"),
              patch.object(record_drills, "at", side_effect=focus),
              patch.object(record_drills, "take", return_value=nullcontext(Mock())),
              patch.object(record_drills.routes, "_fetch_settings", return_value=b"settings"),
              patch.object(record_drills, "save"),
              patch.object(record_drills, "keyboard_cursor") as keyboard,
              self.assertRaisesRegex(RuntimeError, re.escape(sidecar))):
            record_drills.saved(self.ctx)
        self.ctx.press.assert_not_called()
        keyboard.assert_not_called()
        self.assertEqual((self.card / sidecar).read_bytes(), b"unexplained bytes")

    def test_aborted_checkout_archives_sidecars_before_removing_them(self):
        private = "macros/private.json"
        self.put(private, b"unrelated original")
        self.put(INDEX, INDEX_BYTES)
        originals = self.admit()
        batch.reserve(self.ctx, "record-player", TAKE, originals)
        outputs = {
            TAKE[0] + ".tmp": b"interrupted macro",
            TAKE[1] + ".bak": b"retained track",
            TAKE[2] + ".tmp": b"interrupted start",
            INDEX + ".bak": b"retained index",
        }
        for path, raw in outputs.items():
            self.put(path, raw)

        delete = self.disk.delete

        def verify_archive_first(remote):
            path = remote.removeprefix(fixtures.ROOT + "/")
            archived = self.data / "terminal-removed" / path
            self.assertEqual(archived.read_bytes(), outputs[path])
            delete(remote)

        declared = terminal_footprint(self.data, self.boot)
        with patch.object(self.disk, "delete", side_effect=verify_archive_first) as remove:
            fixtures.restore(self.disk, self.data, declared)
        self.assertEqual({c.args[0] for c in remove.call_args_list},
                         {fixtures.ROOT + "/" + path for path in outputs})
        self.assertEqual((self.card / INDEX).read_bytes(), INDEX_BYTES)
        self.assertEqual((self.card / private).read_bytes(), b"unrelated original")
        self.assertTrue(all(not (self.card / path).exists() for path in outputs))

    def test_placement_reuses_prior_start_sidecars_without_suffix_chaining(self):
        start = TAKE[2]
        originals = self.admit()
        batch.reserve(self.ctx, "record-player", (start,), originals)
        self.put(start, b"owned start")
        batch.readback(self.ctx, (start,))
        previous = set(self.files())
        self.assertLessEqual(companions(start), previous)

        record_placement.reserve_transaction_files(self.ctx, start)

        self.assertEqual(set(self.files()), previous)
        self.assertEqual(self.files()[start]["state"], "created")
        self.assertEqual({self.files()[path]["state"] for path in companions(start)}, {"reserved"})

    def test_placement_refuses_sidecar_reuse_without_clean_owned_start(self):
        starts = {case: f"saves/{case}.json" for case in ("unclaimed", "changed", "occupied")}
        batch.reserve(self.ctx, "record-player", tuple(starts.values()), self.admit())
        for start in starts.values():
            self.put(start, b"original start")
        batch.readback(self.ctx, (starts["changed"], starts["occupied"]))
        self.put(starts["changed"], b"foreign replacement")
        self.put(starts["occupied"] + ".tmp", b"foreign sidecar")

        previous = batch.journal(self.ctx).read_bytes()
        for case, start in starts.items():
            with self.subTest(case=case):
                with self.assertRaises(RuntimeError):
                    record_placement.reserve_transaction_files(self.ctx, start)
                self.assertEqual(batch.journal(self.ctx).read_bytes(), previous)


    def test_terminal_hardware_refuses_late_collisions_until_original_absence_returns(self):
        from console_session import Console

        rig = self.root / "rig"
        self.boot = rig / "boot-2"
        self.boot.mkdir(parents=True)
        self.ctx.runner.boot_directory = self.boot
        self.put("settings.json", b"baseline settings")
        self.put("macros/private.json", b"inherited and untouched")
        originals = self.admit()
        batch.reserve(self.ctx, "record-player", TAKE, originals)
        reserved = batch.journal(self.ctx).read_bytes()
        sidecar = TAKE[1] + ".bak"
        self.put(TAKE[0], b"foreign primary")
        self.put(sidecar, b"foreign sidecar")
        with self.assertRaisesRegex(RuntimeError, re.escape(TAKE[0])):
            batch.reserve(self.ctx, "record-player", TAKE, originals)
        self.assertEqual(batch.journal(self.ctx).read_bytes(), reserved)

        digest = hashlib.sha256(b"foreign sidecar").hexdigest()
        # Resolving the first conflict does not release the second, even if its bytes change again.
        (self.card / TAKE[0]).unlink()
        self.put(sidecar, b"third-party replacement before close")
        partial = TAKE[2] + ".tmp"
        self.put(partial, b"own incomplete transaction")
        self.put("settings.json", b"edited settings")
        before_close = fixtures.inventory(self.disk)
        session = Mock(out=self.root, baseline=self.data, history=[])
        session.sd.return_value = nullcontext(self.disk)
        with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision.*" + re.escape(sidecar)):
            Console.restore(session)
        self.assertEqual(fixtures.inventory(self.disk), before_close)
        self.assertFalse((self.data / "terminal-removed").exists())
        self.assertEqual(fixtures.terminal_collisions(rig, self.boot), {
            TAKE[0]: [hashlib.sha256(b"foreign primary").hexdigest()], sidecar: [digest],
        })
        refusal = json.loads((self.data / "restore.json").read_bytes())[-1]
        self.assertEqual(refusal["entries"][0]["observed_sha256"], [digest])

        (self.card / sidecar).unlink()
        Console.restore(session)
        self.assertEqual((self.card / "settings.json").read_bytes(), b"baseline settings")
        self.assertEqual((self.card / "macros/private.json").read_bytes(), b"inherited and untouched")
        self.assertEqual((self.data / "terminal-removed" / partial).read_bytes(), b"own incomplete transaction")
        self.assertFalse((self.data / "terminal-removed" / TAKE[0]).exists())
        self.assertFalse((self.data / "terminal-removed" / sidecar).exists())
        self.assertFalse((self.card / partial).exists())

    def test_record_refuses_first_use_index_changed_between_setup_and_dispatch(self):
        for index_at_early_check in (None, INDEX_BYTES):
            with self.subTest(index_at_early_check=index_at_early_check):
                (self.boot / "parity-session.json").unlink(missing_ok=True)
                batch.journal(self.ctx).unlink(missing_ok=True)
                (self.boot / "pre-dispatch-collisions.json").unlink(missing_ok=True)
                (self.card / INDEX).unlink(missing_ok=True)
                originals = {}
                if index_at_early_check is not None:
                    self.put(INDEX, index_at_early_check)
                    originals[INDEX] = hashlib.sha256(index_at_early_check).hexdigest()
                (self.boot / "parity-session.json").write_text(json.dumps({"file_inventory": originals}))
                foreign = b'{"active":{"player":"foreign","cpu":null}}'

                def replace_index():
                    self.assertEqual(self.files()[INDEX]["before_sha"], originals.get(INDEX))
                    self.put(INDEX, foreign)

                self.ctx.play.side_effect = AssertionError("Record dispatched with a foreign recording index")
                cue = Mock()
                with self.record_context(cue, after_setup=replace_index) as io:
                    with self.assertRaisesRegex(RuntimeError, "Recording index changed before dispatch"):
                        record_take.record(self.ctx, "player")
                cue.assert_called_once_with("start-position")
                io.read.assert_called()
                io.cursor.close.assert_called_once()
                self.ctx.play.assert_not_called()
                self.assertEqual((self.card / INDEX).read_bytes(), foreign)
                self.assertEqual(fixtures.terminal_collisions(self.boot), {INDEX: [hashlib.sha256(foreign).hexdigest()]})

    def test_different_output_cannot_adopt_an_index_after_an_unissued_reservation(self):
        from console_session import Console

        rig = self.root / "rig"
        self.boot = rig / "boot-2"
        self.boot.mkdir(parents=True)
        self.ctx.runner.session_checks = SimpleNamespace(directory=self.boot)
        self.ctx.instance["socket"] = "switch://test"
        originals = self.admit()
        batch.reserve(self.ctx, "first", (TAKE[0],), originals)
        before = batch.journal(self.ctx).read_bytes()
        self.put(INDEX, INDEX_BYTES)
        with self.assertRaisesRegex(RuntimeError, "Recording index"):
            batch.reserve(self.ctx, "second", ("combos/combo-1.json",), originals)
        self.assertEqual(batch.journal(self.ctx).read_bytes(), before)
        session = Mock(out=self.root, baseline=self.data, history=[])
        session.sd.return_value = nullcontext(self.disk)
        with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision"):
            Console.restore(session)
        self.assertEqual((self.card / INDEX).read_bytes(), INDEX_BYTES)
        self.assertFalse((self.data / "terminal-removed").exists())

    def test_admission_uses_the_last_native_receipt_even_for_a_different_output(self):
        self.put(INDEX, b'{"active":{"player":null,"cpu":null}}')
        originals = self.admit()
        batch.reserve(self.ctx, "first", (TAKE[0],), originals)
        self.put(TAKE[0], b"completed native take")
        self.put(INDEX, INDEX_BYTES)
        batch.readback(self.ctx, (TAKE[0],))
        batch.index_receipt(self.ctx, "first")
        self.put(INDEX, b'{"active":{"player":"other","cpu":null}}')
        with self.assertRaisesRegex(RuntimeError, "Recording index"):
            batch.reserve(self.ctx, "second", ("combos/combo-1.json",), originals)
        self.assertNotIn("combos/combo-1.json", self.files())
        self.assertEqual(self.files()[INDEX]["preclose_sha"], hashlib.sha256(INDEX_BYTES).hexdigest())

    def test_invalid_index_readback_does_not_advance_custody(self):
        originals = self.admit()
        batch.reserve(self.ctx, "first", (TAKE[0],), originals)
        self.put(INDEX, b"partial native JSON")
        with self.assertRaises(ValueError):
            batch.index_receipt(self.ctx, "first")
        self.assertNotIn("preclose_sha", self.files()[INDEX])
        with self.assertRaisesRegex(RuntimeError, "Recording index"):
            batch.reserve(self.ctx, "second", ("combos/combo-1.json",), originals)

    def test_index_receipt_rechecks_the_exact_native_bytes_before_advancing(self):
        originals = self.admit()
        batch.reserve(self.ctx, "first", (TAKE[0],), originals)
        self.put(INDEX, b'{"active":{"player":"foreign","cpu":null}}')
        with self.assertRaisesRegex(RuntimeError, "changed after the native write witness"):
            batch.index_receipt(self.ctx, "first", expected=INDEX_BYTES)
        self.assertNotIn("preclose_sha", self.files()[INDEX])
        self.assertIn(INDEX, fixtures.terminal_collisions(self.boot))

    def test_new_reservation_can_use_the_index_after_a_completed_native_write(self):
        originals = self.admit()
        batch.reserve(self.ctx, "record-player", (TAKE[0],), originals)
        self.put(TAKE[0], b"claimed macro")
        self.put(INDEX, INDEX_BYTES)
        batch.readback(self.ctx, (TAKE[0],))
        batch.index_receipt(self.ctx, "record-player", expected=INDEX_BYTES)

        path = "combos/combo-1.json"
        batch.reserve(self.ctx, "recording-live-combo", (path,), originals)
        batch.reserve(self.ctx, "recording-live-combo", (path,), originals)
        self.assertEqual(self.files()[INDEX]["before_sha"], hashlib.sha256(INDEX_BYTES).hexdigest())
        self.assertEqual(fixtures.terminal_collisions(self.boot), {})

    def test_first_use_index_refuses_replacement_and_witnessed_absence_until_baseline_returns(self):
        self.put(INDEX, INDEX_BYTES)
        self.put("settings.json", b"baseline settings")
        originals = self.admit()
        for actual in (b"foreign root index", None):
            if actual is None:
                (self.card / INDEX).unlink()
            else:
                self.put(INDEX, actual)
            with self.assertRaisesRegex(RuntimeError, "differs from the baseline"):
                batch.reserve(self.ctx, "first", TAKE, originals)
        self.assertFalse(batch.journal(self.ctx).exists())
        self.assertEqual(fixtures.terminal_collisions(self.boot), {
            INDEX: [hashlib.sha256(b"foreign root index").hexdigest(), None],
        })

        self.put("settings.json", b"edited settings")
        collisions = fixtures.terminal_collisions(self.boot)
        with self.assertRaisesRegex(RuntimeError, "pre-dispatch collision.*recording-index"):
            fixtures.restore(self.disk, self.data, collisions=collisions)
        self.assertFalse((self.card / INDEX).exists())
        self.assertEqual((self.card / "settings.json").read_bytes(), b"edited settings")
        self.put(INDEX, INDEX_BYTES)
        fixtures.restore(self.disk, self.data, collisions=collisions)
        self.assertEqual((self.card / INDEX).read_bytes(), INDEX_BYTES)
        self.assertEqual((self.card / "settings.json").read_bytes(), b"baseline settings")


if __name__ == "__main__":
    unittest.main()
