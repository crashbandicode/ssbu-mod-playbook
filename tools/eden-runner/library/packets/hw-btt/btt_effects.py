"""Native BTT assertions that supplement the shared smoke hooks."""
import hashlib
import json
import math
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
import menu_steps as menu
import routes
import smoke_common as common

GROUP = ("start.2", "btt_place", "btt_paths", "btt_hitboxes", "btt_layouts", "btt_run_settings")


def private_inventory(ctx):
    """Pin the exact preflight input inventory before the first native input."""
    base = Path(ctx.runner.out).parent / "parity-session.json"
    if routes.on_switch(ctx):
        document = json.loads(base.read_bytes())
        if not all(isinstance(document.get(field), dict) for field in ("layout_inventory", "save_inventory")):
            raise RuntimeError("The physical coordinator must record both fixture inventories")
        return common.save(ctx, "btt-fixture-inventory", document)
    root = Path(ctx.instance["profile"]) / "user/sdmc/ultimate/TrainingRooms"
    inventories = {}
    for field, folder in (("layout_inventory", "layouts"), ("save_inventory", "saves")):
        relative = root / folder
        if relative.is_symlink():
            raise RuntimeError(f"Unexpected indirect private fixture directory: {relative}")
        files = sorted(relative.glob("*.json"))
        if any(file.is_symlink() or not file.is_file() for file in files):
            raise RuntimeError(f"Unexpected indirect private fixture file: {files}")
        inventories[field] = {f"{folder}/{file.name}": hashlib.sha256(file.read_bytes()).hexdigest()
                              for file in files}
    if base.exists():
        if json.loads(base.read_bytes()) != inventories:
            raise RuntimeError("Previously admitted private fixture inventory has changed")
    else:
        base.write_text(json.dumps(inventories, indent=2) + "\n", encoding="utf-8")
    return common.save(ctx, "btt-fixture-inventory", inventories)


def footer_menu(ctx):
    data = {"expected_footer": "0.5.1 · release " + ctx.runner.plan["target"]["plugin"]["commit"][:8],
            "visual_check": "Read the exact release footer from the native CPU page still."}
    common.stop(ctx)
    with common.take(ctx, "btt-footer-and-menu", data) as cue:
        routes.tr_open(ctx, page="cpu")
        cue("Visible binary footer on the native CPU page")
        data["footer"] = common.still(ctx, "exact-release-footer")
        menu.action(ctx, GROUP[0])
        data["group"], _ = menu.walk_menu(ctx, menu.go_menu(ctx), GROUP)
        data["group_still"] = common.still(ctx, "native-six-btt-actions")
        routes.tr_close(ctx)
        data["idle"] = common.observe(ctx, game="none", phase="idle")
    return data


def course_paths(saved, anchors, slots):
    doc = saved["layout"]
    bits = lambda points: [struct.pack("<2f", *point) for point in points]
    paths = doc.get("paths", [])
    schema = doc.get("schema_version")
    valid_schema = schema == 4 or (schema == 1 and not slots and not paths)
    if (not valid_schema or doc.get("stage") != 0 or doc.get("purple")
            or bits(doc.get("targets", [])) != bits(anchors)):
        raise RuntimeError(f"Course anchor bits, colors or stage changed: {doc}")
    by_slot = {path["slot"]: path for path in paths}
    if set(by_slot) != set(slots) or len(by_slot) != len(paths):
        raise RuntimeError(f"Expected moving slots {tuple(slots)}: {doc}")
    return by_slot


def hover_remove(ctx):
    data = {"visual_check": "Read B remove while hovered and B undo away from a target."}
    common.stop(ctx)
    with common.take(ctx, "placement-hover-remove-then-undo", data) as cue:
        common.empty_course(ctx)
        placed = [editor.place(ctx, (x, 39), i) for i, x in enumerate((-29, 0, 31), 1)]
        anchors = [row["cursor"]["xy"] for row in placed]
        data["three"] = placed
        data["hover"] = editor.steer(ctx, anchors[1])
        data["hover_still"] = common.still(ctx, "hover-middle-b-remove")
        cue("B removes the hovered middle disc")
        ctx.press("b", 76)
        data["after_remove"] = editor.placement(ctx, 2)
        data["removed_save"] = editor.save_native(ctx, "only-the-outer-two")
        course_paths(data["removed_save"], [anchors[0], anchors[2]], ())
        data["clear"] = editor.steer(ctx, (anchors[1][0], 54))
        data["clear_still"] = common.still(ctx, "clear-air-b-undo")
        cue("B in clear air undoes the most recent remaining disc")
        ctx.press("b", 76)
        data["after_undo"] = editor.placement(ctx, 1)
        data["undo_save"] = editor.save_native(ctx, "only-original-left")
        course_paths(data["undo_save"], [anchors[0]], ())
        common.stop(ctx)
    return data


def tap(ctx, button):
    ctx.press(button, 66)
    time.sleep(.25)


def draw_start(ctx, anchor, data, label):
    menu.action(ctx, "btt_paths", "btt_trace_path")
    before = menu.go_menu(ctx)
    if before.values.get("action") != "btt_trace_path" or before.values.get("open") != "1":
        raise RuntimeError("Native Paths action is not focused")
    after = routes._tr_input(routes.BridgePickerIO(ctx), before, "tap-a1",
                             time.monotonic() + 9, opened=False)
    time.sleep(.65)
    data[label] = {"menu_before": before.values, "menu_after": after.values,
                   "chooser_still": common.still(ctx, label + "-chooser"),
                   "aim": editor.steer(ctx, anchor)}
    tap(ctx, "a")
    data[label]["draw_still"] = common.still(ctx, label + "-latched")


def horizontal_stroke(ctx, end_x):
    start = editor.cursor(ctx)
    point, pulses = start, []
    direction = 1 if end_x > point[0] else -1
    for _ in range(10):
        remaining = direction * (end_x - point[0])
        if remaining <= 1.2:
            break
        power = .55 if remaining <= 7 else 1.
        ms = max(17, min(175, round(max(1., remaining - .6) * 8 / power)))
        ctx.stick(direction * power, 0, ms)
        new = editor.cursor(ctx)
        pulses.append({"from": point, "to": new, "stick": [direction * power, 0], "ms": ms})
        point = new
    if abs(point[0] - end_x) > 3 or abs(point[1] - start[1]) > .25:
        raise RuntimeError(f"Native horizontal stroke missed its endpoint: {pulses}")
    return {"end": point, "pulses": pulses}


def path_tip(path, observed):
    endpoint = [coord / 10 for coord in path["via"][-1]]
    if math.dist(endpoint, observed) > 1:
        raise RuntimeError(f"The saved tip {endpoint} differs from the authored tip {observed}")


def unchanged(expected, observed, label):
    if observed != expected:
        raise RuntimeError(f"{label} changed other anchors, routes or settings: {observed}")


def target_options(ctx):
    data = {"visual_check": "Read native chooser, latched draw, Target 1 options and Target 2 Undo/Remove."}
    common.stop(ctx)
    with common.take(ctx, "two-menu-drawn-routes-and-target-options", data, cap=360) as cue:
        common.empty_course(ctx)
        anchors, expected_tips = [], []
        for i, (aim, end_x) in enumerate((((-48, 32), -14), ((-16, 51), 34)), 1):
            placed = editor.place(ctx, aim, i)
            anchor = placed["cursor"]["xy"]
            anchors.append(anchor)
            draw_start(ctx, anchor, data, f"t{i}-original")
            cue(f"A begins T{i} Draw, steer, then A commits")
            stroke = data[f"t{i}-stroke"] = horizontal_stroke(ctx, end_x)
            tap(ctx, "a")
            editor.placement(ctx, i)
            expected_tips.append(stroke["end"])

        data["original"] = editor.save_native(ctx, "native-original-independent-routes")
        original = course_paths(data["original"], anchors, (0, 1))
        for slot, tip in enumerate(expected_tips):
            path_tip(original[slot], tip)
            unchanged((1024, True), (original[slot]["speed"], original[slot]["back_and_forth"]),
                      "New route defaults")

        draw_start(ctx, anchors[1], data, "t2-cancel")
        data["cancel_draft"] = horizontal_stroke(ctx, -54)
        cue("B cancels the visibly changed latched T2 draft")
        tap(ctx, "b")
        data["after_cancel"] = editor.save_native(ctx, "native-after-t2-cancel")
        unchanged(original, course_paths(data["after_cancel"], anchors, (0, 1)), "B cancellation")

        editor.steer(ctx, anchors[0])
        tap(ctx, "zr")
        data["t1_panel"] = common.still(ctx, "target-1-options-before")
        cue("Set T1 Speed to half and Back and forth Off")
        for button in ("left", "down", "right"):
            tap(ctx, button)
        data["t1_changed_panel"] = common.still(ctx, "target-1-options-after")
        tap(ctx, "b")
        edited = {0: {**original[0], "speed": 512, "back_and_forth": False}, 1: original[1]}
        data["edited"] = editor.save_native(ctx, "native-after-t1-edit")
        unchanged(edited, course_paths(data["edited"], anchors, (0, 1)), "Target 1 edits")

        editor.steer(ctx, anchors[0])
        for button in ("zr", "up", "a"):
            tap(ctx, button)
        data["preview_still"] = common.still(ctx, "target-panel-preview")
        time.sleep(3)
        tap(ctx, "b")
        data["preview_back_still"] = common.still(ctx, "preview-back-to-target-one")
        tap(ctx, "b")
        editor.placement(ctx, 2)

        draw_start(ctx, anchors[1], data, "t2-replacement")
        new = data["replacement_draft"] = horizontal_stroke(ctx, -54)
        tap(ctx, "a")
        data["replacement"] = editor.save_native(ctx, "native-t2-replacement")
        replacement = course_paths(data["replacement"], anchors, (0, 1))
        unchanged(edited[0], replacement[0], "Target 2 replacement")
        path_tip(replacement[1], new["end"])

        editor.steer(ctx, anchors[1])
        for button in ("zr", "down", "down"):
            tap(ctx, button)
        data["undo_still"] = common.still(ctx, "target-2-undo-last-trace")
        for button in ("a", "b"):
            tap(ctx, button)
        data["undone"] = editor.save_native(ctx, "native-t2-undo")
        unchanged(edited, course_paths(data["undone"], anchors, (0, 1)), "Undo last trace")

        editor.steer(ctx, anchors[1])
        for button in ("zr", "down", "down", "down"):
            tap(ctx, button)
        data["remove_still"] = common.still(ctx, "target-2-remove-path")
        for button in ("a", "b"):
            tap(ctx, button)
        data["removed"] = editor.save_native(ctx, "native-t2-path-removed")
        unchanged({0: edited[0]}, course_paths(data["removed"], anchors, (0,)), "Remove path")
        data["final_placement"] = editor.placement(ctx, 2)
        common.stop(ctx)
    return data


def return_from_stage_picker(ctx, owner, data):
    """Complete a native stage pick when the broad screen lacks a context token."""
    screen = editor.state(ctx, "ssbu.ui", {"screen": "stage_select", "observation.active": "yes"})
    io = routes.BridgePickerIO(ctx)
    tile = io.read("tile.cursor", 4)
    data["native_stage_admission"] = {"screen": screen, "tile": tile.values}
    if screen["boot"] != owner or tile.block["boot"] != owner or screen["values"].get("focus.source") != "tile.cursor":
        raise RuntimeError("Native stage picker cannot be attributed to this solo-room boot")
    at = tile.values.get("at")
    if at not in ("0", "1"):
        raise RuntimeError(f"Stage cursor is outside the qualified Training/Battlefield cells: {tile.values}")
    if at == "0":
        routes.play(ctx, "tile-right", requalify=routes.macro_gate.BLIND)
        time.sleep(.35)
        tile = io.read("tile.cursor", 4)
    data["native_stage_chosen"] = tile.values
    if tile.block["boot"] != owner or (tile.values.get("at"), tile.values.get("stage.kind")) != (
            "1", routes.stage_entry("Battlefield")["ui_kind"]):
        raise RuntimeError("Native stage cursor failed to acknowledge exact Battlefield")
    routes.play(ctx, "tap-a1", requalify=routes.macro_gate.BLIND)
    css = editor.state(ctx, "ssbu.ui", {"screen": "css.training", "observation.active": "yes"}, cap=12)
    if css["boot"] != owner:
        raise RuntimeError("Native Training picker belongs to another boot")
    data["native_css"] = css
    routes.remember(ctx, stage_id=0)


def room_return(ctx, resume_stage=False):
    prior = common.read_prior(ctx, "solo-room-motion", "solo-room")
    owner = prior["entered"]["identity"]["boot"]
    data = {}
    with common.take(ctx, "same-boot-main-to-ordinary-training", data, cap=240) as cue:
        admission = {"screen": "main_menu", "observation.active": "yes", "dashboard": "closed"}
        if resume_stage:
            data["main"] = [prior["departed"]["main_after_leave"]]
            if data["main"][0]["boot"] != owner or data["main"][0]["values"].get("screen") != "main_menu":
                raise RuntimeError("Missing the same boot's prior Main receipt")
            return_from_stage_picker(ctx, owner, data)
        else:
            data["main"] = [editor.state(ctx, "ssbu.ui", admission)]
            time.sleep(.3)
            data["main"].append(editor.state(ctx, "ssbu.ui", admission))
            if any(block["boot"] != owner for block in data["main"]):
                raise RuntimeError("Returned native Main belongs to a different boot")
            data["main_still"] = common.still(ctx, "returned-native-main")
        cue("Re-enter ordinary Training without starting a practice game")
        try:
            data["route"] = routes.reach_training(ctx, p1="Pikachu", cpu="Link", stage="Battlefield", cap=170)
        except RuntimeError:
            if resume_stage:
                raise
            return_from_stage_picker(ctx, owner, data)
            data["route"] = routes.reach_training(ctx, p1="Pikachu", cpu="Link", stage="Battlefield", cap=100)
        data["training"] = editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
        if data["training"]["boot"] != owner:
            raise RuntimeError("Ordinary Training re-entry crossed a boot")
        want = {i: routes.fighter_entry(name)["kind"] for i, name in enumerate(("Pikachu", "Link"))}
        data["native_scene"] = routes.wait_native(ctx, lambda state: (
            state.get("stage") == 0 and (scene := state.get("scene", {})).get("class") == "training"
            and scene.get("battle") is True and all(state.get("fighters", {}).get(role, {}).get("kind") == kind
                                                    for role, kind in want.items())),
            fresh=("scene", "fighters"), cap=10)
        data["training_still"] = common.still(ctx, "returned-native-training-idle")
    return data
