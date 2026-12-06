"""Native frame-advantage and Deluxe menu comparisons with film cues."""
from functools import partial
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

from native import (DISPLAY, P1_CPU, action_button, action_positions, approach, held,
                    observe, reset, restoring, roles, select_train, settings,
                    state, taking, tap, tap_action)
import predicates as p
import routes
from rows_cpu import quiet_options
from rows_display import INPUT_DISPLAY, aimed
from rows_grid import SMASH_SEGMENTS, smash_segment
from rows_timing import quarter


TRAINING = {"screen": "training", "pause.open": "no", "input.owner": "native"}
MENU = {"scene": "training", "open": "0"}
POPUP = "recording.popup.open"
MOVES = (("Forward Tilt", 42), ("Forward Smash", 47), ("Neutral Air", 54))
GUARD_HOLD = 28
GUARD_DAMAGE = 30


def shield_contact(samples, move):
    first = samples[0]
    p.require(first[0]["status"] == 0 and first[1]["status"] == GUARD_HOLD,
              "trial must begin with idle P1 and the CPU holding shield")
    previous_frame = first[0]["frame"]
    p.require(previous_frame == first[1]["frame"], "shield trial begins on split fighter frames")
    active = None
    contact = None
    for player, cpu in samples[1:]:
        p.require(player["frame"] == cpu["frame"] and player["frame"] > previous_frame,
                  "shield trial requires a new paired fighter frame")
        previous_frame = player["frame"]
        p.require(player["dmg"] == first[0]["dmg"] and cpu["dmg"] == first[1]["dmg"],
                  "shield trial changed fighter damage")
        if active is None and player["status"] == move:
            active = player["frame"]
        if active is not None and contact is None and cpu["status"] == GUARD_DAMAGE:
            contact = cpu["frame"]
    p.require(contact is not None, f"no shieldstun on the named fighter move (status {move})")
    return {"attack_frame": active, "shieldstun_frame": contact}


def shield_ready(ctx, read):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        ctx.check_stop()
        pair = read()
        if pair[0]["status"] == 0 and pair[1]["status"] == GUARD_HOLD:
            p.require(all(actor["situation"] == 0 and actor["dmg"] == 0 for actor in pair),
                      "shield fixture requires two grounded zero-damage fighters")
            return pair
    raise ValueError("CPU Shield Hold did not settle in front of idle P1")


def shield_attack(ctx, move, start, read):
    facing = 1 if start[0]["lr"] > 0 else -1
    if move == 42:
        samples = []
        with aimed(ctx, .45 * facing, 0):
            # The tap RPC queues the hold. Keep the tilt live through its game polls.
            time.sleep(.25)
            tap_action(ctx, "attack", 250)
            observe(ctx, samples, read, .5)
        return samples
    if move == 47:
        p.require(facing == 1, "the sealed right Smash requires P1 facing right")
        button = action_button(ctx, "attack") if routes.on_switch(ctx) else None
        segment = smash_segment("right", button)
        ctx.play(segment, among=SMASH_SEGMENTS)
        return []

    tap_action(ctx, "jump", 100)
    deadline = time.monotonic() + 2
    air = []
    while time.monotonic() < deadline:
        ctx.check_stop()
        pair = read()
        if not air or pair[0]["frame"] > air[-1][0]["frame"]:
            air.append(pair)
        if pair[0]["situation"] == 2:
            tap_action(ctx, "attack", 88)
            return air
    raise ValueError("P1 did not enter the air for the neutral aerial")


def on_shield_timing(ctx):
    """Capture three actual shield contacts for reading the numeric native strip."""
    fighters = ("Mario", "Mario")
    read = partial(roles, ctx, "Training", fighters)
    _, cpu = roles(ctx)
    original = settings(ctx)
    baseline_cpu = routes._roster_value({"menu": original}, "cpu_character", cpu["kind"])
    p.require(sum(baseline_cpu) == 1, "the roster route cannot restore inherited CPU form or weights")
    try:
        select_train(ctx, "Training", fighters)
        with taking(ctx, "frame-advantage-on-shield", 175) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            adjust("shield_state", (2,), "list", labels=("None", "Infinite", "Hold", "Constant"))
            adjust("input_display_strip", (1,), "list", DISPLAY, INPUT_DISPLAY)
            adjust("frame_advantage", (0,), "toggle", DISPLAY)
            with quarter(ctx):
                proof["shield_contacts"] = {}
                for label, move in MOVES:
                    reset(ctx, read)
                    approach(ctx, read, distance=8)
                    start = shield_ready(ctx, read)
                    paired = partial(action_positions, ctx, start)
                    mark(f"{label} against a held shield")
                    samples = proof["samples"][label] = [start]
                    action_samples = shield_attack(ctx, move, start, paired)
                    samples.extend(pair for pair in action_samples if pair[0]["frame"] > start[0]["frame"])
                    observe(ctx, samples, paired, 3)
                    proof["shield_contacts"][label] = shield_contact(samples, move)
                    mark(f"{label} native on-shield readout")
                    time.sleep(.8)
    finally:
        # A partial roster change may leave the game on CSS.
        routes.reach_training(ctx, p1=P1_CPU[0], cpu=P1_CPU[1], stage="Battlefield", cap=210)
        roles(ctx)
        if settings(ctx)["cpu_character"] != baseline_cpu:
            routes.set_cpu(ctx, P1_CPU[1])
        p.require(settings(ctx)["cpu_character"] == baseline_cpu, "CPU selection did not return to its saved baseline")
        roles(ctx)
    return proof


def deluxe_toggle(ctx):
    # Keep the shoulders down until the runner finishes the direction pulse.
    with held(ctx, "l", "r"):
        ctx.press("down", 100)
    time.sleep(.45)


def recording_chord(ctx):
    with held(ctx, "zr"):
        ctx.press("right", 100)


def deluxe_closed(ctx):
    menu = state(ctx, "tr.menu", {"scene": "training"})
    p.require(menu["open"] == "0" and menu[POPUP] == "0",
              "TrainingRooms menu or Recording popup opened during Deluxe-owned input")
    return menu


# Fresh full-card 0.10.9 default fixture. The shared Plugins page, two
# companion pages and Performance all precede the always-present Window Options.
DELUXE_RETURN_PAGES = ("Plugins", "Stages + Counterpick", "CPU Pilot",
                       "Performance", "Window Options", "hidden")


def deluxe_menu_input(ctx):
    """Compare the same Recording shortcut on Deluxe Settings and with it hidden."""
    state(ctx, "ssbu.ui", TRAINING)
    p.require(settings(ctx)["recording_popup"] == [int(i in (7, 11)) for i in range(16)],
              "live Recording shortcut must be ZR+D-pad Right")
    with taking(ctx, "deluxe-menu-input", 75) as (proof, mark):
        proof["before"] = deluxe_closed(ctx)
        mark("Start with Deluxe hidden; L+R+Down opens Settings with You selected")
        deluxe_toggle(ctx)
        try:
            mark("Deluxe Settings: ZR+Right moves the You icon focus without toggling it")
            recording_chord(ctx)
            proof["while_deluxe"] = deluxe_closed(ctx)
            time.sleep(.45)
            proof["after_deluxe_chord"] = deluxe_closed(ctx)
            mark("Review You icon focus and closed TrainingRooms Recording")
            with held(ctx, "zr"):
                ctx.press("left", 100)
            proof["restored_icon_focus"] = deluxe_closed(ctx)
        finally:
            current = state(ctx, "tr.menu", {"scene": "training"})
            if current[POPUP] == "1":
                tap(ctx, "b")
                state(ctx, "tr.menu", {**MENU, POPUP: "0"})
            for page in DELUXE_RETURN_PAGES:
                deluxe_toggle(ctx)
                mark(f"Deluxe page cycle: {page}")

        mark("Deluxe hidden: L+R+Left leaves TrainingRooms closed")
        with held(ctx, "l", "r"):
            ctx.press("left", 100)
        proof["peer_chord"] = deluxe_closed(ctx)

        mark("Deluxe hidden: the same ZR+Right opens TrainingRooms Recording")
        recording_chord(ctx)
        proof["hidden_control"] = state(ctx, "tr.menu", {**MENU, POPUP: "1"})
        try:
            time.sleep(.8)
        finally:
            tap(ctx, "b")
            proof["closed"] = state(ctx, "tr.menu", {**MENU, POPUP: "0"})
        state(ctx, "ssbu.ui", TRAINING)
    return proof
