"""Native BTT assertions that supplement the shared smoke hooks."""
from contextlib import ExitStack
import hashlib
import json
import math
import re
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
import menu_steps as menu
from console_fixtures import session_root
import routes
import smoke_common as common

GROUP = ("start.2", "btt_place", "btt_paths", "btt_hitboxes", "btt_layouts", "btt_run_settings")


def checked_inventory(original, live, claimed):
    if not isinstance(original, dict) or not isinstance(claimed, dict) or original.keys() & claimed.keys():
        raise RuntimeError("Invalid or overlapping original and run-owned fixture inventories")
    owned = {name: digest for name, digest in claimed.items() if digest != "pending-native-save"}
    if any(not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in owned.values()):
        raise RuntimeError("Native ownership ledger contains an invalid digest")
    if live != original | owned:
        raise RuntimeError("Private fixture inventory differs from its original and run-owned digests")
    return owned


def private_inventory(ctx):
    """Pin the exact preflight input inventory before the first native input."""
    base = session_root(ctx.runner) / "parity-session.json"
    if routes.on_switch(ctx):
        document = json.loads(base.read_bytes())
        if not all(isinstance(document.get(field), dict) for field in ("layout_inventory", "save_inventory")):
            raise RuntimeError("The physical coordinator must record both fixture inventories")
        return common.save(ctx, "btt-fixture-inventory", document)
    from console_rows import native_owned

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
    native = native_owned(base.parent)
    claimed = {field: {name: value for name, value in native.items() if name.startswith(folder + "/")}
               for field, folder in (("layout_inventory", "layouts"), ("save_inventory", "saves"))}
    if base.exists():
        declared = json.loads(base.read_bytes())
        owned = {field: checked_inventory(declared.get(field), actual, claimed[field])
                 for field, actual in inventories.items()}
    else:
        if any(claimed.values()):
            raise RuntimeError("Owned fixture files require a pre-input baseline")
        inventories["file_inventory"] = inventories["layout_inventory"] | inventories["save_inventory"]
        base.write_text(json.dumps(inventories, indent=2) + "\n", encoding="utf-8")
        declared, owned = inventories, {}
    return common.save(ctx, "btt-fixture-inventory", {**inventories, "baseline": declared, "owned": owned})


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


def place_and_finish(ctx):
    """Repeat the console Mario placement controls and its three-frame Jab course."""
    import smoke_terrain

    data = {}
    common.stop(ctx)
    baseline = routes._fetch_settings(ctx)
    initial = json.loads(baseline)
    pikachu = routes.fighter_entry("Pikachu")["kind"]

    def change_player(fighter):
        # Change stock CSS bodies without modifying the independent saved
        # TrainingRooms fighter selection (which may include a costume form).
        return routes.reach_training(ctx, p1=fighter, cpu="Link", stage="Battlefield")
    with common.take(ctx, "placing-controls-and-one-target-finish", data, cap=355) as cue:
        before = common.place_editor(ctx)
        original_count = int(before["target.count"])
        if original_count:
            data["original"] = editor.save_native(ctx, "pre-Mario-course")
        common.stop(ctx)
        original_kind = int(routes.fenced_positions(ctx, entries=(0,))["positions"][0]["kind"])
        if original_kind != pikachu:
            raise RuntimeError("This route starts in the shared Pikachu Training fixture")
        data["entered_mario"] = change_player("Mario")
        try:
            common.empty_course(ctx)
            body = routes.fenced_positions(ctx, entries=(0, 1))["positions"]
            mario = body[0]
            if (int(mario["kind"]), int(mario["status"]), int(mario["situation"]),
                    int(body[1]["kind"])) != (0, 0, 0, 2):
                raise RuntimeError("The target placement requires idle grounded Mario and CPU Link")
            data["body"] = body
            cue("Mario places three red targets")
            for count, target in enumerate(((-32, 39), (0, 39), (32, 39)), 1):
                editor.steer(ctx, target)
                ctx.press("a", 88)
                data[f"place_{count}"] = editor.placement(ctx, count)
            data["placing_picture"] = common.still(ctx, "placing-three-on-Battlefield")
            ctx.press("b", 88)
            data["removed"] = editor.placement(ctx, 2)
            for _ in range(2):
                ctx.press("y", 88)
                time.sleep(.20)
            data["cleared"] = editor.placement(ctx, 0)
            point = (float(mario["x"]) + 6 * float(mario["lr"]), float(mario["y"]) + 6)
            data["jab_target"] = editor.steer(ctx, point)
            ctx.press("a", 88)
            editor.placement(ctx, 1)
            ctx.press("plus", 88)
            data["ready"] = common.ready_zero(ctx, 1)
            cue("A fresh Mario Jab breaks the only target")
            common.attack_jab(ctx)
            done = data["done"] = common.observe(ctx, game="btt", phase="done", score=1, **{"target.count":1})
            if int(done["attempt.frames"]) <= 0:
                raise RuntimeError("Completing the course did not record a positive time")
            data["done_picture"] = common.still(ctx, "one-target-finish")
            data["auto_retry"] = editor.state(ctx, "tr.practice", {"game":"btt", "phase":"ready",
                                             "score":0, "attempt.frames":0, "target.count":1}, cap=10)
        finally:
            common.stop(ctx)
            data["returned_pikachu"] = change_player("Pikachu")
            if original_count:
                smoke_terrain.load_saved_course(ctx, data["original"], data, cue)
                common.place_editor(ctx)
                editor.placement(ctx, original_count)
            else:
                common.empty_course(ctx)
            common.stop(ctx)
        restored = routes._fetch_settings(ctx)
        after = json.loads(restored)
        data["settings_before_sha256"] = hashlib.sha256(baseline).hexdigest()
        data["settings_after_sha256"] = hashlib.sha256(restored).hexdigest()
        if after != initial:
            raise RuntimeError("Placement controls did not restore the original native settings")
    return data


def handback_words(lines, expected):
    from smoke_pause import NPAD

    polls = [(int(match[1], 16), int(match[2])) for line in lines if (match := NPAD.search(line))]
    for i, (mask, down) in enumerate(polls):
        if mask == expected:
            for up_mask, up in polls[i + 1:]:
                if up_mask == 0 and up > down:
                    return {"mask": mask, "press_frame": down, "neutral_frame": up,
                            "frames_to_neutral": up - down}
    raise RuntimeError(f"Missing native P1 button mask {expected:#x} and subsequent neutral: {polls}")


def grouped_handback(ctx):
    from smoke_c_battlefield import input_lines, input_watch
    from smoke_one_frame import modal, modal_binding, settled_placing

    log = routes.instance_path(ctx, "bridge_log")
    data = {"cases": {}, "visual_check": ["TrainingRooms page and grouped Preview both close while B is held.",
                                        "Placement remains at 2 targets until a separately pressed B."]}
    common.stop(ctx)
    with common.take(ctx, "grouped-preview-and-page-held-back", data, cap=170) as cue:
        common.empty_course(ctx)
        placed = [editor.place(ctx, (x, 39), i) for i, x in enumerate((-29, 31), 1)]
        anchors = [value["cursor"]["xy"] for value in placed]
        data["before"] = editor.save_native(ctx, "grouped-handback-two-native-anchors")
        course_paths(data["before"], anchors, ())
        editor.steer(ctx, (0, 53))
        binding = modal_binding(ctx)
        with input_watch(ctx, log):
            for owner in ("menu", "preview"):
                for buttons, mask in ((("b",), 2), (("plus", "b"), 0x402)):
                    label = owner + "-" + "-".join(buttons)
                    case = data["cases"][label] = {"buttons": buttons}
                    settled_placing(ctx, 2)
                    if owner == "preview":
                        common.choose(ctx, "btt_paths", "btt_preview_course")
                        case["modal_before"] = modal(ctx, binding, 1)
                    else:
                        routes.tr_open(ctx, page="fighters_stages")
                        case["menu_before"] = common.menu_state(ctx, open=1)
                    case["before_still"] = common.still(ctx, label + "-before")
                    cue(f"{owner}: hold {' + '.join(buttons)} through return to Placement")
                    mark = log.stat().st_size
                    with ExitStack() as held:
                        for button in buttons:
                            held.enter_context(editor.hold_button(ctx, button))
                        common.menu_state(ctx, open=0)
                        if owner == "preview":
                            case["modal_after"] = modal(ctx, binding, 0)
                        case["held"] = settled_placing(ctx, 2)
                        case["held_still"] = common.still(ctx, label + "-held")
                    time.sleep(.25)
                    case["released"] = settled_placing(ctx, 2)
                    case["raw_input"] = input_lines(log, mark)
                    case["observed_buttons"] = handback_words(case["raw_input"], mask)
                    common.save(ctx, "grouped-handback-progress", data)
            data["after_all"] = editor.save_native(ctx, "grouped-handback-both-original-anchors")
            course_paths(data["after_all"], anchors, ())
            cue("Now press a fresh B over clear air; exactly one target is removed.")
            mark = log.stat().st_size
            ctx.press("b", 72)
            data["after_fresh_b"] = settled_placing(ctx, 1)
            time.sleep(.25)
            data["fresh_input"] = input_lines(log, mark)
            data["observed_fresh_b"] = handback_words(data["fresh_input"], 2)
            data["remaining"] = editor.save_native(ctx, "grouped-handback-original-left-only")
            course_paths(data["remaining"], anchors[:1], ())
        common.stop(ctx)
    return data


def tap(ctx, button):
    ctx.press(button, 66)
    time.sleep(.25)


def open_path_chooser(ctx, action, data, label, anchor):
    menu.action(ctx, "btt_paths", action)
    before = menu.go_menu(ctx)
    if before.values.get("action") != action or before.values.get("open") != "1":
        raise RuntimeError(f"Native Paths action is not focused: {action}")
    after = routes._tr_input(routes.BridgePickerIO(ctx), before, "tap-a1",
                             time.monotonic() + 9, opened=False)
    time.sleep(.65)
    data[label] = {"menu_before": before.values, "menu_after": after.values,
                   "chooser_still": common.still(ctx, label + "-chooser"),
                   "aim": editor.steer(ctx, anchor)}


def draw_start(ctx, anchor, data, label):
    open_path_chooser(ctx, "btt_trace_path", data, label, anchor)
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
    data = {"visual_check": "Read native chooser, B before choice, latched draw, Target 1 options via ZR and Paths, and Target 2 Undo/Remove."}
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

        cue("B before choosing a target must close the chooser without changing either route.")
        open_path_chooser(ctx, "btt_trace_path", data, "cancel-before-choice", anchors[1])
        tap(ctx, "b")
        data["placement_after_chooser_b"] = common.still(ctx, "ordinary-placement-after-chooser-b")
        data["after_chooser_cancel"] = editor.save_native(ctx, "native-after-chooser-cancel")
        unchanged(original, course_paths(data["after_chooser_cancel"], anchors, (0, 1)), "Chooser B before A")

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
        cue("Open Target options from Paths, choose the existing moving T1, then B back.")
        import smoke_one_frame as one
        binding = one.modal_binding(ctx)
        open_path_chooser(ctx, "btt_path_options", data, "options-from-paths", anchors[0])
        tap(ctx, "a")
        data["options_from_paths_modal"] = one.modal(ctx, binding, 1)
        data["options_from_paths_still"] = common.still(ctx, "actual-target-one-options-from-paths")
        tap(ctx, "b")
        data["paths_options_back_modal"] = one.modal(ctx, binding, 0)
        data["paths_options_back_still"] = common.still(ctx, "ordinary-placement-from-target-options")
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


def room_return(ctx, resume_stage=False, separate_leave=False):
    row, receipt = ("solo-room-leave", "solo-room-departure") if separate_leave else ("solo-room-motion", "solo-room")
    prior = common.read_prior(ctx, row, receipt)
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
    return common.save(ctx, "solo-room-return", data) if separate_leave else data
