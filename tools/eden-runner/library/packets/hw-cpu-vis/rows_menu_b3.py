"""Native frame-advantage and Deluxe menu comparisons with film cues."""
from functools import partial
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

from native import (DISPLAY, P1_CPU, action_button, action_positions, approach, held,
                    observe, reset, restoring, roles, select_train, settings,
                    state, taking, tap_action)
import predicates as p
import routes
from runner import digest, reference_approved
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


def _deluxe_bridge(ctx, provider):
    io = routes.BridgePickerIO(ctx)
    try:
        return io.read(provider, 6)
    finally:
        io.cursor.close()


def _deluxe_popup(ctx, boot):
    observed = _deluxe_bridge(ctx, "tr.menu")
    menu = observed.values
    p.require(observed.block["boot"] == boot and all(menu.get(k) == v for k, v in MENU.items())
              and menu.get(POPUP) in ("0", "1"),
              "Deluxe check lost the owned TrainingRooms Recording popup state")
    return menu


def deluxe_closed(ctx, boot):
    menu = _deluxe_popup(ctx, boot)
    p.require(menu[POPUP] == "0",
              "TrainingRooms Recording popup opened during Deluxe-owned input")
    return menu


# These are reference identities, not the number or order of pad inputs.
DELUXE_VIEWS = {"hidden", "settings-you-stealth", "settings-you-streamer", "plugins",
                "stages-counterpick", "cpu-pilot", "performance", "window-options"}


def _deluxe_observer(ctx, boot):
    backend = "switch" if routes.on_switch(ctx) else "eden"
    prefix = f"deluxe-b3-{backend}-"
    tool = ctx.runner
    views = {name.removeprefix(prefix): gate for name, gate in tool.plan["gates"].items()
             if name.startswith(prefix)}
    if not DELUXE_VIEWS <= views.keys() or any(
        gate.get("kind") != "image" or gate.get("recover") or gate.get("acquire")
        or "tolerance" not in gate or not reference_approved(tool.base, gate)
        for gate in views.values()
    ):
        raise RuntimeError(f"{backend} #87 requires approved Deluxe picture references for the complete native profile")

    def read():
        native = _deluxe_bridge(ctx, "ssbu.ui")
        p.require(native.block["boot"] == boot and all(native.values.get(k) == v for k, v in TRAINING.items()),
                  "Deluxe observation lost the owned Training boot")
        shot = ctx.shot("deluxe-native-view")
        still = tool._still_record(shot)
        p.require(still and still.get("status") in ("fresh", "same")
                  and still.get("boot") == boot and still.get("on") == ctx.on
                  and type(still.get("frame")) is int and still["frame"] >= native.block["frame"]
                  and still.get("sha256") == digest(shot),
                  "Deluxe observation has no fresh owned native picture")
        matches = set()
        for label, gate in views.items():
            p.require(reference_approved(tool.base, gate), "Approved Deluxe picture reference changed")
            delta, _detail = tool.compare_region(shot, Path(tool.base) / gate["reference"], gate["roi"],
                                                 gate.get("reference_is_roi"), tool.image_scale(gate),
                                                 gate.get("frame"), gate["tolerance"])
            if delta <= gate["tolerance"]:
                # Separate Battlefield sky references may identify the same Hidden state.
                matches.add("hidden" if label.startswith("hidden-") else label)
        p.require(len(matches) == 1, f"Native Deluxe view or focus is ambiguous: {sorted(matches)}")
        label = next(iter(matches))
        if label.startswith("settings-you-"):
            return "settings", label.removeprefix("settings-you-")
        return label, None

    return read


def _focus_left(ctx):
    with held(ctx, "zr"):
        ctx.press("left", 100)


def _recover_deluxe_input(action, read, expected, reason):
    try:
        action()
    except Exception as error:
        # Dispatch can be accepted even when the ACK is lost. Decide from a
        # new observation after the pad lease has had time to settle.
        time.sleep(.45)
        observed = read()
        if not expected(observed):
            raise RuntimeError(reason) from error
        return observed
    observed = read()
    p.require(expected(observed), reason)
    return observed


def _restore_deluxe(ctx, read, focus, mark, boot):
    def read_after_close():
        popup = _deluxe_popup(ctx, boot)
        if popup[POPUP] == "1":
            _recover_deluxe_input(lambda: ctx.press("b", 88),
                                 lambda: _deluxe_popup(ctx, boot),
                                 lambda menu: menu[POPUP] == "0",
                                 "Native Recording popup did not close")
        return read()

    view = read_after_close()
    if view[0] == "settings" and focus is not None and view[1] != focus:
        view = _recover_deluxe_input(lambda: _focus_left(ctx), read_after_close,
                                     lambda item: item == ("settings", focus),
                                     "Deluxe did not restore the original You icon focus")

    seen = set()
    while view != ("hidden", None):
        p.require(view not in seen, "Native Deluxe page traversal looped before Hidden")
        seen.add(view)
        previous = view
        view = _recover_deluxe_input(lambda: deluxe_toggle(ctx), read_after_close, lambda item: item != previous,
                                     "Native Deluxe page did not advance toward Hidden")
        mark(f"Observed Deluxe page: {view[0]}")
    return {"deluxe_restored": view, "closed": deluxe_closed(ctx, boot)}


def deluxe_menu_input(ctx):
    """Compare the same Recording shortcut on Deluxe Settings and with it hidden."""
    native = _deluxe_bridge(ctx, "ssbu.ui")
    p.require(all(native.values.get(k) == v for k, v in TRAINING.items()),
              "Deluxe check requires owned native Training")
    boot = native.block["boot"]
    read = _deluxe_observer(ctx, boot)

    def read_uncovered():
        deluxe_closed(ctx, boot)
        return read()

    p.require(read_uncovered() == ("hidden", None), "#87 starts with native Deluxe Hidden")
    p.require(settings(ctx)["recording_popup"] == [int(i in (7, 11)) for i in range(16)],
              "live Recording shortcut must be ZR+D-pad Right")
    with taking(ctx, "deluxe-menu-input", 75) as (proof, mark):
        proof["before"] = deluxe_closed(ctx, boot)
        focus = None
        try:
            mark("Start with Deluxe hidden; L+R+Down opens Settings with You selected")
            deluxe_toggle(ctx)
            page, focus = read_uncovered()
            p.require(page == "settings" and focus is not None, "Native Deluxe Settings / You focus is unavailable")
            proof["settings_before"] = (page, focus)
            mark("Deluxe Settings: ZR+Right moves the You icon focus without toggling it")
            recording_chord(ctx)
            proof["while_deluxe"] = deluxe_closed(ctx, boot)
            time.sleep(.45)
            proof["after_deluxe_chord"] = deluxe_closed(ctx, boot)
            changed = read_uncovered()
            p.require(changed[0] == "settings" and changed[1] != focus,
                      "The same native Settings / You row did not change icon focus")
            proof["settings_after"] = changed
            mark("Review You icon focus and closed TrainingRooms Recording")
            proof.update(_restore_deluxe(ctx, read, focus, mark, boot))

            mark("Deluxe hidden: L+R+Left leaves TrainingRooms closed")
            with held(ctx, "l", "r"):
                ctx.press("left", 100)
            proof["peer_chord"] = deluxe_closed(ctx, boot)

            p.require(read_uncovered() == ("hidden", None), "Deluxe is not Hidden before the positive Recording control")
            mark("Deluxe hidden: the same ZR+Right opens TrainingRooms Recording")
            recording_chord(ctx)
            time.sleep(.45)
            proof["hidden_control"] = _deluxe_popup(ctx, boot)
            p.require(proof["hidden_control"][POPUP] == "1", "Recording did not open with Deluxe Hidden")
            time.sleep(.8)
        finally:
            # Covers the first open and the final shortcut even if either
            # input was accepted without its ACK or follow-up proof.
            time.sleep(.45)
            proof.update(_restore_deluxe(ctx, read, focus, mark, boot))
    return proof
