"""Dispatch and file-custody witnesses for the native placement row."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
import hashlib
from itertools import count
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

PACKET = Path(__file__).resolve().parent
sys.path[:0] = [str(PACKET), str(PACKET.parents[2])]
import record_placement as placement


MACRO = "macros/take.json"
TRACK = "macros/take.pos"
START = "saves/start.json"
ORIGINAL = b'{"name":"Owned","player":{"x":-47,"y":24},"cpu":{"x":40,"y":24}}'


class PlacementRig:
    def __init__(self, directory):
        self.phase = "idle"
        self.menu_open = False
        self.buttons = []
        self.files = {START: ORIGINAL, MACRO: b'{"start_save":"start"}', TRACK: b"track"}
        self.owners = {path: hashlib.sha256(raw).hexdigest() for path, raw in self.files.items()}
        self.reservations = {}
        self.title = "Owned"
        self.x = -47
        self.wrote = False
        self.lost_ack = None
        self.last_read = None
        self.inventoried = {}
        self.active = {"active": {"player": "take", "cpu": None}}
        self.boot = "fixture-boot"
        self.connection = 0
        self.ctx = Mock(row_dir=directory, press=self.press)

    def press(self, button, _ms):
        self.buttons.append(button)
        if button == "a":
            self.menu_open = False
            self.phase = {"idle":"ask", "ask":"where", "where":"spot"}[self.phase]
        elif button == "b":
            self.phase = "where" if self.phase == "spot" else "idle"
        elif button == "right":
            self.x += 1
        elif button == "plus":
            saved = json.loads(self.files[START])
            saved["player"]["x"] = self.x
            self.files[START] = json.dumps(saved).encode()
            self.wrote = True
            self.phase = "idle"
        if self.lost_ack == (button, self.phase):
            raise RuntimeError(f"Lost {button} acknowledgement")

    def menu(self, _ctx, **expected):
        state = {
            "open": str(int(self.menu_open)), "page": "recording", "row": "Change placement",
            "recording.popup.role": "player", "recording.popup.open": "0", "recording.capture.role": "",
            "playback.indicator": "",
            "place.phase": "idle" if self.phase == "idle" else "pages", "place.page": self.phase,
            "place.edit": "p1", "place.recorded": "p1",
            "place.p1": f"on {self.x} 24 standard 0", "place.cpu": "on 40 24 standard 0",
            "notice.header": "Change placement",
        }
        if self.phase == "ask":
            state["notice.body"] = (f"{self.title} · 1 macro starts here\n> Change it for its macro\n"
                                    "  Copy it for this macro\n↑ ↓ choose · A next · B cancel")
        elif self.wrote:
            state["notice.body"] = "Saved · Owned · 1 macro starts here"
        for name, value in expected.items():
            if state.get(name) != value:
                raise RuntimeError(f"Unexpected native {name}")
        return state

    def menu_sample(self, _io, _end):
        return placement.routes.native_picker.Sample(
            {"boot": self.boot, "values": self.menu(self.ctx)}, self.connection
        )

    def focus(self, _ctx, _action):
        self.menu_open = True

    def file_bytes(self, _ctx, path, missing=False):
        if self.last_read is not None:
            self.last_read(path)
        return self.files.get(path) if missing else self.files[path]

    def owned_bytes(self, _ctx, path):
        raw = self.files[path]
        if hashlib.sha256(raw).hexdigest() != self.owners[path]:
            raise RuntimeError(f"Owned bytes differ for {path}")
        return raw

    def reserve(self, _ctx, row, paths, _originals):
        self.reservations.update({path: {"row":row, "state":"reserved", "restore":"remove-owned"} for path in paths})

    def readback(self, _ctx, paths, *, expected=None, validate=None):
        files = {path: self.files[path] for path in paths}
        if expected is not None and files != expected:
            raise RuntimeError("Recording output changed before custody readback")
        if validate is not None:
            validate(files)
        self.owners.update({path: hashlib.sha256(raw).hexdigest() for path, raw in files.items()})
        return files


class PlacementCustody(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        rig = self.rig = PlacementRig(Path(stack.enter_context(TemporaryDirectory())))
        for name, value in {
            "menu": rig.menu, "file_bytes": rig.file_bytes, "owned_bytes": rig.owned_bytes,
            "index": lambda _: rig.active,
            "focus_option": rig.focus, "save": Mock(), "macros": lambda _: {"take":{"start_save":"start"}},
        }.items():
            stack.enter_context(patch.object(placement, name, value))
        stack.enter_context(patch.object(placement.routes, "BridgePickerIO", return_value=Mock(ctx=rig.ctx)))
        stack.enter_context(patch.object(placement.routes, "_tr_current", side_effect=rig.menu_sample))
        stack.enter_context(patch.object(placement.routes, "tr_close"))
        stack.enter_context(patch.object(placement.time, "sleep"))
        stack.enter_context(patch.object(placement.time, "monotonic", side_effect=count(step=9)))
        for name, value in {
            "originals": lambda _: rig.inventoried, "shared_owners": lambda _: rig.owners,
            "load": lambda _: {"files":rig.reservations},
            "reserve": rig.reserve, "readback": rig.readback,
        }.items():
            stack.enter_context(patch.object(placement.batch, name, value))

    def edit(self):
        return placement.edit(self.rig.ctx, "take", START, 1, steps=1)

    def test_lost_open_ack_cancels_the_native_ask_without_writing(self):
        self.rig.lost_ack = ("a", "ask")
        with self.assertRaisesRegex(RuntimeError, "Lost a acknowledgement"):
            self.edit()
        self.assertEqual(self.rig.buttons, ["down", "a", "b"])
        self.assertEqual(self.rig.phase, "idle")
        self.assertEqual(self.rig.files[START], ORIGINAL)

    def test_lost_open_ack_waits_for_a_delayed_native_ask_before_cancelling(self):
        rig = self.rig
        original_press, original_sample = rig.press, rig.menu_sample

        def press(button, ms):
            if button == "a":
                rig.buttons.append(button)
                rig.menu_open = False
                raise RuntimeError("Lost a acknowledgement")
            original_press(button, ms)

        def sample(io, end):
            if "a" in rig.buttons and "b" not in rig.buttons and rig.phase == "idle":
                result = original_sample(io, end)
                rig.phase = "ask"
                return result
            return original_sample(io, end)

        rig.ctx.press = press
        with patch.object(placement.routes, "_tr_current", side_effect=sample), \
                patch.object(placement.time, "monotonic", side_effect=count(step=.1)), \
                self.assertRaisesRegex(RuntimeError, "Lost a acknowledgement"):
            self.edit()
        self.assertEqual(rig.buttons, ["down", "a", "b"])
        self.assertEqual(rig.phase, "idle")

    def test_actual_ask_requires_its_exact_unique_save_and_overwrite_focus(self):
        self.rig.title = "Other"
        with self.assertRaisesRegex(RuntimeError, r"notice\.body"):
            self.edit()
        self.assertEqual(self.rig.buttons, ["down", "a", "b"])
        self.assertEqual(self.rig.files[START], ORIGINAL)

    def test_tampered_position_track_refuses_plus(self):
        self.rig.files[TRACK] = b"same ID, different position track"
        with self.assertRaisesRegex(RuntimeError, r"macros/take\.pos"):
            self.edit()
        self.assertNotIn("plus", self.rig.buttons)
        self.assertEqual(self.rig.files[START], ORIGINAL)

    def test_spot_read_is_fresh_after_transaction_file_checks(self):
        count = 0

        def refocus(path):
            nonlocal count
            if path == START + ".bak":
                count += 1
                if count == 3:
                    self.rig.x += 4

        self.rig.last_read = refocus
        with self.assertRaisesRegex(RuntimeError, r"place\.p1"):
            self.edit()
        self.assertNotIn("plus", self.rig.buttons)

    def test_reconnected_spot_refuses_plus_and_does_not_cancel_the_new_visit(self):
        reads = 0

        def reconnect(path):
            nonlocal reads
            if path == START + ".bak":
                reads += 1
                if reads == 3:
                    self.rig.connection += 1

        self.rig.last_read = reconnect
        with self.assertRaisesRegex(RuntimeError, "bridge connection changed"):
            self.edit()
        self.assertNotIn("plus", self.rig.buttons)
        self.assertNotIn("b", self.rig.buttons)
        self.assertEqual(self.rig.files[START], ORIGINAL)

    def test_macro_added_to_playback_slot_before_plus_refuses_the_write(self):
        reads = 0

        def assign_slot(path):
            nonlocal reads
            if path == START + ".bak":
                reads += 1
                if reads == 3:
                    self.rig.active["slots"] = [None, "take", None, None, None]

        self.rig.last_read = assign_slot
        with self.assertRaisesRegex(RuntimeError, "macro in a playback slot"):
            self.edit()
        self.assertNotIn("plus", self.rig.buttons)
        self.assertEqual(self.rig.files[START], ORIGINAL)

    def test_both_sidecars_appearing_at_last_preflight_are_protected_before_plus(self):
        rig = self.rig
        paths = (START + ".bak", START + ".tmp")
        reads = 0

        def appear(name):
            nonlocal reads
            if name == paths[0]:
                reads += 1
                if reads == 3:
                    rig.files.update({path: path.encode() for path in paths})

        rig.last_read = appear
        with (patch.object(placement.batch, "protect_pre_dispatch") as protect,
              self.assertRaisesRegex(RuntimeError, "existing save transaction file")):
            self.edit()
        self.assertEqual(protect.call_args_list, [call(rig.ctx, path, path.encode()) for path in paths])
        self.assertNotIn("plus", rig.buttons)

    def test_sidecar_appearing_after_plus_remains_an_incomplete_reserved_output(self):
        rig = self.rig
        path = START + ".tmp"

        def leave_transaction(button, duration):
            rig.press(button, duration)
            if button == "plus":
                rig.files[path] = b"partial native transaction"

        rig.ctx.press = leave_transaction
        with (patch.object(placement.batch, "protect_pre_dispatch") as protect,
              self.assertRaisesRegex(RuntimeError, "existing save transaction file")):
            self.edit()
        protect.assert_not_called()
        self.assertEqual(rig.buttons.count("plus"), 1)
        self.assertEqual(rig.reservations[path]["state"], "reserved")
        self.assertEqual(rig.files[path], b"partial native transaction")

    def test_lost_plus_ack_claims_proven_write_and_preserves_the_preimage(self):
        self.rig.lost_ack = ("plus", "idle")
        with self.assertRaisesRegex(RuntimeError, "Lost plus acknowledgement"):
            self.edit()
        self.assertEqual(self.rig.buttons.count("plus"), 1)
        self.assertEqual(set(self.rig.reservations), {START + ".tmp", START + ".bak"})
        self.assertEqual(self.rig.owners[START], hashlib.sha256(self.rig.files[START]).hexdigest())
        self.assertEqual(json.loads(self.rig.files[START])["player"], {"x":-46, "y":24})
        preimage = self.rig.ctx.row_dir / ("placement-before-" + hashlib.sha256(ORIGINAL).hexdigest() + ".json")
        self.assertEqual(preimage.read_bytes(), ORIGINAL)


class PlacementSetupCheckout(unittest.TestCase):
    def test_absent_index_is_pristine_but_unreadable_or_empty_index_refuses_cleanup(self):
        ctx, io, anchor = Mock(), Mock(), Mock()
        pristine = {"player": None, "cpu": None}
        with patch.object(placement, "file_bytes", side_effect=[None, RuntimeError("transfer failed"), b""]) as read, \
                patch.object(placement, "restore_roles") as restore:
            placement.restore_active(ctx, "take", pristine, io=io, anchor=anchor)
            with self.assertRaisesRegex(RuntimeError, "transfer failed"):
                placement.restore_active(ctx, "take", pristine, io=io, anchor=anchor)
            with self.assertRaises(json.JSONDecodeError):
                placement.restore_active(ctx, "take", pristine, io=io, anchor=anchor)
        self.assertTrue(all(call.kwargs == {"missing": True} for call in read.call_args_list))
        restore.assert_not_called()

    def test_lost_setup_ack_restores_original_role_and_intermediate_loop(self):
        for failure in ("role", "loop"):
            with self.subTest(failure=failure), ExitStack() as stack:
                ctx = Mock()
                role = {"place.role": "cpu", "recording.popup.open": "0"}
                loops = {"player": 2, "cpu": 5}

                def set_role(_ctx, value):
                    role["place.role"] = "p1" if value == "player" else "cpu"
                    if failure == "role" and value == "player":
                        raise RuntimeError("Lost role acknowledgement")

                def set_loop(_ctx, side, value):
                    if failure == "loop" and value == 1:
                        loops[side] = 3
                        raise RuntimeError("Lost loop acknowledgement")
                    loops[side] = value

                for name, value in {
                    "training": Mock(),
                    "picker_menu": lambda *_, **__: Mock(values=role),
                    "take": lambda *args: nullcontext(Mock()),
                    "reset": Mock(),
                    "set_popup_role": set_role,
                    "stationary": lambda *args: ("take", "start"),
                    "owned_bytes": Mock(return_value=ORIGINAL),
                    "index": lambda _: {"loop": loops},
                    "admitted_index": lambda _: (
                        None, placement.index_doc(json.dumps({"loop": loops}).encode())),
                    "loop": set_loop,
                }.items():
                    stack.enter_context(patch.object(placement, name, value))
                stack.enter_context(patch.object(placement.routes, "BridgePickerIO"))
                stack.enter_context(patch.object(placement.routes, "_fetch_settings", return_value=b'{"menu":{}}'))
                with self.assertRaisesRegex(RuntimeError, f"Lost {failure} acknowledgement"):
                    placement.placement(ctx)
                self.assertEqual(role["place.role"], "cpu")
                self.assertEqual(loops, {"player": 2, "cpu": 5})


class PlacementIndex(unittest.TestCase):
    @staticmethod
    def raw(doc):
        return json.dumps(doc).encode()

    def test_snapshot_checks_the_actual_baseline_or_last_verified_receipt(self):
        ctx = Mock()
        directory = Path(self.enterContext(TemporaryDirectory()))
        first = self.raw({"active": {"cpu": "held"}})
        next_bytes = self.raw({"active": {"player": "owned", "cpu": "held"}})
        for baseline, receipt, selected in (
                (None, {}, None), (first, {}, first),
                (first, {"preclose_sha": hashlib.sha256(next_bytes).hexdigest()}, next_bytes)):
            with self.subTest(baseline=baseline, receipt=receipt):
                original = {placement.batch.INDEX: hashlib.sha256(baseline).hexdigest()} if baseline is not None else {}
                foreign = None if selected is not None else b'{"other":true}'
                with (patch.object(placement.batch, "originals", return_value=original),
                      patch.object(placement.batch, "load", return_value={"files": {placement.batch.INDEX: receipt}}),
                      patch.object(placement.batch.routes, "fixture_directory", return_value=directory),
                      patch.object(placement.batch, "protect_pre_dispatch") as protect,
                      patch.object(placement, "file_bytes", side_effect=[selected, foreign])):
                    self.assertEqual(placement.admitted_index(ctx)[0], selected)
                    protect.assert_not_called()
                    with self.assertRaisesRegex(RuntimeError, "last verified bytes"):
                        placement.admitted_index(ctx)
                    protect.assert_called_once_with(ctx, placement.batch.INDEX, foreign)

    def test_record_receipt_requires_the_exact_native_role_and_two_recency_entries(self):
        ctx = Mock()
        ctx.runner.session_checks.directory = Path(self.enterContext(TemporaryDirectory()))
        for source in (None, {"active": {"cpu": "held"}, "hot": {"combo": ["drill"]}, "bound_save": "old"}):
            prior = placement.index_doc(self.raw(source) if source is not None else None)
            written = deepcopy(prior)
            written["active"]["player"] = "take"
            written["chord_notice_seen"] = True
            if source is not None:
                prior["last_used"]["macro"].update({"a": 104, "same": 102, "two": 50, "three": 40, "z": 20})
                prior["hot"]["macro"] = ["a", "same", "two", "three", "z"]
                written["last_used"]["macro"] = dict(prior["last_used"]["macro"])
                written["hot"]["macro"] = ["a", "same", "take", "two", "three"]
            else:
                written["hot"]["macro"] = ["take"]
            written["last_used"]["macro"]["take"] = 102
            written["last_used"]["save"]["start"] = 100
            written["hot"]["save"] = ["start"]
            for field in (None, "cpu", "recency", "hot", "bound", "unrelated"):
                with self.subTest(source=source, foreign=field):
                    observed = deepcopy(written)
                    if field == "cpu":
                        observed["active"]["cpu"] = "foreign"
                    elif field == "recency":
                        observed["last_used"]["macro"]["take"] = 106
                    elif field == "hot":
                        observed["hot"]["macro"].append("foreign")
                    elif field == "bound":
                        observed["bound_save"] = "foreign"
                    elif field == "unrelated":
                        observed["new"] = True
                    raw = self.raw(observed)
                    with (patch.object(placement, "file_bytes", return_value=raw),
                          patch.object(placement.batch, "index_receipt") as claim):
                        if field is None:
                            placement.confirm_index(ctx, prior, recording=("take", "start"))
                            claim.assert_called_once_with(ctx, placement.ROW, expected=raw)
                        else:
                            with self.assertRaisesRegex(RuntimeError, "index changed|timestamps"):
                                placement.confirm_index(ctx, prior, recording=("take", "start"))
                            claim.assert_not_called()

    def test_loop_play_and_cleanup_only_admit_the_native_delta(self):
        ctx = Mock()
        ctx.runner.session_checks.directory = Path(self.enterContext(TemporaryDirectory()))
        prior = placement.index_doc(self.raw({
            "loop": {"player": 2, "cpu": 5}, "active": {"player": "take", "cpu": "held"},
            "bound_save": "old", "drill": {"kind": "combo", "id": "foreign-drill"},
        }))
        looped = deepcopy(prior)
        looped["loop"]["player"] = 1
        played = {**looped, "chord_notice_seen": True}
        restored = deepcopy(played)
        restored["loop"]["player"] = 2
        restored["active"]["player"] = "previous"
        restored["last_used"].update({"macro": {"previous": 601, "held": 602},
                                     "save": {"old": 603}, "combo": {"foreign-drill": 604}})
        restored["hot"].update({"macro": ["held", "previous"], "save": ["old"], "combo": ["foreign-drill"]})
        for before, after, options in (
                (prior, looped, {"loop_count": 1}), (looped, played, {"notice": True}),
                (played, restored, {"loop_count": 2, "restore": restored["active"]})):
            with (self.subTest(options=options), patch.object(placement, "file_bytes") as read,
                  patch.object(placement.batch, "index_receipt") as claim):
                for raw, should_claim in ((self.raw(after), True), (None, False), (b"{}", False)):
                    read.return_value = raw
                    claim.reset_mock()
                    if should_claim:
                        placement.confirm_index(ctx, before, **options)
                        claim.assert_called_once_with(ctx, placement.ROW, expected=raw)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "No recording index|index changed|timestamps"):
                            placement.confirm_index(ctx, before, **options)
                        claim.assert_not_called()


class PlacementClaim(unittest.TestCase):
    def test_changed_last_member_or_failed_take_validation_leaves_both_ledgers_untouched(self):
        batch = placement.batch
        good = {MACRO: b"macro", TRACK: b"track", START: ORIGINAL}
        changed = {**good, START: b"substituted save"}
        with TemporaryDirectory() as directory:
            ctx = SimpleNamespace(runner=SimpleNamespace(boot_directory=Path(directory)))
            batch.write(ctx, {"files": {path: {"row": placement.ROW, "state": "reserved"} for path in good}})
            batch.mark_shared(ctx, {MACRO: "admitted-hash"})
            journals = (batch.journal(ctx), Path(directory) / "parity-owned-files.json")
            before = [path.read_bytes() for path in journals]

            def reject_take(_files):
                raise RuntimeError("Native take was not neutral")

            for options, error in (({"expected": good}, "changed before custody"),
                                   ({"validate": reject_take}, "not neutral")):
                with self.subTest(error=error), \
                        patch.object(batch, "file_bytes", side_effect=lambda _, p, **kw: changed[p]) as read, \
                        self.assertRaisesRegex(RuntimeError, error):
                    batch.readback(ctx, good, **options)
                self.assertEqual([call.args[1] for call in read.call_args_list], list(good))
                self.assertEqual([path.read_bytes() for path in journals], before)
