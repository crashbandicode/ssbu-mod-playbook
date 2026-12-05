"""Native gameplay oracles for the training CPU and visualization rows."""
from math import isfinite


def require(ok, message):
    if not ok:
        raise ValueError(message)


def coherent(samples):
    require(len(samples) > 1, "missing fenced fighter observations")
    kinds = tuple(actor["kind"] for actor in samples[0])
    previous = (-1, -1)
    for pair in samples:
        require(len(pair) == 2 and tuple(actor["kind"] for actor in pair) == kinds,
                "fighter roles changed")
        frames = tuple(actor["frame"] for actor in pair)
        require(all(now > old for now, old in zip(frames, previous))
                and abs(frames[0] - frames[1]) <= 1, "stale or unpaired fighter observations")
        require(all(isfinite(actor[field]) for actor in pair for field in ("x", "y", "dmg")),
                "non-finite fighter observation")
        previous = frames


def span(samples):
    return samples[-1][1]["frame"] - samples[0][1]["frame"]


def gap(pair):
    p1, cpu = pair
    return abs(p1["x"] - cpu["x"])


def contact(samples, move, status=None):
    coherent(samples)
    before = samples[0][1]["dmg"]
    moves = [p1["frame"] for p1, _ in samples[1:] if p1["status"] == move]
    landed = next((cpu for _, cpu in samples[1:] if cpu["dmg"] > before
                   and (status is None or cpu["status"] == status)), None)
    require(moves and landed and min(moves) <= landed["frame"] + 1, "native move did not land")
    return landed


def floor_recovery(samples, recovery):
    landed = contact(samples, 53)
    falling = next((cpu["frame"] for _, cpu in samples if cpu["frame"] > landed["frame"]
                    and cpu["status"] == 79 and cpu["situation"] != 0), None)
    wanted = {"roll": 104, "getup": 89}[recovery]
    grounded = [(p1, cpu) for p1, cpu in samples if falling is not None and cpu["frame"] > falling
                and cpu["status"] == wanted and cpu["situation"] == 0]
    require(grounded, "no grounded recovery after the observed fall")
    if recovery == "roll":
        sides = [cpu["x"] - p1["x"] for p1, cpu in grounded]
        require(min(sides) < 0 < max(sides), "roll did not cross P1")
    return {"hit_frame": landed["frame"], "recovery_frames": [cpu["frame"] for _, cpu in grounded]}


def matched_damage(first, second, a, b):
    require(abs(first[0][1]["dmg"] - second[0][1]["dmg"]) < .01
            and abs(a["dmg"] - b["dmg"]) < .01, "trials did not use matched start and contact damage")


def air_dodge(neutral, up):
    a, b = contact(neutral, 53), contact(up, 53)
    matched_damage(neutral, up, a, b)
    dodges = []
    for trial, hit in ((neutral, a), (up, b)):
        matches = [cpu for _, cpu in trial if cpu["status"] == 34 and cpu["situation"] != 0
                   and cpu["frame"] > hit["frame"]]
        require(matches, "no native air dodge after launch")
        dodges.append(matches)
    delta = round(dodges[1][0]["y"] - dodges[0][0]["y"], 4)
    require(delta > 0 and len(dodges[1]) >= 2 and neutral[-1][1]["situation"] == 0,
            "up dodge did not remain airborne above the neutral trial")
    return {"first_height_delta": delta}


def di_launch(neutral, up):
    a, b = contact(neutral, 47), contact(up, 47)
    matched_damage(neutral, up, a, b)
    peak_a, peak_b = [max((cpu for _, cpu in trial if cpu["situation"] != 0 and cpu["status"] == 73),
                         key=lambda cpu: cpu["x"]) for trial in (neutral, up)]
    require(abs(peak_a["x"] - peak_b["x"]) <= 5 and peak_b["y"] > peak_a["y"],
            "different horizontal progress or no upward DI effect")
    return {"height_delta": peak_b["y"] - peak_a["y"]}


def angle_attack(samples):
    hit = contact(samples, 39, 71)
    tilt = next((cpu for _, cpu in samples if cpu["frame"] > hit["frame"] and cpu["status"] == 42), None)
    require(tilt is not None, "no native forward tilt after the landed jab")
    return {"hit_frame": hit["frame"], "tilt_frame": tilt["frame"]}


def whiff(samples, fighter, move):
    coherent(samples)
    p1, cpu = samples[0]
    require(p1["kind"] == fighter and p1["lr"] * (cpu["x"] - p1["x"]) < 0,
            "whiff trial started facing the CPU or with the wrong fighter")
    moves = [attacker["frame"] for attacker, _ in samples if attacker["status"] == move]
    require(moves and all(actor["dmg"] == cpu["dmg"] for _, actor in samples),
            "move never appeared or struck the CPU")
    return moves[0]


def wind_whiffs(on, off):
    require(abs(gap(on[0]) - gap(off[0])) <= 1, "whiff spacing differed")
    return [whiff(series, 24, 43) for series in (on, off)]


def unchanged_damage(samples):
    return all(p1["dmg"] == samples[0][0]["dmg"] and cpu["dmg"] == samples[0][1]["dmg"]
               for p1, cpu in samples)


def repeated_dodge(samples):
    coherent(samples)
    first = samples[0][1]
    require(span(samples) >= 360 and sum(cpu["status"] == 31 for _, cpu in samples) >= 3
            and all(abs(cpu["x"] - first["x"]) < .1 for _, cpu in samples)
            and unchanged_damage(samples), "no sustained autonomous stationary spot dodges")
    return {"frames": span(samples), "dodge_samples": sum(cpu["status"] == 31 for _, cpu in samples)}


def roll_cycles(samples, forwards):
    coherent(samples)
    require(unchanged_damage(samples), "unattended roll trial involved a hit")
    wanted = 32 if forwards else 33
    starts = []
    origin = None
    saw_neutral = False
    for _, cpu in samples:
        status = cpu["status"]
        if status == 0 and cpu["situation"] == 0:
            if origin is not None:
                facing_delta = origin["lr"] * (cpu["x"] - origin["x"])
                require(facing_delta > .25 if forwards else facing_delta < -.25,
                        "completed roll did not move in its observed facing direction")
                starts.append(origin["frame"])
            origin = None
            saw_neutral = True
        elif status == wanted and origin is None and saw_neutral:
            origin = cpu
            saw_neutral = False
    require(len(starts) >= 2 and span(samples) >= 450, "missing distinct completed autonomous rolls")
    return {"game_span": span(samples), "completed_roll_frames": starts}


def distance_jump(far, near):
    coherent([*far, *near])
    origin = far[-1][1]
    require(span(far) >= 145 and all(cpu["status"] == 0 and gap(pair) >= 70
                                     for pair in far for cpu in [pair[1]]),
            "far control was too short, too close, or not idle")
    require(unchanged_damage([*far, *near]) and min(map(gap, near)) < 25
            and any(cpu["situation"] != 0 and cpu["y"] > origin["y"] + 10 for _, cpu in near),
            "approach did not cause a clean jump")
    return {"far_frames": span(far), "nearest": min(map(gap, near)),
            "height_gain": max(cpu["y"] for _, cpu in near) - origin["y"]}


def crouch(poses):
    coherent(poses)
    require([cpu["status"] for _, cpu in poses] == [0, 18, 0] and unchanged_damage(poses)
            and all(abs(cpu["x"] - poses[0][1]["x"]) < .1 and cpu["situation"] == 0
                    for _, cpu in poses), "CPU did not crouch and stand in place")
    return {"status": [0, 18, 0]}


def jab_air_observations(samples):
    hit = contact(samples, 39)
    air = next((cpu["frame"] for _, cpu in samples if cpu["frame"] > hit["frame"]
                and cpu["status"] == 54 and cpu["situation"] != 0), None)
    require(air is not None, "no observed aerial after the jab")
    jump = next((cpu["frame"] for _, cpu in samples if hit["frame"] < cpu["frame"] < air
                 and cpu["status"] in (10, 11)), None)
    return {"hit_frame": hit["frame"], "jump_frame": jump, "aerial_frame": air}


def jab_air(samples):
    timing = jab_air_observations(samples)
    require(timing["jump_frame"] is not None, "no observed jump followed by aerial after the jab")
    return timing


HIDE_JAB_SPACING = 1


def hide_contact(shown, hidden, restored):
    first = contact(shown, 39)
    last = contact(restored, 39)
    matched_damage(shown, restored, first, last)
    coherent(hidden)
    require(any(p1["status"] == 39 for p1, _ in hidden) and unchanged_damage(hidden)
            and all(abs(gap(trial[0]) - gap(shown[0])) <= HIDE_JAB_SPACING for trial in [hidden, restored]),
            "hidden jab did not match the visible trial or landed anyway")
    return {"first_hit": first["frame"], "restored_hit": last["frame"]}

def sdi_comparison(off, high):
    first, second = contact(off, 39), contact(high, 39)
    require(abs(gap(off[0]) - gap(high[0])) <= 1 and first["dmg"] > 0 and second["dmg"] > 0,
            "unmatched Jab spacing or missing contact")
    gains = [gap(trial[-1]) - gap(trial[0]) for trial in (off, high)]
    require(gains[1] > gains[0] + 1, "High Out SDI did not create more separation")
    return {"separation_gain": gains, "final_damage": [trial[-1][1]["dmg"] for trial in (off, high)]}


def clatter(none, high):
    spans = []
    for trial in (none, high):
        coherent(trial)
        catch = next((cpu["frame"] for p1, cpu in trial if p1["status"] in (56, 60)
                      and cpu["status"] in (65, 66)), None)
        release = next((cpu["frame"] for _, cpu in trial if catch is not None
                        and cpu["frame"] > catch and cpu["status"] == 68), None)
        require(release is not None and unchanged_damage(trial), "missing matched grab and escape")
        spans.append(release - catch)
    require(abs(gap(none[0]) - gap(high[0])) <= 1 and spans[1] < spans[0],
            "High did not escape earlier from the same grab")
    return {"captured_game_frames": spans}


def grab_response(samples, response):
    hit = contact(samples, 39)
    held = [(p1, cpu) for p1, cpu in samples if cpu["frame"] > hit["frame"]
            and p1["status"] in (65, 66) and cpu["status"] in (56, 60, 61)]
    require(held, "Link never captured P1 after the Jab")
    held_frame = held[0][1]["frame"]
    if response == "throw":
        thrown = next(((p1, cpu) for p1, cpu in samples if cpu["frame"] > held_frame
                       and cpu["status"] == 64 and p1["status"] in (70, 73)), None)
        require(thrown is not None, "no native throw after the hold")
        p1, cpu = thrown
        delay = cpu["frame"] - held_frame
        require(54 <= delay <= 72 and any(v["dmg"] > samples[0][0]["dmg"]
                and v["frame"] >= cpu["frame"] and cpu["lr"] * (v["x"] - cpu["x"]) < -5
                for v, _ in samples), "throw delay or backward trajectory did not match")
        return {"caught_frame": held_frame, "thrown_frame": cpu["frame"], "delay_frames": delay}
    damage_steps = sorted({p1["dmg"] for p1, cpu in samples if cpu["frame"] > held_frame
                           and cpu["status"] == 61 and p1["status"] == 67
                           and p1["dmg"] > samples[0][0]["dmg"]})
    require(len(damage_steps) >= 2, "no repeated damage during native pummels")
    return {"caught_frame": held_frame, "pummel_damage": damage_steps}


def aerial_comparison(control, variant, comparator):
    base_hit, variant_hit = contact(control, 39), contact(variant, 39)
    matched_damage(control, variant, base_hit, variant_hit)
    if comparator == "hop":
        gains = []
        spans = []
        for trial in (control, variant):
            ground = trial[0][1]["y"]
            airborne = [cpu for _, cpu in trial if cpu["situation"] != 0 and cpu["y"] > ground + 2]
            require(len(airborne) >= 2 and trial[-1][1]["situation"] == 0, "incomplete jump or landing")
            gains.append(max(cpu["y"] for cpu in airborne) - ground)
            spans.append(airborne[-1]["frame"] - airborne[0]["frame"])
        require(gains[1] < gains[0] - 2 and spans[1] < spans[0], "no shorter and lower hop")
        return {"peaks_over_platform": gains, "sampled_airborne_frames": spans}
    aerials = [[pair for pair in trial if pair[1]["status"] == 54 and pair[1]["situation"] != 0]
               for trial in (control, variant)]
    require(all(len(air) >= 2 for air in aerials), "no two samples of the native aerial")
    if comparator == "falling":
        def phase(trial, air, hit):
            frame = air[0][1]["frame"]
            apex = max((cpu for _, cpu in trial if cpu["situation"] != 0), key=lambda cpu: cpu["y"])
            return frame - apex["frame"], frame - hit["frame"]
        base, effect = [phase(trial, aerial, hit) for trial, aerial, hit in
                        zip((control, variant), aerials, (base_hit, variant_hit))]
        require(base[0] < 0 < effect[0] and base[1] < effect[1], "aerial did not move from rise to fall")
        return {"aerial_from_apex_frames": [base[0], effect[0]], "from_hit_frames": [base[1], effect[1]]}
    initial, effect = aerials
    directions = [cpu["x"] - p1["x"] for p1, cpu in effect]
    require(abs(initial[-1][1]["x"] - initial[0][1]["x"]) < 2 and min(directions) < 0 < max(directions),
            "In drift did not cross P1 relative to the stationary control")
    return {"control_dx": initial[-1][1]["x"] - initial[0][1]["x"],
            "effect_dx": effect[-1][1]["x"] - effect[0][1]["x"]}


def reset_exchange(baseline, active, restored):
    coherent([baseline, active, restored])
    require(active[1]["dmg"] > baseline[1]["dmg"] and all(
        end["dmg"] == before["dmg"] == 0 and abs(end["x"] - before["x"]) < 1
        and abs(end["y"] - before["y"]) < 1 for before, end in zip(baseline, restored)),
        "reset did not clear the landed exchange at both native start positions")
    return {"prior_damage": active[1]["dmg"], "restored_bodies": restored}


def action(samples, move):
    coherent(samples)
    frames = [p1["frame"] for p1, _ in samples[1:] if p1["status"] == move]
    require(frames, f"native P1 move {move} did not appear")
    return frames[0]
