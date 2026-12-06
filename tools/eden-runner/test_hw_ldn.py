"""Offline coverage of the native Local Wireless packet and admission."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image

PACKET = Path(__file__).resolve().parent / "library" / "packets" / "hw-ldn"


def import_packet(name):
    spec = importlib.util.spec_from_file_location("hw_ldn_" + name, PACKET / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


materialize = import_packet("materialize")
paired = import_packet("paired")


class Materialization(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.tree = self.root / "source"
        self.tree.mkdir()
        self.pin = self.root / "card-pins.json"
        target = json.loads((PACKET / "peer-host.rows.json").read_bytes())["target"]
        self.plugins = {f"fixture-{i}.nro": "e" * 64 for i in range(18)}
        self.plugins.update({"libtraining_rooms.nro": target["plugin"]["nro_sha256"],
                             "libssbu_hw_bridge.nro": target["bridge_sha256"],
                             "libssbu_tile_cursor.nro": materialize.TILE_SHA256})
        self.write_pins()
        self.pair = self.pair_profile()

    def write_pins(self):
        self.pin.write_text(json.dumps({"plugins": self.plugins}), encoding="utf-8")

    def full_pins(self):
        groups = {"ultimate/mods": (585, "mods_files"),
                  "ultimate/arcropolis/config": (6, "arcropolis_config_files"),
                  "ultimate/arcropolis/resources": (8, "arcropolis_resource_files")}
        stamp = {"stamp": "20261201-1249Z", "files": 20, "sums_sha256": "a" * 64,
                 "asset_sums_sha256": "b" * 64}
        stamp.update({name: count for count, name in groups.values()})
        return {"plugins": dict(self.plugins), "stamp": stamp,
                "assets": {f"{group}/test-{i}": "f" * 64 for group, (count, _) in groups.items()
                           for i in range(count)}}

    def pair_profile(self):
        data = {}
        for role, seat, fighter, color in [("host", "peer", 67, "red"), ("guest", "sw", 8, "blue")]:
            img = Image.new("RGB", (160, 90), "black")
            img.paste(color, (1, 1, 20, 20))
            image = self.root / (role + ".png")
            img.save(image)
            profile = {"schema": 1, "states": {"ready": [{
                "reference": image.name, "frame": [160, 90], "roi": [0, 0, 30, 30],
                "sha256": hashlib.sha256(image.read_bytes()).hexdigest(), "tolerance": 1,
            }]}}
            path = self.root / (role + ".json")
            path.write_text(json.dumps(profile), encoding="utf-8")
            data[role] = {"instance": seat, "fighter": fighter, "screens": path.name}
        path = self.root / "pair.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def make(self, mode, **extra):
        return materialize.materialize(self.root / mode, mode, self.tree, self.tree, self.pin, **extra)

    def test_all_mixed_modes_mark_actual_physical_recording_rows(self):
        for mode in ("peer-host", "rooms-list", "already-joined"):
            with self.subTest(mode=mode):
                result = self.make(mode, hardware=True, pair=self.pair if mode == "already-joined" else None)
                self.assertEqual(result["session_recording"]["on"], "sw")
                self.assertIs(result["session_recording"]["per_row_files"], True)
                self.assertTrue({"row-start", "row-end"} <= set(result["session_recording"]["marks"]))
                self.assertTrue((self.root / mode / "catalog.json").is_file())

    def test_standalone_eden_discovery_and_match_enable_the_required_guest_film(self):
        for mode, arg in (("rooms-list", "native_film"), ("already-joined", "guest_native_film")):
            with self.subTest(mode=mode):
                plan = self.make(mode, pair=self.pair if mode == "already-joined" else None)
                self.assertIs(plan["rows"][0]["steps"][0].get("args", {}).get(arg), True)

    def test_native_join_requires_explicit_qualified_bridge_and_never_uses_legacy_pin(self):
        with self.assertRaisesRegex(ValueError, "explicit"):
            self.make("native-join", hardware=True)
        new = {"commit": "a" * 40, "nro_sha256": "1" * 64}
        path = self.root / "bridge.json"
        path.write_text(json.dumps(new), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "lineup"):
            self.make("native-join", hardware=True, bridge_pin=path)
        self.plugins["libssbu_hw_bridge.nro"] = new["nro_sha256"]
        self.write_pins()
        plan = self.make("native-join", hardware=True, bridge_pin=path)
        self.assertEqual(plan["target"]["bridge"]["commit"], new["commit"])
        self.assertEqual(plan["target"]["bridge_sha256"], new["nro_sha256"])
        self.assertEqual(plan["session_recording"]["on"], "sw")
        self.assertEqual(plan["rows"][0]["steps"][0]["run"], "routes_online:ldn_join")
        self.assertEqual(plan["rows"][0]["steps"][-1]["shot"], "guest-native-waiting-after-join")
        native = materialize.materialize(self.root / "join-native", "native-join",
                                         self.tree, self.tree, self.pin, bridge_pin=path)
        self.assertTrue(native["rows"][0]["steps"][0]["args"]["native_film"])
        self.assertEqual(native["rows"][0]["steps"][-1]["shot"], "guest-native-waiting-after-join")

    def test_paired_session_chains_all_four_owned_rows_without_falling_back_to_old_pin(self):
        with self.assertRaisesRegex(ValueError, "explicit"):
            self.make("paired-session", pair=self.pair)
        new = {"commit": "a" * 40, "nro_sha256": "1" * 64}
        pin = self.root / "qualified.json"
        pin.write_text(json.dumps(new), encoding="utf-8")
        self.plugins["libssbu_hw_bridge.nro"] = new["nro_sha256"]
        self.write_pins()
        with self.assertRaisesRegex(ValueError, "Tile Cursor"):
            self.make("paired-session", bridge_pin=pin, pair=self.pair)
        plan = self.make("paired-session", bridge_pin=pin, pair=self.pair,
                         unpublished_create="allow", tile_tree=self.tree)
        self.assertNotIn("session_recording", plan)
        self.assertEqual(plan["target"]["bridge"]["commit"], new["commit"])
        self.assertEqual(plan["target"]["bridge_sha256"], new["nro_sha256"])
        rows = plan["rows"]
        self.assertEqual([r["id"] for r in rows], [
            "ldn-peer-host", "ldn-rooms-list", "ldn-native-join", "ldn-already-joined",
        ])
        self.assertEqual([r["on"] for r in rows], ["peer", "sw", "sw", "peer"])
        from runner import Runner

        dispatched = []
        runtime = SimpleNamespace(
            base=self.root / "paired-session", row_dir=self.root, default="sw",
            instances={"sw": {}, "peer": {"managed_peer": True}},
            step_handlers={"run": Runner._step_run},
            unverified_hooks=[], effects_passed=[], empty_effect_hooks=[],
            host_ldn_peer=lambda seat, policy, fighter: dispatched.append((seat, policy, fighter)),
        )
        Runner.execute_step(runtime, rows[0]["steps"][0])
        self.assertEqual(dispatched, [("peer", "allow", 67)])
        self.assertEqual([row["steps"][0]["on"] for row in rows], ["peer", "sw", "sw", "peer"])
        self.assertEqual([plan["start"], *(r["end"] for r in rows[:-1])],
                         [r["start"] for r in rows])
        self.assertEqual(rows[0]["steps"][0]["args"], {"fighter": 67, "unpublished_create": "allow"})
        self.assertEqual(rows[2]["steps"][0]["args"]["guest_fighter"], 8)
        self.assertEqual(json.loads((self.root / "paired-session" / "bridge-release-pin.json").read_bytes()), new)

    def test_paired_join_only_binds_the_generic_host_and_ends_at_definitive_membership(self):
        pin = self.root / "join-bridge.json"
        new = {"commit": "1" * 40, "nro_sha256": "2" * 64}
        pin.write_text(json.dumps(new), encoding="utf-8")
        self.plugins["libssbu_hw_bridge.nro"] = new["nro_sha256"]
        self.pin.write_text(json.dumps(self.full_pins()), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "explicit"):
            self.make("paired-join", manual_guest_pick=True, tile_tree=self.tree)
        with self.assertRaisesRegex(ValueError, "Tile Cursor"):
            self.make("paired-join", manual_guest_pick=True, bridge_pin=pin)
        with self.assertRaisesRegex(ValueError, "Eden"):
            self.make("paired-join", manual_guest_pick=True, bridge_pin=pin, tile_tree=self.tree, hardware=True)
        with self.assertRaisesRegex(ValueError, "paired-session"):
            self.make("paired-join", manual_guest_pick=True, bridge_pin=pin, tile_tree=self.tree, guest_course=True)

        with self.assertRaisesRegex(ValueError, "opt in"):
            self.make("paired-join", bridge_pin=pin, tile_tree=self.tree)
        plan = self.make("paired-join", manual_guest_pick=True, bridge_pin=pin, tile_tree=self.tree,
                         interface="wlan0", unpublished_create="allow")
        routes = plan["rows"][2:]
        self.assertEqual([r["id"] for r in plan["rows"][:2]], ["pretitle", "stock-main"])
        self.assertEqual([r["id"] for r in routes], ["ldn-peer-host", "ldn-rooms-list", "ldn-native-join"])
        self.assertEqual([r["steps"][0]["on"] for r in routes], ["peer", "sw", "sw"])
        self.assertEqual([r["steps"][0]["run"] for r in routes],
                         ["paired.py:host_room", "paired.py:rooms_list", "routes_online:ldn_join"])
        self.assertEqual(routes[0]["steps"][0]["args"], {"unpublished_create": "allow"})
        self.assertTrue({"tile.cursor:screen", "tile.cursor:p1.token", "tile.cursor:p1.placed.at"}
                        .issubset(routes[0]["reads"]))
        self.assertEqual(routes[-1]["steps"][0]["args"],
                         {"native_film": True, "cap": 60, "manual_guest_pick": True})
        self.assertEqual(routes[-1]["end"], "both-native-joined")
        self.assertEqual([plan["start"], *(r["end"] for r in plan["rows"][:-1])],
                         [r["start"] for r in plan["rows"]])
        self.assertEqual(plan["target"]["bridge"]["commit"], new["commit"])
        self.assertFalse((self.root / "paired-join/pair.json").exists())

    def test_guest_course_is_opt_in_and_recovers_the_same_joined_visit_before_match(self):
        with self.assertRaisesRegex(ValueError, "paired-session"):
            self.make("peer-host", guest_course=True)
        pin = self.root / "bridge-new.json"
        new = {"commit": "f" * 40, "nro_sha256": "e" * 64}
        pin.write_text(json.dumps(new))
        self.plugins["libssbu_hw_bridge.nro"] = new["nro_sha256"]
        self.write_pins()
        plan = self.make("paired-session", bridge_pin=pin, pair=self.pair,
                         tile_tree=self.tree, guest_course=True)
        rows = plan["rows"]
        self.assertEqual([row["id"] for row in rows], [
            "ldn-peer-host", "ldn-rooms-list", "ldn-native-join", "ldn-joined-course", "ldn-already-joined",
        ])
        join, course, match = rows[-3:]
        self.assertEqual(course["on"], "sw")
        self.assertEqual(join["end"], course["start"])
        self.assertEqual(course["end"], match["start"])
        self.assertEqual(course["on_failure"], "continue")
        self.assertEqual(course["footprint"], [{"path": path, "restore": "baseline"}
                                              for path in ("settings.json", "recording-index.json")])
        self.assertEqual(course["steps"], [{"run": "joined_course.py:run", "check": True, "effect": True, "on": "sw"}])
        self.assertEqual(match["start_gate"], "both-native-ready")
        self.assertEqual(match["recover"], [{"run": "paired.py:recover_joined", "check": True}])
        self.assertEqual(plan["gates"][match["start_gate"]]["function"], "ready_picture")
        self.assertTrue({"tr.menu:scene", "tr.menu:keyboard", "ssbu.ui:input.owner",
                         "ssbu.ui:input.ready", "ssbu.ui:dialog"} <= set(course["reads"]))
        for name in ("joined_course.py", "course_io.py", "layout_load.py"):
            self.assertTrue((self.root / "paired-session" / name).is_file())

    def test_optional_guest_eggs_materializes_physical_and_native_eden(self):
        pin = self.root / "bridge-new.json"
        proof = {"commit": "f" * 40, "nro_sha256": "e" * 64}
        pin.write_text(json.dumps(proof))
        self.plugins["libssbu_hw_bridge.nro"] = proof["nro_sha256"]
        self.write_pins()
        for hardware in (True, False):
            out = self.root / ("eggs-hardware" if hardware else "eggs-eden")
            plan = materialize.materialize(out, "paired-session", self.tree, self.tree, self.pin,
                pair=self.pair, hardware=hardware, bridge_pin=pin, tile_tree=self.tree,
                guest_course=hardware, guest_eggs=True)
            rows = plan["rows"]
            before, eggs, match = rows[-3:]
            self.assertEqual(before["id"], "ldn-joined-course" if hardware else "ldn-native-join")
            self.assertEqual(eggs["start"], before["end"])
            self.assertEqual(match["start"], eggs["end"])
            if hardware:
                self.assertEqual(eggs["recover"], [{"run": "paired.py:recover_guest_eggs", "check": True}])
                self.assertEqual(plan["gates"][eggs["start_gate"]]["function"], "guest_ready_picture")
            else:
                self.assertNotIn("recover", eggs)
            self.assertEqual("session_recording" in plan, hardware)
            self.assertTrue(set(eggs["reads"]) >= {"ssbu.ui:ldn.role", "tr.practice:score"})
            self.assertEqual(eggs["steps"], [{"run": "room_eggs.py:guest", "check": True, "effect": True, "on": "sw"}])
            config = json.loads((out / "bindings.json").read_bytes())
            self.assertEqual(config["menu"]["input_record"], [int(i in (7, 9)) for i in range(16)])
            for name in ("record-start", "record-stop"):
                segment = plan["segments"][name]
                self.assertEqual(hashlib.sha256((out / segment["file"]).read_bytes()).hexdigest(),
                                 segment["sha256"])
            for name in ("room_eggs.py", "eggs_menu.py", "smoke_trace.py"):
                self.assertTrue((out / name).is_file())

    def test_owned_boot_is_bound_to_one_seat_interface_and_full_card(self):
        new = {"commit": "a" * 40, "nro_sha256": "1" * 64}
        pin = self.root / "qualified.json"
        pin.write_text(json.dumps(new), encoding="utf-8")
        self.plugins["libssbu_hw_bridge.nro"] = new["nro_sha256"]
        self.write_pins()
        args = {"bridge_pin": pin, "seat": "sw", "interface": "test-eth0"}
        with self.assertRaisesRegex(ValueError, "stamped"):
            self.make("boot", **args)
        data = self.full_pins()
        self.pin.write_text(json.dumps(data))
        with self.assertRaisesRegex(ValueError, "native Eden"):
            self.make("boot", hardware=True, **args)
        plan = self.make("boot", **args)
        self.assertEqual([row["id"] for row in plan["rows"]], ["pretitle", "stock-main"])
        self.assertEqual([row["on"] for row in plan["rows"]], ["sw", "sw"])
        self.assertEqual(plan["rows"][0]["steps"][0]["args"], {"interface": "test-eth0"})
        self.assertEqual(plan["target"]["bridge_sha256"], new["nro_sha256"])

    def test_paired_guest_boot_precedes_every_peer_effect_under_the_same_root_pins(self):
        new = {"commit": "f" * 40, "nro_sha256": "e" * 64}
        pins = self.full_pins()
        pins["plugins"]["libssbu_hw_bridge.nro"] = new["nro_sha256"]
        self.pin.write_text(json.dumps(pins))
        pin = self.root / "bridge-new.json"
        pin.write_text(json.dumps(new))
        training = {"commit": "b" * 40, "nro_sha256": "c" * 64}
        training_pin = self.root / "training-release.json"
        training_pin.write_text(json.dumps(training))
        with self.assertRaisesRegex(ValueError, "lineup"):
            self.make("paired-session", bridge_pin=pin, pair=self.pair,
                      tile_tree=self.tree, interface="wlp0s20f3", training_pin=training_pin)
        pins["plugins"]["libtraining_rooms.nro"] = training["nro_sha256"]
        self.pin.write_text(json.dumps(pins))
        plan = self.make("paired-session", bridge_pin=pin, pair=self.pair,
                         tile_tree=self.tree, interface="wlp0s20f3", training_pin=training_pin)
        self.assertEqual(plan["target"]["plugin"]["commit"], training["commit"])
        self.assertEqual(plan["target"]["plugin"]["nro_sha256"], training["nro_sha256"])
        self.assertEqual(plan["start"], "frontend")
        self.assertEqual([row["on"] for row in plan["rows"][:2]], ["sw", "sw"])
        self.assertEqual([row["id"] for row in plan["rows"][:2]], ["pretitle", "stock-main"])
        self.assertEqual(plan["rows"][0]["steps"][0]["args"], {"interface": "wlp0s20f3"})
        self.assertTrue((self.root / "paired-session/boot.py").is_file())
        self.assertTrue((self.root / "paired-session/paired.py").is_file())
        self.assertEqual(plan["rows"][1]["end"], plan["rows"][2]["start"])
        self.assertEqual(plan["target"]["bridge"]["commit"], new["commit"])

    def test_nominal_release_pair_requires_full_stamped_assets_and_matching_nro(self):
        plan_args = {"commit": "a" * 40, "nro_sha256": "7" * 64}
        for key in plan_args:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "together"):
                self.make("peer-host", **{key: plan_args[key]})
        with self.assertRaisesRegex(ValueError, "lineup"):
            self.make("peer-host", **plan_args)
        self.plugins["libtraining_rooms.nro"] = plan_args["nro_sha256"]
        self.write_pins()
        with self.assertRaisesRegex(ValueError, "599"):
            self.make("peer-host", **plan_args)
        full = self.full_pins()
        full["assets"].pop(next(iter(full["assets"])))
        self.pin.write_text(json.dumps(full))
        with self.assertRaisesRegex(ValueError, "599"):
            self.make("peer-host", **plan_args)
        self.pin.write_text(json.dumps(self.full_pins()))
        plan = self.make("peer-host", **plan_args)
        self.assertEqual(plan["target"]["plugin"]["commit"], plan_args["commit"])
        self.assertEqual(plan["target"]["plugin"]["nro_sha256"], plan_args["nro_sha256"])
        self.assertEqual(json.loads((self.root / "peer-host/training-release-pin.json").read_bytes()), plan_args)

    def test_paired_references_are_local_and_pinned_by_materialized_bytes(self):
        self.make("already-joined", pair=self.pair)
        root = self.root / "already-joined"
        self.pair.unlink()
        for role in ("host", "guest"):
            (self.root / (role + ".png")).unlink()
            entry = json.loads((root / "pair.json").read_bytes())[role]
            profile = json.loads((root / entry["screens"]).read_bytes())
            spec = profile["states"]["ready"][0]
            image = root / Path(entry["screens"]).parent / spec["reference"]
            self.assertTrue(image.is_relative_to(root / "private"))
            self.assertEqual(hashlib.sha256(image.read_bytes()).hexdigest(), spec["sha256"])


def member(boot, role, **extra):
    return {"name": "ssbu.ui", "filtered": False, "boot": boot, "values": {
        "screen": "ldn.waiting", "observation.active": "yes", "ldn.role": role,
        "ldn.net.key": "6e05fe45", "ldn.net.bssid": "0200013f12c6",
        "ldn.net.session": "43550e3f11c8ef4911a808434449c222", "ldn.net.nodes": "2/8",
        "room.go": "yes", "input.owner": "native", "input.ready": "yes", "dialog": "none",
        "ldn.request_pending": "no", **extra}}


class PairedEvidence(unittest.TestCase):
    def test_option_cleanup_requires_the_original_ready_visit(self):
        host = member("0x0000000000000001", "host")
        guest = member("0x0000000000000002", "guest")
        visit = paired.joined(host, guest)
        seats = {role: Mock() for role in ("host", "guest")}
        for state, ready in ((guest, True), (guest, False), (member("0x0000000000000003", "guest"), True)):
            with self.subTest(boot=state["boot"], ready=ready):
                write, restore = Mock(), Mock()
                with (patch.object(paired, "_ui", side_effect=[host, state]),
                      patch.object(paired, "_still_ready", side_effect=None if ready else RuntimeError("unknown screen"))):
                    paired.restore_waiting_option(seats, visit, {}, write, "speed", restore, "x1")
                if state == guest and ready:
                    restore.assert_called_once_with(seats, visit, "x1", write)
                else:
                    restore.assert_not_called()
                    self.assertEqual(write.call_args.args[0], "speed-cleanup-handback")

    def test_return_does_not_dispatch_from_stale_picture(self):
        host = member("0x0000000000000001", "host")
        guest = member("0x0000000000000002", "guest")
        result = member(guest["boot"], "guest", screen="ldn.result")
        visit = paired.joined(host, guest)
        seats = {role: Mock() for role in ("host", "guest")}
        profiles = {role: {} for role in seats}
        steps = (
            ("moves-to-waiting", [result, guest, guest], [("score", "old.png", {})], False),
            ("picture-changes", [result, result, guest], [("score", "old.png", {}), (None, "unknown.png", {})], False),
            ("same-result", [result, result, guest], [("score", "old.png", {}), ("score", "fresh.png", {})], True),
        )
        for label, frames, pictures, dispatches in steps:
            with self.subTest(label=label):
                write = Mock()
                seats["guest"].press.reset_mock()
                queue = iter(frames)
                with (patch.object(paired, "_ui", side_effect=lambda ctx: host if ctx is seats["host"] else next(queue)),
                      patch.object(paired, "_picture", side_effect=pictures),
                      patch.object(paired, "_still_ready"),
                      patch.object(paired.routes, "native_state", return_value={}),
                      patch.object(paired.time, "sleep")):
                    self.assertEqual(paired._return(seats, visit, profiles, 30, write), {"host": host, "guest": guest})
                if dispatches:
                    seats["guest"].press.assert_called_once_with("a", 88)
                    write.assert_any_call("guest-dispatch-score", {"picture": "fresh.png", "match": {}, "button": "a"})
                else:
                    seats["guest"].press.assert_not_called()

    def test_two_independent_roles_and_native_boots_require_same_room(self):
        host = member("0x0000000000000001", "host")
        guest = member("0x0000000000000002", "guest")
        self.assertEqual(paired.joined(host, guest)["boots"], {"host": host["boot"], "guest": guest["boot"]})
        for key, value in [("ldn.net.key", "abcdef01"), ("ldn.role", "host"),
                           ("screen", "ldn.room_list"), ("ldn.net.nodes", "1/8")]:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                paired.joined(host, {**guest, "values": {**guest["values"], key: value}})
        with self.assertRaises(RuntimeError):
            paired.joined(host, {**guest, "boot": host["boot"]})

    def test_optional_failure_recovery_refuses_changed_room_or_open_guest_editor(self):
        host = member("0x0000000000000001", "host")
        guest = member("0x0000000000000002", "guest")
        visit = paired.joined(host, guest)
        settings = {role: {"instance": seat} for role, seat in (("host", "peer"), ("guest", "sw"))}
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            receipt = out / "ldn-native-join" / "native-join.json"
            receipt.parent.mkdir()
            receipt.write_text(json.dumps({
                "completed": {"room": {"network": visit["room"], "boots": visit["boots"]}},
            }))
            blocks = {"peer": host, "sw": guest}
            state = {"tr.menu": {"open": "0"}, "tr.practice": {"game": "none", "phase": "idle"}}

            def read(provider, _cap):
                return SimpleNamespace(block={"boot": guest["boot"], "filtered": False, "values": state[provider]})

            ctx = SimpleNamespace(runner=SimpleNamespace(out=out, verify_ldn_peer=lambda _seat, boot: {"boot": boot}),
                                  on="peer", row_dir=out)
            with (patch.object(paired, "_pair_settings", return_value=(settings, {})),
                  patch.object(paired, "StepContext", side_effect=lambda runner, on: SimpleNamespace(runner=runner, on=on)),
                  patch.object(paired, "_ui", side_effect=lambda seat: blocks[seat.on]),
                  patch.object(paired.routes, "BridgePickerIO", return_value=SimpleNamespace(read=read)),
                  patch.object(paired, "_still_ready") as ready):
                self.assertEqual(paired.recover_joined(ctx)["visit"], visit)
                self.assertEqual(ready.call_count, 1)
                state["tr.menu"]["open"] = "1"
                with self.assertRaisesRegex(RuntimeError, "editor closed"):
                    paired.recover_joined(ctx)
                blocks["sw"] = member("0x0000000000000003", "guest")
                with self.assertRaisesRegex(RuntimeError, "room or boot"):
                    paired.recover_joined(ctx)
                self.assertEqual(ready.call_count, 1)

    def test_match_counters_require_two_independent_same_boot_advancing_samples(self):
        boot = "0x0000000000000002"
        ui = member(boot, "guest")
        values = {f"cpu.{slot}.ai_thinks": str(slot) for slot in range(1, 8)}
        raw = {"name": "tr.practice", "filtered": False, "boot": boot, "values": values}
        early = paired.counter_sample(ui, {"scene": {"frame": 10}}, raw)
        late = paired.counter_sample(ui, {"scene": {"frame": 20}}, raw)
        self.assertEqual(paired.counter_comparison(early, late), {
            "status": "unchanged", "frames": [10, 20],
            "delta": {key: 0 for key in values},
        })
        changed = paired.counter_sample(ui, {"scene": {"frame": 20}},
                                       {**raw, "values": {**values, "cpu.6.ai_thinks": "7"}})
        self.assertEqual(paired.counter_comparison(early, changed)["status"], "advanced")
        self.assertEqual(paired.counter_comparison(early, late | {"frame": 10})["status"], "unavailable")
        self.assertEqual(paired.counter_comparison(early, late | {"boot": "other"})["status"], "unavailable")
        malformed = paired.counter_sample(ui, {"scene": {"frame": 20}},
                                         {**raw, "values": {"cpu.1.ai_thinks": "1"}})
        self.assertEqual(paired.counter_comparison(early, malformed)["status"], "unavailable")

    def test_movement_requires_the_local_fighter_and_the_other_fighter_held(self):
        initial = {"scene": {"class": "local_wireless", "battle": True, "netplay": True,
                              "init": True, "melee": 1}, "fighters": {
            0: {"kind": 67, "x": -30, "y": 0, "dmg": 0, "dead": 0, "situation": 0, "frame": 10},
            1: {"kind": 8, "x": 30, "y": 0, "dmg": 0, "dead": 0, "situation": 0, "frame": 10},
        }}
        kinds = {"host": 67, "guest": 8}
        for slot, role, direction in [(0, "host", 1), (1, "guest", -1)]:
            after = deepcopy(initial)
            for fighter in after["fighters"].values():
                fighter["frame"] += 12
            after["fighters"][slot]["x"] += direction * 3
            self.assertEqual(paired.movement(initial, after, role, direction, kinds)["dx"], direction * 3)
            after["fighters"][1 - slot]["x"] += 1
            with self.assertRaisesRegex(RuntimeError, "independent"):
                paired.movement(initial, after, role, direction, kinds)
