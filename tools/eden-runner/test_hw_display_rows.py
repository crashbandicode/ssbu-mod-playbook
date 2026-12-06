"""Behavioral regressions for isolated native display controls."""
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent / "library/packets/hw-cpu-vis"))
import native
import rows_display


class DisplayRowsTests(unittest.TestCase):
    def test_bike_stills_bracket_the_grant_and_match_the_expected_notice(self):
        from types import SimpleNamespace
        import rows_items_respawn as items

        ctx, proof = Mock(), {}
        selected, granted = None, None
        pictures = []

        def tap_menu(_ctx, _here, button):
            nonlocal selected, granted
            if button == "tap-a1":
                if selected is None:
                    selected = 0
                else:
                    granted, selected = selected, None
            else:
                selected += {"main-menu-right": 1, "main-menu-down": 5}[button]
            return SimpleNamespace(values={"editor.sel": str(selected)})

        def read_notice(_ctx, provider, wanted, **kwargs):
            self.assertEqual(provider, "tr.menu")
            self.assertEqual(wanted["notice.body"], {7: "Daisy: Bob-omb", 38: "Wario: Bike"}[granted])
            return wanted

        ctx.shot.side_effect = lambda name: pictures.append((name, selected, granted)) or name
        with (patch.object(items, "taking", return_value=nullcontext((proof, Mock()))),
              patch.object(items, "reset"), patch.object(items.routes, "tr_goto"),
              patch.object(items.routes, "tr_close"), patch.object(items, "menu"),
              patch.object(items, "tap_menu", side_effect=tap_menu), patch.object(items, "tap"),
              patch.object(items, "state", side_effect=read_notice), patch.object(items.time, "sleep")):
            items.give_items(ctx)
        self.assertEqual(pictures, [("wario-bike-tile", 38, 7), ("wario-bike-notice", None, 38)])
        self.assertEqual(proof["bike_tile"]["selection"], "38")

    def test_strip_chord_isolates_grader_and_restores_original_options(self):
        for original_strip in ([0, 1], [1, 0]):
            with self.subTest(original_strip=original_strip):
                menu = {"spacing_grader": [1, 0], "input_display_strip": original_strip,
                        "input_display_toggle": [int(i in (5, 9)) for i in range(16)]}
                proof = {"samples": {}, "settings": []}
                ctx = Mock()
                edges = []

                def set_option(_ctx, page, row, kind, target, labels):
                    self.assertEqual((page, row, kind), ("display_controls", "spacing_grader", "toggle"))
                    menu[row] = target
                    return {"row": row, "after": target}

                io, anchor = Mock(), object()
                recovery = []

                def restore_strip(_ctx, target, observed_io, observed_anchor, *, qualify_only=False):
                    self.assertIs(observed_io, io)
                    self.assertIs(observed_anchor, anchor)
                    self.assertEqual(target, original_strip)
                    recovery.append(qualify_only)
                    if qualify_only:
                        self.assertEqual(menu["input_display_strip"], target)
                    else:
                        menu["input_display_strip"] = target
                    return target

                def toggle_strip(_ctx, target, observed_io, observed_anchor):
                    self.assertIs(observed_io, io)
                    self.assertIs(observed_anchor, anchor)
                    self.assertEqual(menu["spacing_grader"], [0, 1])
                    self.assertNotEqual(menu["input_display_strip"], target)
                    menu["input_display_strip"] = target
                    edges.append(target)
                    return {"screen": "training"}

                with (patch("native.settings", return_value=menu),
                      patch("native.set_option", side_effect=set_option),
                      patch.object(rows_display, "settings", return_value=menu),
                      patch.object(rows_display, "taking", return_value=nullcontext((proof, Mock()))),
                      patch.object(rows_display.routes, "BridgePickerIO", return_value=io),
                      patch.object(rows_display.routes, "_tr_current", return_value=anchor),
                      patch.object(rows_display, "restore_strip", side_effect=restore_strip),
                      patch.object(rows_display, "toggle_strip", side_effect=toggle_strip),
                      patch.object(rows_display, "tap_action"), patch.object(rows_display, "roles"),
                      patch.object(rows_display.time, "sleep")):
                    rows_display.input_display(ctx)

                self.assertEqual(edges, [[1, 0], [0, 1]] if original_strip == [0, 1]
                                 else [[0, 1], [1, 0], [0, 1]])
                self.assertEqual(recovery, [True, False])
                io.cursor.close.assert_called_once()
                self.assertEqual(menu["spacing_grader"], [1, 0])
                self.assertEqual(menu["input_display_strip"], original_strip)

    def test_stick_directions_use_the_floor_below_the_reset_platform(self):
        spawn = [{"kind": 8, "x": -40.0, "y": 24.129, "situation": 0, "status": 0},
                 {"kind": 2, "x": 40.0, "y": 24.129, "situation": 0, "status": 0}]
        actor = dict(spawn[0])
        proof = {"samples": {}}
        ctx = Mock()

        def read(*_args):
            return [dict(actor), dict(spawn[1])]

        def reset(_ctx, _read):
            actor.update(spawn[0])
            return read()

        def stick(x, y, milliseconds):
            if (x, y, milliseconds) == (-1, 0, 400):
                actor.update(x=-74.405, y=12.729, situation=2, status=14)
            elif (x, y, milliseconds) == (1, 0, 400):
                if actor["situation"] == 2:
                    actor.update(x=-81.7136, y=-9.935743, situation=1, status=118)
                else:
                    actor.update(x=2.0, y=.0102595)
            else:
                actor["x"] += 12 * x

        def call(verb, params):
            if verb == "input.stick" and params["stick"] == "right":
                actor["status"] = 42 if params["x"] else 0

        def observe(_ctx, out, read_pair, _seconds):
            out.append(read_pair())

        ctx.stick.side_effect = stick
        ctx.call.side_effect = call
        with (patch.object(rows_display, "taking", return_value=nullcontext((proof, Mock()))),
              patch.object(rows_display, "restoring", return_value=nullcontext(Mock())),
              patch.object(rows_display, "roles"),
              patch.object(rows_display, "reset", side_effect=reset),
              patch.object(rows_display, "action_positions", side_effect=read),
              patch.object(rows_display, "observe", side_effect=observe),
              patch.object(rows_display.routes, "tr_close"),
              patch.object(rows_display.time, "sleep")):
            rows_display.strip_sticks(ctx)

        self.assertEqual(proof["samples"]["spawn"], spawn)
        self.assertEqual([pair[0]["x"] for pair in proof["samples"]["directions"]], [2, -10, 2, 2])
        self.assertEqual(proof["samples"]["c-stick"][1][0]["status"], 42)
        self.assertEqual(proof["reset"], spawn)

    def test_hit_grab_samples_steady_guard_while_mapped_button_is_held(self):
        ctx = Mock()
        initial = [dict(frame=100, kind=kind, status=0, x=x, y=.01, dmg=0)
                   for kind, x in ((0, 0), (2, 10))]
        proof = {"samples": {}, "settings": []}
        active = False

        @contextmanager
        def holding(_ctx, button, *, until):
            nonlocal active
            self.assertEqual(button, "zl")
            self.assertGreaterEqual(until, 780)
            active = True
            try:
                yield
            finally:
                active = False

        def position(_ctx, roles):
            self.assertTrue(active)
            self.assertIs(roles, initial)
            return [{**roles[0], "status": 28, "frame": 107}, {**roles[1], "frame": 107}]

        def observe(_ctx, samples, read, _seconds):
            samples.append(read())

        def speed(_ctx, direction, target, *, on_observed=None, boot=None):
            self.assertFalse(active)
            if direction == "left":
                self.assertEqual(target, .25)
                on_observed({"boot": "shield-boot"})
            else:
                self.assertEqual((direction, target, boot), ("right", 1, "shield-boot"))
            return {}

        with (patch.object(rows_display, "taking", return_value=nullcontext((proof, Mock()))),
              patch.object(rows_display, "restoring", return_value=nullcontext(Mock())),
              patch.object(rows_display, "training_fixture", return_value=nullcontext()),
              patch.object(rows_display, "reset"),
              patch.object(rows_display, "roles", return_value=initial),
              patch.object(rows_display, "action_button", return_value="zl"),
              patch.object(rows_display, "held", side_effect=holding),
              patch.object(rows_display, "action_positions", side_effect=position),
              patch.object(rows_display, "observe", side_effect=observe),
              patch.object(native, "speed", side_effect=speed),
              patch.object(rows_display, "fighter_action", return_value=123),
              patch.object(rows_display.time, "sleep")):
            rows_display.hit_grab(ctx)

        self.assertEqual(proof["shield"], 107)
        self.assertEqual(proof["samples"]["Shield bubble over hurtboxes"][1][0]["status"], 28)


if __name__ == "__main__":
    unittest.main()
