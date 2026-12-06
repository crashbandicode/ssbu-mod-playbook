"""Measure player delay, CPU timing and the lifetime of a connected tether."""
from contextlib import contextmanager
from functools import partial
from statistics import median
import time

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes
from native import (DISPLAY, P1_CPU, action_positions,
                    normal_speed, observe, reset, restoring, roles, select_train, settings, speed, state, taking, tap_action)
from predicates import coherent, require
from rows_cpu import mash, quiet_options, YES_NO
from rows_display import idle


@contextmanager
def quarter(ctx):
    armed = False
    def remember_normal():
        nonlocal armed
        armed = True
    try:
        speed(ctx, "left", .25, on_open=remember_normal)
        yield
    finally:
        if armed:
            try:
                normal_speed(ctx, restore=True)
            except (RuntimeError, ValueError, OSError):
                # The previous press may have landed. Reopen and read its actual speed.
                normal_speed(ctx, restore=True)


def game_count(ctx):
    values = state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
    return int(values["cpu.1.ai_thinks"])


def jab_interval(ctx, mark, label):
    base = idle(ctx, partial(roles, ctx))
    mark(label)
    before = game_count(ctx)
    tap_action(ctx, "attack", 88)
    after = game_count(ctx)
    require(after >= before, "game counter moved backwards during input")
    last_idle = before
    last_read = after
    end = time.monotonic() + 5
    while time.monotonic() < end:
        lower = game_count(ctx)
        fighter = action_positions(ctx, base)[0]
        upper = game_count(ctx)
        require(last_read <= lower <= upper, "game counter moved backwards during Jab observation")
        last_read = upper
        if fighter["status"] == 0x27:
            return [max(0, last_idle - after), upper - before]
        require(fighter["status"] == 0, f"P1 left idle with status {fighter['status']} before Jab")
        last_idle = lower
    raise RuntimeError("no jab in the native observation interval")


def count_input(ctx, adjust, mark, label):
    trials = {}
    for delay in (0, 18):
        adjust("input_delay", (delay,), "number", DISPLAY, tuple(map(str, range(31))))
        samples = trials[delay] = []
        for _ in range(3):
            samples.append(jab_interval(ctx, mark, f"{label}: tap Attack with delay {delay}"))
            if max(lo for lo, _ in samples) >= min(hi for _, hi in samples):
                break
    def overlap(samples):
        lo, hi = max(lo for lo, _ in samples), min(hi for _, hi in samples)
        require(0 <= lo <= hi, f"{label}: inconsistent Jab intervals {samples}")
        return lo, hi
    control, delayed = overlap(trials[0]), overlap(trials[18])
    bounds = [delayed[0] - control[1], delayed[1] - control[0]]
    require(bounds == [18, 18], f"{label}: extra game frames inconclusive or incorrect: {bounds}, {trials}")
    return {"zero": trials[0], "eighteen": trials[18], "extra_frames": bounds}


def input_delay(ctx):
    with taking(ctx, "input-delay-frames", 240) as (proof, mark), restoring(ctx, proof) as adjust:
        normal_speed(ctx)
        proof["samples"]["x1"] = count_input(ctx, adjust, mark, "x1")
        with quarter(ctx):
            proof["samples"]["quarter"] = count_input(ctx, adjust, mark, "quarter speed")
    return proof


def jump(ctx, adjust, mark, label):
    # Start the jump only after finding a grounded, still CPU on this stage.
    base = idle(ctx, partial(roles, ctx))
    mash(adjust, (1,), (11,))
    trace = []
    try:
        mark(label)
        start = time.monotonic()
        end = start + 9
        while time.monotonic() < end:
            ctx.check_stop()
            lower = game_count(ctx)
            cpu = action_positions(ctx, base)[1]
            trace.append({"seconds_from_cue": time.monotonic() - start, "game_before": lower, "game_after": game_count(ctx), "cpu": cpu})
    finally:
        adjust("mash_state", ())
    ys = [sample["cpu"]["y"] for sample in trace]
    air = [sample["cpu"]["situation"] != 0 for sample in trace]
    require(ys and max(ys) > base[1]["y"] and any(not a and b for a, b in zip(air, air[1:]))
            and any(a and not b for a, b in zip(air, air[1:])), f"{label}: no takeoff and landing")
    return trace


def fast_fall(ctx):
    with taking(ctx, "fast-fall-delay-frames", 330) as (proof, mark), restoring(ctx, proof) as adjust:
        normal_speed(ctx)
        original = settings(ctx)
        require(original.get("fast_fall_delay_range", []) == [] and len(original["fast_fall_delay"]) == 31
                and all(weight in (0, 1) for weight in original["fast_fall_delay"]),
                "fast-fall comparison requires editable delay ticks without an inherited range or weights")
        quiet_options(adjust)
        adjust("mash_state", ())
        adjust("full_hop", (0,), "list", labels=YES_NO)
        adjust("fast_fall", (0,), "list", labels=YES_NO)
        def compare(label):
            for delay in (0, 10):
                adjust("fast_fall_delay", (delay,))
                cue = f"{label}, {delay} game frames after apex"
                proof["samples"][cue] = jump(ctx, adjust, mark, cue)
        compare("x1")
        with quarter(ctx):
            compare("quarter speed")
    return proof


def dodge_series(ctx, proof, mark, label):
    base = roles(ctx)
    mark(label)
    samples = []
    observe(ctx, samples, partial(action_positions, ctx, base), 8)
    proof.setdefault("states", {})[label] = [(cpu["frame"], cpu["status"]) for _, cpu in samples]
    starts = [(a[1]["frame"] + 1, b[1]["frame"]) for a, b in zip(samples, samples[1:])
              if a[1]["status"] != 31 and b[1]["status"] == 31]
    require(len(starts) >= 7, f"{label}: only {len(starts)} observed spot dodges")
    return [(b[0] - a[1], b[1] - a[0]) for a, b in zip(starts, starts[1:])]


def witness_dodge_reset(ctx, proof, mark, reset_point):
    read = partial(action_positions, ctx, roles(ctx))
    witness = proof["reset_witness"] = {"reset_point": reset_point}
    before = witness["before"] = idle(ctx, read)

    def at_reset_point(pair):
        return all((actor["x"], actor["y"]) == (reset_actor["x"], reset_actor["y"])
                   for actor, reset_actor in zip(pair, reset_point))

    require(at_reset_point(before), "fighters are not at their native reset points before the displacement")
    mark("Move P1 off the native reset point")
    ctx.stick(1 if before[0]["x"] < 0 else -1, 0, 250)
    displaced = witness["displaced"] = idle(ctx, read)
    require(displaced[0]["x"] != reset_point[0]["x"],
            "P1 did not move clear of the native reset point")
    mark("Press L+R+A to return P1 to the native reset point")
    restored = witness["restored"] = reset(ctx, read)
    coherent([before, displaced, restored])
    require(at_reset_point(restored), "L+R+A did not restore both native reset positions")


def dodge_staling(ctx):
    with taking(ctx, "dodge-staling-reset", 320) as (proof, mark), restoring(ctx, proof) as adjust:
        quiet_options(adjust)
        for label, pick in (("Off", 1), ("On", 0), ("Off after reset", 1)):
            adjust("mash_state", ())
            adjust("stale_dodges", (pick,), "toggle")
            if label == "Off after reset":
                witness_dodge_reset(ctx, proof, mark, reset_point)
            else:
                start = reset(ctx, partial(roles, ctx))
                if label == "Off":
                    reset_point = start
            mash(adjust, (3,), (16,))
            proof["samples"][label] = dodge_series(ctx, proof, mark, label)
        gaps = proof["samples"]
        def window(gaps):
            return (median(lo for lo, _ in gaps), median(hi for _, hi in gaps))
        fresh = [window(gaps[label][:3]) for label in ("Off", "Off after reset")]
        fresh.extend(window(gaps[label][-3:]) for label in ("Off", "Off after reset"))
        require(max(lo for lo, _ in fresh) <= min(hi for _, hi in fresh),
                f"fresh dodge intervals diverged before and after reset: {fresh}")
        early = window(gaps["On"][:3])
        late = window(gaps["On"][-3:])
        require(late[0] > max(early[1], *(hi for _, hi in fresh)),
                f"late On dodges did not slow relative to early On and both fresh series: {gaps}")
    return proof


def tether(ctx):
    pair = ("Samus", "Mario")
    read = partial(roles, ctx, "Training", pair)
    _, cpu = roles(ctx)
    original = settings(ctx)
    baseline_cpu = routes._roster_value({"menu": original}, "cpu_character", cpu["kind"])
    require(sum(baseline_cpu) == 1, "the roster route cannot restore inherited CPU form or weights")
    try:
        select_train(ctx, "Training", pair)
        with taking(ctx, "samus-tether-lifetime", 180) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            adjust("hitbox_vis", (1,), "checklist", DISPLAY)
            reset(ctx, read)
            ctx.stick(.60, 0, 250)
            base = idle(ctx, read)
            require(base[0]["x"] < base[1]["x"] and base[0]["lr"] > 0,
                    "Samus must face Mario before the grab")
            with quarter(ctx):
                base = idle(ctx, read)
                mark("Samus extends the tether toward Mario")
                samples = [base]
                tap_action(ctx, "grab", 180)
                observe(ctx, samples, partial(action_positions, ctx, base), 5)
                statuses = [a["status"] for a, _ in samples]
                require(55 in statuses and 56 in statuses[statuses.index(55)+1:],
                        "no connected grab followed by CATCH_PULL")
                pull = statuses.index(56, statuses.index(55) + 1)
                require(any(abs(b["x"] - a["x"]) < abs(base[1]["x"] - base[0]["x"]) and b["status"] in (65, 66)
                            for a, b in samples[pull:]),
                        "Mario did not move toward Samus in capture")
                proof["samples"]["grab_then_pull"] = samples
    finally:
        # An interrupted selection can still be on CSS without any position samples.
        routes.reach_training(ctx, p1=P1_CPU[0], cpu=P1_CPU[1], stage="Battlefield", cap=210)
        roles(ctx)
        if settings(ctx)["cpu_character"] != baseline_cpu:
            routes.set_cpu(ctx, "Link")
        require(settings(ctx)["cpu_character"] == baseline_cpu, "CPU selection did not return to its saved baseline")
        roles(ctx)
    return proof
