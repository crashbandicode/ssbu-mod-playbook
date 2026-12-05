"""Checks for the two native Recording notices and the disposable start save."""
from contextlib import ExitStack, nullcontext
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
                patch.object(rows, "file_bytes", return_value=data):
            self.assertEqual(rows.owned_bytes(None, name), data)
            with patch.object(rows.batch, "originals", return_value={name: sha}):
                with self.assertRaisesRegex(RuntimeError, "owned"):
                    rows.owned_bytes(None, name)
            with patch.object(rows, "file_bytes", return_value=b"other"):
                with self.assertRaisesRegex(RuntimeError, "hash"):
                    rows.owned_bytes(None, name)

    def test_set_popup_role_returns_role_first_observed_open(self):
        ctx = Mock()
        with patch.object(record_take, "menu", side_effect=[
            {"recording.popup.role": "cpu"}, {"recording.popup.role": "player"}]), \
                patch.object(record_take, "set_role"):
            self.assertEqual(record_take.set_popup_role(ctx, "player"), "cpu")

    def test_first_record_creates_donor_then_play_checks_repeat(self):
        for original_role in ("cpu", "player"):
            with self.subTest(original_role=original_role):
                self.check_first_record(original_role)

    def check_first_record(self, original_role):
        ctx = Mock()
        raw = {"active": {"player": None, "cpu": None}}
        index = {"active": {"player": "owned", "cpu": None}, "chord_notice_seen": True}
        pos = {"positions": {0: {"kind": 8, "x": 4, "y": 0}, 1: {"kind": 2, "x": 40, "y": 0}}}
        frame = dict(buttons=0, lstick_x=0, lstick_y=0, rstick_x=0, rstick_y=0)
        recording = {"start_save": "owned-start", "start": {"fighter_kind": 8}, "frames": [frame]}
        outputs = {"macros/owned.json": json.dumps(recording).encode(), "macros/owned.pos": b"track",
                   "saves/owned-start.json": b'{"name":"Start"}'}
        reads = iter([{"notice.body": rows.REMINDER, "notice.header": "Recording"}, {},
                      {"recording.capture.role": "player"}, {}, {"notice.body": "", "playback.indicator": "player"},
                      {"notice.body": "", "playback.indicator": ""}])
        with ExitStack() as stack:
            for name, value in {"training": {"recording.popup.role": ""}, "file_bytes": json.dumps(raw).encode(),
                                "output_ids": ("owned", "owned-start"), "option": "Off", "contact_setup": pos,
                                "take": nullcontext(Mock()), "pair": pos, "loop": 1}.items():
                stack.enter_context(patch.object(rows, name, return_value=value))
            select = stack.enter_context(patch.object(rows, "set_popup_role", return_value=original_role))
            menu = stack.enter_context(patch.object(rows, "menu", side_effect=reads))
            stack.enter_context(patch.object(rows, "save", side_effect=lambda ctx, name, body: body))
            for name, value in {"originals": {}, "reserve": None, "readback": outputs, "index_receipt": index}.items():
                stack.enter_context(patch.object(rows.batch, name, return_value=value))
            remember = stack.enter_context(patch.object(rows.batch, "remember"))
            result = rows.first_reminder(ctx)
        self.assertEqual([c.args[0] for c in ctx.play.call_args_list], ["record-player", "record-player", "play-player"])
        self.assertEqual(menu.call_args_list[0].kwargs["notice.body"], rows.REMINDER)
        self.assertEqual(result["repeat_samples"], 2)
        remember.assert_called_once_with(ctx, "player", "owned")
        expected_roles = ["player"] if original_role == "player" else ["player", "cpu"]
        self.assertEqual([c.args[1] for c in select.call_args_list], expected_roles)

    def test_unowned_or_unselected_donor_stops_before_delete(self):
        ctx = Mock()
        with patch.object(rows, "training"), patch.object(rows.batch, "load", return_value={"roles": {"player": "owned"}}), \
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
