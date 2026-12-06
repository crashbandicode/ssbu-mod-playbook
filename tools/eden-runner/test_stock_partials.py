"""Focused controls for the native Kirby Copy and stock CSS predicates."""
from contextlib import nullcontext
from hashlib import sha256
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import native_picker
import routes

PACKET = Path(__file__).resolve().parent / "library/packets/hw-cpu-vis"


def load(name):
    location = PACKET / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, location)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


stock = load("stock_partials")
materialize = load("materialize")
BOOT = "0x0000000000000001"


def owner(*, boot=BOOT, rev, connection=1, fields=None):
    values = dict(routes.TRAINING_CSS, focus="css.training.tile",
                  **{"observation.active": "yes", "screen.gen": "2", "screen.gap": "0"})
    values.update(fields or {})
    values.update(schema="ssbu.ui/1", boot=boot, rev=str(rev), observation=str(rev))
    return native_picker.Sample({"name": "ssbu.ui", "schema": "ssbu.ui/1", "boot": boot,
                                 "rev": rev, "filtered": False, "values": values}, connection)


def idle(frame, status=0):
    return [{"status": status, "situation": 0, "dmg": 0, "frame": frame},
            {"status": 0, "situation": 0, "dmg": 0, "frame": frame}]


class StockPartialsTests(unittest.TestCase):
    def css_window(self, items):
        io, ctx = MagicMock(), MagicMock()
        wall = 0.0

        def read(provider, cap):
            nonlocal wall
            wall, value = next(items)
            return value

        io.read.side_effect = read
        with (patch.object(stock.routes, "BridgePickerIO", return_value=io),
              patch.object(stock.time, "monotonic", side_effect=lambda: wall)):
            return stock._settled_css(ctx, {"boot": BOOT, "revision": 1, "observation": 1})

    def test_unknown_owner_interrupts_window_even_after_one_valid_reply(self):
        _, _, witness = self.css_window(iter([
            (.1, owner(rev=2)),
            (.16, owner(rev=3, fields=routes._TRAINING_CSS_SETTLING)),
            (.3, owner(rev=4)),
            (1.11, owner(rev=5)),
            (1.35, owner(rev=6)),
        ]))
        self.assertEqual(witness["first"]["rev"], 4)
        self.assertEqual(witness["last"]["rev"], 6)
        self.assertEqual(witness["sample_count"], 3)

    def test_repeated_snapshot_cannot_close_css_window(self):
        repeated = owner(rev=2)
        _, _, witness = self.css_window(iter([
            (.1, repeated), (1.2, repeated), (1.3, owner(rev=3)),
        ]))
        self.assertEqual(witness["last"]["rev"], 3)
        self.assertEqual(witness["sample_count"], 2)

    def test_native_gap_between_two_valid_replies_restarts_the_window(self):
        _, _, witness = self.css_window(iter([
            (.1, owner(rev=2)),
            (1.2, owner(rev=3, fields={"screen.gap": "1"})),
            (1.7, owner(rev=4, fields={"screen.gap": "1"})),
            (2.3, owner(rev=5, fields={"screen.gap": "1"})),
        ]))
        self.assertEqual(witness["first"]["rev"], 3)
        self.assertEqual(witness["last"]["rev"], 5)

    def test_unsafe_css_context_and_second_boot_refuse(self):
        checks = [
            ({"fields": {"screen.context": "local_wireless"}}, "different native screen"),
            ({"boot": "0x0000000000000002"}, "boot changed"),
            ({"connection": 2}, "connection changed"),
        ]
        for input_values, expected in checks:
            with self.subTest(input_values=input_values), self.assertRaisesRegex((RuntimeError, ValueError), expected):
                self.css_window(iter([(.1, owner(rev=2)), (1.2, owner(rev=3, **input_values))]))


    def test_native_toggle_requires_exact_focused_bracketed_value(self):
        ctx, mark = MagicMock(), MagicMock()
        expected = {"open": "1", "page": stock.DISPLAY, "row_id": "taunts", "row": "Taunts"}
        with (patch.object(stock.routes, "tr_goto"), patch.object(stock.routes, "tr_close") as close,
              patch.object(stock.time, "sleep"), patch.object(stock, "await_setting") as readback,
              patch.object(stock, "menu") as menu):
            for setting, value in ((stock.OFF, "[OFF]"), (stock.ON, "[ON]")):
                with self.subTest(value=value):
                    proof = {}
                    menu.return_value = SimpleNamespace(values=dict(expected, **{"list.value": value}))
                    readback.return_value = setting
                    stock._option_on_film(ctx, proof, mark, stock.DISPLAY, "taunts", setting)
                    self.assertEqual(proof["taunts"], menu.return_value.values)
                    close.assert_called_with(ctx)
                    readback.assert_called_with(ctx, "taunts", setting)
            for invalid in ({"list.value": "Off"}, {"list.value": "[off]"}, {"list.value": "[ON]"},
                            {"page": stock.FIGHTERS_PAGE}, {"row_id": "defense"}, {"open": "0"}):
                with self.subTest(invalid=invalid):
                    close.reset_mock()
                    mark.reset_mock()
                    menu.return_value = SimpleNamespace(values=expected | {"list.value": "[OFF]"} | invalid)
                    with self.assertRaisesRegex(ValueError, "taunts did not visibly read Off"):
                        stock._option_on_film(ctx, {}, mark, stock.DISPLAY, "taunts", stock.OFF)
                    close.assert_not_called()
                    mark.assert_not_called()

    def test_lobby_stages_requires_acknowledged_model_grid_on_its_page(self):
        ctx, mark = MagicMock(), MagicMock(side_effect=RuntimeError("grid witness recorded"))
        top_fields = {"open": "1", "page": stock.FIGHTERS_PAGE, "depth": "0",
                      "row_id": "lobby_stages", "editor": "", "editor.sel": "-1"}
        top = SimpleNamespace(values=top_fields)
        observed = top_fields | {"depth": "1", "row_id": "", "editor.sel": "0"}
        proof = {}
        with (patch.object(stock, "_check_stage_fixture"), patch.object(stock, "roles"),
              patch.object(stock, "settings", return_value={"training_stage_rotation": stock.OFF}),
              patch.object(stock, "taking", side_effect=lambda *args: nullcontext((proof, mark))),
              patch.object(stock, "_return_to_battlefield", side_effect=lambda *args: nullcontext()),
              patch.object(stock, "menu", return_value=top) as menu, patch.object(stock.routes, "tr_goto"),
              patch.object(stock.routes, "BridgePickerIO") as bridge_io,
              patch.object(stock.routes, "_tr_input") as menu_input):
            menu_input.return_value = SimpleNamespace(values=observed)
            with self.assertRaisesRegex(RuntimeError, "grid witness recorded"):
                stock.stage_rotation(ctx)
            self.assertEqual(proof["stage_grid"], observed)
            args, kwargs = menu_input.call_args
            self.assertEqual(args[:3], (bridge_io.return_value, top, "tap-a1"))
            self.assertEqual(kwargs, {"source": ("editor.sel",)})

            for invalid in ({"depth": "0"}, {"depth": "2"}, {"editor.sel": "1"}, {"open": "0"},
                            {"editor": "StageGrid"}, {"row_id": "lobby_stages"}, {"page": stock.DISPLAY}):
                with self.subTest(invalid=invalid):
                    mark.reset_mock()
                    menu_input.return_value = SimpleNamespace(values=observed | invalid)
                    with self.assertRaisesRegex(ValueError, "native Lobby Stages grid failed to open"):
                        stock.stage_rotation(ctx)
                    mark.assert_not_called()

            menu.return_value = SimpleNamespace(values=top_fields | {"row_id": "change_stage"})
            menu_input.reset_mock()
            with self.assertRaisesRegex(ValueError, "Lobby Stages row lost menu focus"):
                stock.stage_rotation(ctx)
            menu_input.assert_not_called()

    def test_first_taunt_frame_in_control_cannot_be_hidden_by_later_idle(self):
        ctx = MagicMock()
        with (patch.object(stock, "action_positions", side_effect=[idle(1), idle(8, 471), idle(30)]),
              patch.object(stock.time, "monotonic", side_effect=[0.0, .1, .4, .9])):
            with self.assertRaisesRegex(ValueError, "left idle"):
                stock._bare_up_control(ctx, MagicMock())
        ctx.press.assert_called_once_with("up", 80)

    def test_admission_refuses_mismatched_stage_form_or_list(self):
        ctx = MagicMock()
        ctx.runner.plan = {"stock_partials": {"lobby_stages": [0, 0, 2, 0, 1]}}
        good = {"menu": {"lobby_stages": [0, 0, 2, 0, 1]},
                "stage_preferences": {"mode": "rotation", "rotation_forms": ["normal"] * 4}}
        with patch.object(stock.routes, "_current_settings", return_value=good):
            self.assertEqual(stock._check_stage_fixture(ctx)["lobby_stages"], [0, 0, 2, 0, 1])
            good["stage_preferences"]["rotation_forms"][3] = "omega"
            with self.assertRaisesRegex(ValueError, "both Normal"):
                stock._check_stage_fixture(ctx)

    def test_kirby_guard_requires_the_exact_native_falco_rank_map(self):
        ctx = MagicMock()
        falco = [0] * 90
        falco[21] = 1
        ctx.runner.plan = {"stock_partials": {"player_kirby_hats": falco}}
        with (patch.object(stock, "settings", return_value={"player_kirby_hats": falco, "taunts": stock.OFF}),
              patch.object(stock, "roles", side_effect=RuntimeError("native roster setup begins"))):
            with self.assertRaisesRegex(RuntimeError, "native roster setup begins"):
                stock.kirby_copy(ctx)

        wrong_fighter = falco.copy()
        wrong_fighter[21], wrong_fighter[22] = 0, 1
        extra_rank = falco.copy()
        extra_rank[22] = 2
        boolean_rank = falco.copy()
        boolean_rank[21] = True
        for invalid in (falco[:-1], falco + [0], wrong_fighter, extra_rank, boolean_rank):
            with (self.subTest(ranks=len(invalid), nonzero=sum(invalid)),
                  patch.object(stock, "settings", return_value={"player_kirby_hats": invalid, "taunts": stock.OFF}),
                  patch.object(stock, "roles", side_effect=AssertionError("invalid native ranks admitted")) as roles):
                with self.assertRaisesRegex(ValueError, "Falco-only"):
                    stock.kirby_copy(ctx)
                roles.assert_not_called()

    def test_optional_packet_pins_macros_and_declares_restore(self):
        with TemporaryDirectory() as temp:
            base = Path(temp)
            pins = base / "card.json"
            plugins = {f"other{i}.nro": f"{i:064x}" for i in range(18)}
            plugins.update({
                "libtraining_rooms.nro": materialize.TRAINING,
                "libssbu_hw_bridge.nro": materialize.BRIDGE,
                "libssbu_tile_cursor.nro": materialize.TILE_SHA256,
            })
            pins.write_text(json.dumps({"plugins": plugins}))
            out = base / "offline"
            plan = materialize.materialize(out, "offline", base, base, pins, stock_partials=True, tile_tree=base)
            self.assertEqual([row["id"] for row in plan["rows"]],
                             ["boot", "training", "display-taunts-kirby-copy", "stock-training-stage-rotation"])
            self.assertEqual(plan["rows"][0]["footprint"], [{"path": "settings.json", "restore": "baseline"}])
            self.assertEqual(plan["target"]["repos"]["tile"]["commit"], materialize.TILE_COMMIT)
            self.assertEqual(plan["target"]["providers"]["tile.cursor"]["files"], ["src/provider.rs"])
            spec = plan["segments"]["stock-kirby-falco-hat"]
            data = (out / spec["file"]).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), spec["sha256"])
            self.assertEqual([(event["frame"], event["buttons"]) for event in json.loads(data)["events"]],
                             [(0, 0), (2, 18), (10, 0)])
            self.assertEqual(len(plan["stock_partials"]["player_kirby_hats"]), 90)
            self.assertEqual([i for i, rank in enumerate(plan["stock_partials"]["player_kirby_hats"]) if rank],
                             [21])
            with self.assertRaisesRegex(ValueError, "published v0.5.3 Eden"):
                materialize.materialize(base / "sw", "sw", base, base, pins, hardware=True, stock_partials=True)


if __name__ == "__main__":
    unittest.main()