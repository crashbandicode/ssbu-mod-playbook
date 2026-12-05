import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

PACKETS = Path(__file__).resolve().parent / "library/packets"
sys.path[:0] = [str(PACKETS/p) for p in ("hw-saves","hw-cpu-vis","tr-smoke")]
import cloud
from runner import StepContext
import save_controls as controls
import save_support


class StockSaves(unittest.TestCase):

    def test_both_backends_grade_only_complete_save_effects_by_hook(self):
        import importlib.util
        from unittest.mock import MagicMock
        import runner

        packet = PACKETS / "hw-saves"
        spec = importlib.util.spec_from_file_location("saves_materializer", packet / "materialize.py")
        maker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(maker)
        with TemporaryDirectory() as folder:
            root = Path(folder)
            pins = root / "pins.json"
            cpu_spec = importlib.util.spec_from_file_location("cpu_pins", PACKETS / "hw-cpu-vis/materialize.py")
            cpu = importlib.util.module_from_spec(cpu_spec)
            cpu_spec.loader.exec_module(cpu)
            plugins = {f"fixture{i}.nro": "0" * 64 for i in range(19)}
            plugins.update({"libtraining_rooms.nro": cpu.TRAINING, "libssbu_hw_bridge.nro": cpu.BRIDGE})
            pins.write_text(json.dumps({"plugins": plugins}))
            for instance, physical in (("offline", False), ("sw", True)):
                dest = root / instance
                plan = maker.materialize(dest, instance, root, root, pins, physical)
                for row in plan["rows"]:
                    if row["role"] != "test":
                        continue
                    with self.subTest(backend=instance, row=row["id"]):
                        if row["id"] in ("v051-EF-SAV-03", "EF-SAV-06"):
                            self.assertEqual(row["outcome"], "visual")
                            continue
                        engine = runner.Runner(dest / "rows.json", {instance: {"socket": "fake"}},
                                               root / f"out-{instance}-{row['id']}", 10,
                                               client_factory=lambda _: MagicMock())
                        engine.current_row = row
                        step, = row["steps"]
                        with patch("runner.load_step", return_value=MagicMock(side_effect=ValueError("pose differs"))):
                            with self.assertRaisesRegex(ValueError, "pose differs"):
                                engine._step_run(instance, step)
                        self.assertEqual(engine.effects_passed, [])
                        with patch("runner.load_step", return_value=lambda ctx: {"samples": {"P1": 4, "CPU": 8}}):
                            engine._step_run(instance, step)
                        self.assertEqual(engine.passed_status({}), "PASS")
                        self.assertEqual(engine.effects_passed, ["run:" + step["run"]])

    def test_numeric_taps_leave_a_neutral_interval_after_acknowledgement(self):
        times = []
        clock = [0.0]
        ctx = SimpleNamespace(call=lambda *_: times.append(clock[0]))
        ctx.press = lambda button, ms: StepContext.press(ctx, button, ms)
        def menu(ack):
            return SimpleNamespace(block={"boot": "same"}, values={
                "open": "1", "ack": str(ack), "ack.result": "handled"})
        with patch.object(cloud.routes, "BridgePickerIO") as io, \
             patch("runner.time.sleep", side_effect=lambda sec: clock.__setitem__(0, clock[0] + sec)):
            io.return_value.read.side_effect = [menu(2), menu(3)]
            after = cloud.press(ctx, menu(1), "up")
            cloud.press(ctx, after, "up")
        self.assertGreater(times[1] - times[0], .088)

    def test_numbered_chord_holds_zl_until_the_entire_tap_is_done(self):
        for direction in ("down", "up"):
            with self.subTest(direction=direction):
                clock = [0.0]
                events = []
                def call(method, params):
                    self.assertEqual(method, "input.button")
                    events.append((clock[0], params))
                ctx = SimpleNamespace(call=call)
                ctx.press = lambda button, ms: StepContext.press(ctx, button, ms)
                with patch("runner.time.sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)):
                    cloud.chord(ctx, direction)
                armed, tap, released = events
                self.assertEqual((armed[1]["button"], armed[1]["state"]), ("zl", "press"))
                self.assertEqual((tap[1]["button"], tap[1]["state"], tap[1]["duration_ms"]),
                                 (direction, "tap", 120))
                self.assertEqual((released[1]["button"], released[1]["state"]), ("zl", "release"))
                self.assertGreaterEqual(tap[0], armed[0])
                self.assertGreaterEqual(released[0] - tap[0], 0.120)
                self.assertLess(released[0] - armed[0], armed[1]["lease_ms"] / 1000)


    def test_unchanged_absence_intent_can_be_replayed_only_by_its_own_row(self):
        with TemporaryDirectory() as base:
            root = Path(base)
            file = "saves/save-1.json"
            own = root / "parity-file-intents.json"
            (root / "parity-session.json").write_text('{"file_inventory":{}}')
            own.write_text(json.dumps({file: {"row": "original", "was_absent": True}}))
            ctx = SimpleNamespace(row_dir=root / "out/original", runner=SimpleNamespace(out=root / "out"))
            with patch.object(save_support, "observed_file", return_value=None) as live:
                save_support.reserve(ctx, file)
                live.assert_called_once_with(ctx, file, allow_absent=True)
                ctx.row_dir = root / "out/different"
                with self.assertRaisesRegex(RuntimeError, "already occupied"):
                    save_support.reserve(ctx, file)
            ctx.row_dir = root / "out/original"
            with patch.object(save_support, "observed_file", return_value=b"newly present"):
                with self.assertRaisesRegex(RuntimeError, "already occupied"):
                    save_support.reserve(ctx, file)

    def test_first_free_number_and_stem_collision(self):
        data = {"save-2":{"name":"Renamed"}, "saved":{"name":"Save 1"}, "save-2-2":{"name":"Other"}}
        self.assertEqual(cloud.next_save(data), "save-2-3")
        self.assertEqual(cloud.order(data, ["unknown","saved","saved"]), ["saved","save-2-2","save-2"])

    def test_cloud_natural_reads_absent_and_short_role_arrays(self):
        self.assertEqual(cloud.cloud_code({}), 0)
        self.assertEqual(cloud.cloud_code({"player_buffs":[2]}), 0)
        self.assertEqual(cloud.cloud_code({"player_buffs":[0]*6+[101]}), 101)

    def test_native_limit_steps_from_and_back_to_natural(self):
        get_menu = lambda value: {"menu":{"player_buffs":[0]*6 + [value]+[0]*64,"unrelated":[2]}}
        for old,new in ((0,1),(1,101),(101,0)):
            with self.subTest(old=old,new=new):
                menu = SimpleNamespace(values={"editor.sel":"1"})
                with patch.object(cloud,"observed_file",side_effect=[json.dumps(get_menu(v)).encode() for v in (old,new)]), \
                     patch.object(cloud.routes,"tr_goto"), patch.object(cloud.routes,"tr_close"), \
                     patch.object(cloud.routes,"fighter_entry",return_value={"tile":1}), \
                     patch.object(cloud.native,"menu",return_value=menu), \
                     patch.object(cloud.native,"tap_menu",return_value=menu), patch.object(cloud,"press",return_value=menu) as press:
                    cloud.cloud_value(None,new)
                self.assertEqual([call.args[2] for call in press.call_args_list],
                                 ["up" if new>old else "down"]*abs(new-old))

    def test_original_mirror_coordinates_and_half_percent_native_range(self):
        body = {"x":32,"y":24.129,"lr":-1}
        saved = {"player":body,"cpu":dict(body,x=-40,lr=1)}
        before = copy.deepcopy(saved)
        self.assertEqual([p["x"] for p in controls.expected_pair(saved,True)],[-32,40])
        self.assertEqual([p["lr"] for p in controls.expected_pair(saved,True)],[1,-1])
        self.assertEqual(controls.units([80,86,1,0]), [161,172])
        self.assertEqual(controls.units([80,86]), [160,172])
        self.assertEqual(saved,before)

    def test_cpu_damage_range_backs_out_of_both_numeric_handles_before_closing(self):
        key = "save_damage_limits_cpu"
        state = [0, 150]
        events = []
        screen = ["page"]
        side = [0]

        def values():
            return SimpleNamespace(values={"open": "1", "page": "saves", "row_id": key, "action": key,
                                           "depth": "0" if screen[0] == "page" else "1"})

        def go(ctx, *, page, path):
            self.assertEqual((page, path, screen[0]), ("saves", [key], "page"))
            side[0] = 0

        def tap(ctx, menu, button):
            events.append(button)
            if button == "tap-a1":
                screen[0] = {"page": "hover", "hover": "editing"}[screen[0]]
            elif button == "main-menu-down":
                self.assertEqual(screen[0], "hover")
                side[0] = 1
            elif button == "tap-b1":
                self.assertEqual(screen[0], "editing")
                screen[0] = "hover"
            return values()

        def adjust(ctx, menu, direction):
            self.assertEqual(screen[0], "editing")
            events.append(direction)
            state[side[0]] += 1 if direction == "up" else -1
            return values()

        def close(ctx):
            self.assertEqual(screen[0], "hover", "Back on the numeric editor keeps depth at one")
            events.append("close")
            screen[0] = "page"

        with patch.object(controls.native, "settings", side_effect=lambda ctx: {
                key: [state[0] // 2, state[1] // 2, state[0] % 2, state[1] % 2]}), \
             patch.object(controls.native, "menu", side_effect=lambda ctx: values()), \
             patch.object(controls.native, "tap_menu", side_effect=tap), \
             patch.object(controls.cloud, "press", side_effect=adjust), \
             patch.object(controls.routes, "tr_goto", side_effect=go), \
             patch.object(controls.routes, "tr_close", side_effect=close):
            controls.set_range(None, [1, 149])

        self.assertEqual(state, [1, 149])
        self.assertEqual(events, ["tap-a1", "tap-a1", "up", "tap-b1", "close",
                                  "tap-a1", "main-menu-down", "tap-a1", "down", "tap-b1", "close"])

    def test_cpu_damage_range_refuses_generic_back_when_the_slider_was_already_popped(self):
        key = "save_damage_limits_cpu"
        def view(depth):
            return SimpleNamespace(values={"open": "1", "page": "saves", "row_id": key, "depth": str(depth)})

        with patch.object(controls.native, "settings", return_value={key: [0, 150]}), \
             patch.object(controls.native, "menu", return_value=view(0)), \
             patch.object(controls.native, "tap_menu", side_effect=[view(1), view(1), view(0)]), \
             patch.object(controls.cloud, "press", return_value=view(1)), \
             patch.object(controls.routes, "tr_goto"), \
             patch.object(controls.routes, "tr_close") as close:
            with self.assertRaisesRegex(ValueError, "did not return to slider hover"):
                controls.set_range(None, [1, 300])
        close.assert_not_called()

    def test_ko_requires_native_respawn_and_separates_binding_control(self):
        p = {"kind":8,"x":31.46796,"y":24.129,"lr":1,"situation":0,"status":0}
        cpu = dict(p,kind=2,x=40,lr=-1)
        saved = {role: {"fighter_kind":a["kind"],"situation_kind":0,"lr":a["lr"],
                        "x":a["x"],"y":a["y"]} for role,a in (("player",p),("cpu",cpu))}
        trace = [(dict(p,x=-168.39375,y=-145.30588,status=181),cpu),(dict(p,x=0,y=170,status=182),cpu)]
        fall = dict(p, x=-158.00078, y=-126.70585, frame=60351, situation=2, status=14)
        recovered = dict(p, frame=60378)
        bound_trace = [(fall,cpu),(recovered,cpu)]
        self.assertEqual(controls.ko_effect(bound_trace,saved,True,[60369])["settled"],recovered)
        for loads in ([], [60350], [60379], [60369,60370]):
            with self.subTest(loads=loads), self.assertRaises(ValueError):
                controls.ko_effect(bound_trace,saved,True,loads)
        self.assertEqual(controls.ko_effect(trace+[(dict(p,x=0,y=47.199),cpu)],saved,False)["settled"]["x"],0)
        with self.assertRaises(ValueError):
            controls.ko_effect(trace+[(p,cpu)],saved,False)
        with self.assertRaises(ValueError):
            controls.ko_effect([(p,cpu)],saved,True)
