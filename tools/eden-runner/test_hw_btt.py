"""Fast checks for BTT packet ownership, exact anchors and pad-only settings."""
from contextlib import nullcontext
import importlib.util
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock, call, patch

RUNNER = Path(__file__).resolve().parent
PACKETS = RUNNER / "library" / "packets"
SOURCE = PACKETS / "hw-btt"
SHARED = PACKETS / "tr-smoke"
sys.path[:0] = [str(RUNNER), str(SHARED), str(SOURCE)]

import btt_effects
import cold_btt
import course_io
import native_settings
import room_controls
import room_panel
import smoke_common
import smoke_terrain
import step_control

spec = importlib.util.spec_from_file_location("project_hw_btt", SOURCE / "materialize.py")
packet = importlib.util.module_from_spec(spec)
spec.loader.exec_module(packet)


class BttPacket(unittest.TestCase):
    def test_first_idle_sample_requires_the_boot_of_the_witnessed_room(self):
        scene = {"identity": {"boot": "first", "room": "host-room"}}
        ctx = object()
        with (patch.object(room_controls.room, "waiting", return_value=scene) as waiting,
              patch.object(room_controls.editor, "state",
                           side_effect=[{"boot": "first"}, {"boot": "later"}])):
            self.assertIs(room_controls.idle(ctx, None), scene)
            with self.assertRaisesRegex(RuntimeError, "different boots"):
                room_controls.idle(ctx, None)
        self.assertEqual(waiting.call_args_list, [call(ctx, None, stock=True)] * 2)

    def test_catalog_and_state_chain_use_real_effects(self):
        project = packet.project(json.loads((SHARED / "rows.json").read_bytes()), "sw")
        rows = {row["id"]: row for row in project["rows"]}
        self.assertEqual(len(rows), len(project["rows"]))
        current = "admitted"
        for row in rows.values():
            self.assertEqual((row["on"], row["start"]), ("sw", current))
            current = row["end"]
            for step in row["steps"]:
                file, _ = step["run"].split(":")
                self.assertTrue((SHARED / file).is_file() or (SOURCE / file).is_file(), step)
        self.assertEqual(current, "training-after-solo-room")
        source = json.loads((SHARED / "rows.json").read_bytes())
        variants = [project,
                    packet.solo_project(source, "sw", "first", "combos/combo-1.json", True, True),
                    packet.solo_project(source, "sw", "big")]
        materialized_rows = {row["id"] for variant in variants for row in variant["rows"]}
        catalog = json.loads((SOURCE / "catalog.json").read_bytes())
        procedure_ids = set()
        for item in catalog["procedures"]:
            self.assertNotIn(item["id"], procedure_ids)
            procedure_ids.add(item["id"])
            self.assertTrue(set(item["rows"]) <= materialized_rows, item["id"])
            self.assertTrue(item["effect"] or item["uncovered"])
        self.assertFalse({"e1-requirements", "e2-review"} & rows.keys())

    def test_fully_checked_rows_use_the_same_machine_verdict_on_both_backends(self):
        import runner

        effects = {"c-signed-retreat": "smoke_c_battlefield.py:signed_outward",
                   "b-grouped-handback": "btt_effects.py:grouped_handback",
                   "solo-room-return": "btt_effects.py:room_return"}
        source = (SHARED / "rows.json").read_bytes()
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for instance, hardware in (("offline", False), ("sw", True)):
                projected = packet.project(json.loads(source), instance, hardware=hardware)
                for tag, effect in effects.items():
                    row = next(r for r in projected["rows"] if r["id"] == tag)
                    self.assertEqual(row["steps"], [{"run": effect, "check": True, "effect": True}])
                    self.assertNotEqual(row.get("outcome"), "visual")
                    manifest = root / "rows.json"
                    manifest.write_text(json.dumps({"start": row["start"], "target": {}, "rows": [row]}))
                    for passed in (True, False):
                        with self.subTest(instance=instance, row=tag, passed=passed):
                            out = root / f"{instance}-{tag}-{passed}"
                            engine = runner.Runner(manifest, {instance: {"socket": "fake"}}, out, 15,
                                                   client_factory=lambda _: Mock())
                            hook = Mock(return_value={"native_witness": True},
                                        side_effect=None if passed else RuntimeError("native assertion failed"))
                            with (patch("runner.load_step", return_value=hook),
                                  patch.object(engine, "collect_failure_evidence", return_value=[]),
                                  patch.object(engine, "stop_input")):
                                if passed:
                                    engine.run()
                                else:
                                    with self.assertRaisesRegex(RuntimeError, "native assertion failed"):
                                        engine.run()
                            receipt = json.loads((out / (tag + ".json")).read_bytes())
                            self.assertEqual(receipt["status"], "PASS" if passed else "FAILED")
                            self.assertNotIn("visual_read", receipt)
                            if passed:
                                self.assertEqual(receipt["effects_passed"], ["run:" + effect])
                                self.assertFalse(receipt["blockers"])

    def test_native_roster_accepts_ranked_singleton_only(self):
        menu = {"player_character": [0, 2, 0]}
        with patch.object(btt_effects.routes, "tables", return_value={"roster_catalog": [
                {"kind": 0}, {"kind": 8}, {"kind": 2}]}):
            self.assertEqual(btt_effects.routes._roster_value({"menu": menu}, "player_character", 8), [0, 2, 0])
            for invalid in ([0, 0, 2], [1, 2, 0], [0, 0, 0], [0, True, 0], [0, -1, 0], [0, 4, 0], [0, 2]):
                with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                    btt_effects.routes._roster_value({"menu": {"player_character": invalid}}, "player_character", 8)
            for kind, actual in ((8, [0, 1, 0]), (8, [0, 3, 0]), (0, [1, 0, 0])):
                self.assertEqual(btt_effects.routes._roster_value(
                    {"menu": {"player_character": actual}}, "player_character", kind), actual)
            with self.assertRaises(RuntimeError):
                btt_effects.routes._roster_value({"menu": {"player_character": [2, 0, 0]}}, "player_character", 0)

    def test_placing_finish_validates_settings_after_native_roster_return(self):
        native = Mock()
        reach_training = Mock()
        baseline = b'{"menu":{"player_character":[0,2,0]}}'
        restored = b'{"menu": {"player_character": [0, 2, 0]}}'
        positions = [{"kind": 0, "status": 0, "situation": 0, "x": -40, "y": 0, "lr": 1},
                     {"kind": 2}]
        common = btt_effects.common
        editor = btt_effects.editor
        with (patch.multiple(common, stop=Mock(), place_editor=Mock(return_value={"target.count": 0}),
                             empty_course=Mock(), take=Mock(return_value=nullcontext(Mock())),
                             still=Mock(), ready_zero=Mock(), attack_jab=Mock(),
                             observe=Mock(return_value={"attempt.frames": 3})),
              patch.multiple(editor, steer=Mock(), placement=Mock(), state=Mock()),
              patch.multiple(btt_effects.routes, _fetch_settings=Mock(side_effect=[baseline, restored]),
                             fenced_positions=Mock(side_effect=[
                                 {"positions": [{"kind": 8}]}, {"positions": positions}]),
                             fighter_entry=Mock(return_value={"kind": 8}), reach_training=reach_training),
              patch.object(btt_effects.time, "sleep")):
            receipt = btt_effects.place_and_finish(native)
        self.assertEqual(reach_training.call_args_list, [
            call(native, p1="Mario", cpu="Link", stage="Battlefield"),
            call(native, p1="Pikachu", cpu="Link", stage="Battlefield"),
        ])
        self.assertEqual(receipt["settings_before_sha256"], hashlib.sha256(baseline).hexdigest())
        self.assertEqual(receipt["settings_after_sha256"], hashlib.sha256(restored).hexdigest())

    def test_preview_hold_and_back_preserve_the_actual_placing_clock(self):
        ctx = object()
        modal = {"admitted": True}
        data = {}
        with (patch.object(smoke_terrain.one_frame, "modal", return_value=modal),
              patch.object(smoke_terrain.menu, "action"),
              patch.object(smoke_terrain.routes, "play"),
              patch.object(smoke_common, "native_owner"),
              patch.object(smoke_common, "still"),
              patch.object(smoke_common, "observe", return_value={"attempt.frames": "114"}) as observed):
            smoke_terrain.preview_start(ctx, {}, 2, data)
            smoke_terrain.preview_sample(ctx, 2, data)
            smoke_terrain.preview_back(ctx, {}, 2, data)
        self.assertNotIn("attempt.frames", observed.call_args_list[0].kwargs)
        self.assertEqual([call.kwargs.get("attempt.frames") for call in observed.call_args_list[1:]],
                         ["114", "114", "114"])
        self.assertEqual(data["after_single_back_targets"]["attempt.frames"], "114")

    def test_grouped_handback_checks_observed_overlap_then_neutral(self):
        def sample(word, frame, slot=0):
            return f"input slot={slot} src=npad buttons=0x{word:x} lx=0 ly=0 frame={frame} wall={frame}"

        before_after = [sample(0, 10), sample(0x400, 11), sample(2, 14), sample(0, 16)]
        with self.assertRaisesRegex(RuntimeError, "Missing native P1"):
            btt_effects.handback_words(before_after, 0x402)
        overlap = before_after[:2] + [sample(0x402, 13)] + before_after[2:]
        self.assertEqual(btt_effects.handback_words(overlap, 0x402)["frames_to_neutral"], 3)
        with self.assertRaisesRegex(RuntimeError, "Missing native P1"):
            btt_effects.handback_words(overlap[:-1] + [sample(0, 17, slot=1)], 0x402)

    def test_eden_inventory_allows_only_exact_new_native_owned_files(self):
        original = {"layouts/layout-1-battlefield.json": "1" * 64}
        claimed = {"layouts/layout-2-battlefield.json": "2" * 64}
        pending = {"layouts/layout-3-battlefield.json": "pending-native-save"}
        observed = original | claimed
        self.assertEqual(btt_effects.checked_inventory(original, observed, claimed | pending), claimed)
        for arguments in ((original, observed, {}),
                          (original, observed | pending, claimed | pending),
                          (original, original, original),
                          (original, observed, {name: "3" * 64 for name in claimed})):
            with self.assertRaisesRegex(RuntimeError, "inventory|inventories"):
                btt_effects.checked_inventory(*arguments)

    def test_inventory_reentry_preserves_original_and_checks_prior_native_layout_and_save(self):
        with TemporaryDirectory() as temporary:
            directory = Path(temporary)
            profile = directory / "profile"
            root = profile / "user/sdmc/ultimate/TrainingRooms"
            files = {"layouts/layout-1-battlefield.json": b"original",
                     "layouts/layout-2-battlefield.json": b"owned-layout",
                     "saves/save-1.json": b"owned-save"}
            digest = {name: hashlib.sha256(raw).hexdigest() for name, raw in files.items()}
            for name, raw in files.items():
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            original = {"layout_inventory": {"layouts/layout-1-battlefield.json":
                                             digest["layouts/layout-1-battlefield.json"]},
                        "save_inventory": {}, "marker": "immutable"}
            baseline = directory / "parity-session.json"
            baseline.write_text(json.dumps(original), encoding="utf-8")
            for ledger, name in (("parity-course-cleanup.json", "layouts/layout-2-battlefield.json"),
                                 ("parity-owned-files.json", "saves/save-1.json")):
                (directory / ledger).write_text(json.dumps({name: digest[name]}), encoding="utf-8")
            ctx = SimpleNamespace(instance={"profile": str(profile)},
                                  runner=SimpleNamespace(out=directory / "out"))
            with (patch.object(btt_effects.routes, "on_switch", return_value=False),
                  patch.object(btt_effects.common, "save", side_effect=lambda _ctx, _name, data: data)):
                receipt = btt_effects.private_inventory(ctx)
                self.assertEqual(receipt["baseline"], original)
                self.assertEqual(receipt["owned"]["save_inventory"], {"saves/save-1.json": digest["saves/save-1.json"]})
                self.assertEqual(receipt["layout_inventory"], {name: digest[name] for name in tuple(files)[:2]})
                self.assertEqual(json.loads(baseline.read_bytes()), original)
                (root / "saves/save-1.json").write_bytes(b"wrong")
                with self.assertRaisesRegex(RuntimeError, "original and run-owned digests"):
                    btt_effects.private_inventory(ctx)

    def test_f_step_preview_requeues_before_every_physical_step_and_b(self):
        trace = []
        practice = {"practice": {"values": {"cpu.1.ai_thinks": "31"}}}
        ctx = SimpleNamespace(press=lambda *args: trace.append(args))
        with (patch.object(step_control.menu, "action",
                           side_effect=lambda _ctx, *args: trace.append(("action", *args))),
              patch.object(step_control.common, "native_owner"),
              patch.object(step_control, "passive", return_value=practice),
              patch.object(step_control.one, "modal",
                           side_effect=lambda _ctx, _binding, wanted: trace.append(("modal", wanted))),
              patch.object(step_control.routes, "fenced_positions",
                           side_effect=lambda _ctx, after_arm: after_arm())):
            for index in (1, 2):
                self.assertEqual(step_control.adopt(ctx, "boot-a", {}, index)["cpu_delta"], 0)
        one_pass = [("action", "btt_paths", "btt_preview_course"), ("a", 88),
                    ("modal", 0), ("zl", 78), ("modal", 1), ("b", 76), ("modal", 0)]
        self.assertEqual(trace, one_pass * 2)

    def test_cold_pair_has_distinct_manifests_and_preclose_for_all_retained_files(self):
        original = json.loads((SHARED / "rows.json").read_bytes())
        names = ("layouts/layout-1-battlefield.json", "save-1", "save-2")
        warm = packet.cold_project(packet.project(original, "sw"), "sw", "set", *names)
        cold = packet.cold_project(packet.project(json.loads((SHARED / "rows.json").read_bytes()),
                                                  "sw"), "sw", "read", *names)
        self.assertEqual(warm["rows"][-1]["id"], "cold-btt-set")
        self.assertEqual(cold["rows"][-1]["id"], "cold-btt-read")
        self.assertEqual({item["path"] for item in cold["rows"][-1]["footprint"]
                          if item.get("requires_preclose") == "cold-btt-set"},
                         {names[0], "saves/save-1.json", "saves/save-2.json"})
        self.assertIn("btt_effects.py:private_inventory",
                      [step["run"] for step in cold["rows"][-2]["steps"]])

    def test_cold_check_rejects_different_start_binding_and_course_options(self):
        path = "layouts/layout-1-battlefield.json"
        saved = {"path": path, "layout": {"schema_version": 4, "stage": 0, "name": "Layout 1 · Battlefield",
                 "targets": [[0, 3], [8, 3]], "purple": [1], "start_save": "save-1",
                 "precision": {"selections": [{"key": {"kind": 8, "motion": 41277334910,
                     "slot": 0, "ordinal": 1}}]}, "paths": [
                     {"slot": 0, "via": [[1, 4]], "speed": 512, "back_and_forth": True},
                     {"slot": 1, "via": [[9, 4]], "speed": 2048, "back_and_forth": False}]}}
        cold_btt.check_layout(saved, path, "save-1")
        with self.assertRaisesRegex(RuntimeError, "fixture"):
            cold_btt.check_layout(saved, path, "save-2")
        saved["layout"]["name"] = "Layout 2 · Battlefield"
        with self.assertRaisesRegex(RuntimeError, "fixture"):
            cold_btt.check_layout(saved, path, "save-1")
        saved["layout"]["name"] = "Layout 1 · Battlefield"
        saved["layout"]["paths"][1]["back_and_forth"] = True
        with self.assertRaisesRegex(RuntimeError, "distinct"):
            cold_btt.check_layout(saved, path, "save-1")

    def test_cold_start_off_compares_both_canonical_native_positions(self):
        before = {0: {"x": "-40.0", "y": "24.119"}, 1: {"x": "40.0", "y": "24.119"}}
        same = {entry: {"x": pose["x"], "y": "24.118999481201172"} for entry, pose in before.items()}
        self.assertEqual(cold_btt.preserved(before, same), {0: {"x": 0, "y": 0}, 1: {"x": 0, "y": 0}})
        same[1]["y"] = "24.119001388549805"
        with self.assertRaisesRegex(RuntimeError, "Off changed"):
            cold_btt.preserved(before, same)

    def test_solo_rate_separates_a_live_quarter_speed_and_a_frozen_counter(self):
        def sample(value):
            return {"values": {"cpu.4.ai_thinks": str(value)}}
        ctx = object()
        with (patch.object(room_controls, "identity"),
              patch.object(room_controls.time, "sleep"),
              patch.object(room_controls, "callback_count",
                           side_effect=[(30., sample(90)), (32.4, sample(126)),
                                        (33., sample(126)), (35.4, sample(126)),
                                        (36., sample(126)), (38.4, sample(127))])):
            self.assertAlmostEqual(room_controls.measured_rate(ctx, {})["callbacks_per_second"], 15)
            self.assertEqual(room_controls.measured_rate(ctx, {})["delta"], 0)
            self.assertEqual(room_controls.measured_rate(ctx, {})["delta"], 1)
        def measurement(rate):
            return {"callbacks_per_second": rate, "delta": rate * 2.4}
        ordered = [measurement(rate) for rate in (60.05, 40.07, 29.45, 14.67, 0)]
        room_controls.verify_speed_series(ordered, measurement(58))
        slower = [measurement(rate) for rate in (44, 29, 21, 11, 0)]
        room_controls.verify_speed_series(slower, measurement(43))
        for wrong in (ordered[:-1] + [measurement(.4)], [ordered[0], ordered[0], *ordered[2:]]):
            with self.assertRaisesRegex(RuntimeError, "Expected ordered live CPU rates"):
                room_controls.verify_speed_series(wrong, measurement(58))

    def test_two_exact_release_plugins_in_full_lineup(self):
        pins = json.loads((SOURCE / "card-pins.json").read_bytes())["plugins"]
        baseline = json.loads((SHARED / "card-pins.json").read_bytes())["plugins"]
        self.assertEqual(len(pins), 21)
        self.assertEqual(pins["libtraining_rooms.nro"], packet.TRAINING_ROOMS)
        self.assertEqual(pins["libssbu_hw_bridge.nro"], packet.BRIDGE)
        other = set(pins) - {"libtraining_rooms.nro", "libssbu_hw_bridge.nro"}
        self.assertEqual({name: pins[name] for name in other},
                         {name: baseline[name] for name in other})

    def test_saved_anchors_use_native_f32_and_reject_one_ulp_or_duplicates(self):
        point = [24.119, 0]
        base = {"schema_version": 4, "stage": 0, "targets": [[24.118999481201172, 0]],
                "paths": [{"slot": 0, "via": [[122, 0]]}], "purple": []}
        self.assertEqual(btt_effects.course_paths({"layout": base}, [point], [0])[0]["slot"], 0)
        for change in ({"targets": [[24.119001388549805, 0]]},
                       {"purple": [0]}, {"stage": 1}, {"paths": base["paths"] * 2}):
            with self.subTest(change=change), self.assertRaises(RuntimeError):
                btt_effects.course_paths({"layout": base | change}, [point], [0])

    def test_flagged_eden_and_all_physical_never_use_settings_setter(self):
        for physical, flagged in ((False, True), (True, False)):
            ctx = SimpleNamespace(runner=SimpleNamespace(plan={"native_settings_only": flagged}))
            with patch.object(smoke_common.routes, "on_switch", return_value=physical), patch.object(
                    smoke_common.routes, "tr_settings", side_effect=AssertionError("Bridge setter")), patch.object(
                    native_settings, "apply", return_value={"native_menu": True}) as native:
                self.assertEqual(smoke_common.configure_settings(ctx, {"hud": [1, 0]}), {"native_menu": True})
                native.assert_called_once_with(ctx, {"hud": [1, 0]})

    def test_setting_route_checks_native_label_and_handled_value(self):
        snapshot = lambda label: SimpleNamespace(values={"row_id": "practice_cpu", "list.value": label})
        ctx = object()
        with patch.object(native_settings.routes, "tr_goto") as goto, patch.object(
                native_settings.menu_steps, "go_menu", return_value=snapshot("< Hide >")), patch.object(
                native_settings.menu_steps, "press", return_value=snapshot("< Show >")) as press, patch.object(
                native_settings.routes, "tr_close"):
            result = native_settings.change(ctx, "practice_cpu", [0, 1])
            goto.assert_called_once_with(ctx, page="fighters_stages",
                                         path=["game.2", "btt_run_settings", "practice_cpu"])
            self.assertEqual(press.call_args.args[1], "main-menu-right")
            self.assertEqual(result["after"]["list.value"], "< Show >")
            press.return_value = snapshot("< Hide >")
            with self.assertRaisesRegex(RuntimeError, "failed to reach Show"):
                native_settings.change(ctx, "practice_cpu", [0, 1])


    def test_room_stage_stock_default_uses_all_then_normal_battlefield(self):
        ctx = object()
        original = {"menu": {"lobby_stages": [0, 1, 0, 0, 0]}}
        switched = {"menu": {"lobby_stages": [0, 0, 1, 0, 0]}}
        sample = lambda cell: SimpleNamespace(values={"row_id": "lobby_stages", "editor.sel": str(cell)})
        with patch.object(native_settings.routes, "_current_settings",
                          side_effect=[original, switched]), patch.object(
                native_settings.routes, "tr_goto"), patch.object(
                native_settings.menu_steps, "go_menu", return_value=sample(-1)), patch.object(
                native_settings.menu_steps, "press",
                side_effect=[sample(0), sample(0), sample(1), sample(2), sample(3), sample(3)]) as press, patch.object(
                native_settings.routes, "tr_close"):
            result = native_settings.lobby_battlefield(ctx)
        self.assertEqual([call.args[1] for call in press.call_args_list],
                         ["tap-a1", "tap-a1", "main-menu-right", "main-menu-right", "main-menu-right", "tap-a1"])
        self.assertEqual(result["after"], switched["menu"]["lobby_stages"])

    def test_face_observation_matches_crc_and_picker_clock(self):
        import smoke_face_slide
        import state_gate
        import zlib

        parts = ["wizard.x=-72.0", "wizard.y=3.5"]
        crc = f"{zlib.crc32(chr(10).join(parts).encode()):08x}"
        lines = [f"[Bridge] state begin name=tr.practice schema=tr.practice/1 rev=6 boot=ABC lines=2 filtered=0",
                 *[f"[Bridge] state.{i} {line}" for i, line in enumerate(parts)],
                 f"[Bridge] state end name=tr.practice rev=6 crc={crc}"]
        lines = [line + " frame=101 wall=387" for line in lines]
        block = state_gate.blocks(chr(10).join(lines), "tr.practice")[0] | {"frame": 101, "wall": 387}
        with patch.object(smoke_face_slide.editor, "placement", return_value=block), patch.object(
                smoke_face_slide.placement, "input_lines", return_value=lines):
            result = smoke_face_slide.observed_block(object(), Path("/fixture/log"), 0, "ABC")
            self.assertEqual((result["state_frame"], result["xy"]), (101, [-72., 3.5]))
            block["frame"] = 100
            with self.assertRaisesRegex(smoke_face_slide.Unqualified, "does not match"):
                smoke_face_slide.observed_block(object(), Path("/fixture/log"), 0, "ABC")

    def test_hardware_keeps_the_measured_actions_but_not_unrelated_save_setup(self):
        project = packet.project(json.loads((SHARED / "rows.json").read_bytes()), "sw", hardware=True)
        rows = {row["id"]: row for row in project["rows"]}
        self.assertEqual(rows["training"]["steps"][1]["args"], {"fixture_save": False})
        for row_id in ("training", "c1-solid", "c3-edges", "solo-room-motion"):
            self.assertIn({"path": "settings.json", "restore": "baseline"}, rows[row_id]["footprint"])
        self.assertFalse(any(item["path"] == "save_states.json"
                             for row in rows.values() for item in row.get("footprint", [])))

        ctx = Mock()
        with patch.object(smoke_common.routes, "on_switch", return_value=True), patch.object(
                smoke_common, "mapped_button", side_effect=lambda _, action: {"attack": "x", "special": "y"}[action]):
            from unittest.mock import call
            smoke_common.attack_jab(ctx)
            smoke_common.attack_thunder(ctx)
            self.assertEqual(ctx.mock_calls, [
                call.press("x", 133),
                call.call("input.stick", {"stick": "left", "x": 0, "y": -1, "lease_ms": 700}),
                call.press("y", 133),
                call.call("input.stick", {"stick": "left", "x": 0, "y": 0, "lease_ms": 100}),
            ])

    def test_physical_mapping_requires_measured_trial_and_same_boot(self):
        import console_mapping
        valid = {"boot": "0x12", "bindings": {"attack": "x"}, "buttons": {"x": {"action": "attack"}}}
        self.assertEqual(console_mapping.qualified_button(valid, "0x12", "attack"), "x")
        with self.assertRaisesRegex(RuntimeError, "different physical boot"):
            console_mapping.qualified_button(valid, "0x13", "attack")
        with self.assertRaisesRegex(RuntimeError, "no measured physical binding"):
            console_mapping.qualified_button(valid | {"buttons": {}}, "0x12", "attack")

    def test_missing_layout_on_horizon_requires_the_exact_result_code(self):
        name = "layouts/layout-1-battlefield.json"
        prefix = f"[Bridge] req file result=error reason=read name={name} error="
        ctx = object()
        cursor = Mock()
        for code, stamp, missing_ok, absent in (
            (514, "frame=15282 wall=1481024754", True, True),
            (514, "ev=41 frame=15282 wall=1481024754", True, True),
            (514, "frame=15282 wall=1481024754", False, False),
            (515, "frame=15282 wall=1481024754", True, False),
            (5140, "frame=15282 wall=1481024754", True, False),
        ):
            with self.subTest(code=code, stamp=stamp, missing_ok=missing_ok), patch.object(
                    course_io.routes, "instance_path", return_value=Path("/fixture/bridge.log")), patch.object(
                    course_io.routes, "LogCursor", return_value=cursor), patch.object(
                    course_io.routes, "_spool_file"), patch.object(
                    course_io.routes, "_wait_bridge_lines",
                    side_effect=lambda _, __, ___, match, ____:
                    match(f"{prefix}Result code: {code} {stamp}")):
                if absent:
                    self.assertIsNone(course_io.file_bytes(ctx, name, missing_ok=missing_ok))
                else:
                    with self.assertRaisesRegex(RuntimeError, f"Result code: {code}"):
                        course_io.file_bytes(ctx, name, missing_ok=missing_ok)

    def test_native_uses_literal_uppercase_toggle_labels(self):
        before = SimpleNamespace(values={"row_id": "frame_advantage", "list.value": "[OFF]"})
        after = SimpleNamespace(values={"row_id": "frame_advantage", "list.value": "[ON]"})
        with patch.object(native_settings.routes, "tr_goto"), patch.object(
                native_settings.menu_steps, "go_menu", return_value=before), patch.object(
                native_settings.menu_steps, "press", return_value=after), patch.object(
                native_settings.routes, "tr_close"):
            self.assertEqual(native_settings.change(object(), "frame_advantage", [1, 0])["after"],
                             after.values)



    def test_surface_residual_keeps_finite_face_and_wrong_face_checks(self):
        import c_predicates
        import smoke_face_slide
        import smoke_snap

        for difference in (-.001, -.0009, .0009, .001):
            raw = c_predicates.surface_residual(difference, 0.)
            self.assertEqual(raw["difference"], difference)
            self.assertTrue(raw["accepted"])
        for difference in (-.00101, .00101):
            self.assertFalse(c_predicates.surface_residual(difference, 0.)["accepted"])
        sample = {"fraction": .5, "signed_outward": 4.91030e-6}
        self.assertEqual(smoke_face_slide.check_contact(sample), [])
        self.assertIn("penetration", smoke_face_slide.check_contact(
            sample | {"signed_outward": -.001001}))
        self.assertIn("outside the original finite face", smoke_face_slide.check_contact(
            sample | {"fraction": 1.001}))

        tip = [-24.788997650146484, 24.118999481201172]
        admitted = smoke_snap.measure(tip, "left")
        self.assertTrue(admitted["projected"])
        self.assertEqual(admitted["expected_xy"], [-24.788999557495117, tip[1]])
        self.assertEqual(admitted["surface_residual"]["difference"], 1.9073486328125e-6)
        self.assertFalse(smoke_snap.measure([tip[0] + .01, tip[1]], "left")["projected"])
        self.assertFalse(smoke_snap.measure(tip, "top")["projected"])



    def test_static_native_save_accepts_schema_one_with_exact_anchors(self):
        saved = {"layout": {"schema_version": 1, "stage": 0, "targets": [[-29.69994, 39.01026]]}}
        self.assertEqual(btt_effects.course_paths(saved, [[-29.69994, 39.01026]], []), {})
        with self.assertRaisesRegex(RuntimeError, "anchor bits"):
            btt_effects.course_paths(saved, [[-29.69994, 39.01026]], [0])
        saved["layout"]["paths"] = [{"slot": 0, "via": [[12, 0]]}]
        with self.assertRaisesRegex(RuntimeError, "anchor bits"):
            btt_effects.course_paths(saved, [[-29.69994, 39.01026]], [])

    def test_frame_speed_restore_releases_pen_ownership_before_input(self):
        import smoke_c_battlefield
        import smoke_one_frame

        ctx = Mock()
        data = {}
        with patch.object(smoke_one_frame.editor, "cursor", return_value=[0, 0]), patch.object(
                smoke_c_battlefield, "aim", return_value={"xy": [0, 65]}) as aim, patch.object(
                smoke_one_frame, "speed") as speed:
            smoke_one_frame.restore_speed(ctx, [[0, 0]], "restore", data)
            aim.assert_called_once_with(ctx, (0, 65))
            speed.assert_called_once_with(ctx, "right", "restore", data)
            self.assertEqual(data["moved_from_targets"]["xy"], [0, 65])
            speed.reset_mock()
            aim.return_value = {"xy": [0, 0]}
            with self.assertRaisesRegex(RuntimeError, "cursor is over a target"):
                smoke_one_frame.restore_speed(ctx, [[0, 0]], "restore", {})
            speed.assert_not_called()

    def test_load_again_accepts_only_the_ledgered_recency_revision(self):
        import smoke_terrain

        path = "layouts/layout-18-battlefield.json"
        original = {"schema_version": 4, "stage": 0, "name": "Layout 18 · Battlefield",
                    "used": 18, "targets": [[-88., -16.98]], "paths": []}
        original_bytes = json.dumps(original).encode()
        saved = {"path": path, "layout": original, "sha256": course_io.digest(original_bytes)}
        advanced = original | {"used": 26}
        for current, good_hash, allowed in (
            (original, True, True),
            (advanced, True, True),
            (advanced, False, False),
            (advanced | {"targets": [[-80., -16.98]]}, True, False),
            (original | {"used": 17}, True, False),
        ):
            with self.subTest(current=current, good_hash=good_hash), patch.object(
                    course_io, "file_bytes", return_value=(raw := json.dumps(current).encode())), patch.object(
                    course_io, "ledger", return_value={path: course_io.digest(raw) if good_hash else "unknown"}), patch.object(
                    course_io, "inventory", return_value={path: current}), patch.object(
                    course_io, "accept_used", return_value=current | {"used": current["used"] + 1}) as accept, patch.object(
                    smoke_terrain.common, "choose") as choose, patch.object(
                    smoke_terrain.common, "menu_state", return_value={}), patch.object(
                    smoke_terrain.common, "still"), patch.object(smoke_terrain.routes, "play"), patch.object(
                    smoke_terrain.routes, "tr_close"):
                ctx = Mock()
                data = {}
                if allowed:
                    smoke_terrain.load_saved_course(ctx, saved, data, Mock())
                    accept.assert_called_once_with(ctx, path, current)
                    self.assertEqual(data["course_before_load"]["layout"], current)
                else:
                    with self.assertRaisesRegex(RuntimeError, "checksum|recency"):
                        smoke_terrain.load_saved_course(ctx, saved, data, Mock())
                    choose.assert_not_called()
                    accept.assert_not_called()

    def test_physical_step_runs_after_ack_and_requires_same_frame_for_both_roles(self):
        import routes

        ctx = Mock()
        ack = "[Bridge] req pos result=ok entries=0x3 frame=51"
        p1 = "[TrainingRooms] state pos entry=0 frame=53 kind=8"
        cpu = "[TrainingRooms] state pos entry=1 frame=53 kind=2"
        for read, expected_calls in (
            ([ack, p1, cpu], 1),
            ([ack, p1, cpu.replace("frame=53", "frame=54")], 1),
            ([ack.replace("entries=0x3", "entries=0x1"), p1, cpu], 0),
        ):
            with (self.subTest(read=read),
                  patch.object(routes, "instance_path", return_value=Path("bridge.log")),
                  patch.object(routes, "LogCursor") as cursor, patch.object(routes, "_spool_file") as spool):
                pending = iter(read)
                order = []
                after_arm = Mock(side_effect=lambda: order.append("pilot-ZL"))
                def wire():
                    line = next(pending)
                    order.append(line)
                    return [line]
                cursor.return_value.rotations = 0
                cursor.return_value.read.side_effect = wire
                if read == [ack, p1, cpu]:
                    result = routes.fenced_positions(ctx, after_arm=after_arm)
                    self.assertEqual(result["frame"], 51)
                    self.assertEqual([result["positions"][i]["frame"] for i in (0, 1)], ["53", "53"])
                    self.assertEqual(order, [ack, "pilot-ZL", p1, cpu])
                else:
                    with self.assertRaisesRegex(RuntimeError, "required fighter|one native frame"):
                        routes.fenced_positions(ctx, after_arm=after_arm)
                self.assertEqual(after_arm.call_count, expected_calls)
                spool.assert_called_once_with(ctx, "diag-pos.req", b"")
                cursor.return_value.close.assert_called_once()

if __name__ == "__main__":
    unittest.main()
