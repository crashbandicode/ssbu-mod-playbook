"""Materialize the reviewed CPU/display packet for one admitted instance."""
import argparse
import json
from pathlib import Path
import re
import shutil

TRAINING = "6ec21e7ecfe22ffcedef3c0bb9a78050063c7469964ec916cc6e9816096abad6"
SOURCE = "ceea2a5432b5149a0671c0ad7818e8c949f73f55"
BRIDGE_SOURCE = "45d142daaabc51596fdac8402fca1baed774867b"
BRIDGE = "82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b"


def materialize(out, instance, tree, bridge_tree, pins, hardware=False):
    if not re.fullmatch("[a-zA-Z0-9_-]+", instance) or (instance == "sw") != hardware:
        raise ValueError("Hardware materialization requires instance sw and --hardware")
    if not tree.is_dir() or not bridge_tree.is_dir():
        raise ValueError("Expected source trees for both pinned releases")
    src = Path(__file__).resolve().parent
    plan = json.loads((src / "rows.json").read_bytes())
    lineup = json.loads(pins.read_bytes())
    plugins = lineup["plugins"]
    if (len(plugins) != 21 or plugins.get("libtraining_rooms.nro") != TRAINING
            or plugins.get("libssbu_hw_bridge.nro") != BRIDGE
            or not all(re.fullmatch("[0-9a-f]{64}", sha) for sha in plugins.values())):
        raise ValueError("Card pin must contain the exact 21-plugin lineup and current bridge")
    plan["target"]["plugin"] = {"tree": str(tree.resolve()), "commit": SOURCE, "nro_sha256": TRAINING}
    plan["target"]["bridge"] = {"tree": str(bridge_tree.resolve()), "commit": BRIDGE_SOURCE}
    plan["target"]["bridge_sha256"] = BRIDGE
    for row in plan["rows"]:
        row["on"] = instance
    if hardware:
        eden_only = {"display-save-notice", "cpu-air-dodge", "cpu-di", "cpu-tech-roll",
                     "cpu-tech-getup", "cpu-tech-hide"}
        plan["rows"] = [row for row in plan["rows"] if row["id"] not in eden_only]
        plan["segments"] = {}
        plan["session_recording"] = {"on": instance, "marks": ["row-start", "row-end"], "per_row_files": True}
    shutil.copytree(src, out, ignore=shutil.ignore_patterns("__pycache__", "materialize.py", "rows.json"))
    (out / "card-pins.json").write_text(json.dumps(lineup, indent=2) + "\n", encoding="utf-8")
    (out / "rows.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--instance", required=True)
    cli.add_argument("--tree", required=True, type=Path)
    cli.add_argument("--bridge-tree", required=True, type=Path)
    cli.add_argument("--hardware", action="store_true")
    cli.add_argument("--pins", required=True, type=Path)
    materialize(**vars(cli.parse_args()))
