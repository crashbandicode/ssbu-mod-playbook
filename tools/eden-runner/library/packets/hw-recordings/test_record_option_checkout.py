"""Interrupted native settings setters retain their before-image."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import recording_inputs as controls


class OptionCheckout(unittest.TestCase):
    def exercise(self, *, change_boot=False):
        ctx = Mock()
        live = {"open":"1", "page":"recording", "row_id":"combo_helper", "list.value":"[OFF]",
                "place.phase":"idle", "recording.capture.role":"", "recording.popup.open":"0",
                "playback.indicator":""}
        boot = ["initial"]
        attempts = []

        def snapshot(*_):
            return SimpleNamespace(block={"boot":boot[0]}, connection=1, values=dict(live))

        def setter(_, action, value, *, state, observe):
            self.assertEqual(state["list.value"], live["list.value"])
            attempts.append(value)
            live["list.value"] = f"[{value}]"
            if value == "ON":
                if change_boot:
                    boot[0] = "different"
                raise RuntimeError("lost ACK")

        with patch.object(controls.routes, "BridgePickerIO") as io, \
                patch.object(controls.routes, "_tr_current", side_effect=snapshot), \
                patch.object(controls, "focus_option"), patch.object(controls, "option", side_effect=setter):
            with self.assertRaisesRegex(RuntimeError, "lost ACK") as caught:
                with controls.temporary_option(ctx, "combo_helper", "ON"):
                    self.fail("Unexpected admission after a lost ACK")
            if change_boot:
                self.assertIn("bridge boot changed", caught.exception.__notes__[0])
            io.return_value.cursor.close.assert_called_once()
        return attempts, live["list.value"]

    def test_setter_mutated_before_ack_restores_live_option(self):
        self.assertEqual(self.exercise(), (["ON", "OFF"], "[OFF]"))

    def test_another_boot_receives_no_restore_input(self):
        attempts, _ = self.exercise(change_boot=True)
        self.assertEqual(attempts, ["ON"])
