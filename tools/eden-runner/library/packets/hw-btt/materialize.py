"""Bind the BTT subset of the shared native smoke to an admitted session."""
import argparse
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMON = HERE.with_name("tr-smoke")
EFFECTS = HERE / "btt_effects.py"

# These remain hitbox/visualization campaign rows. The BTT Load hook reads
# d-paths' own prior receipt and does not rely on E1 or E2.
OMIT = {"a-menu", "e1-requirements", "e2-review", "shared-arrows"}
TRAINING_ROOMS = "6ec21e7ecfe22ffcedef3c0bb9a78050063c7469964ec916cc6e9816096abad6"
BRIDGE = "82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b"
SOURCE = "ceea2a5432b5149a0671c0ad7818e8c949f73f55"


def supplemental(row_id, effect, state, minutes):
    return {"id": row_id, "role": "test", "end": state, "on_failure": "stop",
            "budget_min": minutes, "reads": [], "outcome": "visual",
            "steps": [{"run": f"btt_effects.py:{effect}", "check": True}]}


def project(plan, instance, *, hardware=False):
    """Keep the real chronological dependencies and bind supplemental hooks."""
    rows = []
    for row in plan["rows"]:
        tag = row["id"]
        if tag in OMIT:
            continue
        if tag == "training":
            row["steps"][0]["args"]["fixture_save"] = False
            row["steps"].insert(0, {"run": "btt_effects.py:private_inventory", "check": True})
        if hardware and tag in {"training", "c1-solid", "c3-edges", "c-one-frame-snap",
                                "f-one-frame-save", "solo-room-motion"}:
            row["footprint"] = [{"path": "settings.json", "restore": "baseline"}]
        if tag == "c1-solid":
            rows.append(supplemental("footer-menu", "footer_menu", "menu-verified", 4))
        if tag == "b-controls":
            rows.append(supplemental("b-hover", "hover_remove", "hover-undo-proved", 5))
        if tag == "f-load-retry":
            rows.append(supplemental("d-target-options", "target_options", "options-proved", 8))
        rows.append(row)
        if tag == "solo-room-motion":
            rows.append(supplemental("solo-room-return", "room_return", "training-after-solo-room", 6))
    state = plan["start"]
    for row in rows:
        row.update(start=state, on=instance)
        state = row["end"]
    return {**plan, "native_settings_only": True, "about": "Native BTT parity, using the shared smoke controller and capture backend.",
            "rows": rows}


def materialize(out, instance, tree, *, release_nro=None, release_elf=None,
                room_port=None, hardware=False, include_gamecube=False):
    spec = importlib.util.spec_from_file_location("tr_smoke_materialize", COMMON / "materialize.py")
    shared = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shared)
    plan = shared.materialize(
        out, instance, tree, SOURCE, TRAINING_ROOMS, hardware=hardware,
        eden_diagnostics=not hardware, release_nro=release_nro, release_elf=release_elf,
        room_port=room_port, pins=HERE / "card-pins.json", include_gamecube=include_gamecube,
    )
    plan = project(plan, instance, hardware=hardware)
    (out / EFFECTS.name).write_bytes(EFFECTS.read_bytes())
    (out / "catalog.json").write_bytes((HERE / "catalog.json").read_bytes())
    (out / "rows.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--instance", required=True)
    cli.add_argument("--tree", type=Path, required=True)
    cli.add_argument("--release-nro", type=Path)
    cli.add_argument("--release-elf", type=Path)
    cli.add_argument("--room-port", type=int)
    cli.add_argument("--include-gamecube", action="store_true")
    cli.add_argument("--hardware", action="store_true")
    materialize(**vars(cli.parse_args()))
