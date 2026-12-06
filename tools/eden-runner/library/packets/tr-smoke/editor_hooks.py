"""Read the live editor and drive its cursor with the bound controller."""
from contextlib import contextmanager
import math
import time
import harness
import routes
from course_io import save_native

QUIET = {"input_display_strip": [1, 0], "frame_advantage": [0, 1], "spacing_grader": [0, 1]}
PLACEMENT = {"game": "btt", "phase": "placing", "wizard.step": "targets", "score": 0}
STEP_NAMES = {(0,False):"main-menu-left", (0,True):"main-menu-right",
              (1,False):"main-menu-down", (1,True):"main-menu-up"}
STEPS = ("main-menu-left","main-menu-right","main-menu-down","main-menu-up")


def state(ctx, provider, expected=None, cap=5, *, fields=()):
    expected = expected or {}
    io = routes.BridgePickerIO(ctx)
    until = time.monotonic()+cap
    last = {}
    missing = []
    with routes.native_picker_io.ProviderWait(io, provider, until, expected, fields=fields) as wait:
        while (remaining := until-time.monotonic()) > 0:
            ctx.check_stop()
            try:
                block = io.read(provider, remaining).block
            except RuntimeError as error:
                if missing and routes.native_picker_io.no_reply(error, "state " + provider):
                    break
                raise
            if (block.get("schema") != provider+"/1" or block.get("filtered") or not block.get("boot")
                    or block.get("rev",0) < 1):
                raise RuntimeError(f"Incomplete native provider reply: {block}")
            boot = getattr(ctx.runner,"parity_boots",{})
            if ctx.on in boot and boot[ctx.on] != block["boot"]:
                raise RuntimeError("Parity rows crossed a guest boot")
            boot[ctx.on] = block["boot"]
            ctx.runner.parity_boots = boot
            remaining = until - time.monotonic()
            last = block["values"]
            if all(last.get(k) == str(v) for k,v in expected.items()):
                absent = [field for field in fields if last.get(field) in (None, "")]
                if not absent and remaining >= 0:
                    return block
                if absent:
                    missing = absent
            if remaining <= 0:
                break
            time.sleep(min(.05, remaining))
        if missing:
            raise harness.UnconfirmedBridgeState(f"{provider}.{missing[0]}", f"missing {missing}. {wait.report()}")
        raise RuntimeError(wait.report())


def placement(ctx, count=None, *, fields=("target.count",)):
    expected = dict(PLACEMENT)
    if count is not None:
        expected["target.count"] = count
    return state(ctx, "tr.practice", expected, fields=fields)


def player(ctx):
    native = routes.native_state(ctx, fresh=("fighters",), cap=6)
    p1 = native.get("fighters", {}).get(0)
    if not p1 or p1.get("kind") != routes.fighter_entry("Pikachu")["kind"]:
        raise RuntimeError(f"stock native Training P1 differs: {native!r}")
    return p1


def cursor(ctx):
    value = placement(ctx, fields=("wizard.x", "wizard.y"))["values"]
    xy = [float(value["wizard.x"]), float(value["wizard.y"])]
    if not all(map(math.isfinite, xy)):
        raise RuntimeError(f"native placement cursor unavailable: {value}")
    return xy


def steer(ctx, target, *, drawing=False, cap=28):
    notes = []
    for _ in range(cap):
        point = cursor(ctx)
        delta = [g - x for g, x in zip(target, point, strict=True)]
        axis = max(range(2), key=lambda i: abs(delta[i]))
        distance = abs(delta[axis])
        if distance <= .75:
            return {"xy": point, "pulses": notes}
        positive = delta[axis] > 0
        if distance <= 3.3 and not drawing:
            name = STEP_NAMES[axis, positive]
            routes.play(ctx, name, among=STEPS)
            notes.append({"from": point, "segment": name})
        else:
            power = .57 if distance <= 6 else 1
            duration = max(17, min(180, round(distance * (15 if drawing else 8) / power)))
            stick = [0, 0]
            stick[axis] = power if positive else -power
            ctx.stick(*stick, duration)
            notes.append({"from": point, "stick": stick, "duration_ms": duration})
    raise RuntimeError(f"native placement cursor could not reach {target}: {notes[-6:]}")


def place(ctx, target, count):
    position = steer(ctx, target)
    routes.play(ctx, "tap-a1")
    return {"cursor": position, "placement": placement(ctx, count)}


@contextmanager
def hold_button(ctx, button):
    ctx.call("input.button", {"button": button, "state": "press", "lease_ms": 9500})
    sent = time.monotonic()

    def renew():
        nonlocal sent
        if time.monotonic() - sent >= 6:
            ctx.call("input.button", {"button": button, "state": "press", "lease_ms": 9500})
            sent = time.monotonic()

    time.sleep(.06)
    try:
        yield renew
    finally:
        ctx.call("input.button", {"button": button, "state": "release"})


def hold_r(ctx):
    return hold_button(ctx, "r")
