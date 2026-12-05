"""Executable CPU rows. Only native role and effect observations qualify the run."""
from functools import partial
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

from native import CPU, P1_CPU, settings, state, tap, action_positions, approach, observe, reset, restoring, roles, select_train, speed, taking, tap_action
import predicates as p
import routes

YES_NO = ("Yes", "No", "Random")
STRENGTH = ("None", "Normal", "Medium", "High")
HITSTUN = (0,)


def mash(set_value, action, trigger=HITSTUN):
    set_value("mash_state", action)
    set_value("mash_triggers", trigger)
    set_value("follow_up", ())


def quiet_options(set_value):
    mash(set_value, ())
    set_value("hide_cpu", (1,), "toggle")
    set_value("crouch", (1,), "toggle")


def jab_from(ctx, proof, mark, label, baseline, seconds):
    samples = proof["samples"][label] = [baseline]
    mark(label)
    tap_action(ctx, "attack", 60)
    observe(ctx, samples, partial(action_positions, ctx, baseline), seconds)
    return samples


def jab_trial(ctx, proof, mark, label, read, *, seconds=2.5, distance=10, spacing=2):
    reset(ctx, read)
    start = approach(ctx, read, distance=distance, spacing=spacing)
    return jab_from(ctx, proof, mark, label, start, seconds)


def followup(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-hitstun-followup", 205) as (proof, mark), restoring(ctx, proof) as set_value:
        mash(set_value, (1,))
        set_value("follow_up", (6,))
        normal = routes.native_state(ctx, fresh=("speed",), cap=6)["speed"]
        p.require(abs(normal["ratio"] - 1) < .08, "need ordinary speed before the primary Hitstun trial")
        proof["ordinary_speed"] = normal
        trial = jab_trial(ctx, proof, mark, "x1: Jab; Jump then Neutral Air", read)
        ordinary = p.jab_air_observations(trial)
        proof["ordinary_statuses"] = ordinary
        if ordinary["jump_frame"] is None:
            reset(ctx, read)
            start = approach(ctx, read)
            p.require(abs(p.gap(start) - p.gap(trial[0])) <= 1,
                      "quarter-speed control did not match the ordinary Jab spacing")
            proof["quarter_speed"] = speed(ctx, "left", .25)
            try:
                qualified = read()
                fields = ("kind", "x", "y", "lr", "dmg", "status", "situation")
                p.require(all(before[key] == after[key] for before, after in zip(start, qualified) for key in fields),
                          "fighter poses changed while selecting quarter speed")
                slow = jab_from(ctx, proof, mark, "x¼ control: independently sample jump", qualified, 4)
                proof["quarter_statuses"] = p.jab_air(slow)
            finally:
                proof["restored_speed"] = speed(ctx, "right", 1)
        proof["gate"] = {"ordinary": ordinary, "quarter_control": proof.get("quarter_statuses")}
    return proof


def always_dodge(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-always-dodge", 135) as (proof, mark), restoring(ctx, proof) as set_value:
        mash(set_value, (3,), (16,))
        baseline = reset(ctx, read)
        proof["samples"]["dodge"] = trial = [baseline]
        mark("Hands off; stationary CPU spot dodge cycles")
        observe(ctx, trial, read, 7)
        proof["gate"] = p.repeated_dodge(trial)
    return proof


def close_jump(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-close-jump", 135) as (proof, mark), restoring(ctx, proof) as set_value:
        mash(set_value, (1,), (13,))
        proof["samples"]["far"] = far = [reset(ctx, read)]
        mark("Far control; hands off")
        observe(ctx, far, read, 2.8)
        mark("Walk into Close; no attack input")
        side = 1 if far[-1][0]["x"] < far[-1][1]["x"] else -1
        ctx.stick(side, 0, 610)
        ctx.stick(.55 * side, 0, 240)
        nearby = read()
        proof["samples"]["near"] = near = [nearby]
        p1, cpu = nearby
        if (p1["situation"] == cpu["situation"] == 0 and 16 < cpu["y"] - p1["y"] < 30
                and 3 < p.gap(nearby) < 15):
            mark("Jump from under the side platform to enter Close")
            tap_action(ctx, "jump", 155)
        observe(ctx, near, partial(action_positions, ctx, nearby), 3)
        proof["gate"] = p.distance_jump(far, near)
    return proof


def crouch(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-crouch", 135) as (proof, mark), restoring(ctx, proof) as set_value:
        quiet_options(set_value)
        reset(ctx, read)
        proof["samples"]["stationary"] = poses = []
        for label, bit in (("Off; standing", 1), ("On; crouching", 0), ("Off; standing restored", 1)):
            set_value("crouch", (bit,), "toggle")
            mark(label)
            poses.append(read())
        proof["gate"] = p.crouch(poses)
    return proof


def hidden_cpu(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-hide", 155) as (proof, mark), restoring(ctx, proof) as set_value:
        quiet_options(set_value)
        trials = []
        for name, bit in (("Visible Jab", 1), ("Hidden Jab", 0), ("Restored visible Jab", 1)):
            set_value("hide_cpu", (bit,), "toggle")
            if trials:
                first_gap = p.gap(trials[0][0])
                trial = jab_trial(ctx, proof, mark, name, read, distance=first_gap, spacing=p.HIDE_JAB_SPACING)
            else:
                trial = jab_trial(ctx, proof, mark, name, read)
            trials.append(trial)
            if name == "Hidden Jab":
                proof["review_still"] = str(ctx.shot("hidden-cpu-after-jab"))
        proof["gate"] = p.hide_contact(*trials)
    return proof


def sdi(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-sdi", 200) as (proof, mark), restoring(ctx, proof) as adjust:
        quiet_options(adjust)
        trials = []
        for name, direction, strength in (("No SDI", (), 0), ("High Out SDI", (0,), 3)):
            adjust("sdi_state", direction, "direction")
            adjust("sdi_strength", (strength,), "list", labels=STRENGTH)
            reset(ctx, read)
            proof["samples"][name] = trace = [approach(ctx, read)]
            mark(name + "; ten released Jabs")
            for _ in range(10):
                tap_action(ctx, "attack", 60)
                observe(ctx, trace, read, .16)
            observe(ctx, trace, read, .9)
            trials.append(trace)
        proof["gate"] = p.sdi_comparison(*trials)
        reset(ctx, read)
    return proof


def clatter(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-clatter", 170) as (proof, mark), restoring(ctx, proof) as adjust:
        quiet_options(adjust)
        trials = []
        for label, strength in (("Clatter None", 0), ("Clatter High", 3)):
            adjust("clatter_strength", (strength,), "list", labels=STRENGTH)
            reset(ctx, read)
            proof["samples"][label] = trace = [approach(ctx, read, distance=7)]
            mark(label + "; direct standing Grab")
            tap_action(ctx, "grab", 120)
            observe(ctx, trace, read, 3)
            trials.append(trace)
        proof["gate"] = p.clatter(*trials)
        reset(ctx, read)
    return proof


def grab_response(ctx, response):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-grab-" + response, 190) as (proof, mark), restoring(ctx, proof) as adjust:
        quiet_options(adjust)
        mash(adjust, (22,))
        if response == "throw":
            adjust("throw_state", (2,))
            adjust("throw_delay", (12,))
            adjust("pummel_delay", ())
        else:
            adjust("throw_state", (0,))
            adjust("pummel_delay", (0,))
        # The physical catches began 9.2 units apart. Keep the shared ±2
        # approach window inside 9.5 so Jab pushback cannot admit the known whiff.
        proof["gate"] = p.grab_response(jab_trial(ctx, proof, mark,
            "Land Jab; CPU grabs and " + ("throws backward" if response == "throw" else "pummels"),
            read, seconds=5, distance=7.5), response)
        proof["review_still"] = str(ctx.shot(f"after-cpu-{response}"))
        reset(ctx, read)
    return proof


def aerial_pair(ctx, comparator):
    read = partial(roles, ctx)
    with taking(ctx, "cpu-aerial-" + comparator, 200) as (proof, mark), restoring(ctx, proof) as adjust:
        quiet_options(adjust)
        mash(adjust, {"falling": (6,), "drift": (7,), "hop": (1,)}[comparator])
        trials = []
        for enabled in (False, True):
            lead = "Effect" if enabled else "Control"
            if comparator == "falling":
                adjust("falling_aerials", (0 if enabled else 1,), "list", labels=YES_NO)
                label = lead + "; Neutral Air " + ("while falling" if enabled else "on the rise")
            elif comparator == "drift":
                adjust("aerial_drift", (1,) if enabled else ())
                label = lead + "; Forward Air " + ("with In drift" if enabled else "without drift")
            else:
                adjust("full_hop", (1 if enabled else 0,), "list", labels=YES_NO)
                adjust("fast_fall", (0 if enabled else 1,), "list", labels=YES_NO)
                label = lead + ("; short hop and Fast Fall" if enabled else "; full hop without Fast Fall")
            trials.append(jab_trial(ctx, proof, mark, label, read))
        proof["gate"] = p.aerial_comparison(*trials, comparator)
        reset(ctx, read)
    return proof

def attack_angle(ctx):
    pair = ("Link", "Mario")
    read = partial(roles, ctx, "Training", pair)
    select_train(ctx, "Training", pair)
    try:
        with taking(ctx, "cpu-attack-angle", 155) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            mash(adjust, (19,))
            proof["gate"] = {}
            for label, setting in (("Neutral", 0), ("Up", 1)):
                adjust("attack_angle", (setting,))
                reset(ctx, read)
                trial = proof["samples"][label] = [approach(ctx, read, distance=8)]
                mark(f"Attack Angle {label}; Link Jab then CPU Mario forward tilt")
                tap_action(ctx, "attack", 100)
                observe(ctx, trial, partial(action_positions, ctx, trial[0]), 1.5)
                proof["gate"][label] = p.angle_attack(trial)
            proof["review_still"] = str(ctx.shot("after-cpu-tilt-control"))
            proof["visual_review"] = "Compare CPU Forward Tilt geometry in the two native frame windows."
    finally:
        select_train(ctx)



def autonomous_rolls(ctx):
    pair = ("Mario", "Mario")
    read = partial(roles, ctx, "Training", pair)
    select_train(ctx, "Training", pair)
    try:
        with taking(ctx, "cpu-autonomous-rolls", 170) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            proof["gate"] = {}
            for forwards, setting in ((True, 4), (False, 5)):
                label = "Forwards" if forwards else "Backwards"
                mash(adjust, ())
                reference = reset(ctx, read)
                mash(adjust, (setting,), (16,))
                trial = proof["samples"][label] = []
                mark(f"CPU Roll {label} only; P1 does not input")
                observe(ctx, trial, partial(action_positions, ctx, reference), 8.3)
                proof["gate"][label] = p.roll_cycles(trial, forwards)
            proof["review_still"] = str(ctx.shot("live-cpu-roll-comparison"))
    finally:
        select_train(ctx)
    return proof

def stock_level_behavior(ctx, expected, desired):
    routes.tr_close(ctx)
    tap(ctx, "plus")
    panel = {"screen": "pause", "pause.open": "yes", "pause.panel": "base"}
    try:
        here = state(ctx, "ssbu.ui", {**panel, "pause.cpu_behavior": expected})
        def focus_row(here, target, direction):
            visited = set()
            while here["focus.id"] != target:
                focus = here["focus.id"]
                p.require(focus not in visited, f"{target} missing from native pause")
                visited.add(focus)
                ctx.press(direction, ms=88)

                def advanced(block):
                    values = block["values"]
                    return (not block["filtered"] and all(values.get(k) == v for k, v in panel.items())
                            and values.get("focus.id") != focus), str(values)

                block, _ = ctx.runner._state_block(ctx.on, "ssbu.ui", 4, advanced, ask_every=.1)
                here = block["values"]
            return here

        focus_row(here, "cpu_behavior", "down")
        ctx.press("right" if desired == "lv_n" else "left", ms=88)
        result = state(ctx, "ssbu.ui", {**panel, "focus.id": "cpu_behavior", "pause.cpu_behavior": desired})
        # Stock Pause remembers the focused row when closed. The shared Quit route begins at CPU count.
        focus_row(result, "cpu_count", "up")
        return result
    finally:
        tap(ctx, "b")
        state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no"})


def level_entry_notice(ctx):
    levels = ("Off", *(str(i) for i in range(1, 10)))
    with taking(ctx, "cpu-level-entry", 220) as (proof, mark), restoring(ctx, proof) as adjust:
        proof["stock"] = stock_level_behavior(ctx, "stop", "lv_n")
        try:
            adjust("cpu_level", (9,), "list", CPU, levels)
            routes.tr_close(ctx)
            routes.quit_training(ctx)
            mark("Return to Battlefield with the TrainingRooms level set to 9")
            routes.reach_training(ctx, p1=P1_CPU[0], cpu=P1_CPU[1], stage="Battlefield", cap=120)
            notice = {"notice.header": "CPU level", "notice.body": "Lv 9 from TrainingRooms (Training menu: Lv 3)"}
            proof["entry_notice"] = state(ctx, "tr.menu", notice)
            mark("Compare both levels in the entry notice")
            state(ctx, "tr.menu", {"notice.header": ""}, cap=20)
            adjust("cpu_level", (0,), "list", CPU, levels)
            adjust("cpu_level", (9,), "list", CPU, levels)
            routes.tr_close(ctx)
            mark("Reapply the same mismatch within the same Training session")
            start = routes.fenced_positions(ctx)["frame"]
            until = time.monotonic() + 15
            while time.monotonic() < until:
                here = state(ctx, "tr.menu", {"open": "0", "scene": "training"})
                p.require(here["notice.header"] != "CPU level", "CPU level notice repeated in the same session")
                frame = routes.fenced_positions(ctx)["frame"]
                if frame - start >= 90:
                    break
            else:
                raise RuntimeError("insufficient native frames after the repeated mismatch")
            p.require(settings(ctx)["cpu_level"].index(1) == 9, "TrainingRooms changed the selected level")
            proof["repeat_interval"] = [start, frame]
        finally:
            stock_level_behavior(ctx, "lv_n", "stop")
    return proof
