"""Exercise the native Break the Targets Hitboxes editor and Pikachu's Thunder."""
from contextlib import contextmanager
import datetime
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import editor_hooks as editor
import menu_steps
import routes
import smoke_common as common
import smoke_terrain as terrain
import smoke_trace as trace

GROUP = "btt_hitboxes"
EARLY = 196711193553602
LATE = 20248067160848
RECORD = [int(i in (7, 9)) for i in range(16)]
SAVE_LAYOUT = [int(i in (6, 9)) for i in range(16)]
OPTIONS = {"btt_requirement": ("Any selected", "Random per target", "Any hit"),
           "btt_wrong_flash": ("Off", "On"), "btt_accuracy": ("Off", "On"),
           "btt_projectiles": ("Off", "On"), "btt_start_save": ("Off", "On")}


@contextmanager
def take(ctx, name, data, *, cap):
    with common.take(ctx, name, data, cap=cap) as film_cue:
        def cue(label):
            film_cue(label)
            if not routes.on_switch(ctx):
                status = ctx.call("status", {})
                data.setdefault("game_fps", []).append({
                    "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    "cue": label, "fps": status.get("game_fps"),
                    "stats_age_ms": status.get("stats_age_ms"),
                    "emulation_speed": status.get("emulation_speed")})
        cue("Native row begins")
        yield cue
        cue("Native row ends")


def player(ctx, *, floor=False):
    limit = time.monotonic() + 8
    while time.monotonic() < limit:
        sample = routes.fenced_positions(ctx, entries=(0,))
        raw = sample["positions"][0]
        pose = {k: float(raw[k]) for k in ("x", "y", "lr")}
        pose.update({k: int(raw[k]) for k in ("kind", "status", "situation", "frame")})
        pose["fence"] = sample["frame"]
        if (pose["kind"] == routes.fighter_entry("Pikachu")["kind"]
                and pose["status"] == pose["situation"] == 0 and (not floor or abs(pose["y"]) < 1)):
            return pose
    raise RuntimeError(f"Expected grounded Pikachu, floor={floor}: {pose}")


def focused(ctx, key, *, fields=()):
    group = "btt_run_settings" if key == "btt_start_save" else GROUP
    menu_steps.action(ctx, group, key)
    return common.menu_state(ctx, open=1, row_id=key, fields=fields)


def option(ctx, key, wanted, *, originals=None):
    names = OPTIONS[key]
    fields = ("list.value",)
    now = focused(ctx, key, fields=fields)["list.value"].strip("<> ")
    if now not in names:
        raise RuntimeError(f"Unknown native value for {key}: {now!r}")
    original = now
    if originals is not None:
        originals[key] = original
    while now != wanted:
        step = 1 if names.index(wanted) > names.index(now) else -1
        ctx.press("right" if step > 0 else "left", 65)
        expected = names[names.index(now) + step]
        until = time.monotonic() + 5
        while (remaining := until - time.monotonic()) > 0:
            menu = common.menu_state(ctx, open=1, row_id=key, fields=fields, cap=remaining)
            now = menu["list.value"].strip("<> ")
            if now == expected:
                break
        else:
            raise RuntimeError(f"Expected {key} to move one step to {expected}, observed {now}")
    routes.tr_close(ctx)
    return original


def cycle(ctx, expected):
    focused(ctx, expected[0])
    seen = [expected[0]]
    for key in (*expected[1:], expected[0]):
        ctx.press("down", 88)
        seen.append(common.menu_state(ctx, open=1, row_id=key)["row_id"])
    ctx.shot("hitboxes-" + str(len(expected)) + "-rows")
    routes.tr_close(ctx)
    return seen


def record(ctx, attack, cue):
    common.choose(ctx, GROUP, "btt_record_trace")
    common.native_owner(ctx, "native")
    cue("Start the physical trace")
    ctx.play("record-start")
    if attack == "attack-jab":
        ctx.press(routes.gameplay_button(ctx, "attack"), 133)
    else:
        ctx.play(attack)
    player(ctx)
    ctx.play("record-stop")
    return trace.first_active(ctx)


def review(ctx):
    common.choose(ctx, GROUP, "btt_review_trace")


def clear(ctx, cue):
    cue("First Y asks to clear all selected hitboxes")
    ctx.press("y", 81)
    time.sleep(.32)
    ctx.shot("clear-confirmation")
    cue("Second Y confirms clear")
    ctx.press("y", 81)
    trace.close_review(ctx)


def save_placement(ctx, label):
    """Reserve first, then freshly qualify the native consumer of the shared Save chord."""
    before = editor.placement(ctx)
    count = int(before["values"]["target.count"])
    target = course_io.prepare_save(ctx)
    settings = json.loads(routes._fetch_settings(ctx, cap=10))["menu"]
    if settings.get("save_state_save") != SAVE_LAYOUT:
        raise RuntimeError("Expected the admitted ZL + D-pad Down Layout Save chord")
    menu = editor.state(ctx, "tr.menu", {"scene": "training", "open": 0, "keyboard": 0})
    stage = routes.native_state(ctx, fresh=("scene",), cap=6)
    if stage.get("stage") != 0 or stage.get("scene", {}).get("class") != "training":
        raise RuntimeError("Only the reserved Battlefield stage can write a Choice layout")
    after = editor.placement(ctx, count)
    if before["boot"] != menu["boot"] or before["boot"] != after["boot"]:
        raise RuntimeError("The placement boot changed before course Save")
    ctx.check_stop()
    routes.play(ctx, "tr-save")
    saved = course_io.collected(ctx, target, label)
    if len(saved["layout"]["targets"]) != count:
        raise RuntimeError("Saved geometry disagrees with the placement count")
    return saved


def save(ctx, label):
    common.place_editor(ctx)
    saved = save_placement(ctx, label)
    common.stop(ctx)
    return saved


def selected(save):
    return save["layout"].get("precision", {}).get("selections", [])


def same_geometry(left, right):
    return (left["targets"] == right["targets"]
            and left.get("paths", []) == right.get("paths", []))


def require_bolts(save, lines):
    entries = selected(save)
    expected = [(8 if line == EARLY else 9, -79, 31313691604, 0, 0, 1, line) for line in lines]
    actual = [(entry["number"], *(entry["key"][k] for k in
               ("kind", "motion", "slot", "part", "ordinal", "line"))) for entry in entries]
    if actual != expected:
        raise RuntimeError(f"Expected Pikachu Thunder {expected}; saved {actual}")


def cold(ctx):
    data = {}
    with take(ctx, "cold-hitbox-group", data, cap=90) as cue:
        data["pose"] = player(ctx)
        common.observe(ctx, game="none", phase="idle")
        cue("Follow the focus until Record Trace wraps")
        data["actions"] = cycle(ctx, menu_steps.FRESH)
    return data


def original(ctx, data):
    # Establish the Record chord before temporarily putting a target into an empty draft.
    settings = routes._fetch_settings(ctx, cap=10)
    data["settings_sha256"] = hashlib.sha256(settings).hexdigest()
    if json.loads(settings)["menu"].get("input_record") != RECORD:
        raise RuntimeError("Expected the admitted ZR + D-pad Down Record chord")
    data["original_pose"] = player(ctx)
    common.place_editor(ctx)
    state = editor.placement(ctx)
    data["original_targets"] = int(state["values"]["target.count"])
    if data["original_targets"]:
        data["original_course"] = save_placement(ctx, "original-course")
    else:
        # A native Save needs one target. Remove the temporary target on refused admission.
        body = data["original_pose"]
        anchor = (body["x"], body["y"] + 74)
        try:
            editor.place(ctx, anchor, 1)
            copied = data["original_course"] = save_placement(ctx, "original-empty-course-rules")
            if selected(copied):
                raise RuntimeError("The active draft has inherited selections. Use an empty selection list for the Jab exercise.")
        except BaseException as failure:
            try:
                ctx.check_stop()
                fresh = editor.placement(ctx)
                count = int(fresh["values"]["target.count"])
                if fresh["boot"] != state["boot"] or count not in (0, 1):
                    raise RuntimeError("Unconfirmed temporary target ownership")
                if count:
                    editor.steer(ctx, anchor)
                    ctx.press("b", 88)
                    editor.placement(ctx, 0)
                common.stop(ctx)
            except Exception as cleanup:
                failure.add_note(f"Temporary draft requires terminal checkout: {cleanup}")
            raise
    common.stop(ctx)


def jab(ctx):
    data = {}
    with take(ctx, "jab-record-review-clear", data, cap=390) as cue:
        original(ctx, data)
        if selected(data["original_course"]):
            raise RuntimeError("The active draft has inherited selections. Use an empty selection list for the Jab exercise.")
        data["jab_active"] = record(ctx, "attack-jab", cue)
        cue("New native Jab trace on its first active frame")
        for button in ("a", "down", "a"):
            ctx.press(button, 62)
            time.sleep(.20)
        trace.close_review(ctx)
        pair = data["pair"] = save(ctx, "jab-pair")
        keys = selected(pair)
        data["warm_actions"] = cycle(ctx, menu_steps.RECORDED)
        if [(v["number"], v["key"]["kind"], v["key"]["slot"], v["key"]["part"]) for v in keys] != [(0,8,0,0),(1,8,1,0)]:
            raise RuntimeError(f"Expected Pikachu jab #0 and #1: {keys}")
        review(ctx)
        for button in ("r", "r", "l", "r"):
            ctx.press(button, 78)
            time.sleep(.25)
        cue("Review shows the selected jab #1")
        ctx.shot("review-jab-one")
        ctx.press("a", 62)
        trace.close_review(ctx)
        data["retained"] = save(ctx, "jab-after-removal")
        if selected(data["retained"]) != keys[:1]:
            raise RuntimeError("Removing #1 must preserve exactly the saved #0 key")
        review(ctx)
        clear(ctx, cue)
        data["cleared"] = save(ctx, "jab-after-confirmed-clear")
        if selected(data["cleared"]):
            raise RuntimeError("Confirmed clear left a saved selection")
    return data


def thunder_record(ctx):
    data = {}
    prior = common.read_prior(ctx, "moving-restore", "moving-restore-witness")["loaded"]
    with take(ctx, "thunder-record-review", data, cap=250) as cue:
        common.place_editor(ctx)
        before = data["before_draft"] = save_placement(ctx, "thunder-incoming-course")
        if selected(before) or not same_geometry(before["layout"], prior):
            raise RuntimeError("Thunder requires the cleared draft from the moving controls")
        common.stop(ctx)
        original_options = data["original_options"] = {}
        option(ctx, "btt_projectiles", "On", originals=original_options)
        data["origin"] = player(ctx)
        data["first"] = record(ctx, "attack-thunder", cue)
        cue("First active projectile #8")
        ctx.press("a",62)
        # Both native donors reached the late bolt within four game frames.
        for _ in range(4):
            ctx.press("right",38)
            time.sleep(.20)
        ctx.press("a",62)
        trace.close_review(ctx)
        data["both"] = save(ctx, "thunder-pair")
        require_bolts(data["both"], [EARLY,LATE])
        review(ctx)
        for button in ("r","r"):
            ctx.press(button,78)
            time.sleep(.25)
        cue("Review #9, then remove only that projectile")
        ctx.shot("review-thunder-nine")
        ctx.press("a",62)
        trace.close_review(ctx)
        data["early"] = save(ctx, "thunder-early")
        require_bolts(data["early"], [EARLY])
        for key, value in (("btt_accuracy", "On"), ("btt_wrong_flash", "On"),
                           ("btt_requirement", "Random per target"), ("btt_start_save", "Off")):
            option(ctx, key, value, originals=original_options)
    return data


def require_same_cast(prior, floor, course, *, middle):
    if not common.same_pose(prior["before_cast"], floor):
        raise RuntimeError("Thunder controls require the same P1 floor position and facing")
    if middle and course["targets"] != prior["saved"]["layout"]["targets"]:
        raise RuntimeError("The middle casts require identical saved targets")


def clear_course(ctx, layout):
    """Remove each saved anchor under the native placement cursor."""
    common.place_editor(ctx)
    targets = layout["targets"]
    if not targets:
        editor.placement(ctx, 0)
        return
    before = save_placement(ctx, "before-clearing-course")["layout"]
    if not same_geometry(before, layout):
        raise RuntimeError("The live placement geometry changed before clear")
    for index in reversed(range(len(targets))):
        editor.placement(ctx, index + 1)
        editor.steer(ctx, targets[index])
        ctx.press("b", 88)
        editor.placement(ctx, index)


def observe_wrong_cast(ctx):
    expected = {"game": "btt", "phase": "live", "score": 0, "target.count": 1}
    fields = ("attempt.frames",)
    result = common.observe(ctx, fields=fields, **expected)
    until = time.monotonic() + 8
    while int(result["attempt.frames"]) < 66:
        remaining = until - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("Wrong-hit read did not cover the complete cast")
        result = common.observe(ctx, fields=fields, cap=min(5, remaining), **expected)
    return result


def cast(ctx, mode):
    any_hit = mode == "any"
    wrong = mode == "wrong"
    data = {}
    name = "thunder-" + mode
    with take(ctx,name,data,cap=160) as cue:
        data["requirement_from"] = option(ctx,"btt_requirement","Any hit" if any_hit else "Random per target")
        pose = player(ctx)
        if mode == "top" and pose["y"] > 1:
            ctx.stick(0,-1,133)
            time.sleep(.55)
        floor = data["floor"] = player(ctx, floor=True)
        if floor["lr"] != 1:
            raise RuntimeError(f"Ready requires right-facing Pikachu: {floor}")
        if wrong:
            common.place_editor(ctx)
            editor.placement(ctx,1)
        else:
            if any_hit:
                previous = common.read_prior(ctx, "choice-thunder-top", "thunder-top-witness")["saved"]
            else:
                previous = common.read_prior(ctx, "choice-thunder-record", "thunder-record-review-witness")["early"]
            clear_course(ctx, previous["layout"])
            goal = (floor["x"], floor["y"] + (74 if any_hit else 94))
            data["placed"] = editor.place(ctx, goal, 1)
        layout = data["saved"] = save_placement(ctx, name)
        require_bolts(layout,[EARLY])
        course = layout["layout"]
        opts = course["precision"]["options"]
        if (bool(opts.get("any")),bool(opts.get("random")),opts.get("flash"),opts.get("counters")) != (any_hit,not any_hit,True,True):
            raise RuntimeError(f"Unexpected saved Thunder options: {opts}")
        if mode != "top":
            prior_mode = "any" if wrong else "top"
            prior = common.read_prior(ctx, "choice-thunder-"+prior_mode, "thunder-"+prior_mode+"-witness")
            require_same_cast(prior, floor, course, middle=wrong)
        ctx.press("plus",67)
        data["ready"] = common.ready_zero(ctx,1)
        data["before_cast"] = player(ctx, floor=True)
        if not common.same_pose(floor,data["before_cast"]):
            raise RuntimeError("Placement Plus changed the qualified floor pose")
        cue("Cast full down + B")
        ctx.play("attack-thunder")
        if wrong:
            data["result"] = observe_wrong_cast(ctx)
            cue("Intact target and positive Wrong counter, grade from original film")
        else:
            data["result"] = common.observe(ctx,game="btt",phase="done",score=1,**{"target.count":1})
            cue("Target broken and native score 1/1")
        ctx.shot("cast-" + mode + "-outcome")
        common.stop(ctx)
    return data


def restore(ctx):
    data = {}
    prior = common.read_prior(ctx,"choice-jab","jab-record-review-clear-witness")
    opts = common.read_prior(ctx,"choice-thunder-record","thunder-record-review-witness")
    with take(ctx,"restore-hitbox-choice",data,cap=170) as cue:
        common.stop(ctx)
        for key,value in opts["original_options"].items():
            option(ctx,key,value)
        terrain.load_saved_course(ctx,prior["original_course"],data,cue)
        finish_restore(ctx, prior, data)
    return data


def finish_restore(ctx, prior, data):
    if not prior["original_targets"]:
        clear_course(ctx, prior["original_course"]["layout"])
    common.stop(ctx)
    data["idle"] = common.observe(ctx, game="none", phase="idle")
    routes.play(ctx, "reset-lra")
    data["restored_pose"] = player(ctx)
    if not common.same_pose(prior["original_pose"], data["restored_pose"]):
        raise RuntimeError("Reset did not restore the original pose")
    ctx.shot("restored-training")
    # Verify all admitted layout bytes, including their saved use counters.
    course_io.inventory(ctx)
    data["verified_layout_baseline"] = course_io.session(ctx)["layout_inventory"]
    data["scratch_files_for_checkout"] = course_io.ledger(ctx)



def training(ctx):
    return routes.parity_training(ctx)
