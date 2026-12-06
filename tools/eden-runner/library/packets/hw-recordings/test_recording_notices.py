"""Checks for the two native Recording notices and the disposable start save."""
from contextlib import ExitStack, contextmanager, nullcontext
import hashlib
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_notices as rows
import record_take
import hw_recordings


class RecordingNotices(unittest.TestCase):
    def test_old_absent_field_is_unseen_and_used_index_is_refused(self):
        for raw in (None, b'{}', b'{"chord_notice_seen":false}'):
            rows.require_unseen(raw)
        with self.assertRaisesRegex(RuntimeError, "already"):
            rows.require_unseen(b'{"chord_notice_seen":true}')

    def test_repeated_notice_fails_even_on_an_acknowledged_play(self):
        with self.assertRaisesRegex(RuntimeError, "again"):
            rows.no_reminder({"notice.body": rows.REMINDER, "playback.indicator": "player"})

    def test_delete_requires_run_ownership_and_a_fresh_matching_digest(self):
        name = "saves/macro-1-start.json"
        data = b'{"name":"Macro 1 start"}'
        sha = hashlib.sha256(data).hexdigest()
        with patch.object(rows.batch, "originals", return_value={}), \
                patch.object(rows.batch, "shared_owners", return_value={name: sha}), \
                patch.object(rows.batch, "file_bytes", return_value=data):
            self.assertEqual(rows.batch.owned_bytes(None, name), data)
            with patch.object(rows.batch, "originals", return_value={name: sha}):
                with self.assertRaisesRegex(RuntimeError, "owned"):
                    rows.batch.owned_bytes(None, name)
            with patch.object(rows.batch, "file_bytes", return_value=b"other"):
                with self.assertRaisesRegex(RuntimeError, "hash"):
                    rows.batch.owned_bytes(None, name)

    def test_wrong_open_file_cannot_authorize_delete(self):
        ctx = Mock()
        with patch.object(rows, "menu", return_value={"list.value": "On"}), \
             patch.object(rows, "index", return_value={"bound_save": "inherited"}), \
             self.assertRaisesRegex(RuntimeError, "intended save"):
            rows.bind_open_save(ctx, "own-start")
        ctx.press.assert_called_once_with("right", 88)

    def test_missing_start_does_not_dispatch_delete_on_wrong_selection_or_backup(self):
        import tempfile
        macro = b'{"start_save":"start"}'
        saved = b'{"name":"My start"}'
        paths = {"macros/take.json": macro, "saves/start.json": saved}
        owners = {name: hashlib.sha256(raw).hexdigest() for name, raw in paths.items()}
        entries = {name: {"state":"created", "row":"first-reminder", "preclose_sha": digest}
                   for name, digest in owners.items()}
        for bound, backup, error in (("other", None, "intended save"), ("start", b"prior", "backup")):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as root, ExitStack() as mocks:
                ctx = Mock(row_dir=Path(root))
                ctx.runner.session_checks.directory = Path(root)
                index = {"active": {"player":"take"}, "bound_save":None, "loop":{"player":1},
                         "chord_notice_seen": True}
                initial = json.dumps(index).encode()
                entries[rows.batch.INDEX] = {"preclose_sha": hashlib.sha256(initial).hexdigest()}
                ctx.press.side_effect = lambda button, ms: index.update(bound_save=bound) if button == "right" else None
                for name, result in {"training":None, "index":index, "loop":1, "take":nullcontext(Mock()),
                                     "open_save":{}, "save_names":{"start":"My start", "other":"Private"},
                                     "menu":{}, "at":{}, "restore_binding":None,
                                     "training_epoch":nullcontext(Mock())}.items():
                    mocks.enter_context(patch.object(rows, name, return_value=result))
                mocks.enter_context(patch.object(rows, "file_bytes", side_effect=lambda _, name, **opts:
                                               initial if name == rows.batch.INDEX else backup))
                mocks.enter_context(patch.object(rows.batch, "owned_bytes", side_effect=lambda ctx, path: paths[path]))
                mocks.enter_context(patch.object(rows.routes, "tr_close"))
                mocks.enter_context(patch.object(rows.batch, "originals", return_value={}))
                mocks.enter_context(patch.object(rows.batch, "shared_owners", return_value=owners))
                mocks.enter_context(patch.object(rows.batch, "load", return_value={"roles":{"player":"take"}, "files":entries}))
                with self.assertRaisesRegex(RuntimeError, error):
                    rows.missing_start(ctx)
                ctx.press.assert_called_once_with("right", 88)
                self.assertEqual((Path(root) / "deleted-start-save.json").read_bytes(), saved)

    def test_set_popup_role_returns_role_first_observed_open(self):
        ctx = Mock()
        state = {"recording.popup.role": "cpu"}
        def select(ctx, role):
            state["recording.popup.role"] = role
        with patch.object(hw_recordings, "recording_popup",
                          side_effect=lambda *a, **kw: nullcontext(state.copy())), \
                patch.object(hw_recordings, "set_role", side_effect=select):
            with record_take.temporary_record_role(ctx, "player", lambda: state.copy()) as original:
                self.assertEqual(original, "cpu")
                self.assertEqual(state["recording.popup.role"], "player")
            self.assertEqual(state["recording.popup.role"], "cpu")

    def test_first_record_creates_donor_then_play_checks_repeat(self):
        for original_role in ("cpu", "player"):
            with self.subTest(original_role=original_role):
                self.check_first_record(original_role)

    def test_first_reminder_preserves_foreign_cpu_loop_and_publishes_no_receipt(self):
        self.check_first_record("player", foreign_loop=True)

    def test_first_reminder_protects_the_rejected_index_when_the_macro_clock_is_early(self):
        self.check_first_record("player", macro_stamp=101)

    def check_first_record(self, original_role, *, foreign_loop=False, macro_stamp=102):
        from tempfile import TemporaryDirectory
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ctx = Mock(row_dir=Path(temp.name))
        ctx.runner.session_checks.directory = ctx.row_dir
        raw = {"active": {"player": None, "cpu": None}}
        index = {"active": {"player": "owned", "cpu": None}, "chord_notice_seen": True,
                 "loop": {"player": 1, "cpu": 3 if foreign_loop else 1},
                 "hot": {"save": ["owned-start"], "macro": ["owned"]},
                 "last_used": {"save": {"owned-start": 100}, "macro": {"owned": macro_stamp}}}
        pos = {"positions": {0: {"kind": 8, "x": 4, "y": 0}, 1: {"kind": 2, "x": 40, "y": 0}}}
        frame = dict(buttons=0, lstick_x=0, lstick_y=0, rstick_x=0, rstick_y=0)
        recording = {"start_save": "owned-start", "start": {"fighter_kind": 8}, "frames": [frame]}
        outputs = {"macros/owned.json": json.dumps(recording).encode(), "macros/owned.pos": b"track",
                   "saves/owned-start.json": b'{"name":"Start"}'}
        reads = iter([{}, {"notice.body": "", "playback.indicator": "player"},
                      {"notice.body": "", "playback.indicator": ""}])
        @contextmanager
        def capture(ctx, role, observe, **expected):
            self.assertEqual(expected["notice.body"], rows.REMINDER)
            ctx.play("record-player")
            yield expected
            ctx.play("record-player")

        def readback(ctx, paths, *, validate):
            self.assertEqual(set(paths), set(outputs))
            validate(outputs)
            return outputs

        with ExitStack() as stack:
            for name, value in {"training": {"recording.popup.role": ""},
                                "output_ids": ("owned", "owned-start"), "require_roster": (8, 2), "contact_setup": pos,
                                "take": nullcontext(Mock()), "pair": pos, "verify_track": None,
                                "training_epoch": nullcontext(Mock()), "temporary_option": nullcontext(),
                                "temporary_record_role": nullcontext(original_role), "temporary_loop": nullcontext()}.items():
                stack.enter_context(patch.object(rows, name, return_value=value))
            before_bytes, after_bytes = (json.dumps(doc).encode() for doc in (raw, index))
            stack.enter_context(patch.object(rows, "file_bytes",
                                             side_effect=[before_bytes, before_bytes] + [after_bytes] * 3))
            stack.enter_context(patch.object(rows, "capture_role", side_effect=capture))
            stack.enter_context(patch.object(rows, "menu", side_effect=reads))
            stack.enter_context(patch.object(rows, "save", side_effect=lambda ctx, name, body: body))
            for name, value in {"originals": {}, "reserve": None, "index_receipt": index}.items():
                stack.enter_context(patch.object(rows.batch, name, return_value=value))
            stack.enter_context(patch.object(rows.batch, "readback", side_effect=readback))
            remember = stack.enter_context(patch.object(rows.batch, "remember"))
            if foreign_loop or macro_stamp != 102:
                reason = "outside the qualified native Record" if foreign_loop else "native use timestamps"
                with self.assertRaisesRegex(RuntimeError, reason):
                    rows.first_reminder(ctx)
                rows.batch.index_receipt.assert_not_called()
                remember.assert_not_called()
                collision_receipt = ctx.row_dir / "pre-dispatch-collisions.json"
                self.assertTrue(collision_receipt.is_file(), "the rejected index needs a stopped-checkout receipt")
                protected = json.loads(collision_receipt.read_bytes())
                self.assertEqual(protected, {rows.batch.INDEX: [hashlib.sha256(after_bytes).hexdigest()]})
                return
            result = rows.first_reminder(ctx)
        self.assertEqual([c.args[0] for c in ctx.play.call_args_list], ["record-player", "record-player", "play-player"])
        self.assertEqual(result["repeat_samples"], 2)
        remember.assert_called_once_with(ctx, "player", "owned")
        self.assertEqual(result["original_popup_role"], original_role)

    def test_missing_start_preserves_a_rejected_bound_save_clock(self):
        from tempfile import TemporaryDirectory

        directory = Path(self.enterContext(TemporaryDirectory()))
        ctx = Mock()
        ctx.runner.session_checks.directory = directory
        prior = rows.batch.index_doc(b'{"active":{"player":"take"}}')
        raw = json.dumps({**prior, "last_used": {"macro": {"take": 100}, "save": {"start": 101}},
                          "hot": {"macro": ["take"], "save": ["start"]}}).encode()
        with (patch.object(rows, "file_bytes", return_value=raw),
              self.assertRaisesRegex(RuntimeError, "native use timestamps")):
            rows.verify_missing_start_index(ctx, prior, bound=None, player_loop=1, selected_save="start")
        receipt = json.loads((directory / "pre-dispatch-collisions.json").read_bytes())
        self.assertEqual(receipt, {rows.batch.INDEX: [hashlib.sha256(raw).hexdigest()]})

    def test_unowned_or_unselected_donor_stops_before_delete(self):
        ctx = Mock()
        with patch.object(rows, "training"), patch.object(rows, "training_epoch", return_value=nullcontext(Mock())), \
                patch.object(rows.batch, "load", return_value={"roles": {"player": "owned"}}), \
                patch.object(rows, "index", return_value={"active": {"player": "original"}}), self.assertRaisesRegex(RuntimeError, "active"):
            rows.missing_start(ctx)
        ctx.press.assert_not_called()

    def test_no_warp_checks_both_seats_and_both_axes(self):
        def bodies(cpu_y):
            return {"positions": {0: {"x": "-22.5", "y": "0"}, 1: {"x": "18", "y": cpu_y}}}
        rows.same_place(bodies("0"), bodies("0"))
        with self.assertRaisesRegex(RuntimeError, "seat 1"):
            rows.same_place(bodies("0"), bodies("5"))

    def test_save_order_keeps_hot_then_actual_display_name(self):
        files = {"one": "A", "two": "C", "start": "B"}
        self.assertEqual(rows.save_order(files, ["gone", "two"]), ["two", "one", "start"])


if __name__ == "__main__":
    unittest.main()
