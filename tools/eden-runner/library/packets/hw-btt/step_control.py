"""Measure fighter steps independently of bridge transport frames."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import editor_hooks as editor
import menu_steps as menu
import routes
import smoke_common as common
import smoke_one_frame as one

OPTIONS = {"practice_cpu": [0, 1], "btt_start_save": [1, 0],
           "btt_hit_streak": [1, 0], "btt_projectiles": [0, 1]}
POINTS = ((-32.21863, 8.711241), (-2.6919727, 14.617244), (43.77856, 37.85732))


def passive(ctx, boot, count=None):
    ui = editor.state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no"})
    expected = {} if count is None else {"game": "btt", "phase": "placing", "target.count": count}
    practice = editor.state(ctx, "tr.practice", expected)
    if ui["boot"] != boot or practice["boot"] != boot:
        raise RuntimeError("Training scene and practice state did not remain on the same boot")
    return {"ui": ui, "practice": practice}


def stamp(callbacks):
    return {entry: int(body["frame"]) for entry, body in callbacks["positions"].items()}


def ai(sample):
    return int(sample["practice"]["values"]["cpu.1.ai_thinks"])


def ordinary_control(ctx, boot):
    before = routes.fenced_positions(ctx)
    time.sleep(.35)
    after = routes.fenced_positions(ctx)
    delta = {entry: frame - stamp(before)[entry] for entry, frame in stamp(after).items()}
    if set(delta) != {0, 1} or not all(amount > 1 for amount in delta.values()):
        raise RuntimeError(f"Ordinary speed did not advance both fighters without a Step press: {delta}")
    return {"first": before, "second": after, "fighter_frame_deltas": delta,
            "native": passive(ctx, boot, 3)}


def arm(ctx):
    return routes.fenced_positions(ctx, after_arm=lambda: one.step(ctx))


def adopt(ctx, boot, binding, index, *, stills=False):
    menu.action(ctx, "btt_paths", "btt_preview_course")
    ctx.press("a", 88)
    common.native_owner(ctx, "native")
    data = {"pending": passive(ctx, boot, 3), "modal_before": one.modal(ctx, binding, 0)}
    if stills:
        data["pending_still"] = common.still(ctx, "fresh-step-to-preview")
    data["step"] = arm(ctx)
    data["modal_open"] = one.modal(ctx, binding, 1)
    data["adopted"] = passive(ctx, boot, 3)
    if stills:
        data["preview_still"] = common.still(ctx, "preview-after-one-zl")
    ctx.press("b", 76)
    data["modal_closed"] = one.modal(ctx, binding, 0)
    data["back"] = passive(ctx, boot, 3)
    if stills:
        data["back_still"] = common.still(ctx, "placement-after-one-b")
    data["index"] = index
    data["cpu_delta"] = ai(data["adopted"]) - ai(data["pending"])
    return data


def run(ctx):
    common.stop(ctx)
    initial = routes._current_settings(ctx, 8)["menu"]
    original = {key: initial[key] for key in OPTIONS}
    if initial["game_speed"] != one.SPEED_CHORD:
        raise RuntimeError("F-step requires the configured native R + Up speed binding")
    native = routes.native_state(ctx, fresh=("scene", "fighters"), cap=6)
    roles = native["fighters"]
    if (native.get("stage") != 0 or native["scene"]["class"] != "training"
            or [roles[i]["kind"] for i in (0, 1)] != [8, 2]):
        raise RuntimeError("F-step requires native Battlefield Pikachu and Link")
    screen = editor.state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no",
                                           "pause.cpu_behavior": "stop"})
    boot = screen["boot"]
    data = {"scene": native, "boot": boot, "original_options": original,
            "controls_ms": {"ZL": 78, "B": 76}, "neutral": [], "fresh_preview": []}
    frozen = False
    anchors = []
    try:
        data["options"] = common.configure_settings(ctx, OPTIONS)
        with common.take(ctx, "ordinary-speed-and-fresh-one-frame-previews", data, cap=410) as cue:
            cue("Author one moving target and two static targets at ordinary speed.")
            common.empty_course(ctx)
            for index, point in enumerate(POINTS, 1):
                placed = editor.place(ctx, point, index)["cursor"]["xy"]
                anchors.append(placed)
                if index == 1:
                    with editor.hold_r(ctx):
                        data["route"] = editor.steer(ctx, (-15.37, placed[1]), drawing=True)
            editor.steer(ctx, (15.8, 59.25))
            original_course = data["course"] = editor.save_native(ctx, "f-step-three-target-course")
            if ([path["slot"] for path in original_course["layout"].get("paths", [])] != [0]
                    or len(original_course["layout"]["targets"]) != 3):
                raise RuntimeError("The native fixture did not contain three targets with only T1 moving")
            data["ordinary_speed"] = ordinary_control(ctx, boot)
            binding = data["modal_binding"] = one.modal_binding(ctx)
            cue("Select One Frame, then count ten separately armed steps without Preview.")
            frozen = True
            data["one_frame_popup"] = {}
            one.speed(ctx, "left", "one-frame", data["one_frame_popup"])
            baseline = data["neutral_before"] = passive(ctx, boot, 3)
            time.sleep(.35)
            held = data["neutral_held_without_input"] = passive(ctx, boot, 3)
            if ai(baseline) != ai(held):
                raise RuntimeError("CPU callbacks advanced before any physical One Frame input")
            for _ in range(10):
                data["neutral"].append(arm(ctx))
            final = data["neutral_after"] = passive(ctx, boot, 3)
            data["neutral_cpu_delta"] = ai(final) - ai(held)
            cue("Request each Preview from Placement, tap ZL once and B once. Repeat ten times.")
            for index in range(10):
                data["fresh_preview"].append(adopt(ctx, boot, binding, index + 1, stills=index == 0))
            data["fresh_preview_cpu_delta"] = sum(row["cpu_delta"] for row in data["fresh_preview"])
            for series in (data["neutral"], [trial["step"] for trial in data["fresh_preview"]]):
                frames = [stamp(pair)[0] for pair in series]
                if any(b <= a for a, b in zip(frames, frames[1:])):
                    raise RuntimeError(f"Distinct native steps reused fighter frames: {frames}")
            data["visual_to_verify"] = [
                "One Frame is shown in the native Game speed popup.",
                "Fresh pending Step to preview course becomes Preview after one ZL.",
                "One B returns to Placement with all three targets and no extra Step.",
            ]
            data["return_speed"] = {}
            one.restore_speed(ctx, anchors, "return-x1", data["return_speed"])
            frozen = False
            data["restored_ordinary_speed"] = ordinary_control(ctx, boot)
            data["after_course"] = editor.save_native(ctx, "f-step-unchanged-course")
            one.require_same_copy(data["after_course"]["layout"], original_course["layout"])
    finally:
        try:
            if frozen:
                data["recover_x1"] = {}
                one.restore_speed(ctx, anchors, "recover-x1", data["recover_x1"])
            common.stop(ctx)
            data["restored_options"] = common.configure_settings(ctx, original)
            data["idle"] = common.observe(ctx, game="none", phase="idle")
        finally:
            common.save(ctx, "f-step-control", data)
    return data
