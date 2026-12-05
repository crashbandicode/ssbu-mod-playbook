"""Author and reopen the same native two-color course on distinct boots."""
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import course_io
import editor_hooks as editor
import routes
import smoke_common as common
import smoke_one_frame as one
import smoke_terrain as terrain
import smoke_trace as trace

KEY = "btt_start_save"


def boot(ctx):
    return editor.state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no"})["boot"]


def position(ctx):
    return routes.fenced_positions(ctx)["positions"]


def save_flow(ctx):
    from cloud import index, binding, saves

    docs = saves(ctx)

    def bound():
        return index(ctx).get("bound_save")

    def bind(wanted):
        if wanted is None:
            if (current := bound()) is not None:
                binding(ctx, docs, current, False)
        else:
            binding(ctx, docs, wanted, True)
        if bound() != wanted:
            raise RuntimeError(f"Native Save binding did not read back as {wanted}")

    return docs, bound, bind


def checked_saves(ctx, names):
    from save_support import observed_file

    result = {}
    for name in names:
        raw = observed_file(ctx, f"saves/{name}.json")
        result[name] = {"sha256": hashlib.sha256(raw).hexdigest(), "save": json.loads(raw)}
        numbered = re.fullmatch(r"save-(\d+)(?:-\d+)?", name)
        if numbered is None or result[name]["save"].get("name") != f"Save {numbered[1]}":
            raise RuntimeError(f"Native Save label differs from its nominated ID: {name}")
        for role, kind in (("player", 8), ("cpu", 2)):
            saved = result[name]["save"][role]
            if saved["saved_stage"] != 0 or saved["fighter_kind"] != kind:
                raise RuntimeError("Cold BTT saves must belong to Pikachu/Link in normal Battlefield")
    first, second = (result[name]["save"]["player"] for name in names)
    if math.dist((first["x"], first["y"]), (second["x"], second["y"])) < 8:
        raise RuntimeError("The comparison save must preserve a distinct P1 pose")
    return result


def native_save(ctx, docs, name):
    from cloud import chord, index, next_save
    from save_support import claim, near_pose, observed_file, reserve

    if next_save(docs) != name or index(ctx).get("bound_save") is not None:
        raise RuntimeError(f"Native lowest available Save must be {name} with no active binding")
    path = f"saves/{name}.json"
    reserve(ctx, path)
    pair = position(ctx)
    chord(ctx, "down")
    until = time.monotonic() + 8
    while time.monotonic() < until:
        ctx.check_stop()
        if index(ctx).get("bound_save") == name:
            break
        time.sleep(.10)
    else:
        raise RuntimeError(f"The native Save did not publish the expected binding {name}")
    raw = observed_file(ctx, path)
    digest = claim(ctx, path, raw)
    doc = docs[name] = json.loads(raw)
    return {"path": path, "sha256": digest, "name": doc["name"], "positions": pair,
            "pose_residuals": {i: near_pose(pair[i], doc[role]) for i, role in enumerate(("player", "cpu"))}}


def config(ctx, on):
    return common.configure_settings(ctx, {KEY: [int(not on), int(on)]})


def check_layout(saved, layout_path, save_id):
    data = saved["layout"]
    keys = data.get("precision", {}).get("selections", [])
    numbered = re.fullmatch(r"layouts/layout-(\d+)-battlefield(?:-\d+)?\.json", layout_path)
    if (numbered is None or data.get("name") != f"Layout {numbered[1]} · Battlefield"
            or saved["path"] != layout_path or data["schema_version"] != 4 or data["stage"] != 0
            or data.get("purple") != [1] or data.get("start_save") != save_id
            or len(data["targets"]) != 2 or len(keys) != 1):
        raise RuntimeError(f"Retained cold layout does not match the requested fixture: {saved}")
    key = keys[0]["key"]
    if (key.get("kind"), key.get("motion"), key.get("slot"), key.get("ordinal")) != (8, 41277334910, 0, 1):
        raise RuntimeError(f"Retained choice is not the first Pikachu Jab volume: {keys[0]}")
    paths = data.get("paths", [])
    if [path["slot"] for path in paths] != [0, 1] or not all(path["via"] for path in paths):
        raise RuntimeError("Cold layout must retain separate real red and purple paths")
    if [(path["speed"], path["back_and_forth"]) for path in paths] != [(512, True), (2048, False)]:
        raise RuntimeError("Cold layout did not retain the requested distinct per-target options")


def setting_color(ctx):
    color = editor.placement(ctx, 1)["values"]
    ctx.press("x", 88)
    after = editor.placement(ctx, 1)["values"]
    return {"before": color, "after": after, "still": common.still(ctx, "cold-purple-next-color")}


def target_options(ctx, anchor, taps, *, label):
    editor.steer(ctx, anchor)
    ctx.press("zr", 66)
    before = common.still(ctx, "cold-target-options-" + label)
    for button in taps:
        ctx.press(button, 88)
        time.sleep(.13)
    after = common.still(ctx, "cold-target-options-updated-" + label)
    ctx.press("b", 76)
    editor.placement(ctx)
    return {"before": before, "after": after, "buttons": taps}


def first_choice(ctx):
    common.choose(ctx, "btt_hitboxes", "btt_record_trace")
    common.native_owner(ctx, "native")
    ctx.play("record-start")
    common.attack_jab(ctx)
    ctx.play("record-stop")
    active = trace.qualified_scan(ctx)
    routes.play(ctx, "tap-a1")
    still = common.still(ctx, "cold-exact-selected-pikachu-jab")
    trace.close_review(ctx)
    return {"trace": active, "still": still}


def set_course(ctx, layout_path, save_id, control_id):
    common.stop(ctx)
    data = {"boot": boot(ctx)}
    docs, bound, bind = save_flow(ctx)
    data["binding_before"] = original = bound()
    settings = routes._current_settings(ctx, 8)["menu"]
    data["start_save_before"] = before = settings[KEY]
    if (settings.get("save_state_enable") != [1, 0] or settings.get("save_state_mirroring") != [1, 0, 0]
            or settings.get("save_state_save") != [int(i in (6, 9)) for i in range(16)]):
        raise RuntimeError("Cold setter needs Save States On, Mirroring None and the native ZL + Down map")
    if course_io.next_name(course_io.inventory(ctx)) != layout_path:
        raise RuntimeError("The declared course pathname is not the next absent native fixture slot")
    try:
        with common.take(ctx, "cold-btt-set-two-native-colors-and-a-jab", data, cap=150) as cue:
            data["chosen_jab"] = first_choice(ctx)
            common.stop(ctx)
            if original is not None:
                bind(None)
            data["save_a"] = native_save(ctx, docs, save_id)
            bind(None)
            data["save_b_displacement"] = displace(ctx, docs[save_id], force=True)
            data["save_b"] = native_save(ctx, docs, control_id)
            saves = checked_saves(ctx, (save_id, control_id))
            data["save_digests"] = {name: value["sha256"] for name, value in saves.items()}
            bind(save_id)
            data["bound_setter"] = bound()
            data["start_save_on"] = config(ctx, True)
            common.empty_course(ctx)
            cue("Place a red target and draw its route with held R. Then place a purple target and draw its own route.")
            red = editor.place(ctx, (-32, 32), 1)["cursor"]["xy"]
            editor.steer(ctx, red)
            with editor.hold_r(ctx):
                data["red_path"] = editor.steer(ctx, (2, red[1]), drawing=True)
            data["color"] = setting_color(ctx)
            # Native target.count grades red targets only; saved native bytes
            # will attest both colors after appending purple.
            editor.steer(ctx, (-32, 52))
            purple = editor.cursor(ctx)
            ctx.press("a", 88)
            editor.placement(ctx, 1)
            editor.steer(ctx, purple)
            with editor.hold_r(ctx):
                data["purple_path"] = editor.steer(ctx, (2, purple[1]), drawing=True)
            cue("Use Target N to keep red at half speed with a turn, purple at double speed with no turn.")
            data["red_options"] = target_options(ctx, red, ("left",), label="red")
            data["purple_options"] = target_options(ctx, purple, ("right", "down", "left"), label="purple")
            data["owned_layout"] = editor.save_native(ctx, "cold-owned-layout-before-close")
            check_layout(data["owned_layout"], layout_path, save_id)
            common.stop(ctx)
            config(ctx, False)
            bind(control_id)
            data["binding_before_close"] = bound()
            data["visual_to_verify"] = ["Both colors and two distinct drawn routes.",
                                         "First active Pikachu Jab selected.",
                                         "Red half-speed turning, purple double-speed one-way."]
    finally:
        if "binding_before_close" not in data:
            common.stop(ctx)
            common.configure_settings(ctx, {KEY: before})
            bind(original)
        common.save(ctx, "cold-btt-set", data)
    return data


def displace(ctx, saved, *, force=False):
    original = position(ctx)
    p1 = original[0]
    reference = saved["player"]
    if not force and math.dist((float(p1["x"]), float(p1["y"])), (reference["x"], reference["y"])) >= 8:
        return {"before": original, "after": original}
    direction = 1 if float(p1["x"]) < 0 else -1
    ctx.stick(.8 * direction, 0, 610)
    time.sleep(.40)
    away = position(ctx)
    reference = saved["player"]
    if math.dist((float(away[0]["x"]), float(away[0]["y"])), (reference["x"], reference["y"])) < 8:
        raise RuntimeError("Native P1 did not move far enough from the recorded bound pose")
    return {"before": original, "after": away}


def preserved(before, after):
    from c_predicates import f32

    differences = {seat: {axis: f32(float(after[seat][axis])) - f32(float(before[seat][axis]))
                          for axis in ("x", "y")} for seat in (0, 1)}
    if any(delta for axes in differences.values() for delta in axes.values()):
        raise RuntimeError(f"Start from save Off changed the native position: {differences}")
    return differences


def await_restore(ctx, named_save):
    from save_support import near_pose

    deadline = time.monotonic() + 8
    while True:
        ctx.check_stop()
        after = position(ctx)
        try:
            residuals = {i: near_pose(after[i], named_save[role]) for i, role in enumerate(("player", "cpu"))}
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise
        else:
            return after, residuals


def read_course(ctx, layout_path, save_id, control_id):
    common.stop(ctx)
    setter = common.read_prior(ctx, "cold-btt-set", "cold-btt-set")
    data = {"current_boot": boot(ctx), "setter_boot": setter["boot"], "setter": setter["owned_layout"]}
    if data["current_boot"] == setter["boot"]:
        raise RuntimeError("The cold reader is still in its setter boot")
    check_layout(data["setter"], layout_path, save_id)
    target = data["setter"]["path"]
    raw = course_io.file_bytes(ctx, target)
    if course_io.digest(raw) != setter["owned_layout"]["sha256"]:
        raise RuntimeError("Cold reader did not see the exact retained course bytes before any input")
    saves = checked_saves(ctx, (save_id, control_id))
    _, bound, bind = save_flow(ctx)
    if ({name: value["sha256"] for name, value in saves.items()} != setter["save_digests"]
            or bound() != control_id):
        raise RuntimeError("Cold reader lost original file custody or the independent comparison binding")
    settings = routes._current_settings(ctx, 8)["menu"]
    if settings[KEY] != [1, 0]:
        raise RuntimeError("Cold reader must start from the actually retained Off setting")
    try:
        with common.take(ctx, "cold-btt-read-actual-saved-course-and-bound-poses", data, cap=140) as cue:
            data["cpu_present"] = common.configure_settings(ctx, {"practice_cpu": [0, 1]})
            cue(f"Fresh native boot. Load {setter['owned_layout']['layout']['name']} with {control_id} bound.")
            data["off_away"] = displace(ctx, saves[save_id]["save"])
            terrain.load_saved_course(ctx, setter["owned_layout"], data, cue)
            if bound() != save_id:
                raise RuntimeError("The native course Load did not switch binding from the comparison save to the course save")
            data["loaded_binding"] = bound()
            data["start_off"] = one.enter_ready(ctx, 1)
            data["off_after"] = position(ctx)
            data["off_preserved"] = preserved(data["off_away"]["after"], data["off_after"])
            data["off_still"] = common.still(ctx, "cold-off-stays-displaced")
            common.stop(ctx)
            data["on"] = config(ctx, True)
            data["on_away"] = displace(ctx, saves[save_id]["save"])
            cue("Start again with Start from save state On. Both fighters must return to the saved native pair.")
            data["start_on"] = one.enter_ready(ctx, 1)
            data["on_after"], data["pose_residuals"] = await_restore(ctx, saves[save_id]["save"])
            data["on_still"] = common.still(ctx, "cold-on-restored-two-native-fighters")
            data["files_after"] = {name: value["sha256"] for name, value in checked_saves(ctx, (save_id, control_id)).items()}
            if data["files_after"] != setter["save_digests"]:
                raise RuntimeError("Native cold read modified a named state file")
            data["visual_to_verify"] = ["Exact named course loads with both original paths and both colors intact.",
                                         "Off keeps P1 displaced. On restores the bound fighter pair."]
    finally:
        common.stop(ctx)
        data["option_restored"] = common.configure_settings(
            ctx, {KEY: setter["start_save_before"], "practice_cpu": settings["practice_cpu"]})
        bind(setter["binding_before"])
        data["final_binding"] = bound()
        common.save(ctx, "cold-btt-read", data)
    return data
