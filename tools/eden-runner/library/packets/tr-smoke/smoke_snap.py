"""Measure the displayed nearest-surface picker through native placement and controller input."""
import math
from pathlib import Path
import sys
import time
from contextlib import ExitStack

sys.path.insert(0, str(Path(__file__).resolve().parent))
import c_predicates as checks
import course_io
import smoke_one_frame as one

import editor_hooks as editor
import routes
import smoke_c_battlefield as battlefield
import smoke_common as common

# Finite stock Battlefield segments, in native binary32 world coordinates.
# Each tuple gives normal axis, surface coordinate, tangent interval, inward sign.
FACES = {
    "floor": (1, .00025950794224627316, -74.98560333251953, 74.98930358886719, -1),
    "left": (1, 24.118999481201172, -59.422000885009766, -24.788999557495117, -1),
    "top": (1, 47.189002990722656, -17.316495895385742, 17.316495895385742, -1),
    "side": (0, -79.98560333251953, -8.318714141845703, .00025950794224627316, 1),
}


def measure(xy, face):
    axis, level, low, high, inward = FACES[face]
    point = battlefield.exact_identity(xy)
    tangent = point[1 - axis]
    depth = inward * (point[axis] - level)
    expected = list(point)
    expected[axis] = level
    expected[1 - axis] = min(high, max(low, tangent))
    residual = checks.surface_residual(math.dist(point, expected), 0.)
    # The separate exterior-side row requires the exact native surface coordinate.
    projected = point == expected if face == "side" else residual["accepted"]
    return {"face": face, "xy": point, "expected_xy": expected, "signed_inward": depth,
            "tangent": tangent, "finite_tangent_interval": [low, high],
            "surface_residual": residual, "projected": projected}


def sample(ctx):
    start = time.monotonic_ns()
    block = editor.placement(ctx)
    return {"xy": battlefield.exact_identity(battlefield.position(block)), "native": block,
            "sample_start_ns": start, "sample_end_ns": time.monotonic_ns()}


def require_face(observation, face):
    check = measure(observation["xy"], face)
    if not check["projected"]:
        raise RuntimeError(f"Displayed crosshair missed the expected finite {face} face: {check}")
    return check


def stroke(ctx, renew, vector, duration, history):
    renew()
    before = sample(ctx)
    command = {"stick": vector, "duration_ms": duration, "before": before}
    history.append(command)
    try:
        command["input"] = ctx.call("input.stick", {"stick": "left", "x": vector[0], "y": vector[1],
                                                    "lease_ms": duration})
        time.sleep(duration / 1000)
    finally:
        command["neutral"] = ctx.call("input.stick", {"stick": "left", "x": 0, "y": 0, "lease_ms": 100})
    command["after"] = sample(ctx)
    return command["after"]


def transition(ctx, renew, start_face, end_face, vector, history):
    for index in range(30):
        renew()
        before = sample(ctx)
        before_face = require_face(before, start_face)
        still = common.still(ctx, f"snap-{start_face}-{end_face}-before-{index}")
        after = stroke(ctx, renew, vector, 65, history)
        end = measure(after["xy"], end_face)
        history[-1]["before_face"] = before_face
        if end["projected"]:
            history[-1]["after_face"] = end
            require_face(history[-1]["before"], start_face)
            return {"from": history[-1]["before"], "to": after, "from_still": still,
                    "from_face": measure(history[-1]["before"]["xy"], start_face),
                    "to_face": measure(after["xy"], end_face),
                    "to_still": common.still(ctx, f"snap-{start_face}-{end_face}-after")}
        history[-1]["after_face"] = require_face(after, start_face)
    raise RuntimeError(f"Steering did not switch from {start_face} to {end_face}")


def require_progress(previous, following, face, direction):
    before = require_face(previous, face)
    after = require_face(following, face)
    if direction * (after["tangent"] - before["tangent"]) <= 0:
        raise RuntimeError(f"No signed tangential progress on {face}: {before}, {after}")
    return after


def tangent(ctx, renew, face, vector, data, duration=36):
    axis = 1 - FACES[face][0]
    for _ in range(3):
        current = stroke(ctx, renew, vector, duration, data["inputs"])
        command = data["inputs"][-1]
        command["before_face"] = measure(command["before"]["xy"], face)
        point = require_progress(command["before"], current, face, vector[axis])
        data["tangent"].append(point)
    return current


def free_stroke(ctx, direction, data):
    axis, sign = direction
    vector = [0., 0.]
    vector[axis] = .55 * sign
    history = data["free_stick"] = []
    free = stroke(ctx, lambda: None, vector, 35, history)
    before = history[0]["before"]["xy"]
    if sign * (free["xy"][axis] - before[axis]) <= 0 or free["xy"][1-axis] != before[1-axis]:
        raise RuntimeError(f"Clear-air stick failed to move freely from the released pose: {history}")


def check_release(ctx, shown, direction, data):
    after = data["after_modifier_release"] = sample(ctx)
    if after["xy"] != shown["xy"]:
        raise RuntimeError(f"Modifier release moved the displayed crosshair: {shown}, {after}")
    axis, sign = direction
    data["free_step_input"] = routes.play(ctx, editor.STEP_NAMES[axis, sign > 0], among=editor.STEPS)
    free = data["free_after_one_unit"] = sample(ctx)
    expected = list(shown["xy"])
    expected[axis] = battlefield.f32(expected[axis] + sign)
    if free["xy"] != expected:
        raise RuntimeError(f"Ordinary one-unit movement did not start at the displayed pose: {expected}, {free}")


def prove_chain(ctx, room=False):
    """Enter from admitted Battlefield Placement; caller verifies the solo-room identity when applicable."""
    modifier = battlefield.snap_button(ctx)
    label = "room" if room else "training"
    data = {"physical_modifier": modifier, "inputs": [], "transitions": [], "tangent": []}
    with common.take(ctx, f"snap-{label}-nearest-surfaces", data, cap=240) as cue:
        sentinel = data["sentinel"] = battlefield.place_air_sentinel(ctx)
        data["approach"] = battlefield.aim(ctx, (-42, 4))
        cue("Hold the confirmed modifier and steer from the floor to the left platform")
        with editor.hold_button(ctx, modifier) as renew:
            battlefield.engage_snap(ctx)
            floor = data["initial_floor"] = sample(ctx)
            data["floor_contact"] = require_face(floor, "floor")
            stable = data["stable_floor"] = sample(ctx)
            data["stable_floor_contact"] = require_face(stable, "floor")
            if stable["xy"] != floor["xy"]:
                raise RuntimeError("The initial quiet floor projection did not stabilize")
            data["transitions"].append(transition(ctx, renew, "floor", "left", (0, .65), data["inputs"]))
            face = "left"
            if not room:
                cue("Keep the modifier held and steer up-right until the high platform takes over")
                data["transitions"].append(transition(ctx, renew, "left", "top", (.65, .80), data["inputs"]))
                face = "top"
                # The first high projection can clamp at the left endpoint.
                # Continue up-right until X is inside the span before measuring a tangent.
                data["top_approach"] = []
                for _ in range(24):
                    here = require_face(sample(ctx), face)
                    data["top_approach"].append(here)
                    if FACES[face][2] < here["tangent"] < FACES[face][3]:
                        break
                    stroke(ctx, renew, (.65, .80), 50, data["inputs"])
                else:
                    raise RuntimeError("The high platform projection never reached the finite interior")
                tangent(ctx, renew, face, (.60, 0), data)
            renew()
            shown = data["a_time"] = sample(ctx)
            data["projection_at_a"] = require_face(shown, face)
            data["a_time_still"] = common.still(ctx, label + "-projected-before-a")
            renew()
            if sample(ctx)["xy"] != shown["xy"]:
                raise RuntimeError("Displayed projection changed before A")
            if not room:
                data["a"] = battlefield.press_a(ctx)
                data["first_count"] = editor.placement(ctx)
            before_release = data["before_release"] = sample(ctx)
        if room:
            if before_release["xy"] != shown["xy"] or sample(ctx)["xy"] != shown["xy"]:
                raise RuntimeError("The quiet room L11 centre changed on release")
            data["ordinary_a"] = battlefield.press_and_check(ctx, cue, "room-exact-l11", sentinel,
                delta=1, expected_status="no refusal",
                qualify=lambda at: battlefield.checks.exact_l11(at) and battlefield.exact_identity(at) == shown["xy"])
            return data
        if before_release["xy"] != shown["xy"]:
            raise RuntimeError("Placement changed the quiet snapped centre")
        check_release(ctx, before_release, (1, 1), data)
        free_stroke(ctx, (1, 1), data)
        data["readback"] = editor.placement(ctx, 2)
        time.sleep(1.05)
        data["settled"] = editor.placement(ctx, 2)
        if int(data["first_count"]["values"]["target.count"]) != 2:
            raise RuntimeError("First native read after the projected A did not contain both targets")
        saved = data["saved"] = editor.save_native(ctx, f"snap-{label}-projected-a")
        actual = [battlefield.exact_identity(p) for p in saved["layout"]["targets"]]
        if saved["layout"]["stage"] != 0 or actual != [sentinel["identity"], shown["xy"]]:
            raise RuntimeError(f"Native Save differs from the sentinel and actual A-time centre: {actual}")
        data["ready"] = common.fresh_ready(ctx, 2)
        data["ready_still"] = common.still(ctx, f"snap-{label}-ready")
        time.sleep(1.05)
        data["ready_held"] = common.ready_zero(ctx, 2)
        data["ready_held_still"] = common.still(ctx, f"snap-{label}-ready-held")
    return data


def prove_side(ctx):
    modifier = battlefield.snap_button(ctx)
    data = {"physical_modifier": modifier, "inputs": [], "tangent": []}
    with common.take(ctx, "snap-finite-exterior-side", data, cap=120) as cue:
        common.empty_course(ctx)
        data["outside_route"] = [battlefield.aim(ctx, point) for point in
                                 ((-94, 16), (-94, -4))]
        cue("Hold the modifier outside the body and steer toward its finite vertical side")
        with editor.hold_button(ctx, modifier) as renew:
            for _ in range(16):
                at = stroke(ctx, renew, (.55, 0), 28, data["inputs"])
                if measure(at["xy"], "side")["projected"]:
                    break
            else:
                raise RuntimeError("The displayed crosshair did not project onto the finite left side")
            data["side_contact"] = require_face(at, "side")
            direction = 1 if at["xy"][1] < -4 else -1
            tangent(ctx, renew, "side", (0, .40 * direction), data, duration=18)
            data["side_still"] = common.still(ctx, "snap-side-signed-tangent")
            renew()
            before_release = data["before_release"] = sample(ctx)
        check_release(ctx, before_release, (0, -1), data)
        free_stroke(ctx, (0, -1), data)
    return data


def require_pending(ctx, target):
    if course_io.file_bytes(ctx, target, missing_ok=True) is not None:
        raise RuntimeError(f"Native one-frame course appeared before the placement step: {target}")


def one_frame(ctx):
    modifier = battlefield.snap_button(ctx)
    if modifier != "l":
        raise RuntimeError("The joined One Frame snap row requires the confirmed Pro layout")
    common.stop(ctx)
    common.configure_settings(ctx, values={"game_speed": one.SPEED_CHORD})
    if routes._current_settings(ctx, 8)["menu"]["game_speed"] != one.SPEED_CHORD:
        raise RuntimeError("Native game-speed chord differs from the joined One Frame setup")
    routes.tr_close(ctx)
    data = {"modifier": modifier, "inputs": [], "one_frame_speed": {}, "normal_speed": {}}
    with common.take(ctx, "snap-one-frame-l11", data, cap=150) as cue:
        sentinel = data["sentinel"] = battlefield.place_air_sentinel(ctx)
        data["approach"] = battlefield.aim(ctx, (-43, 18))
        target = data["expected_new_file"] = course_io.prepare_save(ctx)
        try:
            one.speed(ctx, "left", "snap-select-one-frame", data["one_frame_speed"])
            with editor.hold_button(ctx, modifier) as renew:
                cue("Steer with snap held before the first explicit fighter step")
                data["before_projection_step"] = stroke(ctx, renew, (0, .55), 42, data["inputs"])
                require_pending(ctx, target)
                data["before_step_still"] = common.still(ctx, "snap-one-frame-before-projection-step")
                renew()
                one.step(ctx)
                shown = data["after_projection_step"] = sample(ctx)
                if not checks.exact_l11(shown["xy"]):
                    raise RuntimeError(f"One native projection step missed exact L11: {shown}")
            at = data["at_a"] = sample(ctx)
            if at["xy"] != shown["xy"]:
                raise RuntimeError("One Frame modifier release changed the displayed centre")
            data["physical_a"] = battlefield.press_a(ctx)
            data["pending_a"] = editor.placement(ctx)
            if int(data["pending_a"]["values"]["target.count"]) != 1:
                raise RuntimeError("A committed before the native placement step")
            data["physical_save"] = routes.play(ctx, "tr-save")
            require_pending(ctx, target)
            data["deferred_still"] = common.still(ctx, "snap-one-frame-before-placement-step")
            cue("Advance one fighter step for the pending A and native Save")
            one.step(ctx)
            data["first"] = editor.placement(ctx)
            saved = data["saved"] = course_io.collected(ctx, target, "snap-one-frame-l11")
            time.sleep(1.06)
            data["settled"] = editor.placement(ctx)
        finally:
            anchors = [sentinel["identity"]]
            if "at_a" in data:
                anchors.append(data["at_a"]["xy"])
            one.restore_speed(ctx, anchors, "snap-restore-normal-speed", data["normal_speed"])
        data["ready"] = common.fresh_ready(ctx, 2)
        data["ready_still"] = common.still(ctx, "snap-one-frame-ready")
        time.sleep(1.05)
        data["ready_held"] = common.ready_zero(ctx, 2)
        data["ready_held_still"] = common.still(ctx, "snap-one-frame-ready-held")
        counts = [int(data[k]["values"]["target.count"]) for k in ("first", "settled")]
        counts.extend(int(data[k]["target.count"]) for k in ("ready", "ready_held"))
        data["counts"] = counts
        if saved["layout"]["stage"] != 0 or not checks.surviving(
                counts, saved["layout"]["targets"], [sentinel["identity"], at["xy"]]):
            raise RuntimeError("Native one-frame Save or Ready changed the projected placement")
    common.stop(ctx)
    return data


def gamecube(ctx):
    modifier = battlefield.snap_button(ctx, gamecube_supplement=True)
    if modifier != "zr":
        raise RuntimeError("The GameCube supplement requires a confirmed GameCube P1 mapping")
    common.stop(ctx)
    data = {"modifier": modifier, "inputs": []}
    with common.take(ctx, "snap-gamecube-physical-r", data, cap=160) as cue:
        sentinel = data["sentinel"] = battlefield.place_air_sentinel(ctx)
        data["stationary_before"] = editor.placement(ctx, 1)
        cue("Hold and release stationary physical R on T1; inspect the Target 1 options")
        with editor.hold_button(ctx, modifier):
            time.sleep(.18)
            data["r_held_still"] = common.still(ctx, "gc-r-stationary-held")
        time.sleep(.25)
        data["r_released_options"] = common.still(ctx, "gc-r-released-target-options")
        ctx.press("b", 62)
        data["options_closed"] = editor.placement(ctx, 1)
        data["approach"] = battlefield.aim(ctx, (-43, 18))
        with ExitStack() as held:
            renew = held.enter_context(editor.hold_button(ctx, modifier))
            cue("Move the D-pad with physical R held, then place at the projected centre")
            data["dpad"] = ctx.call("input.button", {"button": "up", "state": "tap",
                                                     "duration_ms": 65, "lease_ms": 550})
            shown = data["after_dpad"] = sample(ctx)
            for _ in range(6):
                if checks.exact_l11(shown["xy"]):
                    break
                shown = stroke(ctx, renew, (0, .55), 42, data["inputs"])
            if not checks.exact_l11(shown["xy"]):
                raise RuntimeError(f"GameCube R and motion did not produce exact L11: {shown}")
            data["moving_projection"] = shown
            data["moving_still"] = common.still(ctx, "gc-held-r-snap-without-options")
            renew()
            data["held_a"] = battlefield.press_and_check(ctx, cue, "gc-held-r-a", sentinel,
                delta=1, qualify=lambda xy: checks.identity(xy) == shown["xy"],
                expected_status="no refusal", release_after_first=held.close)
        common.stop(ctx)
        sentinel = battlefield.place_air_sentinel(ctx)
        data["free_approach"] = battlefield.aim(ctx, (-40, 34))
        data["ordinary_a"] = battlefield.press_and_check(ctx, cue, "gc-normal-a", sentinel,
            delta=1, qualify=lambda xy: -42 < xy[0] < -38 and 32 < xy[1] < 36,
            expected_status="no refusal")
        checks.assert_placements([data["held_a"], data["ordinary_a"]], ["gc-held-r-a", "gc-normal-a"])
    common.stop(ctx)
    return data
