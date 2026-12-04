"""Exact release One Frame ordering proof using only stock inputs, bridge and course files."""
from pathlib import Path
import math
import re
import struct
import sys
import time

import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import editor_hooks as editor
import menu_steps as menu
import smoke_common as common
import smoke_terrain as terrain

SPEED_CHORD = [int(i in (5, 8)) for i in range(16)]


def speed(ctx, direction, label, data):
    held = []
    try:
        for button in ("r", "up"):
            ctx.call("input.button", {"button": button, "state": "press",
                                    "duration_ms": 9000, "lease_ms": 9000})
            held.append(button)
        time.sleep(.240)
        data["popup_before"] = common.still(ctx, label + "-opening-value")
        for _ in range(4):
            ctx.press(direction, 108)
        data["popup_after"] = common.still(ctx, label + "-selected-value")
        time.sleep(.35)
    finally:
        for button in reversed(held):
            ctx.call("input.button", {"button": button, "state": "release",
                                    "duration_ms": 1, "lease_ms": 150})
    time.sleep(.30)


def step(ctx):
    ctx.press("zl", 78)


def represented_anchors(points):
    # Provider text and JSON both round-trip the native f32. Slope path
    # waypoints elsewhere in the packet are stored in separate tenth units.
    return [[struct.unpack("<f",struct.pack("<f",axis))[0] for axis in point] for point in points]


def require_back_preserved(before, after, previous, current):
    if (int(before) != 2 or int(after) != 2 or len(previous) != 2
            or represented_anchors(previous) != represented_anchors(current)):
        raise RuntimeError(f"One Frame Preview Back changed the placed targets: "
                           f"{before} {previous} -> {after} {current}")


def proof(ctx):
    data = {}
    common.stop(ctx)
    routes.tr_settings(ctx, values={"game_speed": SPEED_CHORD})
    stored = routes._current_settings(ctx, 8)["menu"]["game_speed"]
    if stored != SPEED_CHORD:
        raise RuntimeError(f"R + Up speed binding differs: {stored}")
    routes.tr_close(ctx)
    exact_event = re.compile(r"^\d+ hw=1 path=btt\.path_preview build=" +
                             re.escape(ctx.runner.plan["target"]["plugin"]["commit"][:8]) + "$")

    def preview_events():
        return [line for line in course_io.events(ctx) if exact_event.fullmatch(line)]

    with common.take(ctx, "one-frame-ordered-save-and-preview", data, cap=200) as cue:
        data["using_native_speed_binding"] = stored
        p1 = data["native_ground"] = terrain.ensure_floor(ctx)["grounded"]
        common.empty_course(ctx)
        x, y, face = p1["x"], p1["y"], p1["lr"]
        cue("Certify T1 and author its clear route at normal speed")
        data["t1"] = editor.place(ctx, (x + 8.0 * face, y + 9.0), 1)
        anchor = data["t1"]["cursor"]["xy"]
        with editor.hold_r(ctx):
            ctx.stick(face, 0, 100)
        data["t1_route_tip"] = editor.cursor(ctx)
        if math.dist(data["t1_route_tip"], anchor) < 3:
            raise RuntimeError("The starting moving T1 route was not actually drawn")
        data["t2_cursor_before_speed"] = editor.steer(ctx, (x + 33. * face, y + 15.0))

        cue("Select 1 Frame in the native Training speed popup")
        data["one_frame_popup"] = {}
        speed(ctx, "left", "native-one-frame", data["one_frame_popup"])
        data["t2_cursor"] = editor.cursor(ctx)
        if math.dist(data["t2_cursor"], anchor) < 15:
            raise RuntimeError("Queued T2 cursor is not independently separated from committed T1")
        data["one_target_before_a"] = editor.placement(ctx, 1)["values"]
        target = course_io.prepare_save(ctx)
        prior_preview = data["previous_preview_events"] = preview_events()

        cue("A queues legal T2 without stepping Training")
        routes.play(ctx, "tap-a1")
        data["a_is_still_pending"] = editor.placement(ctx, 1)["values"]
        data["target_step_prompt"] = common.still(ctx, "pending-t2-step-to-place-target")
        cue("Issue exactly one native layout Save while T2 still waits")
        routes.play(ctx, "tr-save")
        data["save_is_still_pending"] = editor.placement(ctx, 1)["values"]
        data["save_step_prompt"] = common.still(ctx, "pending-t2-step-to-check-and-save")
        if course_io.file_bytes(ctx,target,missing_ok=True) is not None:
            raise RuntimeError("A layout was written before pending T2 certification")

        menu.action(ctx, "btt_paths", "btt_preview_course")
        data["paths_preview_menu"] = common.still(ctx, "pending-save-paths-preview-course")
        cue("Select Preview course before any step or placement certification")
        routes.play(ctx, "tap-a1")
        data["native_owner_after_preview_request"] = common.native_owner(ctx, "native")
        data["pending_at_preview_request"] = editor.placement(ctx, 1)["values"]
        data["pending_before_step"] = common.still(ctx, "preview-requested-before-step")
        if (course_io.file_bytes(ctx,target,missing_ok=True) is not None or preview_events() != prior_preview):
            raise RuntimeError("Save or Preview took effect before the unstepped T2 was certified")

        cue("Press native Pro Controller ZL to certify T2 and release the chord-time Save")
        step(ctx)
        data["two_after_step"] = editor.placement(ctx, 2)["values"]
        saved = data["saved"] = course_io.collected(ctx,target,"one-frame-chord-time-saved")
        after_events = preview_events()
        # The preview event is emitted once per boot. Row D has normally
        # consumed it. The marked successive pictures score this Preview.
        if prior_preview:
            if after_events != prior_preview:
                raise RuntimeError("Once-per-boot Preview history changed unexpectedly")
        elif len(after_events) != 1:
            raise RuntimeError("Missing first Preview release event after native step")
        data["preview_event_history"] = after_events
        expected = represented_anchors([anchor,data["t2_cursor"]])
        data["expected_chord_time_targets_f32"] = expected
        if represented_anchors(saved["layout"]["targets"]) != expected or saved["layout"]["stage"] != 0:
            raise RuntimeError(f"Native chord-time Save changed T1/T2 or their coordinates: {saved}")
        if [path["slot"] for path in saved["layout"].get("paths", [])] != [0]:
            raise RuntimeError(f"The deferred Save did not retain exactly T1's authored path: {saved}")
        cue("Frame-stepped Preview renders T1 moving and the certified T2 present")
        data["preview_first"] = common.still(ctx, "two-target-preview-after-certification")
        time.sleep(.8)
        data["preview_next"] = common.still(ctx, "two-target-preview-followup")

        data["before_preview_back"] = editor.placement(ctx)["values"]
        routes.play(ctx, "tap-b1")
        data["after_preview_back"] = editor.placement(ctx)["values"]
        data["preview_back_still"] = common.still(ctx,"immediate-post-preview-back")
        cue("Return to x1 and read both post-Back editor anchors through a second native Save")
        data["normal_speed_popup"] = {}
        speed(ctx, "right", "native-return-normal-speed", data["normal_speed_popup"])
        after_save = data["after_preview_back_save"] = editor.save_native(ctx,"post-preview-back")
        require_back_preserved(data["before_preview_back"]["target.count"],
                               data["after_preview_back"]["target.count"],
                               saved["layout"]["targets"],after_save["layout"]["targets"])
        common.stop(ctx)
        terrain.load_saved_course(ctx, saved, data, cue)
        if common.observe(ctx).get("phase") == "placing":
            data["reload_ready"] = common.fresh_ready(ctx, 2)
        elif common.observe(ctx).get("phase") == "ready":
            data["reload_ready"] = common.ready_zero(ctx, 2)
        else:
            common.choose(ctx, "start.2")
            routes.tr_close(ctx)
            data["reload_ready"] = common.ready_zero(ctx, 2)
        data["reload_both"] = common.still(ctx, "reloaded-chord-time-layout-t1-t2")
    return data
