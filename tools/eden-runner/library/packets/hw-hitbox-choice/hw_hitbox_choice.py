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


def stock_main(ctx):
    data = {}
    with take(ctx, "stock-main", data, cap=20) as cue:
        io = routes.BridgePickerIO(ctx)
        current = routes.native_picker.wait_sample(io, routes.native_picker.UI, time.monotonic()+6)
        if current.values.get("screen") != "main_menu":
            raise RuntimeError(f"Expected fresh stock Main: {current.values}")
        data["state"] = current.values
        cue("Actual stock Main")
        data["still"] = str(ctx.shot("stock-main"))
        time.sleep(1)
    return data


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


def focused(ctx, key):
    group = "btt_run_settings" if key == "btt_start_save" else GROUP
    menu_steps.action(ctx, group, key)
    return common.menu_state(ctx, open=1, row_id=key)


def option(ctx, key, wanted):
    names = OPTIONS[key]
    now = focused(ctx, key)["list.value"].strip("<> ")
    original = now
    while now != wanted:
        step = 1 if names.index(wanted) > names.index(now) else -1
        ctx.press("right" if step > 0 else "left", 65)
        expected = names[names.index(now) + step]
        until = time.monotonic() + 5
        while time.monotonic() < until:
            now = common.menu_state(ctx, open=1, row_id=key)["list.value"].strip("<> ")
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


def save(ctx, label):
    common.place_editor(ctx)
    count = int(editor.placement(ctx)["values"]["target.count"])
    saved = editor.save_native(ctx, label)
    if len(saved["layout"]["targets"]) != count:
        raise RuntimeError("Saved geometry disagrees with the placement count")
    common.stop(ctx)
    return saved


def selected(save):
    return save["layout"].get("precision", {}).get("selections", [])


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
    data["original_pose"] = player(ctx)
    state = common.place_editor(ctx)
    data["original_targets"] = int(state["target.count"])
    if data["original_targets"]:
        data["original_course"] = editor.save_native(ctx, "original-course")
    else:
        # Save requires a target. Capture the original rules with a temporary
        # anchor; checkout removes this anchor again after reloading its rules.
        body = data["original_pose"]
        editor.place(ctx, (body["x"], body["y"] + 74), 1)
        data["original_course"] = editor.save_native(ctx, "original-empty-course-rules")
    common.stop(ctx)
    # Trace arm uses the native Record binding from the admitted session.
    settings = routes._fetch_settings(ctx, cap=10)
    data["settings_sha256"] = hashlib.sha256(settings).hexdigest()
    if json.loads(settings)["menu"].get("input_record") != RECORD:
        raise RuntimeError("Expected the admitted ZR + D-pad Down Record chord")


def jab(ctx):
    data = {}
    with take(ctx, "jab-record-review-clear", data, cap=390) as cue:
        original(ctx, data)
        data["jab_active"] = record(ctx, "attack-jab", cue)
        cue("New native Jab trace on its first active frame")
        if selected(data["original_course"]):
            ctx.press("y", 81)
            time.sleep(.32)
            ctx.press("y", 81)
            time.sleep(.32)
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
    with take(ctx, "thunder-record-review", data, cap=250) as cue:
        data["original_options"] = {"btt_projectiles": option(ctx, "btt_projectiles", "On")}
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
            data["original_options"][key] = option(ctx, key, value)
    return data


def require_same_cast(prior, floor, course, *, middle):
    if not common.same_pose(prior["before_cast"], floor):
        raise RuntimeError("Thunder controls require the same P1 floor position and facing")
    if middle and course["targets"] != prior["saved"]["layout"]["targets"]:
        raise RuntimeError("The middle casts require identical saved targets")


def clear_course(ctx, targets):
    """Remove each saved anchor under the native placement cursor."""
    common.place_editor(ctx)
    editor.placement(ctx, len(targets))
    for index in reversed(range(len(targets))):
        editor.steer(ctx, targets[index])
        ctx.press("b", 88)
        editor.placement(ctx, index)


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
            clear_course(ctx, previous["layout"]["targets"])
            goal = (floor["x"], floor["y"] + (74 if any_hit else 94))
            data["placed"] = editor.place(ctx, goal, 1)
        layout = data["saved"] = editor.save_native(ctx, name)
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
            data["result"] = common.observe(ctx,game="btt",phase="live",score=0,**{"target.count":1})
            limit = time.monotonic()+8
            while int(data["result"]["attempt.frames"]) < 66 and time.monotonic()<limit:
                data["result"] = common.observe(ctx,game="btt",phase="live",score=0,**{"target.count":1})
            if int(data["result"]["attempt.frames"]) < 66:
                raise RuntimeError("Wrong-hit read did not cover the complete cast")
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
        clear_course(ctx, prior["original_course"]["layout"]["targets"])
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
    return routes.parity_training(ctx, after_main=stock_main)
