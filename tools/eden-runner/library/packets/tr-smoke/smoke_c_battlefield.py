"""Native Battlefield c-first placement matrix. No fixture writes or diagnostics."""
from contextlib import contextmanager
from pathlib import Path
import configparser
import json
import math
import re
import sys
import time

from console_fixtures import session_root
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import c_predicates as checks
from c_predicates import f32, identity as exact_identity
import editor_hooks as editor
import face_depth as faces
import menu_steps as menu
import smoke_terrain as terrain
import smoke_common as common

# Exact native Battlefield L11 Y recovered from the retained stage contour.
PLATFORM_Y = checks.L11[0][1]
# Native Fixed camera, same 1920x1080 Battlefield scene, retained f681 proof.
REFERENCE = dict(origin=(0.0, -172.26312255859375), scale=(6.890124320983887, 6.801440238952637),
                 half=(960, 540), visible=(-139.32985172362103, -54.06750107651237,
                                           139.32985172362103, 104.72239665936934),
                 blast=(-240., -140.00003051757812, 240., 192.00009155273438),
                 source="f681163dc Battlefield fixed-camera calibration, 1920x1080")
SETTINGS = {"practice_cpu":[0,1], "btt_start_save":[1,0], "btt_hit_streak":[1,0], "btt_projectiles":[0,1]}

def reference_pixel(point):
    canvas = [u * s + o for u, s, o in zip(point, REFERENCE["scale"], REFERENCE["origin"])]
    hx, hy = REFERENCE["half"]
    offscreen = abs(canvas[0]) > hx or abs(canvas[1]) > hy
    if offscreen:
        canvas = [max(-half + pad, min(half - pad, v))
                  for v, half, pad in zip(canvas, (hx, hy), (40, 90))]
    return {"kind": "edge pointer" if offscreen else "crosshair",
            "predicted_same_fixed_pose": [hx + canvas[0], hy - canvas[1]]}


def press_a(ctx):
    return ctx.call("input.button", {"button": "a", "state": "tap",
                                    "duration_ms": 62, "lease_ms": 550})


def aim(ctx, target, renew=lambda: None, tolerance=.95):
    strokes = []
    for _ in range(24):
        xy = editor.cursor(ctx)
        dx, dy = (goal - here for goal, here in zip(target, xy, strict=True))
        dist = max(abs(dx), abs(dy))
        if dist <= tolerance:
            return {"xy": xy, "inputs": strokes}
        renew()
        power = .84 if dist > 8 else .51
        x, y = power * dx / dist, power * dy / dist
        lease = min(340, max(18, round(dist * 1000 / (122 * power))))
        ctx.stick(x, y, lease)
        strokes.append({"before": xy, "stick": [x, y], "duration_ms": lease})
    raise RuntimeError(f"cursor did not reach {target}: {strokes[-5:]}")


def wait_floor(ctx, *, near_spawn=False):
    native = routes.wait_native(ctx, lambda s: (
        s.get("stage") == 0 and (p := s.get("fighters", {}).get(0, {})).get("kind") == 8
        and p.get("situation") == 0 and abs(p.get("y", 999)) < 1
        and (not near_spawn or abs(p.get("x", 999) + 40) < 3)),
        cap=9, fresh=("scene", "fighters"))
    return native["fighters"][0]


def stock_floor(ctx):
    p = editor.player(ctx)
    if p["situation"] != 0 or abs(p["y"]) >= 1 or abs(p["x"] + 40) >= 3:
        common.stop(ctx)
        routes.play(ctx, "reset-lra")
        # Stock reset can put Pikachu on the left pass-through platform.
        grounded = routes.wait_native(ctx, lambda s: (
            s.get("stage") == 0 and (q := s.get("fighters", {}).get(0, {})).get("kind") == 8
            and q.get("situation") == 0 and abs(q.get("x", 999) + 40) < 3),
            cap=9, fresh=("scene", "fighters"))["fighters"][0]
        if grounded["y"] > 8:
            ctx.stick(0, -1, 135)
        return wait_floor(ctx, near_spawn=True)
    return p


def witness_settings(ctx, scene="training"):
    current = routes._current_settings(ctx, 8)["menu"]
    actual = {key: current.get(key) for key in SETTINGS}
    if actual != SETTINGS:
        raise RuntimeError(f"native placement settings differ: {actual}")
    stills = {}
    for key in ("btt_hitboxes", "btt_run_settings"):
        if scene == "lobby":
            routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", key], then="press")
        else:
            menu.action(ctx, key, "btt_projectiles" if key == "btt_hitboxes" else "btt_start_save")
        stills[key] = common.still(ctx, f"{scene}-{key}-labelled-values")
    if scene == "lobby":
        routes.tr_menu_in_room(ctx, then="close")
    else:
        routes.tr_close(ctx)
    return {"readback": actual, "stills": stills}


PLATFORM = (checks.L11[0][0], checks.L11[1][0], PLATFORM_Y)
RADIUS = checks.RADIUS
READY = {"game": "btt", "phase": "ready", "score": 0, "attempt.frames": 0}


def position(block):
    return [float(block["values"][f"wizard.{axis}"]) for axis in ("x", "y")]


def distance_platform(point):
    x = max(PLATFORM[0], min(point[0], PLATFORM[1]))
    return math.hypot(point[0] - x, point[1] - PLATFORM[2])


def place_air_sentinel(ctx):
    common.empty_course(ctx)
    aim(ctx, (0, 72))
    before = editor.placement(ctx, 0)
    at = position(before)
    command = press_a(ctx)
    after = editor.placement(ctx, 1)
    return {"before": before, "xy": at, "a": command, "after": after,
            "identity": exact_identity(at), "still": common.still(ctx, "sentinel-t1")}


def press_and_check(ctx, cue, name, sentinel, *, delta, expected_status, qualify=lambda at: True, release_after_first=None):
    data = {"name": name, "expected_count_delta": delta, "expected_hud_text": expected_status,
            "manual_verbatim_status": None, "sentinel": sentinel}
    try:
        before = editor.placement(ctx, 1)
        at = position(before)
        data.update(before=before, logical_xy=at,
                    platform_height_error=f32(at[1]) - PLATFORM[2],
                    platform_distance=distance_platform(at), reference_cursor=reference_pixel(at))
        data["before_still"] = common.still(ctx, name + "-a-before")
        if not qualify(at):
            data["qualification"] = "failed: observed XY falls outside the named case"
            raise RuntimeError(f"{name}: actual position {at} does not qualify")
        if editor.cursor(ctx) != at:
            raise RuntimeError(f"{name}: native cursor changed before A")
        cue(f"{name}: physical A at actual {at}")
        data["a_issued_ns"] = time.time_ns()
        data["input_a"] = press_a(ctx)
        data["a_return_monotonic_ns"] = time.monotonic_ns()
        data["first"] = editor.placement(ctx)
        if release_after_first is not None:
            release_after_first()
        data["first_still"] = common.still(ctx, name + "-a-first")
        remaining = 1.06 - (time.monotonic_ns() - data["a_return_monotonic_ns"]) / 1e9
        if remaining > 0:
            time.sleep(remaining)
        data["settled"] = editor.placement(ctx)
        data["settled_monotonic_ns"] = time.monotonic_ns()
        data["settled_still"] = common.still(ctx, name + "-a-settled")
        data["saved"] = editor.save_native(ctx, "next-c-" + name)
        keeps = data["saved"]["layout"]["targets"]
        data["saved_ordered_coordinate_identities"] = keeps
        data["required_ready_identities"] = [{"hud_slot": f"T{i}", "saved_xy": xy}
                                              for i, xy in enumerate(keeps, start=1)]
        routes.play(ctx, "tap-plus1")
        data["ready"] = common.observe(ctx, **READY)
        data["ready_still"] = common.still(ctx, name + "-plus-ready")
        time.sleep(1.05)
        data["ready_held"] = common.observe(ctx, **READY)
        data["ready_held_still"] = common.still(ctx, name + "-plus-ready-after-one-second")
        counts = [int(data[item]["values"]["target.count"] if item in ("first", "settled")
                      else data[item]["target.count"]) for item in ("first", "settled", "ready", "ready_held")]
        want = [sentinel["identity"]] + ([exact_identity(at)] if delta else [])
        exact_keeps = [exact_identity(xy) for xy in keeps]
        data["counts_first_settled_ready_held"] = counts
        data["coordinate_count_checks_pass"] = checks.surviving(counts, keeps, want)
        data["qualification"] = "actual position tested; HUD text and Ready identities need visual read"
        if not data["coordinate_count_checks_pass"]:
            raise RuntimeError(f"{name}: survival mismatch counts={counts} expected_xy={want} actual={keeps}")
        return data
    finally:
        common.save(ctx, name + "-next-c-point", data)



def release_motion(ctx, scene="training"):
    if scene == "training":
        common.stop(ctx)
        common.configure_settings(ctx, values=SETTINGS)
        witness_settings(ctx)
        stock_floor(ctx)
    elif scene != "lobby":
        raise ValueError(scene)
    data = {}
    with common.take(ctx, "next-c-" + scene + "-motion", data, cap=95) as cue:
        sentinel = place_air_sentinel(ctx)
        aim(ctx, (-52, 9))
        data["floor_push_start"] = editor.cursor(ctx)
        cue("straight down input pushes into the mapped Battlefield floor")
        ctx.stick(0, -1, 300)
        data["floor_stop"] = editor.cursor(ctx)
        data["floor_stop_still"] = common.still(ctx, "next-c-floor-stop")
        ctx.stick(0, -1, 170)
        data["floor_repeated_inward"] = editor.cursor(ctx)
        cue("continued inward input with a left tangent")
        ctx.stick(-.76, -.64, 170)
        data["floor_slide"] = editor.cursor(ctx)
        data["floor_slide_still"] = common.still(ctx, "next-c-floor-diagonal-slide")
        first = data["floor_stop"]
        depth = data["finite_face_strokes"] = {
            "floor_inward": faces.certify("floor", first, reference=data["floor_push_start"])}
        depth["floor_repeated_inward"] = faces.certify("floor", data["floor_repeated_inward"],
                                                       reference=first)
        slide = faces.certify("floor", data["floor_slide"], reference=first, along_limit=None)
        depth["floor_diagonal_slide"] = slide
        if slide["along_signed_offset"] > -5:
            raise RuntimeError(f"diagonal input did not advance tangentially on the floor: {slide}")
        cue("go above the top edge and outside the side wall")
        aim(ctx, (-93, 8))
        aim(ctx, (-93, -4))
        data["wall_push_start"] = editor.cursor(ctx)
        ctx.stick(1, 0, 270)
        data["wall_stop"] = editor.cursor(ctx)
        data["wall_stop_still"] = common.still(ctx, "next-c-wall-stop")
        depth["wall_inward"] = faces.certify("wall", data["wall_stop"], reference=data["wall_push_start"])
        cue("repeat the inward stick on the same wall face")
        ctx.stick(1, 0, 160)
        data["wall_repeated_inward"] = editor.cursor(ctx)
        depth["wall_repeated_inward"] = faces.certify("wall", data["wall_repeated_inward"],
                                                      reference=data["wall_stop"])
        if scene == "lobby":
            cue("retreat to reachable open air outside the stage wall")
            aim(ctx, (-96, 10))
            data["open_air_a"] = press_and_check(ctx, cue, "lobby-open-air", sentinel,
                delta=1, expected_status="no refusal", qualify=lambda xy: xy[0] < -90 and xy[1] > 6)
            return data
        cue("retreat, round the left exterior, and cross under the solid stage")
        for name, xy in (("exterior", (-94, -4)), ("down_exterior", (-94, -49)),
                         ("beneath_left", (-38, -49)), ("beneath_right", (28, -49))):
            data[name] = aim(ctx, xy)
            data[name]["still"] = common.still(ctx, "next-c-" + name)
        cue("Push up and right into the finite lower-left slanted face, then repeat")
        data["underside_seed"] = aim(ctx, (-88, -17))
        normal = (.732835713, .680405627)
        ctx.stick(*normal, 240)
        below_stop = editor.cursor(ctx)
        depth["underside_inward"] = faces.certify("slope", below_stop,
            reference=data["underside_seed"]["xy"])
        ctx.stick(*normal, 130)
        depth["underside_repeated_inward"] = faces.certify("slope", editor.cursor(ctx),
            reference=below_stop)
        data["underside_stop_still"] = common.still(ctx, "next-c-underside-stop")
        aim(ctx, (-94, -21))
        aim(ctx, (-94, -49))
        aim(ctx, (28, -49))
        data["below_a"] = press_and_check(ctx, cue, "below-solid-open-air", sentinel,
                                           delta=1, expected_status="no refusal",
                                           qualify=lambda xy: abs(xy[0]) < 40 and xy[1] < -42)
    return data


STROKES = (
    ("diagonal", -.84, -.6426747305980168, (-26023, -19910)),
    ("down", 0., -1., (0, -32767)),
    ("left", -1., 0., (-32767, 0)),
)
NPAD = re.compile(r"input slot=0 src=npad .*? lx=(-?\d+) ly=(-?\d+).*? frame=(\d+)")


def physical_pulse(lines, expected):
    observed = [tuple(map(int, m.groups())) for line in lines if (m := NPAD.search(line))]
    return any((x, y) == expected and any(
        (rx, ry) == (0, 0) and release > frame for rx, ry, release in observed[i+1:])
        for i, (x, y, frame) in enumerate(observed))


def signed_motion(face, before, after):
    (ax, ay), (bx, by) = face
    length = math.hypot(bx - ax, by - ay)
    ux, uy = (bx - ax) / length, (by - ay) / length
    dx, dy = after[0] - before[0], after[1] - before[1]
    return {"outward": ux * dy - uy * dx, "along": ux * dx + uy * dy}


def input_lines(log, mark):
    with log.open("rb") as stream:
        stream.seek(mark)
        return stream.read().decode(errors="replace").splitlines()


@contextmanager
def input_watch(ctx, log):
    mark = log.stat().st_size
    routes.bridge_v2(ctx, "input_watch on")
    try:
        deadline = time.monotonic() + 4
        while not any("req input_watch result=ok on=true" in line for line in input_lines(log, mark)):
            ctx.check_stop()
            if time.monotonic() >= deadline:
                raise RuntimeError("No native guest input-watch admission")
            time.sleep(.05)
        yield
    finally:
        routes.bridge_v2(ctx, "input_watch off")


def signed_outward(ctx):
    common.stop(ctx)
    stock_floor(ctx)
    data = {"strokes": []}
    log = routes.instance_path(ctx, "bridge_log")

    with common.take(ctx, "v051-signed-outward", data, cap=110) as cue:
        data["sentinel"] = place_air_sentinel(ctx)
        aim(ctx, (-93, 8))
        aim(ctx, (-93, -17))
        with input_watch(ctx, log):
            for label, x, y, expected in STROKES:
                stroke = {"label": label, "requested_words": expected}
                data["strokes"].append(stroke)
                stroke["seed"] = aim(ctx, (-88, -17))
                cue("Push into the finite lower-left face, then repeat the inward stroke")
                normal = (.732835713, .680405627)
                ctx.stick(*normal, 240)
                near = checks.identity(editor.cursor(ctx))
                stroke["contact"] = faces.certify("slope", near,
                    reference=stroke["seed"]["xy"], along_limit=None)
                ctx.stick(*normal, 130)
                stroke["before"] = editor.placement(ctx, 1)
                before = checks.identity(position(stroke["before"]))
                stroke["repeated_contact"] = faces.certify("slope", before, reference=near)
                stroke["before_still"] = common.still(ctx, "v051-slope-before-" + label)
                cue("Ordinary outward stroke: " + label)
                offset = log.stat().st_size
                ctx.stick(x, y, 147)
                time.sleep(.24)
                stroke["after"] = editor.placement(ctx, 1)
                after = checks.identity(position(stroke["after"]))
                lines = [line for line in input_lines(log, offset) if "input slot=0 " in line]
                stroke["native_guest_slot_0_words"] = lines
                stroke["physical_pulse"] = physical_pulse(lines, expected)
                stroke["motion"] = signed_motion(stroke["contact"]["face"], before, after)
                stroke["after_still"] = common.still(ctx, "v051-slope-after-" + label)
            if not all(stroke["physical_pulse"] and stroke["motion"]["outward"] > 0
                       for stroke in data["strokes"]):
                raise RuntimeError("An authenticated outward stroke did not move openward; see raw witness")
    common.stop(ctx)
    return data



def snap_button(ctx, *, gamecube_supplement=False):
    if routes.on_switch(ctx):
        from parity_admission import verify_pad
        admitted = json.loads((session_root(ctx.runner) / "journal.json").read_bytes())["pad"]
        expected_mode = admitted["mode"]
        if gamecube_supplement:
            if not any(row["id"] == "c-gamecube" for row in ctx.runner.plan["rows"]):
                raise RuntimeError("GameCube qualification was not scheduled for this session")
            expected_mode = "gc"
        live = verify_pad(ctx.call("status"), admitted["fw"], expected_mode)
        mode = live["mode"]
    else:
        profile = Path(ctx.instance["profile"])
        controls = configparser.ConfigParser(interpolation=None, strict=False)
        with (profile / "user/config/qt-config.ini").open(encoding="utf-8-sig") as stream:
            controls.read_file(stream)
        # Settings::ControllerType in Eden: ProController=0, GameCube=5.
        mode = {"0": "pro", "5": "gc"}.get(controls.get("Controls", "player_0_type"))
    if mode not in ("pro", "gc"):
        raise RuntimeError(f"Unqualified controller for the snap row: {mode}")
    return "l" if mode == "pro" else "zr"  # gc_r is the firmware alias for zr.


def engage_snap(ctx):
    # GameCube R tap belongs to Target options. Move while held on both
    # layouts; single-axis input preserves the independent modifier lease.
    ctx.stick(.50, 0., 45)


def aim_platform_exact(ctx, button):
    aim(ctx, (-43., PLATFORM_Y + 1.))
    before = editor.cursor(ctx)
    with editor.hold_button(ctx, button):
        engage_snap(ctx)
        until = time.monotonic() + 4
        while time.monotonic() < until:
            held = editor.placement(ctx, 1)
            snapped = position(held)
            if checks.exact_l11(snapped):
                break
            time.sleep(.05)
        else:
            raise RuntimeError(f"Snap did not reach exact native L11: {snapped}")
    # Release at neutral. An unchanged XY must be observed on a later native frame.
    until = time.monotonic() + 4
    while time.monotonic() < until:
        after = editor.placement(ctx, 1)
        if int(after["frame"]) > int(held["frame"]):
            break
        time.sleep(.05)
    else:
        raise RuntimeError("Native placement frame did not advance after releasing snap")
    released = position(after)
    if exact_identity(snapped) != exact_identity(released):
        raise RuntimeError(f"The released cursor left the snapped point: {snapped} -> {released}")
    return {"before": before, "snapped": snapped, "released": released,
            "hold_frame": held["frame"], "release_frame": after["frame"]}


def platform_cases(ctx):
    modifier = snap_button(ctx)
    common.stop(ctx)
    data = {"p1": stock_floor(ctx), "face": PLATFORM, "cases": [], "offset_travel": {}}
    labels = ("platform-exact-l11", "platform-free-plus-one", "platform-free-minus-one",
              "platform-finite-tip", "disc-spacing")
    with common.take(ctx, "next-c-training-platforms", data, cap=155) as cue:
        for name in labels:
            sentinel = place_air_sentinel(ctx)
            if name == labels[0]:
                data["exact"] = aim_platform_exact(ctx, modifier)
                qualify = checks.exact_l11
            elif name in labels[1:3]:
                sign = 1 if name == labels[1] else -1
                path = data["offset_travel"][name] = {}
                path["from"] = aim(ctx, (-43, 15 if sign > 0 else 33))
                path["across"] = aim(ctx, (-43, 33 if sign > 0 else 15))
                if not checks.crosses_l11(path["from"]["xy"], path["across"]["xy"], sign):
                    raise RuntimeError(f"{name}: free stick never crossed finite L11")
                # Establish a reproducible grid origin, then use an ordinary
                # unmodified D-pad input for the exact +1 or -1 placement.
                path["origin"] = aim_platform_exact(ctx, modifier)
                path["last_step"] = routes.play(ctx, editor.STEP_NAMES[1, sign > 0], among=editor.STEPS)
                qualify = lambda at, sign=sign: checks.offset_l11(at, sign)
            elif name == labels[3]:
                aim(ctx, (-61.4, 25.5))
                qualify = checks.overlaps_l11_tip
            else:
                aim(ctx, (2, 72))
                qualify = lambda at: 0 < math.dist(at, sentinel["xy"]) < 2 * RADIUS
            data["cases"].append(press_and_check(ctx, cue, name, sentinel,
                delta=int(name != labels[-1]),
                expected_status="Too close to another target" if name == labels[-1] else "no refusal",
                qualify=qualify))
            common.stop(ctx)
        checks.assert_placements(data["cases"], labels)
    return data


def arrow_cases(ctx):
    common.stop(ctx)
    data = {"cases": []}
    with common.take(ctx, "next-c-training-border-arrows", data, cap=155) as cue:
        reference = REFERENCE["visible"]
        for name, lead, xy, axis, limit in (
            ("left", (-103, 72), (-170, 72), 0, reference[0]),
            ("right", (100, 72), (170, 72), 0, reference[2]),
            ("top", (-100, 72), (-94, 120), 1, reference[3]),
            ("bottom", (-94, 10), (-94, -87), 1, reference[1]),
        ):
            sentinel = place_air_sentinel(ctx)
            aim(ctx, lead)
            data[name + "_in_view"] = {"xy": editor.cursor(ctx),
                "still": common.still(ctx, name + "-ordinary-visible-cursor")}
            cue(f"steer the logical cursor beyond the {name} edge")
            aim(ctx, xy)
            if name == "left":
                before_menu = editor.placement(ctx, 1)
                cue("Open and close the ordinary menu over the gold arrow; film the entire fade")
                data["menu_open"] = routes.tr_open(ctx, cap=9)
                time.sleep(.72)
                data["menu_close"] = routes.tr_close(ctx, cap=9)
                time.sleep(.62)
                after_menu = editor.placement(ctx, 1)
                if position(before_menu) != position(after_menu):
                    raise RuntimeError("Logical cursor moved across the menu fade")
                data["after_menu_pose"] = after_menu
            data["cases"].append(press_and_check(ctx, cue, "arrow-" + name, sentinel,
                delta=1, expected_status="no refusal",
                qualify=lambda at: at[axis] > limit if name in ("right", "top") else at[axis] < limit))
            common.stop(ctx)
        checks.assert_placements(data["cases"], ["arrow-" + k for k in ("left", "right", "top", "bottom")])
    common.configure_settings(ctx, values={"practice_cpu": [1, 0], "btt_start_save": [1, 0]})
    routes.tr_close(ctx)
    return data
