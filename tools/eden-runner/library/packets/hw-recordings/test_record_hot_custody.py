"""Independent native popup focus, acknowledgement and cleanup witnesses for #30."""
from contextlib import ExitStack
import hashlib
from itertools import count
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_hot as hot


NAMES = {f"macro-{n}": f"Macro {n}" for n in range(1, 7)}
ORIGINAL = {"active": {"player": "macro-6", "cpu": None},
            "hot": {"macro": ["macro-6", "macro-5", "macro-4", "macro-3", "macro-2"]}}
PROMOTED = {"active": {"player": "macro-1", "cpu": None},
            "hot": {"macro": ["macro-1", "macro-6", "macro-5", "macro-4", "macro-3"]}}
RESTORED = {**ORIGINAL, "hot": {"macro": ["macro-6", "macro-1", "macro-5", "macro-4", "macro-3"]}}


class NativeRig:
    def __init__(self):
        self.opened = False
        self.ordinal = 4
        self.place_first = 0
        self.ack = 40
        self.rev = count(1)
        self.connection = 0
        self.result = "handled"
        self.ack_delta = 1
        self.toggle_y = True
        self.lose_ack = None
        self.index = ORIGINAL
        self.buttons = []
        self.ctx = Mock(press=self.press, play=self.open)
        self.ctx.runner.still_records = {}
        self.ctx.runner._still_record.side_effect = lambda path: self.ctx.runner.still_records.get(str(path))

    def open(self, name):
        self.buttons.append(name)
        self.opened = True
        if self.lose_ack == name:
            self.lose_ack = None
            raise RuntimeError("lost opening reply")

    def press(self, button, ms):
        self.buttons.append(button)
        if button == "b":
            self.opened = False
        elif button == "down":
            self.ordinal += 1
        elif button == "up":
            self.ordinal -= 1
        elif button == "y" and self.toggle_y:
            self.place_first ^= 1
        self.ack += self.ack_delta
        if self.lose_ack == button:
            self.lose_ack = None
            raise RuntimeError("lost button reply")

    def read(self, _io, _until):
        value = {**hot.PARKED, hot.POPUP: "1" if self.opened else "0", hot.ROLE: "player",
                 "list": hot.MACRO_LIST if self.opened else "", "list.count": "7", "list.index": str(self.ordinal),
                 "list.value": "", "ack": str(self.ack), "ack.result": self.result, "place.first": str(self.place_first)}
        rev = next(self.rev)
        return hot.routes.native_picker.Sample({"values": value, "boot": "boot", "rev": rev, "frame": 100 + rev},
                                              self.connection)


class HotPopupCustody(unittest.TestCase):
    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        self.rig = NativeRig()
        self.stack.enter_context(patch.object(hot.routes, "BridgePickerIO"))
        self.stack.enter_context(patch.object(hot.routes, "_tr_current", side_effect=self.rig.read))
        self.stack.enter_context(patch.object(hot.time, "monotonic", side_effect=count(step=.5)))
        self.popup = hot.Popup(self.rig.ctx, self.stack)

    def test_lost_open_reply_closes_only_observed_owned_popup(self):
        self.rig.lose_ack = "record-popup"
        self.stack.callback(hot.checkout, self.popup, NAMES, ORIGINAL)
        with self.assertRaisesRegex(RuntimeError, "lost opening reply"):
            self.popup.initial = self.popup.open()
        self.stack.close()
        self.assertEqual(self.rig.buttons, ["record-popup", "b"])
        self.assertFalse(self.rig.opened)

    def test_y_needs_a_fresh_single_handled_ack_and_native_place_first(self):
        self.popup.open()
        for delta, result, toggled in ((0, "handled", False), (0, "handled", True), (2, "handled", True),
                                      (1, "ignored", False), (1, "handled", False)):
            with self.subTest(delta=delta, result=result, toggled=toggled):
                self.rig.ack_delta, self.rig.result, self.rig.toggle_y = delta, result, toggled
                self.rig.place_first = 0
                before = self.popup.observe()
                self.rig.buttons.clear()
                with self.assertRaises(RuntimeError):
                    self.popup.press(before, "y", {"place.first": "1"})
                self.assertEqual(self.rig.buttons, ["y"])

    def test_lost_y_dispatch_is_restored_once_with_native_ownership(self):
        before = self.popup.open()
        self.rig.lose_ack = "y"
        with self.assertRaisesRegex(RuntimeError, "lost button reply"):
            self.popup.press(before, "y", {"place.first": "1"},
                             on_send=lambda current: setattr(self.popup, "attempted_y", current))
        self.assertEqual(self.rig.place_first, 1)
        restored = hot.restore_place_first(self.popup, self.popup.observe())
        self.assertEqual(restored.values["place.first"], "0")
        self.assertEqual(self.rig.buttons, ["record-popup", "y", "y"])

    def test_connection_change_blocks_a_and_cleanup_inputs(self):
        before = self.popup.open()
        self.rig.connection = 1
        with self.assertRaisesRegex(RuntimeError, "bridge connection changed"):
            self.popup.press(before, "a", {})
        with self.assertRaisesRegex(RuntimeError, "bridge connection changed"):
            hot.checkout(self.popup, NAMES, ORIGINAL)
        self.assertEqual(self.rig.buttons, ["record-popup"])

    def test_checkout_repositions_by_original_macro_after_active_restoration_reorders(self):
        self.popup.initial = self.popup.open()
        self.popup.attempted_a = self.popup.initial
        self.rig.index = PROMOTED
        self.rig.ordinal = 0

        def restore(_ctx, requested):
            self.assertEqual(requested, ORIGINAL["active"])
            self.assertFalse(self.rig.opened)
            self.rig.index = RESTORED

        with patch.object(hot, "index", side_effect=lambda _: self.rig.index), \
                patch.object(hot, "restore_active", side_effect=restore) as restore_roles:
            hot.checkout(self.popup, NAMES, ORIGINAL)
        restore_roles.assert_called_once()
        self.assertEqual(self.rig.ordinal, 5)
        self.assertFalse(self.rig.opened)
        self.assertNotIn("a", self.rig.buttons)

    def test_cleanup_refuses_unrelated_active_macro_and_does_not_select_another(self):
        self.popup.initial = self.popup.open()
        self.popup.attempted_a = self.popup.initial
        wrong = {**PROMOTED, "active": {"player": "macro-2", "cpu": None}}
        with patch.object(hot, "index", return_value=wrong), \
                patch.object(hot, "restore_active") as restore_roles, self.assertRaises(RuntimeError):
            hot.checkout(self.popup, NAMES, ORIGINAL)
        restore_roles.assert_not_called()
        self.assertEqual(self.rig.buttons, ["record-popup", "b"])
        self.assertFalse(self.rig.opened)

    def test_still_is_bracketed_by_same_focus_and_has_matching_frame_and_sha(self):
        before = self.popup.open()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "native.png"
            Image.new("RGB", (1280, 720)).save(path)
            self.rig.ctx.shot.return_value = path
            record = {"status": "fresh", "boot": "boot", "frame": before.block["frame"],
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            self.rig.ctx.runner.still_records[str(path)] = record
            with patch.object(hot, "identity_distances", return_value={"title_digit": .01}):
                hot.picture_identity(self.popup, before, "proof")
                record["frame"] -= 1
                with self.assertRaisesRegex(RuntimeError, "outside the fenced native focus"):
                    hot.picture_identity(self.popup, before, "stale")
                self.rig.ordinal += 1
                with self.assertRaisesRegex(RuntimeError, "changed during its identity still"):
                    hot.picture_identity(self.popup, before, "reordered")


class HotPictureIdentity(unittest.TestCase):
    def test_digit_and_suffix_controls_reject_neighboring_identity(self):
        doc = json.loads((HERE / "refs/hot-popup-macro-1.json").read_bytes())
        references = doc["references"]
        picture = Image.new("L", tuple(doc["display_size"]))

        def paint(reference, image, target=None):
            x1, y1, x2, y2 = reference["box"]
            width = x2 - x1
            tile = Image.frombytes("L", (width, y2 - y1), bytes(255 if digit == "1" else 0
                for row in reference["rows"] for digit in f"{int(row, 16):0{width}b}"))
            box = tuple(target or reference["box"])
            image.paste(tile.resize((box[2] - box[0], box[3] - box[1])), box[:2])

        for reference in references.values():
            paint(reference, picture)
        self.assertTrue(all(value <= .28 for value in hot.identity_distances(picture, doc).values()))

        wrong = picture.copy()
        x1, y1, x2, y2 = references["title_digit"]["box"]
        wrong.paste(0, (x1, y1, x2, y2))
        paint(doc["neighbor_digit"], wrong, (x1 + 2, y1 + 1, x2 - 2, y2 - 1))
        self.assertGreater(hot.identity_distances(wrong, doc)["title_digit"], .28)

        no_suffix = picture.copy()
        no_suffix.paste(0, tuple(references["linked_on"]["box"]))
        self.assertGreater(hot.identity_distances(no_suffix, doc)["linked_on"], .28)
