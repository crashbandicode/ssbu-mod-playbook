"""Host tests for the scoped named-Setup row and its native text gates."""
from contextlib import contextmanager
from pathlib import Path
import json
import sys
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

RUNNER = Path(__file__).resolve().parent
for packet in ("hw-cpu-vis", "hw-saves", "tr-smoke"):
    sys.path.insert(0, str(RUNNER / "library" / "packets" / packet))

import cloud
import named_setup as subject


def actor(kind, x, y, damage, frame=32):
    return {"kind": kind, "x": x, "y": y, "lr": -1., "dmg": damage,
            "status": 0, "situation": 0, "frame": frame}


def draw_mask(field):
    reference = subject.GLYPHS[field]
    left, top, right, _bottom = reference["box"]
    width = right - left
    frame = Image.new("RGB", (1280, 720), (15, 15, 15))
    for y, row in enumerate(reference["rows"]):
        for x, bit in enumerate(f"{int(row, 16):0{width}b}"):
            if bit == "1":
                frame.putpixel((left+x, top+y), (255, 255, 255))
    return frame


class NamedSetupTests(unittest.TestCase):
    def setUp(self):
        self.poses = [actor(8, 2.44967, .010259508, 0), actor(2, 17.206495, 47.199, 13.86)]

    def setup_json(self):
        player, cpu = subject.pose_record(self.poses)
        return {"schema_version": 1, "game_version": "13.0.5", "stage_id": 0, "name": "hw69",
                "player": player, "cpu": cpu}

    def test_saved_file_covers_actual_both_roles_and_damage(self):
        doc = self.setup_json()
        _, comparison = subject.setup_record(json.dumps(doc), self.poses)
        self.assertEqual([row["pose"]["x"]["f32_steps"] for row in comparison], [0, 0])
        doc["cpu"]["percent"] = 80.0
        with self.assertRaisesRegex(ValueError, "damage differs"):
            subject.setup_record(json.dumps(doc), self.poses)

    def test_rejects_wrong_setup_or_swapped_character(self):
        doc = self.setup_json()
        doc["name"] = "hw690"
        with self.assertRaisesRegex(ValueError, "identity differs"):
            subject.setup_record(json.dumps(doc), self.poses)
        doc["name"] = "hw69"
        doc["cpu"]["fighter_kind"] = 8
        with self.assertRaisesRegex(RuntimeError, "fighter"):
            subject.setup_record(json.dumps(doc), self.poses)

    def test_each_role_must_move_in_a_new_fenced_frame(self):
        still_cpu = [dict(self.poses[0], x=3.0, frame=33), dict(self.poses[1], frame=33)]
        with self.assertRaisesRegex(ValueError, "both roles"):
            subject.displaced(self.poses, still_cpu)
        still_cpu[1]["x"] -= 2
        p1, cpu = subject.displaced(self.poses, still_cpu)
        self.assertAlmostEqual(p1, .55033)
        self.assertEqual(cpu, 2.0)
        still_cpu[1]["frame"] = 32
        with self.assertRaisesRegex(ValueError, "stale"):
            subject.displaced(self.poses, still_cpu)

    def test_wrong_keyboard_initial_state_suffix_and_blank_are_rejected(self):
        final = draw_mask("keyboard_hw69")
        reference = subject.GLYPHS["keyboard_hw69"]
        self.assertEqual(subject.text_distance(final, reference), 0)
        self.assertGreater(subject.text_distance(draw_mask("keyboard_initial"), reference), subject.STOCK_TEXT_LIMIT)
        self.assertGreater(subject.text_distance(Image.new("RGB", (1280, 720)), reference), subject.STOCK_TEXT_LIMIT)
        ImageDraw.Draw(final).rectangle((241, 84, 255, 107), fill="white")
        self.assertGreater(subject.text_distance(final, reference), subject.STOCK_TEXT_LIMIT)

    @staticmethod
    def applet(text, window="keyboard", field_window=None):
        def widget(name, kind, obj_id, host, **props):
            return {"name": name, "class": kind, "id": obj_id, "window": host,
                    "visible": True, "enabled": True,
                    "properties": {key: {"value": val} for key, val in props.items()}}
        return [
            dict(widget("QtSoftwareKeyboardDialog", "QtSoftwareKeyboardDialog", window, window),
                 modality=2),
            widget("text_edit_osk", "QTextEdit", "text", field_window or window, plainText=text),
            widget("label_characters_box", "QLabel", "count", window, text=f"{len(text)}/48"),
        ]

    def test_eden_native_applets_only_observe_read_only_tree_between_pad_actions(self):
        ctx = Mock()
        ctx.shot.return_value = "native.png"
        ctx.call.side_effect = [self.applet(text) for text in [
            "Setup", "Setup", "Setu", "Set", "Se", "S", "", "h", "hw", "hw6", "hw69",
        ]]
        with patch.object(subject, "pad") as pad, patch.object(subject.native, "state"):
            proof = subject.enter_eden_name(ctx)
        self.assertEqual(proof["confirmation"]["text"], "hw69")
        self.assertEqual(proof["confirmation"]["length"], "4/48")
        self.assertEqual({call.args[0] for call in ctx.call.call_args_list}, {"ui.tree"})
        self.assertEqual([call.args[-1] for call in pad.call_args_list[:10]], ["r"]*5 + ["b"]*5)
        self.assertNotIn("plus", [call.args[-1] for call in pad.call_args_list])

    def test_eden_applets_refuse_ignored_backspace_or_foreign_field(self):
        for second, third in ((self.applet("Setup"), self.applet("Setup")),
                              (self.applet("Setup", field_window="foreign"), None)):
            with self.subTest(second=second, third=third):
                ctx = Mock()
                ctx.shot.return_value = "native.png"
                ctx.call.side_effect = [self.applet("Setup"), second, third]
                with (patch.object(subject, "pad") as pad, patch.object(subject.native, "state"),
                      self.assertRaisesRegex(ValueError, "keyboard")):
                    subject.enter_eden_name(ctx)
                self.assertTrue(all(call.args[-1] in ("r", "b") for call in pad.call_args_list))

    def test_eden_only_closes_verified_stock_pause_after_naming(self):
        ctx = Mock()
        idle = {"screen": "training", "pause.open": "no"}
        base = {"screen": "pause", "pause.open": "yes", "pause.panel": "base"}
        with patch.object(subject.native, "state", return_value=idle), patch.object(subject, "pad") as pad:
            subject.clear_eden_stock_pause(ctx)
            pad.assert_not_called()
        with patch.object(subject.native, "state", side_effect=[base, idle]) as read, patch.object(subject, "pad") as pad:
            subject.clear_eden_stock_pause(ctx)
            pad.assert_called_once_with(ctx, "plus")
            self.assertEqual(read.call_args.args[-1],
                             {"screen": "training", "pause.open": "no", "input.owner": "native"})
        with (patch.object(subject.native, "state", return_value=dict(base, **{"pause.panel": "detail"})),
              patch.object(subject, "pad") as pad, self.assertRaisesRegex(ValueError, "unexpected owner")):
            subject.clear_eden_stock_pause(ctx)
        pad.assert_not_called()

    def test_native_library_walk_never_selects_before_verifying_name(self):
        with (patch.object(subject, "screen", side_effect=[{"matched": False}] * 4
                    + [{"matched": True}]) as screen,
              patch.object(subject, "pad") as pad,
              patch.object(subject.native, "state")):
            self.assertTrue(subject.find_setup(Mock(), 7)["matched"])
        self.assertEqual(screen.call_count, 5)
        self.assertEqual([call.args[-1] for call in pad.call_args_list],
                         ["right", "right", "right", "left", "left", "left", "down"])

    def test_restore_here_checks_slot_custody_before_confirming(self):
        ctx = Mock()
        menu = Mock()
        raw = json.dumps(self.setup_json()).encode()
        with (patch.object(subject, "displaced"), patch.object(subject, "menu_row"),
              patch.object(subject, "pad") as pad, patch.object(subject, "find_setup"),
              patch.object(subject, "screen"), patch.object(subject.native, "state"),
              patch.object(subject.native, "menu", return_value=menu),
              patch.object(subject, "numbered_target", side_effect=RuntimeError("slot occupied")),
              patch.object(subject.routes, "tr_close") as close):
            with self.assertRaisesRegex(RuntimeError, "slot occupied"):
                subject.restore_saved(ctx, Mock(), Mock(), self.poses, "save-1", raw, self.setup_json(),
                                      {}, Mock(), {"samples": {}}, Mock())
        # Two A presses enter the library and open the file actions. There is no Restore A.
        self.assertEqual([call.args[-1] for call in pad.call_args_list], ["a", "a"])
        close.assert_not_called()

    def test_restore_here_qualifies_the_serialized_setup_slot_pair(self):
        doc = self.setup_json()
        doc["player"]["held_item"] = {"kind": "item"}
        doc["player"]["charge"] = {"charge": 22}
        legacy_player, legacy_cpu = (subject.setup_slot_records(doc)[role] for role in ("player", "cpu"))
        self.assertEqual(legacy_player, {**doc["player"], "state": "NoAction", "saved_stage": 0,
                                        "steve_state": None, "mii": None})
        self.assertEqual(legacy_cpu, {**doc["cpu"], "state": "NoAction", "saved_stage": 0,
                                     "steve_state": None, "held_item": None, "mii": None})

    def test_restore_here_withholds_restore_a_for_a_numbered_companion(self):
        ctx = Mock()
        raw = json.dumps(self.setup_json()).encode()
        with (patch.object(subject, "displaced"), patch.object(subject, "menu_row"),
              patch.object(subject, "pad") as pad, patch.object(subject, "find_setup"),
              patch.object(subject, "screen"), patch.object(subject.native, "state"),
              patch.object(subject.native, "menu"),
              patch.object(subject, "numbered_target", return_value=("boot", 0, None)),
              patch.object(subject, "reserve_numbered", side_effect=RuntimeError("save_states.json.bak")) as reserve,
              patch.object(subject.routes, "tr_close") as close,
              self.assertRaisesRegex(RuntimeError, r"save_states\.json\.bak")):
            subject.restore_saved(ctx, Mock(), Mock(), self.poses, "save-1", raw, self.setup_json(),
                                  {}, Mock(), {"samples": {}}, Mock())
        reserve.assert_called_once_with(ctx, boot="boot")
        self.assertEqual([call.args[-1] for call in pad.call_args_list], ["a", "a"])
        close.assert_not_called()

    def test_setup_run_refuses_companions_before_settings_or_binding_for_both_paths(self):
        ctx = Mock()
        for old in (None, "save-1"):
            with (self.subTest(bound=old), patch.object(subject, "idle"),
                  patch.object(subject.native, "roles", return_value=[{"status": 0, "situation": 0, "dmg": 0}]),
                  patch.object(subject, "setup_files", return_value={}),
                  patch.object(subject, "binding", return_value=old),
                  patch.object(subject, "numbered_target", return_value=("boot", 0, None)),
                  patch.object(subject, "reserve_numbered", side_effect=RuntimeError("inherited backup")) as reserve,
                  patch.object(subject.native, "restoring") as settings,
                  patch.object(subject, "binding_control") as binding,
                  patch.object(subject, "pad") as pad,
                  self.assertRaisesRegex(RuntimeError, "inherited backup")):
                subject.run(ctx)
            reserve.assert_called_once_with(ctx, boot="boot")
            settings.assert_not_called()
            binding.assert_not_called()
            pad.assert_not_called()

    def test_bound_save_is_used_without_creating_or_changing_any_binding(self):
        ctx, set_value = Mock(), Mock()
        with (patch.object(subject, "saves") as read, patch.object(subject, "numbered_save") as allocate):
            with subject.binding_control(ctx, "save-8", {}, set_value) as (chosen, owned):
                self.assertEqual((chosen, owned), ("save-8", {}))
        read.assert_not_called()
        allocate.assert_not_called()
        set_value.assert_not_called()

    def test_unbound_profile_uses_reserved_native_save_then_unbinds(self):
        ctx, set_value = Mock(), Mock()
        proof = {}
        @contextmanager
        def allocate(inner_ctx, records, original, *, before_unbind):
            self.assertEqual((inner_ctx, records, original), (ctx, {}, None))
            yield "save-1", "frozen-digest"
            before_unbind()

        with (patch.object(subject, "saves", return_value={}),
              patch.object(subject, "numbered_save", side_effect=allocate)):
            with subject.binding_control(ctx, None, proof, set_value) as (chosen, owned):
                self.assertEqual(chosen, "save-1")
                self.assertEqual(owned, {"saves/save-1.json": "frozen-digest"})
                set_value.assert_not_called()
        set_value.assert_called_once_with("save_state_enable", (0,), "toggle", "saves")
        self.assertEqual(proof["numbered_control"], {"path": "saves/save-1.json", "sha256": "frozen-digest"})

    def test_new_binding_appearing_after_reservation_blocks_native_save(self):
        ctx = Mock()
        with (patch.object(subject, "saves", return_value={}), patch.object(cloud, "reserve"),
              patch.object(cloud, "index", return_value={"bound_save": "operator"}),
              patch.object(cloud, "chord") as pad):
            with self.assertRaisesRegex(ValueError, "still bound"), subject.binding_control(ctx, None, {}, Mock()):
                self.fail("numbered Save accepted a live binding")
        pad.assert_not_called()
