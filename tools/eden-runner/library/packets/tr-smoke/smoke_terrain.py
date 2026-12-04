"""Terrain, path playback, and native Save/Load evidence for rows c/d/f."""
import math
from pathlib import Path
import re
import sys
import time

import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import editor_hooks as editor
import menu_steps as menu
import smoke_common as common


def ensure_floor(ctx):
    before = editor.player(ctx)
    if before["y"] > 8:
        ctx.stick(0, -1, 135)
    native = routes.wait_native(ctx, lambda s: (
        s.get("stage") == 0 and s.get("fighters", {}).get(0, {}).get("situation") == 0
        and abs(s.get("fighters", {}).get(0, {}).get("y", 999)) < 1
    ), cap=9, fresh=("scene", "fighters"))
    return {"before": before, "grounded": native["fighters"][0]}


def offstage_cursor(ctx):
    data = {}

    def on_platform(native):
        p1 = native.get("fighters", {}).get(0, {})
        return (native.get("stage") == 0 and p1.get("status") == 0 and p1.get("situation") == 0
                and -54 <= p1.get("x", 999) <= -27 and abs(p1.get("y", 999) - 24.129) <= .20)

    with common.take(ctx, "terrain-cursor-and-placement", data, cap=165) as cue:
        fresh = ("scene", "fighters")
        current = routes.native_state(ctx, fresh=fresh, cap=8)
        data["platform_setup"] = current["fighters"][0]
        if not on_platform(current):
            at_spawn = current["fighters"][0]
            if (abs(at_spawn["x"] + 40) > 1 or abs(at_spawn["y"] - .0103) > .20
                    or at_spawn["status"] != 0 or at_spawn["situation"] != 0):
                raise RuntimeError(f"Before platform jump, expected native Battlefield spawn: {at_spawn}")
            cue("Jump from native Battlefield spawn to the left platform")
            ctx.play("jump-onto-left-platform")
            current = routes.wait_native(ctx, on_platform, cap=12, fresh=fresh)
        p1 = data["platform_p1"] = current["fighters"][0]
        common.empty_course(ctx)
        cue("The placement cursor can move beneath Pikachu's left platform")
        data["below_platform"] = editor.steer(ctx, (p1["x"], 12.0))
        data["below_platform_still"] = common.still(ctx, "cursor-below-left-platform")
        cue("Continue the same native cursor below the stage")
        data["below_stage"] = editor.steer(ctx, (-94.0, -18.0))
        data["below_stage_still"] = common.still(ctx, "cursor-below-stage")
        cue("Move below the Fixed camera view, capture the native edge marker and place the target")
        data["edge"] = editor.steer(ctx, (-94.0, -62.129726))
        data["edge_before"] = common.still(ctx, "actual-bottom-edge-cursor")
        routes.play(ctx, "tap-a1")
        data["placed"] = editor.placement(ctx, 1)["values"]
        data["edge_after"] = common.still(ctx, "offscreen-target-placed")
        data["inside"] = editor.steer(ctx, (0.0, -5.0))
        cue("A inside the solid Battlefield body refuses placement")
        routes.play(ctx, "tap-a1")
        data["inside_still"] = common.still(ctx, "inside-stage-target-not-placed")
        data["inside_rejected"] = editor.placement(ctx, 1)["values"]
        data["inside_second_still"] = common.still(ctx, "inside-stage-refusal-linger")
        data["required_native_refusal"] = "Inside stage · target not placed"
        # The release's brief placement banner is retained directly in the native
        # recording/still. Save independently verifies the count and offscreen XY.
        data["save"] = editor.save_native(ctx, "offscreen-one-target")
        saved = data["save"]["layout"]
        if saved["stage"] != 0 or len(saved["targets"]) != 1 or saved.get("paths"):
            raise RuntimeError(f"Unexpected native below-view layout: {saved}")
        [actual] = saved["targets"]
        if actual != [round(axis * 10) / 10 for axis in data["edge"]["xy"]] or actual[1] > -61:
            raise RuntimeError(f"Offscreen cursor and actual saved anchor differ: {actual}")
        common.stop(ctx)
        data["floor"] = ensure_floor(ctx)
    return data


def trim_axis(ctx, axis, wanted):
    """Same measured physical one-unit D-pad approach as the terrain flight."""
    inputs = []
    for _ in range(16):
        xy = editor.cursor(ctx)
        delta = wanted - xy[axis]
        if abs(delta) <= .04:
            return {"xy": xy, "inputs": inputs}
        if abs(delta) <= 5:
            segment = editor.STEP_NAMES[axis, delta > 0]
            routes.play(ctx, segment, among=("main-menu-left", "main-menu-right",
                                           "main-menu-down", "main-menu-up"))
            inputs.append({"from": xy, "segment": segment})
        else:
            stick = [0, 0]
            stick[axis] = 1 if delta > 0 else -1
            lease = min(180, max(18, int((abs(delta) - 3) / .12)))
            ctx.stick(*stick, lease)
            inputs.append({"from": xy, "stick": stick, "lease_ms": lease})
    raise RuntimeError(f"Cannot put actual cursor axis {axis} at {wanted}: {inputs}")


def event(ctx, cursor, action, extra=""):
    tag = re.escape(ctx.runner.plan["target"]["plugin"]["commit"][:8])
    pattern = re.compile(r"^\d+ hw=1 path=btt\." + action + " build=" + tag + extra + "$")
    return course_io.new_event(ctx, cursor, pattern)


def paths(ctx):
    data = {}
    with common.take(ctx, "slope-save-paths-preview-and-moving-break", data, cap=220) as cue:
        data["grounded"] = ensure_floor(ctx)["grounded"]
        common.empty_course(ctx)
        data["seek_slope"] = [trim_axis(ctx, i, value)
            for i, value in enumerate((-84., -8.989740371704102))]
        routes.play(ctx, "tap-a1")
        editor.placement(ctx, 1)
        data["slope_anchor"] = editor.cursor(ctx)
        cue("Hold R and push a horizontal trace directly into Battlefield's left underside slope")
        with editor.hold_r(ctx):
            ctx.stick(1, 0, 200)
            data["at_slope"] = editor.cursor(ctx)
            ctx.stick(1, 0, 290)
            data["held_at_slope"] = editor.cursor(ctx)
            data["slope_still"] = common.still(ctx, "held-stroke-stops-on-slope")
            time.sleep(.4)
        data["after_release"] = editor.cursor(ctx)
        data["released_still"] = common.still(ctx, "slope-released-retained")
        if (math.dist(data["at_slope"], data["held_at_slope"]) > .12 or
                data["held_at_slope"][0] - data["slope_anchor"][0] < 2):
            raise RuntimeError(f"True clipped-slope repeat was absent: {data}")
        p1 = data["grounded"]
        anchor = (p1["x"] + 9.8 * p1["lr"], p1["y"] + 7)
        data["place_near"] = editor.place(ctx, anchor, 2)
        near = data["place_near"]["cursor"]["xy"]
        cue("Draw the second route near Pikachu")
        with editor.hold_r(ctx):
            ctx.stick(.35 * p1["lr"], 0, 34)
        data["near_tip"] = editor.cursor(ctx)
        editor.steer(ctx, near)
        ctx.press("zr", 66)
        routes.play(ctx, "main-menu-left")
        routes.play(ctx, "tap-b1")
        data["saved"] = editor.save_native(ctx, "native-slope-and-near-routes")
        course = data["saved"]["layout"]
        traced = {path["slot"]: path for path in course.get("paths", [])}
        if course["schema_version"] != 4 or course["stage"] != 0 or set(traced) != {0, 1}:
            raise RuntimeError(f"Expected two real native saved moving routes: {course}")
        data["saved_slope_endpoint"] = traced[0]["via"][-1]
        data["held_slope_endpoint_tenths"] = [round(axis * 10) for axis in data["held_at_slope"]]
        if data["saved_slope_endpoint"] != data["held_slope_endpoint_tenths"]:
            raise RuntimeError("The persisted prefix endpoint differs from the same released stroke "
                f"after quantization: held {data['held_at_slope']}; route {traced[0]}")
        if (data["saved_slope_endpoint"] != [-794, -90] or
                abs(data["slope_anchor"][1] - -8.989740371704102) > .04):
            raise RuntimeError(f"The native stroke differed from the known clipped slope case: {data}")
        if traced[1]["speed"] != 512 or not traced[1]["back_and_forth"]:
            raise RuntimeError(f"The second route speed or direction differs: {traced[1]}")
        # Leave the cursor on a moving slot so the Paths menu preview has
        # one genuine selected route and the other is unselected.
        editor.steer(ctx, near)
        menu.action(ctx, "btt_paths", "btt_preview_course")
        data["preview_menu"] = common.still(ctx, "paths-preview-course-menu")
        cue("Select Preview course from Paths; hold long enough to see both routes and both solid dot colors")
        watcher = course_io.events(ctx)
        routes.play(ctx, "tap-a1")
        data["preview_event"] = event(ctx, watcher, "path_preview")
        data["preview_frames"] = [common.still(ctx, "native-preview-a")]
        time.sleep(.7)
        data["preview_frames"].append(common.still(ctx, "native-preview-b"))
        time.sleep(.65)
        data["preview_frames"].append(common.still(ctx, "native-preview-c"))
        routes.play(ctx, "tap-b1")
        editor.placement(ctx, 2)
        data["ready"] = common.fresh_ready(ctx, 2)
        data["still_ready"] = common.still(ctx, "one-near-moving-one-slope-ready")
        cue("Grounded Pikachu Thunder breaks the near moving red while the slope red remains")
        watcher = course_io.events(ctx)
        ctx.play("attack-thunder")
        data["score"] = common.observe(ctx, game="btt", phase="live", score=1, **{"target.count": 2})
        data["break_event"] = event(ctx, watcher, "path_break", r" rule=any")
        data["broken_still"] = common.still(ctx, "native-moving-target-break")
        data["observed_path_events_file"] = "events.log"
        common.stop(ctx)
    return data


def ordered_course_index(target, docs):
    candidates = [{"used": doc["used"], "name": doc["name"], "path": path}
                  for path,doc in docs.items() if doc["stage"] == 0]
    by_use = sorted(candidates, key=lambda row: (-row["used"], row["path"]))
    ordered = by_use[:5] + sorted(by_use[5:], key=lambda row: (row["name"], row["path"]))
    return next(i for i,row in enumerate(ordered) if row["path"] == target), ordered


def load_saved_course(ctx, saved, data, cue):
    target = saved["path"]
    if target not in course_io.ledger(ctx) or course_io.digest(course_io.file_bytes(ctx,target)) != saved["sha256"]:
        raise RuntimeError("Expected a run-owned native course with its original checksum")
    index, candidates = ordered_course_index(target, course_io.inventory(ctx))
    data["layouts_before"] = candidates
    data["expected_native_layout_name"] = saved["layout"]["name"]
    common.choose(ctx, "btt_layouts")
    data["layout_list"] = common.menu_state(ctx, open=1, editor="Layouts")
    # Layouts is a native auxiliary panel, so tr.menu reports its owner
    # but does not publish its file cursor. The selected name is visible,
    # and the post-Load stamp identifies the exact file that was chosen.
    for _ in range(index):
        routes.play(ctx, "main-menu-down")
        common.menu_state(ctx, open=1, editor="Layouts")
    data["named_layout_still"] = common.still(ctx, "native-selected-saved-moving-course")
    routes.play(ctx, "tap-a1")
    data["load_action_still"] = common.still(ctx, "native-load-action")
    cue("Load the same two-path native saved file")
    routes.play(ctx, "tap-a1")
    data["loaded"] = course_io.accept_used(ctx, target, saved["layout"])
    for _ in range(3):
        if common.menu_state(ctx).get("editor") != "Layouts":
            break
        routes.play(ctx, "tap-b1")
    routes.tr_close(ctx)


def load_retry(ctx):
    data = {}
    prior = common.read_prior(ctx, "d-paths", "slope-save-paths-preview-and-moving-break-witness")
    saved = data["prior_save"] = prior["saved"]
    with common.take(ctx, "native-save-load-retry-and-release-event-ids", data, cap=130) as cue:
        if common.observe(ctx).get("phase") == "placing":
            common.fresh_ready(ctx, 2)
        common.stop(ctx)
        load_saved_course(ctx, saved, data, cue)
        phase = common.observe(ctx)
        if phase.get("phase") == "placing":
            data["first_ready"] = common.fresh_ready(ctx, 2)
        elif phase.get("phase") == "ready":
            data["first_ready"] = common.ready_zero(ctx, 2)
        else:
            common.choose(ctx, "start.2")
            routes.tr_close(ctx)
            data["first_ready"] = common.ready_zero(ctx, 2)
        ctx.play("attack-jab")
        data["active"] = common.playing(ctx, 2)
        cue("Retry returns the loaded course's numbered movers to the initial Ready/0")
        data["retried"] = common.retry(ctx, 2)
        data["retry_still"] = common.still(ctx, "loaded-course-ready-zero-after-retry")
        events = course_io.events(ctx)
        keys = ("preview_event", "break_event")
        data["exact_release_events"] = {key: prior[key] for key in keys if prior[key] in events}
        if set(data["exact_release_events"]) != set(keys):
            raise RuntimeError("Both build-stamped release event IDs are required in the actual guest log")
    return data


def opaque_dots(ctx):
    data = {}
    common.stop(ctx)
    with common.take(ctx, "two-long-routes-paths-preview", data, cap=95) as cue:
        ensure_floor(ctx)
        common.empty_course(ctx)
        routes_data = data["drawn"] = []
        for index, (x, y, direction) in enumerate(((-66, 60, 1), (64, 33, -1)), 1):
            data["placement"] = editor.place(ctx, (x, y), index)
            start = editor.cursor(ctx)
            cue(f"Hold R to draw T{index} across clear air")
            with editor.hold_r(ctx):
                ctx.stick(direction, 0, 370)
            tip = editor.cursor(ctx)
            routes_data.append({"anchor": start, "tip": tip, "span": math.dist(start, tip)})
            if routes_data[-1]["span"] < 24.:
                raise RuntimeError(f"Native T{index} did not draw a clearly spaced stroke: {routes_data[-1]}")
        data["native_course"] = editor.save_native(ctx, "two-long-routes")
        if {p["slot"] for p in data["native_course"]["layout"].get("paths", [])} != {0, 1}:
            raise RuntimeError("Native Save lacks either long path")
        editor.steer(ctx, routes_data[1]["anchor"])
        menu.action(ctx,"btt_paths","btt_preview_course")
        data["preview_menu"] = common.still(ctx,"paths-preview-course")
        cue("Preview both long stored paths; read the selected and unselected markers in motion")
        routes.play(ctx,"tap-a1")
        data["preview_frames"] = []
        for i in range(4):
            time.sleep(.52)
            data["preview_frames"].append(common.still(ctx,f"long-paths-preview-{i}"))
        routes.play(ctx, "tap-b1")
        editor.placement(ctx, 2)
        common.stop(ctx)
    return data
