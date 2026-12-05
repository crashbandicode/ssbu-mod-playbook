"""Terrain, path playback, and native Save/Load evidence for rows c/d/f."""
import json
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
import smoke_one_frame as one_frame


def ensure_floor(ctx):
    before = editor.player(ctx)
    if before["y"] > 8:
        ctx.stick(0, -1, 135)
    native = routes.wait_native(ctx, lambda s: (
        s.get("stage") == 0 and s.get("fighters", {}).get(0, {}).get("situation") == 0
        and abs(s.get("fighters", {}).get(0, {}).get("y", 999)) < 1
    ), cap=9, fresh=("scene", "fighters"))
    return {"before": before, "grounded": native["fighters"][0]}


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


def preview_sample(ctx, count, data, *, baseline=False):
    fields = {"wizard.step": "targets", "target.count": count}
    if not baseline:
        fields["attempt.frames"] = data["before_preview_clock"]["attempt.frames"]
    observed = common.observe(ctx, game="btt", phase="placing", score=0, **fields)
    if baseline and int(observed["attempt.frames"]) < 0:
        raise RuntimeError(f"Invalid native editor attempt clock: {observed}")
    return observed


def preview_start(ctx, binding, count, data):
    data["before_preview_clock"] = preview_sample(ctx, count, data, baseline=True)
    data["before_preview_modal"] = one_frame.modal(ctx, binding, 0)
    menu.action(ctx, "btt_paths", "btt_preview_course")
    data["paths_menu_still"] = common.still(ctx, "paths-preview-course-option")
    routes.play(ctx, "tap-a1")
    common.native_owner(ctx, "native")
    data["actual_preview_modal"] = one_frame.modal(ctx, binding, 1)
    data["preview_clock"] = preview_sample(ctx, count, data)


def preview_back(ctx, binding, count, data):
    routes.play(ctx, "tap-b1")
    data["after_single_back_modal"] = one_frame.modal(ctx, binding, 0)
    data["after_single_back_targets"] = preview_sample(ctx, count, data)
    data["after_single_back_still"] = common.still(ctx, "native-placement-after-one-preview-back")


def paths(ctx):
    from smoke_c_battlefield import aim
    data = {}
    with common.take(ctx, "slope-save-paths-preview-and-moving-break", data, cap=220) as cue:
        data["grounded"] = ensure_floor(ctx)["grounded"]
        common.empty_course(ctx)
        data["seek_slope"] = [trim_axis(ctx, i, value)
            for i, value in enumerate((-88., -16.989740371704102))]
        routes.play(ctx, "tap-a1")
        editor.placement(ctx, 1)
        data["slope_anchor"] = editor.cursor(ctx)
        inward = (.732835713, .680405627)
        reference = (-79.36258697509766, -8.989740371704102)
        cue("Trace along the inward normal to Battlefield’s left underside slope")
        with editor.hold_r(ctx):
            ctx.stick(*inward, 200)
            data["at_slope"] = editor.cursor(ctx)
            ctx.stick(*inward, 290)
            data["held_at_slope"] = editor.cursor(ctx)
            data["slope_still"] = common.still(ctx, "held-stroke-stops-on-slope")
            time.sleep(.4)
        data["after_release"] = editor.cursor(ctx)
        data["released_still"] = common.still(ctx, "slope-released-retained")
        from face_depth import certify
        data["signed_contact"] = {
            "first": certify("slope", data["at_slope"], reference=reference),
            "held": certify("slope", data["held_at_slope"], reference=data["at_slope"]),
            "released": certify("slope", data["after_release"], reference=data["held_at_slope"]),
        }
        if math.dist(data["after_release"], data["slope_anchor"]) < 4:
            raise RuntimeError("The signed contact did not retain a real authored prefix")
        data["around_solid"] = [aim(ctx, point) for point in
            ((-95., data["after_release"][1]), (-95., 13.), (-63., 13.))]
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
        data["released_slope_endpoint_tenths"] = [round(axis * 10) for axis in data["after_release"]]
        if data["saved_slope_endpoint"] != data["released_slope_endpoint_tenths"]:
            raise RuntimeError("The persisted prefix endpoint differs from the same released stroke "
                f"after quantization: held {data['held_at_slope']}; route {traced[0]}")
        if data["saved_slope_endpoint"] != [-794,-90]:
            raise RuntimeError(f"The native Save changed the expected slope endpoint: {traced[0]}")
        data["saved_signed_contact"] = certify("slope", [n / 10 for n in data["saved_slope_endpoint"]],
                                               reference=reference, contact=False)
        if traced[1]["speed"] != 512 or not traced[1]["back_and_forth"]:
            raise RuntimeError(f"The second route speed or direction differs: {traced[1]}")
        # Leave the cursor on a moving slot so the Paths menu preview has
        # one genuine selected route and the other is unselected.
        editor.steer(ctx, near)
        binding = data["modal_binding"] = one_frame.modal_binding(ctx)
        watcher = course_io.events(ctx)
        preview_start(ctx, binding, 2, data)
        data["preview_event"] = event(ctx, watcher, "path_preview")
        data["preview_frames"] = [common.still(ctx, "native-preview-a")]
        time.sleep(.7)
        data["preview_frames"].append(common.still(ctx, "native-preview-b"))
        time.sleep(.65)
        data["preview_frames"].append(common.still(ctx, "native-preview-c"))
        preview_back(ctx, binding, 2, data)
        data["ready"] = common.fresh_ready(ctx, 2)
        data["still_ready"] = common.still(ctx, "one-near-moving-one-slope-ready")
        cue("Grounded Pikachu Thunder breaks the near moving red while the slope red remains")
        watcher = course_io.events(ctx)
        common.attack_thunder(ctx)
        data["score"] = common.observe(ctx, game="btt", phase="live", score=1, **{"target.count": 2})
        data["break_event"] = event(ctx, watcher, "path_break", r" rule=any")
        data["broken_still"] = common.still(ctx, "native-moving-target-break")
        data["observed_path_events_file"] = "events.log"
        common.stop(ctx)
    return data


def ordered_course_index(target, docs, *, stage=0):
    candidates = [{"used": doc["used"], "name": doc["name"], "path": path}
                  for path,doc in docs.items() if doc["stage"] == stage]
    by_use = sorted(candidates, key=lambda row: (-row["used"], row["path"]))
    ordered = by_use[:5] + sorted(by_use[5:], key=lambda row: (row["name"], row["path"]))
    return next(i for i,row in enumerate(ordered) if row["path"] == target), ordered


def load_saved_course(ctx, saved, data, cue):
    target = saved["path"]
    owned = course_io.ledger(ctx).get(target)
    if owned is None:
        raise RuntimeError("Expected a run-owned native course")
    raw = course_io.file_bytes(ctx, target)
    current = json.loads(raw)
    if course_io.digest(raw) != owned:
        raise RuntimeError("Run-owned course differs from its last accepted checksum")
    original = saved["layout"]
    if (current["used"] < original["used"]
            or current != {**original, "used": current["used"]}
            or (current["used"] == original["used"] and owned != saved["sha256"])):
        raise RuntimeError("Native course changed beyond an accepted Load recency update")
    data["course_before_load"] = {"layout": current, "sha256": owned}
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
    data["loaded"] = course_io.accept_used(ctx, target, current)
    for _ in range(3):
        if common.menu_state(ctx).get("editor") != "Layouts":
            break
        routes.play(ctx, "tap-b1")
    routes.tr_close(ctx)


def author_load_retry_course(ctx):
    """Create the two movers and genuine release events needed by isolated F."""
    data = {}
    with common.take(ctx, "native-load-retry-course-setup", data, cap=125) as cue:
        body = data["grounded"] = ensure_floor(ctx)["grounded"]
        common.empty_course(ctx)
        anchors = [(body["x"] + 9.8 * body["lr"], body["y"] + 7), (0, 57.)]
        data["drawn"] = []
        for count, anchor in enumerate(anchors, 1):
            placed = editor.place(ctx, anchor, count)
            cue(f"Draw real moving target {count} for Load and Retry")
            with editor.hold_r(ctx):
                ctx.stick(.35 * body["lr"], 0, 34 if count == 1 else 110)
            data["drawn"].append({"placed": placed, "tip": editor.cursor(ctx)})
        data["saved"] = editor.save_native(ctx, "native-load-retry-moving-course")
        doc = data["saved"]["layout"]
        if (doc["stage"] != 0 or doc["schema_version"] != 4
                or [path["slot"] for path in doc["paths"]] != [0, 1]):
            raise RuntimeError(f"Expected both live-authored moving targets: {doc}")
        editor.steer(ctx, data["drawn"][0]["placed"]["cursor"]["xy"])
        binding = one_frame.modal_binding(ctx)
        watcher = course_io.events(ctx)
        preview_start(ctx, binding, 2, data)
        data["preview_event"] = event(ctx, watcher, "path_preview")
        preview_back(ctx, binding, 2, data)
        data["ready"] = common.fresh_ready(ctx, 2)
        cue("Pikachu Thunder breaks the close mover before the Load trial")
        watcher = course_io.events(ctx)
        common.attack_thunder(ctx)
        data["score"] = common.observe(ctx, game="btt", phase="live", score=1, **{"target.count": 2})
        data["break_event"] = event(ctx, watcher, "path_break", r" rule=any")
        common.stop(ctx)
    return data


def load_retry(ctx, *, isolated=False):
    data = {}
    prior = (author_load_retry_course(ctx) if isolated else
             common.read_prior(ctx, "d-paths", "slope-save-paths-preview-and-moving-break-witness"))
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
        common.attack_jab(ctx)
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


def verified_bands(layout, drawn):
    actual = {path["slot"]: path for path in layout.get("paths", [])}
    if set(actual) != {0, 1}:
        raise RuntimeError(f"Expected two genuinely authored long routes in native file: {actual}")
    bands = []
    for index, authored in enumerate(drawn):
        anchor = authored["anchor"]
        if one_frame.represented_anchors([layout["targets"][index]]) != one_frame.represented_anchors([anchor]):
            raise RuntimeError("Actual Save anchors do not match the two physical As")
        vertices = [anchor] + [[x / 10, y / 10] for x, y in actual[index]["via"]]
        span = abs(vertices[-1][0] - anchor[0])
        if span < 50 or abs(vertices[-1][1] - anchor[1]) > 2:
            raise RuntimeError(f"Native route is not long and visibly separate: {vertices}")
        bands.append({"slot": index, "span_world_x": span, "vertices": vertices})
    if min(p[1] for p in bands[0]["vertices"]) - max(p[1] for p in bands[1]["vertices"]) < 20:
        raise RuntimeError(f"The two authored paths overlap visually in world height: {bands}")
    return bands


def opaque_dots(ctx):
    from smoke_c_battlefield import aim
    data = {"drawn": [], "native_path_preview_visual_gate": [
        "Read literal Preview course · B back, both authored routes and two moving discs.",
        "Read the selected lower route's distinct gold squares and the upper route's smaller white squares.",
        "Compare clean dot interiors over the stage background; neither route may be obscured by its disc.",
    ]}
    common.stop(ctx)
    binding = data["modal_binding"] = one_frame.modal_binding(ctx)
    with common.take(ctx, "two-long-routes-paths-preview", data, cap=155) as cue:
        common.empty_course(ctx)
        for index, (x, y, direction) in enumerate(((-67., 65., 1), (69., 40., -1)), 1):
            start = editor.place(ctx, (x, y), index)
            anchor = start["cursor"]["xy"]
            cue(f"Hold R and draw T{index}'s route through clear air")
            with editor.hold_r(ctx) as renew:
                trace = aim(ctx, (anchor[0] + 60 * direction, anchor[1]), renew=renew)
            data["drawn"].append({"slot": index - 1, "placed": start, "anchor": anchor,
                                  "stroke": trace, "tip": editor.cursor(ctx)})
        data["saved"] = saved = editor.save_native(ctx, "two-visibly-separated-native-routes")
        data["visible_bands"] = verified_bands(saved["layout"], data["drawn"])
        data["selected_cursor"] = editor.steer(ctx, data["drawn"][1]["anchor"])
        cue("Use Paths Preview while T2 is selected; both long routes stay in the native frame")
        preview_start(ctx, binding, 2, data)
        data["preview_stills"] = []
        for i in range(5):
            time.sleep(.44)
            data["preview_stills"].append(common.still(ctx, f"long-routes-native-preview-{i + 1}"))
        data["preview_clock_after_hold"] = preview_sample(ctx, 2, data)
        preview_back(ctx, binding, 2, data)
        common.stop(ctx)
    return data
