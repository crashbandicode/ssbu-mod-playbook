"""Native acknowledgement and checkout regressions without a title or controller."""
from contextlib import nullcontext
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import hw_recordings
import record_cpu
import record_drills
import record_mismatch
import record_take
import recording_inputs


class RecordingCleanup(unittest.TestCase):
    def test_lost_checkbox_ack_commits_partial_edit_before_restoring_original_bits(self):
        ctx = Mock()
        native, persisted = [1, 0], [1, 0]
        state = {"open": "0", "page": "cpu", "row_id": "mash_state",
                 "list": "page", "list.index": "0", "list.count": "2",
                 "ack": "0", "ack.result": "handled"}
        lost = True

        def press(button, length):
            nonlocal lost
            self.assertEqual((button, length), ("a", 88))
            state["ack"] = str(int(state["ack"]) + 1)
            if state["list"] == "page":
                state["list"] = "popup/mash_state"
                return
            native[int(state["list.index"])] ^= 1
            if lost:
                lost = False
                raise RuntimeError("lost first checkbox acknowledgement")

        def close(ctx):
            state.update(open="0", list="page")

        writes = []
        def writer(ctx, cursor, deadline):
            self.assertEqual(state["open"], "0")
            persisted[:] = native
            writes.append(persisted.copy())

        ctx.press.side_effect = press
        with patch.object(record_cpu, "training_epoch", side_effect=lambda ctx: nullcontext(lambda: state.copy())), \
             patch.object(record_cpu, "flags", side_effect=lambda *a: persisted.copy()), \
             patch.object(record_cpu, "at", side_effect=lambda ctx, name, index: state.update({"list.index": str(index)})), \
             patch.object(recording_inputs.routes, "tr_goto", side_effect=lambda *a, **kw: state.update(open="1", list="page")), \
             patch.object(recording_inputs.routes, "tr_close", side_effect=close), \
             patch.object(recording_inputs.routes, "instance_path", return_value=HERE / "bridge.log"), \
             patch.object(recording_inputs.routes, "LogCursor"), \
             patch.object(recording_inputs.routes, "_wait_writer", side_effect=writer):
            with self.assertRaisesRegex(RuntimeError, "lost first checkbox"):
                with record_cpu.temporary_checkboxes(ctx, "Mash", "mash_state", [0, 1]):
                    self.fail("The row body must not run after partial setup")
        self.assertEqual(writes, [[0, 0], [1, 0]])
        self.assertEqual((native, persisted, state["open"]), ([1, 0], [1, 0], "0"))

    def test_lost_popup_open_ack_closes_only_the_same_qualified_popup(self):
        for same_boot in (True, False):
            with self.subTest(same_boot=same_boot):
                ctx = Mock()
                state = {"open": "0", "recording.popup.open": "0", "recording.popup.role": "",
                         "list": "recording/popup/8/1"}

                def observe(**kwargs):
                    if state["recording.popup.open"] == "1" and not same_boot:
                        raise RuntimeError("bridge boot changed")
                    return state.copy()

                def open_popup(name):
                    state.update({"recording.popup.open": "1", "recording.popup.role": "cpu"})
                    raise RuntimeError("lost popup acknowledgement")

                ctx.play.side_effect = open_popup
                ctx.press.side_effect = lambda *args: state.update({"recording.popup.open": "0"})
                with self.assertRaisesRegex(RuntimeError, "lost popup acknowledgement") as failure:
                    with hw_recordings.recording_popup(ctx, observe):
                        self.fail("Unexpected popup body")
                if same_boot:
                    ctx.press.assert_called_once_with("b", 88)
                    self.assertEqual(state["recording.popup.open"], "0")
                else:
                    ctx.press.assert_not_called()
                    self.assertTrue(any("bridge boot changed" in note for note in failure.exception.__notes__))
                self.assertEqual(state["recording.popup.role"], "cpu")

    def test_lost_record_ack_stops_owned_capture_without_repeating_a_refused_chord(self):
        for landed in (True, False):
            with self.subTest(landed=landed):
                state = {"open": "0", "recording.popup.role": "player", "recording.capture.role": ""}
                ctx = Mock()

                def send(name):
                    if not state["recording.capture.role"]:
                        if landed:
                            state["recording.capture.role"] = "player"
                        raise RuntimeError("lost Record acknowledgement")
                    state["recording.capture.role"] = ""

                ctx.play.side_effect = send
                with patch.object(record_take, "require_roster"), patch.object(record_take, "menu"):
                    with self.assertRaisesRegex(RuntimeError, "lost Record acknowledgement"):
                        with record_take.capture_role(ctx, "player", lambda **kw: state.copy()):
                            self.fail("Unexpected recording body")
                self.assertEqual(state["recording.capture.role"], "")
                self.assertEqual(ctx.play.call_count, 2 if landed else 1)

    def test_unknown_roster_refuses_before_reset_or_binding_lookup(self):
        ctx = Mock()
        with patch.object(recording_inputs, "roster_kinds", return_value=(-1, -2)), \
             patch.object(recording_inputs, "controls") as controls:
            with self.assertRaisesRegex(RuntimeError, "Expected native roster"):
                recording_inputs.contact_setup(ctx, ("Pikachu", "Link"))
        controls.assert_not_called()
        ctx.play.assert_not_called()
        ctx.press.assert_not_called()

    def test_partial_roster_change_restores_but_unknown_seat_refuses_navigation(self):
        fighter = {"Pikachu": 8, "Link": 2, "Mario": 0, "Ryu": 60}
        ctx = Mock()
        for current, expected in (((0, 2), (8, 2)), ((0, -1), (0, -1))):
            with self.subTest(current=current):
                live = list(current)

                def apply(ctx, seat, name, before, observe):
                    self.assertEqual(tuple(live), before)
                    live[seat] = fighter[name]

                with patch.object(record_drills, "roster_kinds", side_effect=lambda ctx: tuple(live)), \
                     patch.object(record_drills.routes, "fighter_entry", side_effect=lambda n: {"kind": fighter[n]}), \
                     patch.object(record_drills, "change", side_effect=apply) as change:
                    with self.assertRaisesRegex(RuntimeError, "lost fighter acknowledgement") as failure:
                        with record_drills.roster_checkout(ctx, choices=(("Mario",), ("Ryu",)),
                                                           observe=lambda: {"open": "0"}):
                            raise RuntimeError("lost fighter acknowledgement")
                self.assertEqual(tuple(live), expected)
                if current[1] == -1:
                    change.assert_not_called()
                    self.assertTrue(any("Unrecognized native roster" in note for note in failure.exception.__notes__))

    def test_failed_mismatch_open_retires_only_the_proven_prompt(self):
        for landed in (True, False):
            with self.subTest(landed=landed):
                ctx = Mock()
                visible = False

                def show(_):
                    nonlocal visible
                    visible = landed
                    raise RuntimeError("lost Play acknowledgement")

                def header(ctx, label, present):
                    if present is not None:
                        self.assertEqual(visible, present)
                    return visible

                def close(*args):
                    nonlocal visible
                    visible = False

                ctx.play.side_effect, ctx.press.side_effect = show, close
                with patch.object(record_mismatch, "index", return_value={"active": {"player": "own"}}), \
                     patch.object(record_mismatch, "require_roster"), patch.object(record_mismatch, "menu"), \
                     patch.object(record_mismatch, "header", side_effect=header):
                    with self.assertRaisesRegex(RuntimeError, "lost Play acknowledgement"):
                        with record_mismatch.mismatch_prompt(ctx, "own", "keep", lambda **kw: {"open": "0"}):
                            self.fail("Unexpected mismatch body")
                if landed:
                    ctx.press.assert_called_once_with("b", 100)
                else:
                    ctx.press.assert_not_called()
                self.assertFalse(visible)

    def test_track_binds_inputs_and_id_with_exact_native_length(self):
        expect = [dict(buttons=0, lstick_x=-1, lstick_y=0, rstick_x=4, rstick_y=0)]
        packed = b"\x00\x00\x00\x00\xff\x00\x04\x00"
        track = struct.pack("<4sHBBIIQQBB6x", b"TRPS", 2, 2, 44, 1, 1, record_take.fnv64(b"own"),
                            record_take.fnv64(packed), 1, 0) + bytes(88)
        record_take.verify_track("own", expect, track)
        for key, frames, raw in (("other", expect, track), ("own", [{**expect[0], "lstick_x": 1}], track),
                                 ("own", expect, track[:-1])):
            with self.subTest(key=key, frames=frames, size=len(raw)), self.assertRaisesRegex(RuntimeError, "bind"):
                record_take.verify_track(key, frames, raw)
