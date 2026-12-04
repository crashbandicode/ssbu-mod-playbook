"""Native Battlefield c-first placement matrix. No fixture writes or diagnostics."""
from pathlib import Path
import struct
import sys
import time

import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
import menu_steps as menu
import smoke_common as common

# Exact native Battlefield L11 Y recovered from the retained stage contour.
PLATFORM_Y = 24.118999481201172
# Native Fixed camera, same 1920x1080 Battlefield scene, retained f681 proof.
REFERENCE = dict(origin=(0.0, -172.26312255859375), scale=(6.890124320983887, 6.801440238952637),
                 half=(960, 540), visible=(-139.32985172362103, -54.06750107651237,
                                           139.32985172362103, 104.72239665936934),
                 blast=(-240., -140.00003051757812, 240., 192.00009155273438),
                 source="f681163dc Battlefield fixed-camera calibration, 1920x1080")
SETTINGS = {"practice_cpu":[0,1], "btt_start_save":[1,0], "btt_hit_streak":[1,0], "btt_projectiles":[0,1]}
CASES = {
    "solid": [
        ("solid-deep", (0, -21.0), "Inside stage · target not placed"),
        ("solid-just-under-top", (10, -1.6), "Inside stage · target not placed"),
        ("solid-side-lip", (-77.0, -4.5), "Inside stage · target not placed"),
    ],
    "platform": [
        ("platform-exact-centre", (-43, PLATFORM_Y), "On a platform · target not placed"),
        ("platform-one-above", (-43, PLATFORM_Y + 1), ""),
        ("platform-one-below", (-43, PLATFORM_Y - 1), ""),
        ("platform-overlap-only", (-59.422 - 2., PLATFORM_Y + 1.5), ""),
        ("beneath-platform", (-40, 12), ""),
    ],
    "edges": [
        ("offscreen-left", (-148, 75), ""),
        ("offscreen-right", (148, 75), ""),
        ("offscreen-top", (-61, 113), ""),
        ("offscreen-bottom", (-94., -62.129726), ""),
    ],
}


def reference_pixel(point):
    canvas = [u * s + o for u, s, o in zip(point, REFERENCE["scale"], REFERENCE["origin"])]
    hx, hy = REFERENCE["half"]
    offscreen = abs(canvas[0]) > hx or abs(canvas[1]) > hy
    if offscreen:
        canvas = [max(-half + pad, min(half - pad, v))
                  for v, half, pad in zip(canvas, (hx, hy), (40, 90))]
    return {"kind": "edge pointer" if offscreen else "crosshair",
            "predicted_same_fixed_pose": [hx + canvas[0], hy - canvas[1]]}


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def press_a(ctx):
    return ctx.call("input.button", {"button": "a", "state": "tap",
                                    "duration_ms": 62, "lease_ms": 550})


def course_point(point):
    # The native schema-1 writer uses the shortest decimal for each raw f32,
    # just like the practice provider. Compare their represented coordinates.
    return [f32(axis) for axis in point]


def point_attempt(ctx, cue, name, nominal, expected, sentinel, aim=None):
    info = {"selected": list(nominal), "historical_expectation": expected or "placed",
            "deviations": []}
    try:
        info["input_route"] = (aim or editor.steer)(ctx, nominal)
        captured = editor.placement(ctx, 1)
        at = [float(captured["values"][f"wizard.{axis}"]) for axis in ("x", "y")]
        info["at_a"] = at
        info["source_before_a"] = captured
        info["platform_y_delta"] = f32(at[1]) - PLATFORM_Y
        info["reference_cursor"] = reference_pixel(at)
        info["before_a_still"] = common.still(ctx, name + "-cursor-before-a")
        # Confirm the same real crosshair immediately before the physical edge.
        if editor.cursor(ctx) != at:
            raise RuntimeError(f"Native crosshair changed before A: {at}")
        cue(name + " — physical A at " + str(at))
        info["a_issued_ns"] = time.time_ns()
        info["a_input"] = press_a(ctx)
        info["a_rpc_returned_ns"] = time.time_ns()
        info["first_observed"] = editor.placement(ctx)
        info["first_sample_ns"] = time.time_ns()
        info["first_sample_ms_after_a_rpc"] = (info["first_sample_ns"] - info["a_rpc_returned_ns"]) / 1e6
        info["first_native_hud"] = common.still(ctx, name + "-immediate-native-hud")
        time.sleep(1.06)
        info["settled"] = editor.placement(ctx)
        info["settled_ns"] = time.time_ns()
        info["settled_native_hud"] = common.still(ctx, name + "-settled-native-hud")
        first_count = int(info["first_observed"]["values"]["target.count"])
        count = int(info["settled"]["values"]["target.count"])
        info["count_progression"] = {"before_a": 1, "first_observed": first_count, "settled": count}
        info["first_sample_interpretation"] = (
            "already counted as placed in the first observable provider block" if first_count == 2
            else "placement not counted in this block; consult contiguous native capture for pending/refusal text")
        info["native_save"] = editor.save_native(ctx, name)
        layout = info["native_save"]["layout"]
        info["surviving_targets"] = layout["targets"]
        routes.play(ctx, "tap-plus1")
        info["after_plus"] = common.observe(ctx, game="btt", phase="ready")
        info["after_plus_still"] = common.still(ctx, name + "-plus-ready")
        time.sleep(.45)
        info["ready_second"] = common.observe(ctx, game="btt", phase="ready")
        info["ready_second_still"] = common.still(ctx, name + "-plus-ready-retained")
        info["count_progression"].update(plus=int(info["after_plus"]["target.count"]),
                                          plus_retained=int(info["ready_second"]["target.count"]))
        if (info["count_progression"]["plus"] != count
                or info["count_progression"]["plus_retained"] != count
                or info["ready_second"]["attempt.frames"] != "0"):
            info["deviations"].append("Ready count or clock changed across Plus")
        if layout["stage"] != 0 or [course_point(p) for p in layout["targets"][:1]] != [sentinel]:
            raise RuntimeError(f"{name}: native Save did not preserve the Battlefield sentinel: {info}")
        qualified = name != "platform-exact-centre" or f32(at[1]) == PLATFORM_Y
        info["qualification"] = ("actual centre at exact L11 f32" if name == "platform-exact-centre" and qualified
                                  else "nearest drive, record delta without exact-line verdict" if not qualified
                                  else "actual centre recorded")
        wanted_count = 1 if expected else 2
        if qualified and count != wanted_count:
            info["deviations"].append(f"historical count expectation {wanted_count}, observed {count}")
        info["outcome"] = ("PLACED" if count == 2 else "REFUSED_OR_DISCARDED" if count == 1 else "UNEXPECTED_COUNT")
        if count == 2 and [course_point(p) for p in layout["targets"][1:]] != [course_point(at)]:
            info["deviations"].append(f"native Save differs from actual A: {at}, {layout['targets']}")
        if len(layout["targets"]) != count:
            info["deviations"].append("Native saved count differs from settled placement")
        if not qualified and aim is not None:
            info["deviations"].append("Exact-line verdict unavailable: P1 cursor did not reach L11")
        if info["deviations"]:
            raise RuntimeError(f"{name}: {info['deviations']}")
    finally:
        common.save(ctx, name + "-native-point", info)
    return info


def group(ctx, name):
    cases = CASES[name]
    data = {"group": name, "cases": [], "reference": REFERENCE,
            "platform_l11": [[-59.422, PLATFORM_Y], [-24.789, PLATFORM_Y]],
            "sentinel": [0., 72.]}
    common.stop(ctx)
    routes.tr_settings(ctx, values=SETTINGS)
    actual = routes._current_settings(ctx, 8)["menu"]
    data["settings"] = {key: actual.get(key) for key in SETTINGS}
    if data["settings"] != SETTINGS:
        raise RuntimeError(f"Requested real CPU and BTT run options do not match: {data['settings']}")
    routes.tr_close(ctx)
    # c begins with the native same Battlefield/Pikachu/Link guest. Paste no
    # target coordinates: only actual neutral menus, native pad and committed A.
    with common.take(ctx, "battlefield-terrain-" + name, data, cap=195) as cue:
        for group_key, key, label in (("btt_run_settings","btt_start_save","Off"),
                                      ("btt_run_settings","btt_hit_streak","Off"),
                                      ("btt_hitboxes","btt_projectiles","On")):
            menu.action(ctx,group_key,key)
            data[key] = common.menu_state(ctx,open=1,action=key,**{"list.value":label})
            data[key+"-still"] = common.still(ctx,key+"-"+label.lower())
        routes.tr_close(ctx)
        native = routes.native_state(ctx, fresh=("scene", "fighters"), cap=8)
        if native.get("stage") != 0 or native["fighters"][1]["kind"] != routes.fighter_entry("Link")["kind"]:
            raise RuntimeError("The requested actual Battlefield/Link CPU was not established")
        data["stock_cpu"] = native["fighters"][1]
        for point_name, point, expected in cases:
            common.empty_course(ctx)
            mark = editor.place(ctx, data["sentinel"], 1)
            sentinel = course_point(mark["cursor"]["xy"])
            data["cases"].append(point_attempt(ctx, cue, point_name, point, expected, sentinel))
            common.stop(ctx)
        if name == "edges":
            # The following rows start from an empty saved draft.
            common.empty_course(ctx)
            common.stop(ctx)
            routes.tr_settings(ctx, values={"practice_cpu": [1, 0], "btt_start_save": [1, 0]})
            routes.tr_close(ctx)
    return data
