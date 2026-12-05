"""Exact release One Frame ordering proof using only stock inputs, bridge and course files."""
from pathlib import Path
import json
import math
import struct
import sys
import time

import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import item_ram
import editor_hooks as editor
import menu_steps as menu
import smoke_common as common
import smoke_terrain as terrain

SPEED_CHORD = [int(i in (5, 8)) for i in range(16)]


def speed(ctx, direction, label, data, *, steps=4):
    held = []
    try:
        for button in ("r", "up"):
            ctx.call("input.button", {"button": button, "state": "press",
                                    "duration_ms": 9000, "lease_ms": 9000})
            held.append(button)
        time.sleep(.240)
        data["popup_before"] = common.still(ctx, label + "-opening-value")
        for _ in range(steps):
            ctx.press(direction, 108)
        data["popup_after"] = common.still(ctx, label + "-selected-value")
        time.sleep(.35)
    finally:
        for button in reversed(held):
            ctx.call("input.button", {"button": button, "state": "release",
                                    "duration_ms": 1, "lease_ms": 150})
    time.sleep(.30)


def restore_speed(ctx, anchors, label, data):
    """Use the speed chord only when the placement pen does not own it."""
    from smoke_c_battlefield import aim

    cursor = data["cursor_before"] = editor.cursor(ctx)
    def clear(xy):
        return all(math.dist(anchor, xy) > 5 for anchor in anchors)

    if not clear(cursor):
        goal = next(xy for xy in ((0, 65), (-32, 65), (32, 65)) if clear(xy))
        data["moved_from_targets"] = aim(ctx, goal)
        if not clear(data["moved_from_targets"]["xy"]):
            raise RuntimeError("Cannot restore x1 while the cursor is over a target")
    speed(ctx, "right", label, data)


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


def modal_binding(ctx):
    if routes.on_switch(ctx) or not ctx.runner.plan.get("eden_diagnostics"):
        return {"observation": "marked native HUD"}
    return item_ram.plugin_symbol(ctx, "path_modal_offset")


def modal(ctx, binding, expected):
    if binding.get("observation") == "marked native HUD":
        return {"native_owner": common.native_owner(ctx, "native"),
                "visual_to_verify": "Preview course · B back" if expected else "ordinary Placement"}
    until = time.monotonic() + 5
    reads = []
    while time.monotonic() < until:
        ctx.check_stop()
        addr = binding["address"]
        sample = item_ram.reads(ctx, (f"peek {addr:#x} 1",))[addr]
        value, = item_ram.raw(sample)
        reads.append(sample | {"value": value})
        if value not in (0, 1):
            raise RuntimeError(f"Exact PATH_MODAL byte is not a Boolean: {reads}")
        if value == expected:
            return reads
    raise RuntimeError(f"Native path modal did not settle at {expected}: {reads}")


def saved_content(layout, *, copy=False):
    ignored = {"used", "name"} if copy else {"used"}
    return {key: value for key, value in layout.items() if key not in ignored}


def require_chord_layout(layout, expected, tip):
    actual = represented_anchors(layout["targets"])
    if actual != expected or layout["stage"] != 0 or layout["schema_version"] != 4:
        raise RuntimeError(f"Chord-time Save changed either exact f32 native anchor: {actual} != {expected}")
    paths = layout.get("paths", [])
    if [path["slot"] for path in paths] != [0] or paths[0]["via"][-1] != tip:
        raise RuntimeError(f"Chord-time Save changed the native T1 path or assigned a path to T2: {paths}")


def require_same_copy(actual, saved):
    if saved_content(actual, copy=True) != saved_content(saved, copy=True):
        raise RuntimeError(f"Live Save readback differs from the independent chord-time layout: {actual}")


def settled_placing(ctx, count):
    return common.observe(ctx, game="btt", phase="placing", score=0,
                          **{"wizard.step": "targets", "attempt.frames": 0, "target.count": count})


def enter_ready(ctx, count):
    phase = common.observe(ctx)["phase"]
    if phase == "placing":
        return common.fresh_ready(ctx, count)
    if phase != "ready":
        common.choose(ctx, "start.2")
        routes.tr_close(ctx)
    return common.ready_zero(ctx, count)


def proof(ctx):
    from smoke_c_battlefield import aim
    data = {}
    common.stop(ctx)
    wanted = {"game_speed": SPEED_CHORD}
    common.configure_settings(ctx, values=wanted)
    if routes._current_settings(ctx, 8)["menu"]["game_speed"] != SPEED_CHORD:
        raise RuntimeError("Native R + Up speed chord differs")
    routes.tr_close(ctx)
    data["modal_binding"] = binding = modal_binding(ctx)
    data["native_settings"] = wanted
    with common.take(ctx, "one-frame-ordered-save-preview-and-reload", data, cap=225) as cue:
        p1 = data["grounded"] = terrain.ensure_floor(ctx)["grounded"]
        common.empty_course(ctx)
        x, y, face = p1["x"], p1["y"], p1["lr"]
        cue("Place T1 and trace an authored route at normal speed")
        data["t1"] = editor.place(ctx, (x + 8 * face, y + 9), 1)
        anchor = data["t1"]["cursor"]["xy"]
        with editor.hold_r(ctx) as renew:
            aim(ctx, (anchor[0] + 18 * face, anchor[1]), renew=renew)
        tip = data["t1_tip"] = editor.cursor(ctx)
        if math.dist(tip, anchor) < 12:
            raise RuntimeError(f"Observed T1 moving path is too short to inspect: {anchor}, {tip}")
        data["t2_aim_before_freeze"] = editor.steer(ctx, (x + 38 * face, y + 15))
        cue("Select native 1 Frame, then record the legal T2 crosshair")
        data["one_frame_popup"] = {}
        speed(ctx, "left", "native-one-frame", data["one_frame_popup"])
        t2 = data["t2_cursor"] = editor.cursor(ctx)
        if math.dist(t2, anchor) < 20:
            raise RuntimeError(f"Actual T2 is not distinct from T1: {anchor}, {t2}")
        data["chord_time_targets_f32"] = expected = represented_anchors([anchor, t2])
        data["before_a"] = settled_placing(ctx, 1)
        data["modal_before_a"] = modal(ctx, binding, 0)
        target = course_io.prepare_save(ctx)
        data["expected_new_file"] = target

        cue("Queue a legal T2 with A, then issue one Save while Training stays frozen")
        routes.play(ctx, "tap-a1")
        data["a_pending"] = settled_placing(ctx, 1)
        data["pending_target_hud"] = common.still(ctx, "native-step-to-check-target")
        if represented_anchors([editor.cursor(ctx)])[0] != expected[1]:
            raise RuntimeError("Physical A moved the sampled crosshair before the chord-time Save")
        routes.play(ctx, "tr-save")
        data["save_pending"] = settled_placing(ctx, 1)
        data["pending_save_hud"] = common.still(ctx, "native-step-to-check-targets-and-save")
        if course_io.file_bytes(ctx, target, missing_ok=True) is not None:
            raise RuntimeError("Native Save ran before certification")

        cue("Request Paths → Preview course before the first ZL")
        menu.action(ctx, "btt_paths", "btt_preview_course")
        data["actual_paths_menu"] = common.still(ctx, "native-paths-preview-course-option")
        routes.play(ctx, "tap-a1")
        data["request_closed_native_menu"] = common.native_owner(ctx, "native")
        data["before_step"] = settled_placing(ctx, 1)
        data["modal_before_step"] = modal(ctx, binding, 0)
        data["before_step_hud"] = common.still(ctx, "requested-preview-and-save-still-frozen")
        if course_io.file_bytes(ctx, target, missing_ok=True) is not None:
            raise RuntimeError("Native Save appeared before the only ZL")

        cue("Tap ZL once and observe two targets, native Preview and the chord-time Save")
        ctx.press("zl", 78)
        data["after_zl"] = settled_placing(ctx, 2)
        data["modal_after_zl"] = modal(ctx, binding, 1)
        saved = data["original_saved"] = course_io.collected(ctx, target, "one-frame-chord-time-saved")
        require_chord_layout(saved["layout"], expected, [round(axis * 10) for axis in tip])
        data["preview_frame_a"] = common.still(ctx, "native-two-target-preview-a")
        time.sleep(.45)
        data["preview_frame_b"] = common.still(ctx, "native-two-target-preview-b")
        data["modal_before_back"] = modal(ctx, binding, 1)
        data["visual_to_verify"] = [
            "Frozen menu and HUD prove true 1 Frame and the deferred one-target state before ZL.",
            "Literal Preview course · B back and both red discs after ZL.",
            "One B exits Preview, leaving both placed anchors visible in native Placement.",
            "After restoring x1 and loading the original file, two correct anchors appear at Ready/0.",
        ]

        cue("Tap Back exactly once. Both live targets must remain in Placement.")
        routes.play(ctx, "tap-b1")
        data["modal_after_one_back"] = modal(ctx, binding, 0)
        data["observed_after_one_back"] = common.observe(ctx)
        data["after_one_back_hud"] = common.still(ctx, "one-back-actual-native-placement")
        data["after_one_back"] = settled_placing(ctx, 2)
        time.sleep(1.05)
        data["after_one_back_linger"] = settled_placing(ctx, 2)
        data["after_one_back_linger_hud"] = common.still(ctx, "one-back-placement-two-targets-after-second")

        cue("Return to x1 and prove both post-Back live anchors with an ordinary Save")
        data["normal_speed_popup"] = {}
        restore_speed(ctx, saved["layout"]["targets"], "native-return-x1", data["normal_speed_popup"])
        data["after_back_live_save"] = editor.save_native(ctx, "two-live-anchors-after-one-back")
        require_back_preserved(data["after_zl"]["target.count"], data["after_one_back_linger"]["target.count"],
                               saved["layout"]["targets"], data["after_back_live_save"]["layout"]["targets"])
        require_same_copy(data["after_back_live_save"]["layout"], saved["layout"])

        cue("Replace the draft with a visibly different single sentinel before the file reload")
        common.empty_course(ctx)
        sentinel = data["sentinel"] = editor.place(ctx, (16, 60), 1)
        if any(math.dist(sentinel["cursor"]["xy"], target) < 24 for target in expected):
            raise RuntimeError("Native reload control sentinel is not distinct from both saved anchors")
        data["sentinel_ready"] = common.fresh_ready(ctx, 1)
        data["sentinel_still"] = common.still(ctx, "different-one-target-before-file-load")
        common.stop(ctx)
        terrain.load_saved_course(ctx, saved, data, cue)
        data["after_load_ready"] = enter_ready(ctx, 2)
        data["after_load_ready_still"] = common.still(ctx, "reloaded-exact-two-target-ready-zero")
        time.sleep(.45)
        data["after_load_ready_linger"] = common.ready_zero(ctx, 2)

        cue("Read back the actual reloaded course with a second ordinary native Save")
        common.stop(ctx)
        common.place_editor(ctx)
        settled_placing(ctx, 2)
        data["after_load_live_save"] = editor.save_native(ctx, "reloaded-live-f32-anchors")
        require_same_copy(data["after_load_live_save"]["layout"], saved["layout"])
        current = json.loads(course_io.file_bytes(ctx, saved["path"]))
        if (saved_content(current) != saved_content(saved["layout"])
                or current["used"] != data["loaded"]["used"]
                or current["used"] <= saved["layout"]["used"]):
            raise RuntimeError("The actual original layout content changed besides one Load recency stamp")
        common.stop(ctx)
        data["done_training_idle"] = common.observe(ctx, game="none", phase="idle")
    return data
