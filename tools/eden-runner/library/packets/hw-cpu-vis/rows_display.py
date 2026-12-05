"""Executable visualization rows with native inputs and marked film review."""
from contextlib import contextmanager
from functools import partial
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import predicates as p
from native import (DISPLAY, P1_CPU, action_button, await_setting, menu, observe, play, reset, restoring, roles, save,
                    select_train, set_option, settings, state, taking, tap, tap_action, tap_menu)
from rows_cpu import jab_trial, quiet_options
import routes

PAGES = ("fighters_stages", "display_controls", "cpu", "saves", "recording")


@contextmanager
def held(ctx, *buttons, until=3500):
    acquired = []
    try:
        for button in buttons:
            ctx.call("input.button", {"button": button, "state": "press",
                                      "duration_ms": until, "lease_ms": until})
            acquired.append(button)
        yield
    finally:
        for button in reversed(acquired):
            ctx.call("input.button", {"button": button, "state": "release",
                                      "duration_ms": 1, "lease_ms": 150})


def menu_cycle(ctx):
    with taking(ctx, "display-menu-cycle", 65) as (proof, mark):
        routes.tr_close(ctx)
        state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})
        # Establish the same remembered first page as the physical receipt.
        routes.tr_open(ctx, page=PAGES[0])
        routes.tr_close(ctx)
        mark("Open TrainingRooms over Training using the configured chord")
        here = play_open(ctx)
        proof["pages"] = [here.values["page"]]
        for index in range(1, len(PAGES) + 1):
            here = tap_menu(ctx, here, "tap-r1")
            expected = PAGES[index % len(PAGES)]
            p.require(here.values["page"] == expected and here.values["open"] == "1",
                      f"R did not land on {expected}")
            proof["pages"].append(expected)
            mark(expected)
        routes.tr_close(ctx)
        proof["closed"] = state(ctx, "ssbu.ui",
                                {"screen": "training", "pause.open": "no", "input.owner": "native"})
        mark("B closes the overlay; native Training remains")
    return proof


def play_open(ctx):
    routes.tr_open(ctx)
    here = menu(ctx)
    p.require(here.values["page"] == PAGES[0] and here.values["open"] == "1",
              "configured chord did not open the intended first page")
    return here


def toggle_strip(ctx, target):
    with held(ctx, "r", "down"):
        time.sleep(1.5)
    await_setting(ctx, "input_display_strip", target)
    return state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})


def input_display(ctx):
    before = settings(ctx)["input_display_strip"]
    p.require(settings(ctx)["input_display_toggle"] == [int(i in (5, 9)) for i in range(16)],
              "card input-display chord was not R+D-pad Down")
    with taking(ctx, "display-strip-toggle", 75) as (proof, mark):
        read = partial(roles, ctx)
        try:
            if before != [0, 1]:
                toggle_strip(ctx, [0, 1])
            mark("Strip shown, before the chord")
            tap_action(ctx, "attack", 60)
            time.sleep(.30)
            proof["samples"]["visible"] = read()
            proof["hidden"] = toggle_strip(ctx, [1, 0])
            mark("R+Down 1500 ms; strip hidden, Training uninterrupted")
            proof["shown"] = toggle_strip(ctx, [0, 1])
            mark("R+Down 1500 ms; strip shown again")
            proof["samples"]["restored"] = read()
        finally:
            if settings(ctx)["input_display_strip"] != before:
                proof["restore"] = toggle_strip(ctx, before)
    return proof


def hud(ctx):
    with taking(ctx, "display-native-hud", 110) as (proof, mark), restoring(ctx, proof) as adjust:
        for label, bit in (("HUD On", 0), ("HUD Off", 1), ("HUD On restored", 0)):
            adjust("hud", (bit,), "toggle", DISPLAY)
            state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})
            mark(label)
            time.sleep(.7)
    return proof


def advantage(ctx, variant):
    read = partial(roles, ctx)
    with taking(ctx, "display-" + variant, 170) as (proof, mark), restoring(ctx, proof) as adjust:
        quiet_options(adjust)
        adjust("input_display_strip", (0 if variant == "notice" else 1,), "list",
               DISPLAY, ("Off", "On"))
        if variant == "notice":
            from native import approach
            adjust("frame_advantage", (0,), "toggle", DISPLAY)
            baseline = reset(ctx, read)
            proof["samples"]["notice"] = trial = [approach(ctx, read)]
            mark("Landed Jab with the strip hidden")
            tap_action(ctx, "attack", 60)
            observe(ctx, trial, read, .35)
            proof["notice"] = state(ctx, "tr.menu", {"open": "0", "notice.header": "Frame Advantage",
                                                     "notice.body": "-10"}, cap=2)
            proof["gate"] = {"before": baseline, "hit": p.contact(trial, 39)}
            mark("Frame Advantage notice over the dark plate")
        elif variant == "reset":
            baseline = reset(ctx, read)
            trial = jab_trial(ctx, proof, mark, "Jab before L+R+A", read)
            p.contact(trial, 39)
            mark("L+R+A; both fighters and strip reset")
            proof["gate"] = p.reset_exchange(baseline, trial[-1], reset(ctx, read))
        else:
            first = jab_trial(ctx, proof, mark, "First landed Jab and ADVANTAGE", read)
            hit_a = p.contact(first, 39)
            mark("Idle strip first comparison")
            time.sleep(.70)
            mark("Idle strip second comparison")
            time.sleep(.30)
            mark("New Jab changes the strip")
            second = proof["samples"]["new_attack"] = [read()]
            tap_action(ctx, "attack", 60)
            observe(ctx, second, read, 1)
            proof["gate"] = {"first_hit": hit_a["frame"], "next_jab": p.action(second, 39)}
    return proof


def speed(ctx, direction, expected):
    p.require(settings(ctx)["game_speed"] == [int(i in (5, 8)) for i in range(16)],
              "card speed chord was not R+D-pad Up")
    with held(ctx, "r", "up", until=5500):
        time.sleep(.24)
        for _ in range(3):
            ctx.press(direction, 108)
    actual = routes.native_state(ctx, fresh=("speed",), cap=6)["speed"]
    p.require(abs(actual["ratio"] - expected) < .08, f"native logic rate did not match {expected}: {actual}")
    return actual


def fighter_action(ctx, proof, mark, read, label, action, move, milliseconds=100, seconds=2):
    proof["samples"][label] = samples = [read()]
    mark(label)
    tap_action(ctx, action, milliseconds)
    observe(ctx, samples, read, seconds)
    frame = p.action(samples, move)
    return frame


def hit_grab(ctx):
    pair = ("Mario", "Link")
    read = partial(roles, ctx, "Battlefield", pair)
    select_train(ctx, "Battlefield", pair)
    try:
        with taking(ctx, "display-hit-hurt-grab", 150) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            adjust("hitbox_vis", (0, 1, 2, 6), "checklist", DISPLAY)
            reset(ctx, read)
            mark("Grey hurtboxes with both fighters idle")
            time.sleep(.65)
            proof["shield"] = fighter_action(ctx, proof, mark, read,
                                             "Shield bubble over hurtboxes", "shield", 28, 780, 1.1)
            proof["slow"] = speed(ctx, "left", .25)
            try:
                proof["attack"] = fighter_action(ctx, proof, mark, read,
                                                 "Quarter speed grounded Jab", "attack", 39, 120, 3)
                proof["grab"] = fighter_action(ctx, proof, mark, read,
                                               "Quarter speed grounded Grab", "grab", 55, 150, 3)
            finally:
                proof["normal"] = speed(ctx, "right", 1)
            adjust("hitbox_vis", (6,), "checklist", DISPLAY)
            mark("Main hurtboxes and hitboxes Off; native shield and fighters remain")
            time.sleep(.65)
    finally:
        select_train(ctx, "Battlefield", P1_CPU)
    return proof


def fireball(ctx):
    pair = ("Mario", "Link")
    read = partial(roles, ctx, "Battlefield", pair)
    select_train(ctx, "Battlefield", pair)
    try:
        with taking(ctx, "display-mario-fireball", 150) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            proof["moves"] = []
            for on in (True, False):
                adjust("hitbox_vis", (0, 6) if on else (6,), "checklist", DISPLAY)
                reset(ctx, read)
                label = "Hitboxes On; Mario fireball" if on else "Hitboxes Off; stock fireball control"
                proof["moves"].append(fighter_action(ctx, proof, mark, read, label, "special", 476))
    finally:
        select_train(ctx, "Battlefield", P1_CPU)
    return proof

def save_notice(ctx):
    p.require(not routes.on_switch(ctx), "physical Save notice needs the named save custody procedure")
    root = routes.instance_path(ctx, "sdmc:ultimate/TrainingRooms/settings.json").parent
    p.require(settings(ctx)["save_state_save"] == [int(i in (6, 9)) for i in range(16)],
              "card Save chord was not ZL+D-pad Down")
    p.require(settings(ctx)["save_state_enable"] == [1, 0], "save state disabled")
    p.require(not (root / "save_states.json").exists()
              and not any((root / "saves").glob("*.json")), "requires a fresh private save fixture")
    with taking(ctx, "display-save-notice", 60) as (proof, mark):
        reset(ctx, partial(roles, ctx))
        mark("ZL+Down 120 ms; Save State")
        with held(ctx, "zl", "down", until=800):
            time.sleep(.12)
        proof["native"] = state(ctx, "tr.menu", {"open": "0", "notice.header": "Save State",
                                                 "notice.body": "Saved"}, cap=3)
        mark("Save State / Saved on its own dark plate")
        end = time.monotonic() + 8
        while time.monotonic() < end:
            files = [*root.glob("save_states.json"), *(root / "saves").glob("*.json")]
            if files:
                from native import digest
                proof["saved_files"] = {str(file.relative_to(root)): digest(file) for file in files}
                break
            time.sleep(.1)
        p.require(proof.get("saved_files"), "native notice lacked a private save file")
    return proof


def ganondorf_wind(ctx):
    pair = ("Ganondorf", "Mario")
    read = partial(roles, ctx, "Training", pair)
    select_train(ctx, "Training", pair)
    try:
        with taking(ctx, "display-ganondorf-wind", 150) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            proof["normal_control"] = routes.native_state(ctx, fresh=("speed",), cap=6)["speed"]
            p.require(abs(proof["normal_control"]["ratio"] - 1) < .08, "expected normal game speed")
            proof["slow"] = speed(ctx, "left", .25)
            try:
                for enabled in (True, False):
                    adjust("hitbox_vis", (4,) if enabled else (), "checklist", DISPLAY)
                    reset(ctx, read)
                    ctx.stick(-1, 0, 300)
                    label = "Windboxes On" if enabled else "Windboxes Off"
                    proof["samples"][label] = trace = [read()]
                    mark(label + "; grounded Up Tilt whiff")
                    ctx.call("input.stick", {"stick": "left", "x": 0, "y": .5, "lease_ms": 1350})
                    try:
                        time.sleep(.7)
                        tap_action(ctx, "attack", 100)
                        observe(ctx, trace, read, .4)
                    finally:
                        ctx.call("input.stick", {"stick": "left", "x": 0, "y": 0, "lease_ms": 100})
                    observe(ctx, trace, read, 4)
                proof["moves"] = p.wind_whiffs(proof["samples"]["Windboxes On"], proof["samples"]["Windboxes Off"])
            finally:
                proof["restored_speed"] = speed(ctx, "right", 1)
    finally:
        select_train(ctx, "Battlefield", P1_CPU)
    return proof

def taunts(ctx):
    with taking(ctx, "display-taunts", 70) as (proof, mark):
        before = settings(ctx)["taunts"]
        p.require(before in ([1, 0], [0, 1]), "Taunts did not start at a native toggle value")
        try:
            for label, button, wanted in (("Left changes Taunts", "left", before[::-1]),
                                          ("Right restores Taunts", "right", before)):
                routes.tr_goto(ctx, page=DISPLAY, path=["taunts"])
                here = menu(ctx)
                p.require(here.values.get("row_id") == "taunts", "native Taunts focus missing")
                mark(here.values.get("list.value", "") + "; " + label)
                here = tap_menu(ctx, here, f"main-menu-{button}")
                p.require(here.values.get("row_id") == "taunts", "direction changed focus instead of value")
                mark(label + "; " + here.values.get("list.value", ""))
                routes.tr_close(ctx)
                proof[label] = await_setting(ctx, "taunts", wanted)
        finally:
            if settings(ctx)["taunts"] != before:
                proof["restore"] = set_option(ctx, DISPLAY, "taunts", "toggle", before)
    return proof


def scrollback(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "display-scrollback", 110) as (proof, mark), restoring(ctx, proof) as adjust:
        adjust("input_display_strip", (1,), "list", DISPLAY, ("Off", "On"))
        for action in ("attack", "jump", "attack"):
            tap_action(ctx, action, 88)
            time.sleep(.55)

        def cursor(scroll, milliseconds):
            return state(ctx, "tr.menu", {"open": "0", "strip.scroll": str(scroll),
                                         "strip.back_ms": str(milliseconds)}, cap=.65)

        mark("Live Jab before holding R3")
        tap_action(ctx, "attack", 88)
        time.sleep(.25)
        proof["scroll"] = [cursor(0, 0)]
        with held(ctx, "r3", until=3800):
            begin = time.monotonic()
            for offset, direction, cells, milliseconds in ((.4, "left", 15, 250),
                                                              (1.2, "left", 30, 500),
                                                              (2, "right", 15, 250)):
                time.sleep(max(0, begin + offset - time.monotonic()))
                tap(ctx, direction, 88)
                proof["scroll"].append(cursor(cells, milliseconds))
                mark(f"R3 held; {direction} -> {cells} frames / {milliseconds} ms back")
            time.sleep(max(0, begin + 3.2 - time.monotonic()))
        proof["scroll"].append(cursor(0, 0))
        mark("R3 released; new live Jab")
        trial = proof["samples"]["live"] = [read()]
        tap_action(ctx, "attack", 88)
        observe(ctx, trial, read, 1)
        proof["gate"] = {"new_jab": p.action(trial, 39), "live": cursor(0, 0)}
    return proof


def pilot_information(ctx):
    with taking(ctx, "display-pilot-information", 75) as (proof, mark):
        before = settings(ctx)
        try:
            routes.tr_goto(ctx, page="cpu", path=[{"row": "Player 1 control"}, {"row": "P1 control"}])
            here = menu(ctx)
            p.require(here.values.get("row", "").casefold() == "p1 control", "read-only P1 control focus missing")
            proof["row"] = dict(here.values)
            mark("Read-only P1 control; verify CPU pilot plugin wording in the original")
            time.sleep(.70)
        finally:
            routes.tr_close(ctx)
        p.require(settings(ctx) == before, "read-only P1 control browsing changed a setting")
        proof["closed"] = state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})
    return proof


@contextmanager
def aimed(ctx, x, y, lease=1300):
    ctx.call("input.stick", {"stick": "left", "x": x, "y": y, "lease_ms": lease})
    try:
        yield
    finally:
        ctx.call("input.stick", {"stick": "left", "x": 0, "y": 0, "lease_ms": 100})


def idle(ctx, read, cap=4):
    until = time.monotonic() + cap
    while time.monotonic() < until:
        ctx.check_stop()
        pair = read()
        if all(actor["status"] == 0 and actor["situation"] == 0 for actor in pair):
            return pair
    raise RuntimeError("No fresh grounded idle at the visualization fixture")


def olimar(ctx):
    pair = ("Olimar", "Mario")
    read = partial(roles, ctx, "Training", pair)
    select_train(ctx, "Training", pair)
    try:
        with taking(ctx, "display-olimar-article-grab", 175) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            proof["normal"] = routes.native_state(ctx, fresh=("speed",), cap=6)["speed"]
            p.require(abs(proof["normal"]["ratio"] - 1) < .08, "Olimar fixture requires normal starting speed")
            proof["gate"] = {}
            for label, options in (("Article hurtboxes and Grab boxes On", (1, 6)),
                                   ("Same Grab; both overlays Off", ())):
                adjust("hitbox_vis", options, "checklist", DISPLAY)
                reset(ctx, read)
                initial = idle(ctx, read)
                p.require(26 < p.gap(initial) < 34 and initial[0]["lr"] * (initial[1]["x"] - initial[0]["x"]) > 0,
                          "Olimar starts outside the proven ground contact spacing")
                mark(label + "; native Olimar Neutral Special")
                tap_action(ctx, "special", 100)
                time.sleep(1.1)
                proof["slow"] = speed(ctx, "left", .25)
                try:
                    trace = proof["samples"][label] = [idle(ctx, read)]
                    mark(label + "; matched grounded Grab")
                    tap_action(ctx, "grab", 167)
                    observe(ctx, trace, read, 5)
                    catch = p.action(trace, 55)
                    p.require(any(lead["status"] == 60 and cpu["status"] == 66 for lead, cpu in trace),
                              "Olimar Grab did not attain held victim status")
                    proof["gate"][label] = catch
                finally:
                    proof["normal_restored"] = speed(ctx, "right", 1)
            proof["visual_review"] = "Grade the separate follower pills and moving magenta disc before contact, vs Off."
    finally:
        select_train(ctx)
    return proof


def mario_legend(ctx, comparator):
    pair = ("Mario", "Mario")
    read = partial(roles, ctx, "Training", pair)
    select_train(ctx, "Training", pair)
    try:
        with taking(ctx, "display-mario-" + comparator, 175) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            reset(ctx, read)
            if comparator == "wind":
                adjust("hitbox_vis", (5,), "checklist", DISPLAY)
                charge = proof["samples"]["charge"] = [idle(ctx, read)]
                mark("Grounded Mario; Down + Special 100 ms charges FLUDD")
                with aimed(ctx, 0, -1):
                    tap_action(ctx, "special", 100)
                    observe(ctx, charge, read, .18)
                observe(ctx, charge, read, 2.4)
                spray = proof["samples"]["spray"] = [idle(ctx, read)]
                mark("Second Down + Special; FLUDD discharge")
                with aimed(ctx, 0, -1):
                    tap_action(ctx, "special", 100)
                    observe(ctx, spray, read, .18)
                observe(ctx, spray, read, 1.8)
                cape = proof["samples"]["cape"] = [idle(ctx, read)]
                mark("Grounded idle then horizontal + Special 100 ms; Cape")
                with aimed(ctx, 1, 0):
                    tap_action(ctx, "special", 100)
                    observe(ctx, cape, read, .18)
                observe(ctx, cape, read, 1.3)
                proof["gate"] = {"charge": p.action(charge, 479), "spray": p.action(spray, 479),
                                 "cape": p.action(cape, 477)}
                proof["visual_review"] = "Independently grade actual FLUDD blue volume and a distinct Cape area; the action gate proves neither."
            else:
                adjust("hitbox_vis", (2,), "checklist", DISPLAY)
                shield = action_button(ctx, "shield")
                proof["gate"] = {}
                for label, aim, action_status in (("Spot dodge", (0, -1), 31), ("Forward roll", (1, 0), 32)):
                    trace = proof["samples"][label] = [idle(ctx, read)]
                    mark(label + "; grey at idle, yellow during native dodge")
                    with held(ctx, shield, until=1250):
                        time.sleep(.05)
                        ctx.stick(*aim, 300)
                    observe(ctx, trace, read, .8)
                    proof["gate"][label] = p.action(trace, action_status)
                    mark(label + "; posture returned to normal")
                proof["visual_review"] = "Grade yellow and grey only. Revival platform and green states require separate controls."
    finally:
        select_train(ctx)
    return proof



def direction_art(ctx):
    with taking(ctx, "display-direction-art", 160) as (proof, mark), restoring(ctx, proof) as adjust:
        for key, picks, label in (("di_state", (), "DI control with no selected direction"),
                                  ("di_state", (2,), "DI Up selected once"),
                                  ("sdi_state", (2,), "SDI Up selected once")):
            adjust(key, picks, "direction")
            routes.tr_goto(ctx, page="cpu", path=[key])
            focused = menu(ctx)
            p.require(focused.values.get("row_id") == key, f"wrong direction grid: {key}")
            opened = tap_menu(ctx, focused, "tap-a1")
            p.require(opened.values.get("row_id") == key and routes._tr_depth(opened) > routes._tr_depth(focused),
                      f"direction grid did not open: {key}")
            proof["samples"][label] = dict(opened.values)
            mark(label)
            time.sleep(.8)
            tap_menu(ctx, opened, "tap-b1")
            routes.tr_close(ctx)
        proof["visual_review"] = "Choose one empty control and the two active Up chips at native resolution."
    return proof



def slow_grab_shape(ctx, fighter):
    pair = (fighter, "Mario")
    read = partial(roles, ctx, "Training", pair)
    select_train(ctx, "Training", pair)
    is_samus = fighter == "Samus"
    try:
        with taking(ctx, "display-" + fighter.casefold() + "-shape", 205) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            original_rate = routes.native_state(ctx, fresh=("speed",), cap=6)["speed"]
            p.require(abs(original_rate["ratio"] - 1) < .08, "shape donor requires normal speed for reset setup")
            branches = (("Grab boxes only", (1,)), ("Grab boxes and Hurtboxes", (1, 2)),
                        ("Both overlays Off", ())) if is_samus else (("Hitboxes On", (0,)), ("Hitboxes Off", ()))
            proof["gate"] = {}
            for label, picks in branches:
                adjust("hitbox_vis", picks, "checklist", DISPLAY)
                reset(ctx, read)
                if is_samus:
                    ctx.stick(.60, 0, 250)
                    time.sleep(.4)
                baseline = idle(ctx, read)
                p.require(baseline[0]["lr"] > 0 and baseline[0]["x"] < baseline[1]["x"],
                          "shape donor requires a grounded fighter facing right toward CPU Mario")
                slow = speed(ctx, "left", .25)
                try:
                    fresh = idle(ctx, read)
                    p.require(abs(p.gap(fresh) - p.gap(baseline)) < 1, "paired fixture drifted during speed selection")
                    trial = proof["samples"][label] = [fresh]
                    mark(label + f"; {fighter} before the measured gesture")
                    if is_samus:
                        shield = action_button(ctx, "shield")
                        with held(ctx, shield, until=500):
                            tap_action(ctx, "attack", 250)
                            observe(ctx, trial, read, .5)
                    else:
                        with aimed(ctx, .45, 0):
                            time.sleep(.25)
                            tap_action(ctx, "attack", 250)
                            observe(ctx, trial, read, .5)
                    observe(ctx, trial, read, 6 if is_samus else 5)
                    move = p.action(trial, 55 if is_samus else 42)
                    if is_samus:
                        pulled = any(cpu["status"] in (56, 65, 66) and cpu["x"] < fresh[1]["x"] - 1
                                     for _, cpu in trial)
                        p.require(pulled,
                                  "tether did not move a captured CPU toward Samus")
                    proof["gate"][label] = {"move_frame": move, "slow": slow, "grounded_facing_setup": baseline}
                finally:
                    proof["restored_speed"] = speed(ctx, "right", 1)
            proof["visual_review"] = ("Distinguish the single tether capsule, sustained pull and Samus's own hurtboxes."
                                      if is_samus else "Review connected tail capsule at the matching active forward-tilt pose.")
    finally:
        select_train(ctx)
    return proof
