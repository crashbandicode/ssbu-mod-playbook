"""Bind the BTT subset of the shared native smoke to an admitted session."""
import argparse
import importlib.util
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMON = HERE.with_name("tr-smoke")
HOOKS = ("btt_effects.py", "step_control.py", "room_controls.py", "room_panel.py", "room-panel-glyphs.json")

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
            rows.append(supplemental("b-grouped-handback", "grouped_handback", "grouped-handback-proved", 5))
        if tag == "f-load-retry":
            rows.append(supplemental("d-target-options", "target_options", "options-proved", 8))
        if tag == "solo-room-motion":
            for row_name, fn, end, minutes in (
                    ("solo-room-entry", "smoke_room.py:enter", "solo-room-idle", 6),
                    ("solo-room-speed", "room_controls.py:speed", "solo-room-speed-verified", 4),
                    ("solo-room-items", "room_controls.py:items", "solo-room-items-cleared", 6),
                    ("solo-room-panel", "room_panel.py:run", "solo-room-panel-restored", 6)):
                control = supplemental(row_name, "run", end, minutes)
                control["steps"][0]["run"] = fn
                if hardware and row_name in {"solo-room-entry", "solo-room-items", "solo-room-panel"}:
                    control["footprint"] = [{"path": "settings.json", "restore": "baseline"}]
                rows.append(control)
            row["steps"][0].setdefault("args", {})["after_controls"] = True
        rows.append(row)
        if tag == "f-one-frame-save":
            step = supplemental("f-step-control", "run", "fresh-preview-steps-proved", 9)
            step["steps"][0]["run"] = "step_control.py:run"
            if hardware:
                step["footprint"] = [{"path": "settings.json", "restore": "baseline"}]
            rows.append(step)
        if tag == "solo-room-motion":
            rows.append(supplemental("solo-room-return", "room_return", "training-after-solo-room", 6))
    state = plan["start"]
    for row in rows:
        row.update(start=state, on=instance)
        state = row["end"]
    return {**plan, "native_settings_only": True, "about": "Native BTT parity, using the shared smoke controller and capture backend.",
            "rows": rows}


def cold_project(plan, instance, mode, layout_path, save_id, control_id):
    if (not re.fullmatch(r"layouts/layout-\d+-battlefield(?:-\d+)?\.json", layout_path)
            or any(not re.fullmatch(r"save-\d+(?:-\d+)?", name) for name in (save_id, control_id))
            or save_id == control_id):
        raise ValueError("Cold BTT fixture needs distinct declared native Save IDs and one Battlefield layout")
    initial = [row for row in plan["rows"] if row["id"] in ("boot", "training")]
    names = [layout_path, f"saves/{save_id}.json", f"saves/{control_id}.json"]
    row = supplemental("cold-btt-" + mode, "run", "native-cold-" + mode + "-verified", 8)
    row.update(start=initial[-1]["end"], on=instance)
    row["steps"][0].update(run="cold_btt.py:" + ("set_course" if mode == "set" else "read_course"),
                           args={"layout_path": layout_path, "save_id": save_id, "control_id": control_id})
    row["footprint"] = [{"path": name, "restore": "remove-owned"} if mode == "set"
                        else {"path": name, "requires_preclose": "cold-btt-set", "restore": "remove-owned"}
                        for name in names]
    row["footprint"] += [{"path": name, "restore": "baseline"}
                         for name in ("settings.json", "recording-index.json", "save_states.json")]
    return {**plan, "about": f"BTT cold {mode}, same owned checkout across distinct boots",
            "rows": [*initial, row]}


def materialize(out, instance, tree, *, commit=SOURCE, nro_sha256=TRAINING_ROOMS, pins=None,
                release_nro=None, release_elf=None,
                room_port=None, hardware=False, include_gamecube=False, cold=None,
                cold_layout="layouts/layout-1-battlefield.json", cold_save="save-1", cold_control_save="save-2"):
    spec = importlib.util.spec_from_file_location("tr_smoke_materialize", COMMON / "materialize.py")
    shared = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shared)
    plan = shared.materialize(
        out, instance, tree, commit, nro_sha256, hardware=hardware,
        eden_diagnostics=not hardware, release_nro=release_nro, release_elf=release_elf,
        room_port=room_port, pins=pins if pins is not None else HERE / "card-pins.json",
        include_gamecube=include_gamecube,
    )
    plan = project(plan, instance, hardware=hardware)
    if cold is not None:
        plan = cold_project(plan, instance, cold, cold_layout, cold_save, cold_control_save)
        donors = {HERE: ("cold_btt.py",),
                  HERE.with_name("hw-saves"): ("cloud.py", "save_support.py"),
                  HERE.with_name("hw-cpu-vis"): ("native.py", "predicates.py")}
        for folder, files in donors.items():
            for name in files:
                (out / name).write_bytes((folder / name).read_bytes())
    for name in HOOKS:
        (out / name).write_bytes((HERE / name).read_bytes())
    (out / "catalog.json").write_bytes((HERE / "catalog.json").read_bytes())
    (out / "rows.json").write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--instance", required=True)
    cli.add_argument("--tree", type=Path, required=True)
    cli.add_argument("--commit", default=SOURCE, help="Full TrainingRooms source commit")
    cli.add_argument("--nro-sha256", default=TRAINING_ROOMS, help="Matching release NRO SHA-256")
    cli.add_argument("--pins", type=Path, help="Staged card-pins.json for the common 21-plugin lineup")
    cli.add_argument("--release-nro", type=Path)
    cli.add_argument("--release-elf", type=Path)
    cli.add_argument("--room-port", type=int)
    cli.add_argument("--include-gamecube", action="store_true")
    cli.add_argument("--hardware", action="store_true")
    cli.add_argument("--cold", choices=("set", "read"))
    cli.add_argument("--cold-layout", default="layouts/layout-1-battlefield.json")
    cli.add_argument("--cold-save", default="save-1")
    cli.add_argument("--cold-control-save", default="save-2")
    materialize(**vars(cli.parse_args()))
