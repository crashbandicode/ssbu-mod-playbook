"""Offline coverage of the native Local Wireless packet and admission."""
from copy import deepcopy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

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
        self.plugins = {f"fixture-{i}.nro": "e" * 64 for i in range(19)}
        self.plugins.update({"libtraining_rooms.nro": target["plugin"]["nro_sha256"],
                             "libssbu_hw_bridge.nro": target["bridge_sha256"]})
        self.write_pins()
        self.pair = self.pair_profile()

    def write_pins(self):
        self.pin.write_text(json.dumps({"plugins": self.plugins}), encoding="utf-8")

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
