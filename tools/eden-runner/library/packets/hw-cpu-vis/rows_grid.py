"""Native same-report launch tests with exact same-report Smash onset."""
from functools import partial
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

from film import NATIVE_MP4_MAX_SECONDS
from native import action_button, action_positions, approach, observe, play, restoring, roles, select_train, state, taking
from rows_cpu import mash, quiet_options
import predicates as p
import routes


STOCK_PAUSE = {"screen": "pause", "pause.open": "yes", "pause.panel": "base"}
CPU_DAMAGE = {**STOCK_PAUSE, "focus.id": "cpu_damage", "focus": "pause.cpu_damage"}
CPU_COUNT = {**STOCK_PAUSE, "focus.id": "cpu_count"}


def restore_stock_count_focus(ctx):
    from_damage = state(ctx, "ssbu.ui", CPU_DAMAGE)
    play(ctx, "main-menu-up")
    return {"before": from_damage, "after": state(ctx, "ssbu.ui", CPU_COUNT)}


def stock_cpu_damage(ctx, read, desired):
    original = read()
    current = round(original[1]["dmg"])
    if abs(original[1]["dmg"] - desired) < .02:
        return {"before": original, "after": original, "changes": []}
    changes = []
    for _ in range(2):
        direction = "right" if desired > current else "left"
        if not changes:
            taps = 1
        else:
            increment = abs(changes[-1]["to"] - changes[-1]["from"])
            p.require(increment > 0 and abs(desired - current) % increment == 0,
                      "stock damage increment did not qualify")
            taps = abs(desired - current) // increment
        p.require(1 <= taps <= 100, "stock damage change exceeded the bounded route")
        ctx.press("plus", 100)
        stock = state(ctx, "ssbu.ui", STOCK_PAUSE)
        from_count = stock.get("focus.id") == "cpu_count" and stock.get("focus.index") == "0"
        focus = None
        focus_restore = None
        try:
            if from_count:
                play(ctx, "main-menu-down")
            focus = state(ctx, "ssbu.ui", CPU_DAMAGE)
            for _ in range(taps):
                routes.play(ctx, f"main-menu-{direction}", among=("main-menu-right", "main-menu-left"))
        finally:
            try:
                if from_count and focus is not None:
                    focus_restore = restore_stock_count_focus(ctx)
            finally:
                ctx.press("plus", 100)
                state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no"})
        after = read()
        value = round(after[1]["dmg"])
        changes.append({"focus": focus, "focus_restore": focus_restore, "direction": direction,
                        "taps": taps, "from": current, "to": value})
        if abs(after[1]["dmg"] - desired) < .02:
            return {"before": original, "after": after, "changes": changes}
        current = value
    raise RuntimeError(f"stock CPU Damage did not reach {desired}: {changes}")


SMASH_SEGMENTS = (
    "cpu-smash-up", "cpu-smash-right",
    "cpu-smash-up-a", "cpu-smash-up-b", "cpu-smash-up-x", "cpu-smash-up-y",
    "cpu-smash-up-l", "cpu-smash-up-r", "cpu-smash-up-zl", "cpu-smash-up-zr",
    "cpu-smash-right-a", "cpu-smash-right-b", "cpu-smash-right-x", "cpu-smash-right-y",
    "cpu-smash-right-l", "cpu-smash-right-r", "cpu-smash-right-zl", "cpu-smash-right-zr",
)


def smash_segment(axis, physical_attack):
    name = f"cpu-smash-{axis}" + (f"-{physical_attack}" if physical_attack else "")
    p.require(name in SMASH_SEGMENTS, "no sealed same-report segment for measured Attack")
    return name


def smash_trial(ctx, read, proof, mark, label, damage, axis, seconds):
    play(ctx, "reset-lra")
    time.sleep(.55)
    approach(ctx, read, distance=8)
    setting = stock_cpu_damage(ctx, read, damage)
    proof.setdefault("stock_damage", {})[label] = setting
    samples = proof["samples"][label] = [setting["after"]]
    p.require(gap_is_smash_ready(samples[0]), "stock pause changed grounded, facing Smash spacing")
    button = action_button(ctx, "attack") if routes.on_switch(ctx) else None
    segment = smash_segment(axis, button)
    pin = ctx.runner.plan["segments"][segment]["sha256"]
    mark(f"{label}; {axis} + Attack on the same report, held six reports")
    ctx.play(segment, among=SMASH_SEGMENTS)
    observe(ctx, samples, partial(action_positions, ctx, samples[0]), seconds)
    status = 0x35 if axis == "up" else 0x2f
    active = [pair[0]["frame"] for pair in samples if pair[0]["status"] == status]
    p.require(active, f"native fighter never reported active {axis} Smash (status {status})")
    proof.setdefault("gestures", {})[label] = {
        "segment": segment, "sha256": pin, "attack_button": button or "a",
        "native_status": status, "native_frames": active,
    }
    return samples


def gap_is_smash_ready(pair):
    p1, cpu = pair
    return (5 < cpu["x"] - p1["x"] < 10 and p1["lr"] > 0 and abs(p1["y"] - cpu["y"]) < 2
            and p1["situation"] == cpu["situation"] == 0)


def grid_cpu(ctx, comparator):
    pair = ("Mario", "Mario")
    read = partial(roles, ctx, "Training", pair)
    select_train(ctx, "Training", pair)
    recording_seconds = NATIVE_MP4_MAX_SECONDS if comparator == "di" else 400
    try:
        with taking(ctx, "cpu-grid-" + comparator, recording_seconds) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            baseline = read()[1]["dmg"]
            p.require(abs(baseline - round(baseline)) < .02, "non-integer stock CPU damage outside the portable fixture")
            try:
                if comparator == "air-dodge":
                    mash(adjust, (0,), (3,))
                    for label, pick in (("Neutral", 8), ("Up", 2)):
                        adjust("air_dodge_dir", (pick,), "direction")
                        smash_trial(ctx, read, proof, mark, label, 40, "up", 3.5)
                    proof["gate"] = p.air_dodge(proof["samples"]["Neutral"], proof["samples"]["Up"])
                elif comparator == "di":
                    proof["gate"] = []
                    for repeat in range(1, 4):
                        for label, picks in (("Default", ()), ("Up", (2,))):
                            adjust("di_state", picks, "direction")
                            smash_trial(ctx, read, proof, mark, f"{label} launch {repeat}", 80, "right", 2.7)
                        proof["gate"].append(p.di_launch(proof["samples"][f"Default launch {repeat}"],
                                                        proof["samples"][f"Up launch {repeat}"]))
                    proof["visual_review"] = "Confirm the blue direction-grid artwork independently."
                else:
                    tech_trial(ctx, read, proof, mark, adjust, comparator)
                proof["review_still"] = str(ctx.shot(f"after-{comparator}-controls"))
            finally:
                play(ctx, "reset-lra")
                time.sleep(.55)
                proof["stock_damage_restore"] = stock_cpu_damage(ctx, read, round(baseline))
    finally:
        select_train(ctx)
    return proof


def tech_trial(ctx, read, proof, mark, adjust, comparator):
    proof["gate"] = {}
    recovery = "getup" if comparator == "getup" else "roll"
    adjust("tech_state", (0 if recovery == "getup" else 1,))
    adjust("miss_tech_state", (1,))
    for hide in ((False, True) if comparator == "hide" else (False,)):
        adjust("tech_hide", (0 if hide else 1,), "toggle")
        label = "Roll, Hide On" if hide else "Roll, Hide Off" if recovery == "roll" else "No Tech; Getup Attack"
        samples = smash_trial(ctx, read, proof, mark, label, 50, "up", 2.7)
        proof["gate"][label] = p.floor_recovery(samples, recovery)
    if comparator == "hide":
        proof["visual_review"] = "Compare actual CPU body and marker during status 104 and after recovery."
