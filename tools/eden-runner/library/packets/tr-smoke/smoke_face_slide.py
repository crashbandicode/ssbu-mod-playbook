"""Ordinary native top, side and L1 slide with authenticated guest input."""
import math
import re
import time

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import smoke_c_battlefield as placement
import editor_hooks as editor
from face_depth import MAX_INWARD
import routes
import smoke_common as common
import state_gate
from c_predicates import residual



COLLISION_SHA = "fd3ee120f8c01e345f1504e9b61161a409a6aaff7d3ab1cca2de37202a77a84d"
FACES = (
    ("top", 5, ((-52., 9.),), (0., -1.), 300, (-.76, -.64)),
    ("side", 3, ((-93., 8.), (-93., -5.8)), (1., 0.), 270, (.62, .73)),
    # Same inward/left direction as the trial. A shorter input stays on the
    # face even from the trial's near-end X when the slide works.
    ("underside-l1", 0, ((98., 12.), (98., -49.), (-34.13354, -49.)),
     (0., 1.), 200, (-.84, .36023)),
)
POLL_SEGMENTS = ("face-slide-top-poll", "face-slide-side-poll", "face-slide-underside-l1-poll")
SAMPLED_POLLS = 3
STATE_FRAME = re.compile(r" frame=(\d+) wall=(\d+)$")
NPAD = re.compile(
    r"input slot=0 src=npad buttons=(0x[0-9a-f]+) lx=(-?\d+) ly=(-?\d+) "
    r"rx=(-?\d+) ry=(-?\d+).*? frame=(\d+)"
)
STICK_DIRECTION_BITS = 0xf0000


class Unqualified(RuntimeError):
    """Precondition or observer failure with no qualified face verdict."""


# Measured finite segments of stock Battlefield COL_00_Floor01. Indices match the
# asset named by COLLISION_SHA; only the three tested line segments are needed.
EDGES = {
    5: ((-74.98560333251953, .00025950794224627316), (74.98930358886719, .00025950794224627316)),
    3: ((-79.98560333251953, -8.318714141845703), (-79.98560333251953, .00025950794224627316)),
    0: ((41.41615676879883, -40.11806869506836), (-41.39619827270508, -40.098976135253906)),
}


def frame(index):
    a, b = EDGES[index]
    length = math.dist(a, b)
    tangent = [(b[i] - a[i]) / length for i in (0, 1)]
    return {"edge_number": index + 1, "endpoints": [a, b], "outward": [-tangent[1], tangent[0]],
            "tangent": tangent, "length": length}


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def project(face, xy):
    origin = face["endpoints"][0]
    dx = [p - q for p, q in zip(xy, origin, strict=True)]
    along = dot(dx, face["tangent"])
    outward = dot(dx, face["outward"])
    return {"xy": xy, "fraction": along / face["length"], "along": along,
            "signed_outward": outward, "inward_depth": max(0., -outward)}


def resting(point):
    return 0. < point["fraction"] < 1. and abs(point["signed_outward"]) <= MAX_INWARD


def guest_words(lines, request):
    observed = []
    for line in lines:
        m = NPAD.search(line)
        if m:
            buttons, lx, ly, rx, ry, native_frame = m.groups()
            observed.append({"buttons": int(buttons, 16), "left": [int(lx), int(ly)],
                             "right": [int(rx), int(ry)], "frame": int(native_frame)})
    axis_words = [{math.floor(value * 32767.), math.ceil(value * 32767.)} for value in request]
    active = [(i, word) for i, word in enumerate(observed) if word["left"] != [0, 0]]
    if len(active) != 1:
        raise Unqualified(f"Expected one active guest P1 stick change, observed {len(active)}")
    if any(word["right"] != [0, 0] or (word["buttons"] & ~STICK_DIRECTION_BITS)
           for word in observed):
        raise Unqualified("Conflicting native P1 stick or button changed during the sampled poll")
    first_index, first = active[0]
    if any(first["left"][axis] not in axis_words[axis] for axis in (0, 1)):
        raise Unqualified("Guest P1 stick or button words differ from the sole ordinary request")
    releases = [word for word in observed[first_index + 1:]
                if word["buttons"] == 0 and word["left"] == word["right"] == [0, 0]
                and word["frame"] > first["frame"]]
    if not releases:
        raise Unqualified("No later neutral P1 input poll")
    return {"records": observed, "held": first, "release": releases[0],
            "held_guest_frames": releases[0]["frame"] - first["frame"],
            "expected_axis_words": [sorted(words) for words in axis_words]}


def measured_rest(face, samples):
    observed = [project(face, xy) for xy in samples]
    if len(observed) < 3 or not all(resting(sample) for sample in observed):
        raise Unqualified("Insufficient resting samples on the intended finite face")
    signed = [sample["signed_outward"] for sample in observed]
    return {"samples": observed, "min_signed": min(signed), "max_signed": max(signed),
            "open_side_bound": max(0., max(signed))}


def check_contact(sample, open_side_bound):
    issues = []
    if not 0. < sample["fraction"] < 1.:
        issues.append("outside the original finite face")
    if sample["inward_depth"] > MAX_INWARD:
        issues.append("penetration")
    if sample["signed_outward"] > open_side_bound:
        diff = sample["open_side_residual"] = residual(sample["signed_outward"], open_side_bound)
        if not diff["accepted"]:
            issues.append("detached on the open side")
    return issues


def verdict(face, rest, stroke, direction, survived):
    if len(stroke) != SAMPLED_POLLS:
        raise Unqualified("Missing one or more authenticated stroke polls")
    prev = before = rest["samples"][-1]
    problems = []
    results = []
    release_frame = -1
    for sample in stroke:
        held, released = sample["held_frame"], sample["neutral_frame"]
        if held <= release_frame or released - held != 1:
            raise Unqualified("The stroke polls are not separate, ordered one-frame admissions")
        if sample["state_frame"] < released:
            raise Unqualified("Cursor read predates the neutral P1 poll")
        release_frame = sample["state_frame"]
        delivered = sample["delivered_xy"]
        tangent = dot(delivered, face["tangent"])
        normal = dot(delivered, face["outward"])
        if normal >= 0 or direction * tangent <= 0:
            raise Unqualified("Actual P1 word did not push inward in the requested tangent direction")
        current = project(face, sample["xy"])
        progress = direction * (current["along"] - prev["along"])
        failures = check_contact(current, rest["open_side_bound"])
        if progress <= 0.:
            failures.append("stationary tangent" if progress == 0. else "wrong tangent direction")
        results.append(sample | {"geometry": current, "signed_step": progress, "issues": failures,
                                 "inward_input": -normal, "tangential_input": tangent})
        problems.extend(f"poll {held}: {issue}" for issue in failures)
        prev = current
    if not survived:
        problems.append("sentinel changed")
    return {"before": before, "after": prev, "direction": direction,
            "tangential_travel": direction * (prev["along"] - before["along"]),
            "max_inward": MAX_INWARD, "open_side_bound": rest["open_side_bound"],
            "samples": results, "sentinel_survived": survived, "issues": problems,
            "verdict": "FAIL" if problems else "PASS"}


def observed_block(ctx, log, offset, expected_boot):
    block = editor.placement(ctx)
    lines = placement.input_lines(log, offset)
    if block["boot"] != expected_boot or any(state_gate.BOUNDARY.search(line) for line in lines):
        raise Unqualified("Guest bridge epoch changed during the native state read")
    payload = {key: value for key, value in block.items() if key not in ("frame", "wall")}
    header = f"[Bridge] state begin name=tr.practice schema={block['schema']} rev={block['rev']} boot={block['boot']} "
    footer = f"[Bridge] state end name=tr.practice rev={block['rev']} "
    begins = [i for i, line in enumerate(lines) if line.startswith(header)]
    for begin in reversed(begins):
        end = next((i for i in range(begin + 1, len(lines)) if lines[i].startswith(footer)), None)
        if end is None:
            continue
        segment = lines[begin:end + 1]
        if state_gate.blocks("\n".join(segment), "tr.practice") == [payload]:
            break
    else:
        raise Unqualified("No fresh exact-boot, CRC-valid native cursor block")
    stamp = STATE_FRAME.search(lines[end])
    if stamp is None or int(stamp[1]) != block.get("frame") or int(stamp[2]) != block.get("wall"):
        raise Unqualified("Raw cursor block clock does not match the fenced provider clock")
    return {"block": block, "xy": placement.position(block), "state_frame": int(stamp[1]),
            "raw_state": lines[begin:end + 1]}


def sampled_poll(ctx, log, name, request, boot, raw):
    offset = log.stat().st_size
    raw["log_start_byte"] = offset
    ctx.play(name, among=POLL_SEGMENTS)
    raw["state_start_byte"] = log.stat().st_size
    try:
        raw.update(observed_block(ctx, log, raw["state_start_byte"], boot))
    finally:
        raw["raw_npad"] = [line for line in placement.input_lines(log, offset) if "input slot=0 " in line]
    delivered = raw["pad"] = guest_words(raw["raw_npad"], request)
    if delivered["held_guest_frames"] != 1:
        raise Unqualified(f"Macro delivered {delivered['held_guest_frames']} active guest frames, expected one")
    held = delivered["held"]["frame"]
    released = delivered["release"]["frame"]
    if raw["state_frame"] < released:
        raise Unqualified("Cursor receipt predates neutral after the qualified pad poll")
    raw.update(held_frame=held, neutral_frame=released,
               delivered_xy=[word / 32767. for word in delivered["held"]["left"]])


def counts(*snapshots):
    return [int((entry.get("values") or entry)["target.count"]) for entry in snapshots]


def take_face(ctx, specification, input_log, summary):
    name, index, waypoints, approach, approach_ms, request = specification
    key = "v051-native-slide-" + name
    face = frame(index)
    data = summary[name] = {
        "face": face, "asset": {"sha256": COLLISION_SHA,
                               "collider": "COL_00_Floor01", "stage": 0},
        "requested": {"xy": request, "frames_per_pulse": 1, "pulse_count": SAMPLED_POLLS},
        "verdict": "UNQUALIFIED",
    }
    common.stop(ctx)
    try:
        with common.take(ctx, key, data, cap=98) as cue:
            try:
                data["native_before"] = routes.native_state(ctx, fresh=("scene", "fighters"), cap=8)
                scene = data["native_before"]
                if scene["stage"] != 0 or scene["scene"]["class"] != "training":
                    raise Unqualified("This is not ordinary stock Battlefield Training")
                data["sentinel"] = sentinel = placement.place_air_sentinel(ctx)
                data["route"] = [placement.aim(ctx, xy) for xy in waypoints]
                cue(f"{name}: reach the finite face with an ordinary inward stick")
                ctx.stick(*approach, approach_ms)
                first = editor.placement(ctx, 1)
                data["resting_raw"] = samples = []
                for _ in range(4):
                    offset = input_log.stat().st_size
                    ctx.stick(*approach, 115)
                    samples.append(observed_block(ctx, input_log, offset, first["boot"]))
                data["resting"] = rest = measured_rest(face, [sample["xy"] for sample in samples])
                data["before_still"] = common.still(ctx, key + "-resting-contact")

                data["stroke_raw"] = stroke = []
                segment = f"face-slide-{name}-poll"
                for index in range(SAMPLED_POLLS):
                    cue(f"{name}: one inward/tangential native poll {index + 1}, then neutral")
                    stroke.append({"segment": segment})
                    sampled_poll(ctx, input_log, segment, request, first["boot"], stroke[-1])
                    if index == 0:
                        data["first_after_still"] = common.still(ctx, key + "-first-poll")
                time.sleep(1.05)
                offset = input_log.stat().st_size
                data["settled_after"] = settled = observed_block(ctx, input_log, offset, first["boot"])
                data["settled_still"] = common.still(ctx, key + "-settled")
                direction = math.copysign(1., dot(request, face["tangent"]))
                data["count_samples"] = counts(first, *(sample["block"] for sample in samples),
                                               *(sample["block"] for sample in stroke), settled["block"])
                survived = all(count == 1 for count in data["count_samples"])
                data["motion"] = motion = verdict(face, rest, stroke, direction, survived)
                motion["settled"] = project(face, settled["xy"])
                motion["issues"].extend("settled: " + issue for issue in
                                        check_contact(motion["settled"], rest["open_side_bound"]))
                if settled["xy"] != stroke[-1]["xy"]:
                    motion["issues"].append("cursor moved after the last neutral poll")
                data["verdict"] = motion["verdict"] = "FAIL" if motion["issues"] else "PASS"
                if survived:
                    cue(f"{name}: native Save and Plus verify the unchanged sentinel")
                    data["saved"] = editor.save_native(ctx, key + "-sentinel")
                    kept = [placement.exact_identity(xy) for xy in data["saved"]["layout"]["targets"]]
                    data["sentinel_same_xy"] = kept == [sentinel["identity"]]
                    data["ready"] = common.fresh_ready(ctx, 1)
                    data["ready_still"] = common.still(ctx, key + "-ready-sentinel")
                    if not data["sentinel_same_xy"]:
                        data["motion"]["issues"].append("saved sentinel coordinate changed")
                        data["verdict"] = data["motion"]["verdict"] = "FAIL"
                data["native_after"] = routes.native_state(ctx, fresh=("scene", "fighters"), cap=8)
            except Unqualified as error:
                data["qualification_error"] = str(error)
    finally:
        common.save(ctx, key + "-judgement", data)
        common.stop(ctx)


def run(ctx):
    placement.stock_floor(ctx)
    log = routes.instance_path(ctx, "bridge_log")
    data = {"target": ctx.runner.plan["target"]["plugin"], "faces": {},
            "frame_interval": "One active P1 game poll, then neutral on the next frame. Each CRC-checked "
                              "cursor sample follows that neutral and precedes the next active poll."}
    try:
        with placement.input_watch(ctx, log):
            for definition in FACES:
                ctx.check_stop()
                take_face(ctx, definition, log, data["faces"])
    finally:
        common.save(ctx, "v051-native-face-slide-summary", data)
    outcomes = {name: witness["verdict"] for name, witness in data["faces"].items()}
    if len(outcomes) != len(FACES) or any(value != "PASS" for value in outcomes.values()):
        raise RuntimeError(f"Top, side, L1 verdicts: {outcomes}")
    return data
