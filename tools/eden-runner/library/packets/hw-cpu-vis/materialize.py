"""Materialize the reviewed CPU/display packet for one admitted instance."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil

TRAINING = "53e4e4746a234ba6407a8feb523229eb0581b6757ce042375b6d9bfdea4d6ba9"
SOURCE = "a0ce2f68b8650428d9dc1a85772720808716477a"
BRIDGE_SOURCE = "45d142daaabc51596fdac8402fca1baed774867b"
BRIDGE = "82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b"


def smash_segments(source, out, plan):
    # Eden input macro v1 protocol bits, shared with switch-remote's MEV encoder.
    attack_bits = {"a": 0, "b": 1, "x": 2, "y": 3, "l": 6, "r": 7, "zl": 8, "zr": 9}
    for axis in ("up", "right"):
        base = plan["segments"][f"cpu-smash-{axis}"]
        raw = (source / base["file"]).read_bytes()
        if sha256(raw).hexdigest() != base["sha256"]:
            raise ValueError(f"Directional Smash source hash differs: {axis}")
        doc = json.loads(raw)
        for button, bit in attack_bits.items():
            name = f"cpu-smash-{axis}-{button}"
            doc["name"] = name
            doc["events"][0]["buttons"] = 1 << bit
            path = f"segments/{name}.edenmacro.json"
            data = (json.dumps(doc, separators=(",", ":"), sort_keys=True) + "\n").encode()
            (out / path).write_bytes(data)
            plan["segments"][name] = {"file": path, "sha256": sha256(data).hexdigest(), "cap": base["cap"]}


def materialize(out, instance, tree, bridge_tree, pins, hardware=False, *, commit=SOURCE, nro_sha256=TRAINING):
    if not re.fullmatch("[a-zA-Z0-9_-]+", instance) or (instance == "sw") != hardware:
        raise ValueError("Hardware materialization requires instance sw and --hardware")
    if not tree.is_dir() or not bridge_tree.is_dir():
        raise ValueError("Expected source trees for both pinned releases")
    src = Path(__file__).resolve().parent
    plan = json.loads((src / "rows.json").read_bytes())
    lineup = json.loads(pins.read_bytes())
    plugins = lineup["plugins"]
    if not re.fullmatch("[0-9a-f]{40}", commit) or not re.fullmatch("[0-9a-f]{64}", nro_sha256):
        raise ValueError("Expected full TrainingRooms source and NRO identities")
    if (len(plugins) != 21 or plugins.get("libtraining_rooms.nro") != nro_sha256
            or plugins.get("libssbu_hw_bridge.nro") != BRIDGE
            or not all(re.fullmatch("[0-9a-f]{64}", sha) for sha in plugins.values())):
        raise ValueError("Card pin must contain the exact 21-plugin lineup and current bridge")
    plan["target"]["plugin"] = {"tree": str(tree.resolve()), "commit": commit, "nro_sha256": nro_sha256}
    plan["target"]["bridge"] = {"tree": str(bridge_tree.resolve()), "commit": BRIDGE_SOURCE}
    plan["target"]["bridge_sha256"] = BRIDGE
    for row in plan["rows"]:
        row["on"] = instance
    if hardware:
        plan["session_recording"] = {"on": instance, "marks": ["row-start", "row-end"], "per_row_files": True}
    shutil.copytree(src, out, ignore=shutil.ignore_patterns("__pycache__", "materialize.py", "rows.json"))
    smash_segments(src, out, plan)
    for name in ("cloud.py", "save_support.py"):
        shutil.copyfile(src.with_name("hw-saves") / name, out / name)
    roster = src.with_name("hw-roster")
    roster_segments = json.loads((roster / "rows.json").read_bytes())["segments"]
    for name in ("cycle-player-88", "cycle-cpu-88", "cycle-cpu-100"):
        segment = roster_segments[name]
        shutil.copyfile(roster / segment["file"], out / segment["file"])
        plan["segments"][name] = segment
    for name in ("roster.py", "preload.py", "roster_custody.py"):
        shutil.copyfile(roster / name, out / name)
    for name in ("c_predicates.py", "course_io.py", "editor_hooks.py", "record-binding.json"):
        shutil.copyfile(src.with_name("tr-smoke") / name, out / name)
    (out / "card-pins.json").write_text(json.dumps(lineup, indent=2) + "\n", encoding="utf-8")
    (out / "rows.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--instance", required=True)
    cli.add_argument("--tree", required=True, type=Path)
    cli.add_argument("--bridge-tree", required=True, type=Path)
    cli.add_argument("--commit", default=SOURCE)
    cli.add_argument("--nro-sha256", default=TRAINING)
    cli.add_argument("--hardware", action="store_true")
    cli.add_argument("--pins", required=True, type=Path)
    materialize(**vars(cli.parse_args()))
