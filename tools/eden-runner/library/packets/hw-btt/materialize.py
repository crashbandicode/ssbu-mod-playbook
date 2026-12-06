"""Bind the BTT subset of the shared native smoke to an admitted session."""
import argparse
from copy import deepcopy
import hashlib
import importlib.util
import json
import re
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMON = HERE.with_name("tr-smoke")
HOOKS = ("btt_effects.py", "step_control.py", "room_controls.py", "room_panel.py", "room-panel-glyphs.json")

# These remain hitbox/visualization campaign rows. The BTT Load hook reads
# d-paths' own prior receipt and does not rely on E1 or E2.
OMIT = {"a-menu", "e1-requirements", "e2-review", "shared-arrows"}
TRAINING_ROOMS = "6ec21e7ecfe22ffcedef3c0bb9a78050063c7469964ec916cc6e9816096abad6"
BRIDGE = "82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b"
BRIDGE_SOURCE = "45d142daaabc51596fdac8402fca1baed774867b"
SOURCE = "ceea2a5432b5149a0671c0ad7818e8c949f73f55"


PANEL_SOURCE = "a0ce2f68b8650428d9dc1a85772720808716477a"
PANEL_NRO = "53e4e4746a234ba6407a8feb523229eb0581b6757ce042375b6d9bfdea4d6ba9"
PANEL_ELF = "44d39d7691575977bc170a0be5bfd6ec47bc283ea29556920a4141d0681a5b51"
PANEL_FILES = {
    "card-pins.json": "c9710644ebc84fc463e06373d147f440520c18164068cef29fd5229d9e2123e5",
    "room-item-trace-contract.json": "32cdb994ff8284986769e8ab38e1cb12337222fc15d10f899b9922fb5f599a4d",
    "room-item-trace-samples.json": "f8a684e8731cec6e10b93fc8a2ace1d6e1324d5717a5edb06d0b1ea58e1725b6",
}


def panel_inputs(tree, bridge_tree, nro, elf):
    for path, expected in ((tree, PANEL_SOURCE), (bridge_tree, BRIDGE_SOURCE)):
        if path is None or not path.is_dir():
            raise ValueError(f"Panel fixture requires the clean source checkout {expected}")
        git = ["git", "-C", str(path)]
        if (subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip() != expected
                or subprocess.check_output([*git, "status", "--porcelain"])):
            raise ValueError(f"Panel fixture needs clean source at {expected}: {path}")
    assets = HERE / "solo-panel-v053"
    inputs = [(assets / name, digest) for name, digest in PANEL_FILES.items()]
    for path, digest in [*inputs, (nro, PANEL_NRO), (elf, PANEL_ELF)]:
        if path is None or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Missing or mismatched registered panel fixture input: {path}")
    return assets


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
            older = supplemental("placing-controls-and-finish", "place_and_finish", "single-target-course-restored", 7)
            older["footprint"] = [{"path":"settings.json", "restore":"baseline"}]
            rows.append(older)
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
        if row["id"] in {"c-signed-retreat", "b-grouped-handback", "solo-room-return"}:
            # The native hook already asserts the complete effect; leave its film intact.
            row.pop("outcome", None)
            row["steps"][0]["effect"] = True
        row.update(start=state, on=instance)
        state = row["end"]
    return {**plan, "native_settings_only": True, "about": "Native BTT parity, using the shared smoke controller and capture backend.",
            "rows": rows}


def solo_final_project(plan, instance):
    """One scoped solo follow-up, with read-only recovery gates between independent rows."""
    by_id = {row["id"]: row for row in plan["rows"]}
    training, entry, panel, motion, returning, items = (by_id[name] for name in (
        "training", "solo-room-entry", "solo-room-panel", "solo-room-motion", "solo-room-return", "solo-room-items"))
    leave = supplemental("solo-room-leave", "run", "stock-main-after-room", 6)
    leave["steps"][0].update(run="smoke_room.py:depart", effect=True)
    leave.pop("outcome")
    reentry = supplemental("solo-room-items-entry", "run", "solo-room-items-idle", 6)
    reentry["steps"][0].update(run="smoke_room.py:enter", args={"reenter": True})
    panel["steps"][0]["args"] = {"qualified_chain": True}
    motion["steps"][0]["args"].update(after_controls=True, separate_leave=True)
    motion["end"] = "solo-room-motion-restored"
    returning["steps"][0]["args"] = {"separate_leave": True}
    items["steps"][0]["args"] = {"traced_reentry": True}
    panel["on_failure"] = motion["on_failure"] = "continue"
    motion["recover"] = [{"run": "smoke_room.py:after_panel", "check": True}]
    leave["recover"] = [{"run": "smoke_room.py:after_motion", "check": True}]
    for row, handback in ((motion, "after_panel"), (leave, "after_motion")):
        row["start_gate"] = "settled-solo-host"
        row["steps"].insert(0, {"run": f"smoke_room.py:{handback}", "check": True})
    gates = {**plan.get("gates", {}), "settled-solo-host": {
        "kind": "state", "provider": "ssbu.ui", "cap": 8, "where": {
            "screen": "ldn.waiting", "ldn.role": "host", "ldn.net.nodes": "1/8",
            "ldn.request_pending": "no", "observation.active": "yes",
            "input.owner": "native", "input.ready": "yes", "dialog": "none",
        },
    }}
    rows = [training, entry, panel, motion, leave, returning, reentry, items]
    state = plan["start"]
    for row in rows:
        row.update(start=state, on=instance)
        state = row["end"]
    return {**plan, "rows": rows, "gates": gates}


def solo_panel_fixture_project(plan, instance):
    """Independently prove Return, then Panel and Items in the newly admitted room."""
    projected = solo_final_project(deepcopy(plan), instance)
    by_id = {row["id"]: row for row in projected["rows"]}
    leave, panel, items = (by_id[name] for name in ("solo-room-leave", "solo-room-panel", "solo-room-items"))
    leave.pop("recover")
    leave["steps"][0] = {"run": "smoke_room.py:before_return", "check": True}
    panel["steps"][0]["args"]["reenter"] = True
    for row in (panel, items):
        row["start_gate"] = "settled-solo-host"
    handback = {"run": "smoke_room.py:after_panel", "check": True, "args": {"reenter": True}}
    items["steps"].insert(0, handback.copy())
    items["recover"] = [handback]

    rows = [by_id[name] for name in (
        "training", "solo-room-entry", "solo-room-leave", "solo-room-return",
        "solo-room-items-entry", "solo-room-panel", "solo-room-items")]
    state = plan["start"]
    for row in rows:
        row["start"] = state
        state = row["end"]
    return {**projected, "rows": rows}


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


def solo_project(plan, instance, mode, combo_path=None, follow_big=False, solo_eggs=False):
    if mode not in ("first", "big"):
        raise ValueError("Unknown solo BTT route")
    if combo_path is not None and (mode != "first" or not re.fullmatch(r"combos/[a-z0-9_-]+\.json", combo_path)):
        raise ValueError("Solo Rename requires a declared compatible Combo JSON path")
    if follow_big and mode != "first":
        raise ValueError("Same-boot Big Battlefield follows the first solo room")
    if solo_eggs and mode == "first" and not follow_big:
        raise ValueError("Historical solo Eggs needs the Big Battlefield visit")
    stage = 0 if mode == "first" else 2
    rows = [
        ("solo-" + mode + "-entry", "enter", {"stage": stage}, 12),
    ]
    if mode == "first":
        rows.append(("solo-first-hitboxes", "hitboxes", {}, 8))
        if combo_path is not None:
            rows.append(("solo-combo-rename", "rename", {"path": combo_path}, 8))
    else:
        if solo_eggs:
            rows.append(("solo-room-eggs", "solo", {}, 12))
        rows.append(("solo-big-course", "course", {}, 8))
    rows.append(("solo-" + mode + "-leave", "leave", {"stage": stage}, 6))
    if follow_big:
        rows[0][2]["follow_big"] = True
        rows.extend([
            ("solo-big-entry", "change_to_big", {}, 10),
            *([("solo-room-eggs", "solo", {}, 12)] if solo_eggs else []),
            ("solo-big-course", "course", {}, 8),
            ("solo-big-leave", "leave_and_restore", {}, 10),
        ])
    state, selected = plan["start"], []
    for row_id, name, args, budget in rows:
        row = supplemental(row_id, name, row_id + "-observed", budget)
        row.update(start=state, on=instance)
        row["steps"][0].update(run=f"solo_room_effects.py:{name}", args=args)
        if row_id == "solo-room-eggs":
            row["steps"][0].update(run="room_eggs.py:solo", effect=True)
            row["clauses"] = [{"id": "solo-mario-rule-and-contact", "effect": "run:room_eggs.py:solo"},
                              {"id": "solo-room-native-selector-and-counters", "visual": True}]
        if name in ("hitboxes", "change_to_big", "leave_and_restore", "solo"):
            row["footprint"] = [{"path": "settings.json", "restore": "baseline"}]
        selected.append(row)
        state = row["end"]
    segments = {name: segment for name, segment in plan.get("segments", {}).items()
                if name in ("ldn-leave-stock", "ldn-rooms-back")}
    return {**plan, "about": "Native solo room from the admitted title; no stock Training entry",
            "native_settings_only": True,
            "setup": [{"state": "Native Main before the first solo room",
                       "via": "hook", "ref": "solo_room_effects.py:enter"}],
            "segments": segments, "rows": selected}


def materialize(out, instance, tree, *, commit=None, nro_sha256=None, pins=None,
                release_nro=None, release_elf=None,
                room_port=None, hardware=False, include_gamecube=False, cold=None,
                cold_layout="layouts/layout-1-battlefield.json", cold_save="save-1", cold_control_save="save-2",
                solo=None, solo_combo=None, solo_follow_big=False, solo_eggs=False,
                bridge_tree=None, bridge_pin=None, solo_panel_fixture=False):
    if solo_panel_fixture:
        if (hardware or solo or cold or include_gamecube or solo_eggs or solo_combo or solo_follow_big
                or bridge_pin or pins or commit or nro_sha256 or room_port is None):
            raise ValueError("The Eden panel fixture needs a room port and its registered release and lineup")
        assets = panel_inputs(tree, bridge_tree, release_nro, release_elf)
        commit, nro_sha256, pins = PANEL_SOURCE, PANEL_NRO, assets / "card-pins.json"
    if commit is None:
        commit = SOURCE
    if nro_sha256 is None:
        nro_sha256 = TRAINING_ROOMS
    if (solo and (cold or include_gamecube)) or (solo_combo is not None or solo_follow_big) and solo != "first" or solo_eggs and solo is None:
        raise ValueError("Solo room, cold BTT and GameCube selections are separate")
    if solo_eggs:
        if bridge_tree is None or not bridge_tree.is_dir():
            raise ValueError("Solo Eggs needs the pinned bridge source to verify native room reads")
        bridge = (json.loads(bridge_pin.read_bytes()) if bridge_pin is not None else
                  {"commit": BRIDGE_SOURCE, "nro_sha256": BRIDGE})
        if (set(bridge) != {"commit", "nro_sha256"}
                or not re.fullmatch(r"[0-9a-f]{40}", bridge["commit"])
                or not re.fullmatch(r"[0-9a-f]{64}", bridge["nro_sha256"])):
            raise ValueError("Solo Eggs needs an exact bridge release receipt")
        lineup = json.loads((pins or HERE / "card-pins.json").read_bytes())["plugins"]
        if lineup["libssbu_hw_bridge.nro"] != bridge["nro_sha256"]:
            raise ValueError("Solo Eggs bridge release does not match the admitted lineup")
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
    if solo_panel_fixture:
        plan = solo_panel_fixture_project(plan, instance)
        plan["about"] = "Independent native Training Return before the same-boot re-entry, stock Panel and traced Items."
        plan["target"].update(bridge={"tree": str(bridge_tree.resolve()), "commit": BRIDGE_SOURCE},
                              bridge_sha256=BRIDGE)
        for name in ("room-item-trace-contract.json", "room-item-trace-samples.json"):
            (out / name).write_bytes((assets / name).read_bytes())
        (out / "room_item_trace.py").write_bytes((HERE / "room_item_trace.py").read_bytes())
    if solo is not None:
        plan = solo_project(plan, instance, solo, solo_combo, solo_follow_big, solo_eggs)
        donors = {HERE: ("solo_room_effects.py",),
                  HERE.with_name("hw-cpu-vis"): ("room_display.py", "native.py", "predicates.py",
                                                 "rows_display.py", "rows_cpu.py"),
                  HERE.with_name("hw-recordings"): ("hw_recordings.py",)}
        for folder, files in donors.items():
            for name in files:
                (out / name).write_bytes((folder / name).read_bytes())
        donor = HERE.with_name("hw-recordings")
        segment = "record-next-group"
        manifest = json.loads((donor / "rows.json").read_bytes())
        source = manifest["segments"][segment]
        path = source["file"]
        (out / path).write_bytes((donor / path).read_bytes())
        plan["segments"][segment] = source
    if solo_eggs:
        egg_spec = importlib.util.spec_from_file_location("room_eggs_manifest",
            HERE.with_name("hw-eggs") / "room_eggs_manifest.py")
        egg_manifest = importlib.util.module_from_spec(egg_spec)
        egg_spec.loader.exec_module(egg_manifest)
        plan["target"]["bridge"] = {"tree": str(bridge_tree.resolve()), "commit": bridge["commit"]}
        plan["target"]["bridge_sha256"] = bridge["nro_sha256"]
        egg_manifest.stage(out, plan)
        next(row for row in plan["rows"] if row["id"] == "solo-room-eggs")["reads"] = egg_manifest.READS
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
    cli.add_argument("--commit", help="Full TrainingRooms source commit")
    cli.add_argument("--nro-sha256", help="Matching release NRO SHA-256")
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
    cli.add_argument("--solo-panel-fixture", action="store_true", help="Return-first Eden room fixture on v0.5.3")
    cli.add_argument("--solo", choices=("first", "big"))
    cli.add_argument("--solo-combo", help="Declared compatible Mario Combo, e.g. combos/combo-1.json")
    cli.add_argument("--solo-follow-big", action="store_true")
    cli.add_argument("--solo-eggs", action="store_true")
    cli.add_argument("--bridge-tree", type=Path, help="pinned bridge source for solo Eggs or the Return-first panel fixture")
    cli.add_argument("--bridge-pin", type=Path, help="optional exact bridge release override for solo Eggs")
    materialize(**vars(cli.parse_args()))
