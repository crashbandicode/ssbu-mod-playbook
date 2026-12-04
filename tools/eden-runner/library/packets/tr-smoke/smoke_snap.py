"""Measure the displayed nearest-surface picker through native placement and controller input."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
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
    return {"face": face, "xy": point, "signed_inward": depth, "tangent": tangent,
            "finite_tangent_interval": [low, high],
            "projected": low <= tangent <= high and point[axis] == level and depth <= .001}


def sample(ctx):
    start = time.monotonic_ns()
    block = editor.placement(ctx)
    return {"xy": battlefield.exact_identity(battlefield.position(block)), "native": block,
            "sample_start_ns": start, "sample_end_ns": time.monotonic_ns()}


def require_face(observation, face):
    check = measure(observation["xy"], face)
    if not check["projected"]:
        raise RuntimeError(f"Displayed crosshair missed the exact finite {face} face: {check}")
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
        require_face(before, start_face)
        still = common.still(ctx, f"snap-{start_face}-{end_face}-before-{index}")
        after = stroke(ctx, renew, vector, 65, history)
        if measure(after["xy"], end_face)["projected"]:
            require_face(history[-1]["before"], start_face)
            return {"from": history[-1]["before"], "to": after, "from_still": still,
                    "from_face": measure(history[-1]["before"]["xy"], start_face),
                    "to_face": measure(after["xy"], end_face),
                    "to_still": common.still(ctx, f"snap-{start_face}-{end_face}-after")}
        require_face(after, start_face)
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
        point = require_progress(data["inputs"][-1]["before"], current, face, vector[axis])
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
            require_face(stable, "floor")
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
                for _ in range(24):
                    here = require_face(sample(ctx), face)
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
            data["a"] = battlefield.press_a(ctx)
            data["first_count"] = editor.placement(ctx)
            before_release = data["before_release"] = sample(ctx)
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
