"""Native index receipts keep filtered recording rows eligible for later reservations."""
from contextlib import ExitStack, nullcontext
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, call, patch

PACKET = Path(__file__).resolve().parent
sys.path[:0] = [str(PACKET), str(PACKET.parent / "hw-roster"), str(PACKET.parent / "tr-smoke"),
                str(PACKET.parents[2])]
import record_drills as drills
import record_notices as notices
import record_placement as placement
import record_playback as playback


def raw(doc):
    return json.dumps(doc).encode()


class FirstReminderReceipt(unittest.TestCase):
    def test_loop_restore_checks_the_exact_post_action_delta(self):
        for case in ("restored", "foreign", "repeat-failure"):
            with self.subTest(case=case), ExitStack() as stack:
                ctx = Mock()
                ctx.runner.session_checks.directory = Path(self.enterContext(TemporaryDirectory()))
                initial = {"active": {"player": None, "cpu": None}, "loop": {"player": 3, "cpu": 5}}
                recorded = {**initial, "active": {"player": "take", "cpu": None}, "chord_notice_seen": True,
                            "last_used": {"save": {"start": 10}, "macro": {"take": 12}},
                            "hot": {"save": ["start"], "macro": ["take"]}}
                playing = placement.index_doc(raw({**recorded, "loop": {"player": 1, "cpu": 5}}))
                restored = raw({**playing, "loop": {"player": 3, "cpu": 2 if case == "foreign" else 5}})
                poses = {"positions": {0: {"kind": 8, "x": 4, "y": 0}, 1: {"kind": 2, "x": 40, "y": 0}}}
                frame = dict(buttons=0, lstick_x=0, lstick_y=0, rstick_x=0, rstick_y=0)
                outputs = {"macros/take.json": raw({"start_save":"start", "start":{"fighter_kind":8},
                                                   "frames":[frame]}),
                           "macros/take.pos": b"track", "saves/start.json": b'{"name":"Start"}'}
                signals = [
                    {"recording.capture.role": "player", "notice.body": ""},
                    {"playback.indicator": "player", "notice.body": notices.REMINDER if case == "repeat-failure" else ""},
                    {"playback.indicator": "", "notice.body": ""},
                ]
                observe = Mock()
                for name, value in {
                    "training": None, "require_roster": (8, 2), "output_ids": ("take", "start"),
                    "training_epoch": nullcontext(observe), "temporary_option": nullcontext(),
                    "temporary_record_role": nullcontext("player"),
                    "capture_role": nullcontext({"notice.body": notices.REMINDER}),
                    "contact_setup": poses, "pair": poses, "take": nullcontext(Mock()),
                    "verify_track": None, "save": None,
                }.items():
                    stack.enter_context(patch.object(notices, name, return_value=value))
                stack.enter_context(patch.object(notices, "menu", side_effect=signals))
                reads = [raw(initial), raw(initial), raw(recorded), raw(playing), restored]
                stack.enter_context(patch.object(notices, "file_bytes", side_effect=reads))
                stack.enter_context(patch.object(playback, "training_epoch", return_value=nullcontext(observe)))
                stack.enter_context(patch.object(playback, "index", side_effect=[recorded, playing]))
                loop = stack.enter_context(patch.object(playback, "loop", side_effect=[
                    3, RuntimeError("restore blocked") if case == "repeat-failure" else 1]))
                for name, value in {"originals": {}, "reserve": None, "remember": None}.items():
                    stack.enter_context(patch.object(notices.batch, name, return_value=value))

                def readback(_ctx, _paths, *, validate):
                    validate(outputs)
                    return outputs

                stack.enter_context(patch.object(notices.batch, "readback", side_effect=readback))
                receipt = stack.enter_context(patch.object(notices.batch, "index_receipt"))
                recorded_receipt = call(ctx, "first-reminder", expected=raw(recorded))
                if case == "restored":
                    notices.first_reminder(ctx)
                    self.assertEqual(receipt.call_args_list, [
                        recorded_receipt, call(ctx, "first-reminder-loop-restored", expected=restored)])
                elif case == "foreign":
                    with self.assertRaisesRegex(RuntimeError, "outside the first-reminder Loop restoration"):
                        notices.first_reminder(ctx)
                    self.assertEqual(receipt.call_args_list, [recorded_receipt])
                    collision = ctx.runner.session_checks.directory / "pre-dispatch-collisions.json"
                    self.assertEqual(json.loads(collision.read_bytes())[notices.batch.INDEX],
                                     [hashlib.sha256(restored).hexdigest()])
                else:
                    with self.assertRaisesRegex(RuntimeError, "reminder appeared again") as error:
                        notices.first_reminder(ctx)
                    self.assertIn("restore blocked", error.exception.__notes__[0])
                    self.assertEqual(receipt.call_args_list, [recorded_receipt])
                self.assertEqual(loop.call_args_list, [call(ctx, "player", 1), call(ctx, "player", 3)])
                observe.assert_called()


class ComboGradeReceipt(unittest.TestCase):
    def test_native_drill_receipt_checks_focus_owned_bytes_and_selection_delta(self):
        for case in ("confirmed", "wrong-focus", "foreign-file", "foreign-index"):
            with self.subTest(case=case):
                ctx, io, observe = Mock(), Mock(), Mock()
                ctx.runner.session_checks.directory = Path(self.enterContext(TemporaryDirectory()))
                key, path = "combo-1", "combos/combo-1.json"
                combo = b'{"name":"Owned Combo"}'
                sha = hashlib.sha256(combo).hexdigest()
                prior = placement.index_doc(raw({"active": {"player": "p", "cpu": "c"},
                                                 "bound_save": "bound", "drill": {"kind": "combo", "id": key},
                                                 "hot": {"combo": [key]}}))
                published = deepcopy(prior)
                published["last_used"].update(
                    {"macro": {"p": 20, "c": 21}, "save": {"bound": 22}, "combo": {key: 23}})
                published["hot"].update({"macro": ["c", "p"], "save": ["bound"]})
                if case == "foreign-index":
                    published["slots"][0] = "foreign"
                live_raw = raw(published)

                def sample(ack, **fields):
                    values = {"open":"1", "page":"recording", "depth":"0", "list":"recording/page/9/1",
                              "list.index":"1", "list.count":"3", "recording.page.role":"player",
                              "ack":str(ack), "ack.result":"handled"}
                    values.update(fields)
                    return drills.routes.native_picker.Sample({"boot":"first", "values":values}, 0)

                origin = sample(1)
                file = {"depth":"1", "list":"recording/file", "list.index":"0", "list.count":"3",
                        "list.value":"This becomes the drill"}
                opened = sample(2, **file)
                fresh = sample(2, **(file | ({"list.index":"1"} if case == "wrong-focus" else {})))
                closed = sample(4, **{"open":"0"})

                def read(_, name, **_kw):
                    if name == path:
                        return b"replaced file" if case == "foreign-file" else combo
                    self.assertEqual(name, drills.batch.INDEX)
                    return live_raw

                with (patch.object(drills.routes, "BridgePickerIO", return_value=io),
                      patch.object(drills.routes, "_tr_current", side_effect=[origin, opened, fresh, sample(3, **file), closed]),
                      patch.object(drills.routes, "tr_close"), patch.object(drills, "menu"),
                      patch.object(placement, "admitted_index", return_value=(raw(prior), prior)),
                      patch.object(drills, "file_bytes", side_effect=read),
                      patch.object(drills.batch, "index_receipt") as receipt):
                    if case == "confirmed":
                        drills.activate_grade_drill(ctx, key, origin.values, sha, observe)
                        receipt.assert_called_once_with(ctx, "recording-combo-grade", expected=live_raw)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "lost its focus|changed before selection|outside the qualified"):
                            drills.activate_grade_drill(ctx, key, origin.values, sha, observe)
                        receipt.assert_not_called()
                        if case == "foreign-index":
                            collision = ctx.runner.session_checks.directory / "pre-dispatch-collisions.json"
                            self.assertEqual(json.loads(collision.read_bytes())[drills.batch.INDEX], [hashlib.sha256(live_raw).hexdigest()])
                expected_presses = 1 if case in ("wrong-focus", "foreign-file") else 2
                self.assertEqual(ctx.press.call_args_list, [call("a", 88)] * expected_presses)
                io.cursor.close.assert_called_once_with()
