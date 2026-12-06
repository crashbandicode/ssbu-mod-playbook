"""Executable visualization rows with native inputs and marked film review."""
from contextlib import contextmanager
from functools import partial
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import predicates as p
from native import (DISPLAY, action_button, action_positions, approach, await_setting, held, menu, observe, play, recorded_quarter, reset, restoring,
                    roles, save, set_option, settings, speed_popup, state, taking, tap, tap_action, tap_menu, training_fixture)
from rows_cpu import jab_from, jab_trial, quiet_options
import routes

PAGES = ("fighters_stages", "display_controls", "cpu", "saves", "recording")
INPUT_DISPLAY = ("Off", "Frame strip")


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


def strip_value(here):
    values = here.values
    label = values.get("list.value", "").strip(" <>")
    p.require(values.get("open") == "1" and values.get("row_id") == "input_display_strip"
              and label in INPUT_DISPLAY, "native Input Display focus or value missing")
    return [int(label == option) for option in INPUT_DISPLAY]


def strip_menu(io, anchor, until):
    here = routes._tr_current(io, until)
    routes.native_picker.same_epoch(anchor, here, in_flight=True)
    return here


def toggle_strip(ctx, target, io, anchor):
    before = strip_menu(io, anchor, time.monotonic() + 6)
    p.require(before.values["open"] == "0", "Input Display chord requires the closed menu")
    with held(ctx, "r", "down"):
        time.sleep(1.5)
    end = time.monotonic() + 6
    while time.monotonic() < end:
        after = strip_menu(io, before, end)
        if (after.block["rev"] > before.block["rev"] and after.values["open"] == "0"
                and after.values.get("notice.header") == "Input display"
                and after.values.get("notice.body") == ("On" if target[1] else "Off")):
            break
    else:
        raise RuntimeError("Input Display chord did not publish its target notice")
    await_setting(ctx, "input_display_strip", target)
    return state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})


def restore_strip(ctx, before, io, anchor, *, qualify_only=False):
    strip_menu(io, anchor, time.monotonic() + 6)
    routes.tr_goto(ctx, page=DISPLAY, path=["input_display_strip"])
    writer = None
    try:
        here = strip_menu(io, anchor, time.monotonic() + 6)
        if strip_value(here) != before:
            p.require(not qualify_only, "live Input Display and saved baseline differ")
            writer = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), hold=False)
            button = "main-menu-right" if before[1] else "main-menu-left"
            here = routes._tr_input(io, here, button, time.monotonic() + 6, source=("list.value",))
            p.require(strip_value(here) == before, "Input Display setting did not restore")
    finally:
        try:
            strip_menu(io, anchor, time.monotonic() + 6)
            routes.tr_close(ctx)
            if writer is not None:
                routes._wait_writer(ctx, writer, time.monotonic() + 8)
        finally:
            if writer is not None:
                writer.close()
    return await_setting(ctx, "input_display_strip", before)


def input_display(ctx):
    original = settings(ctx)
    before = original["input_display_strip"]
    p.require(before in ([1, 0], [0, 1]), "Input Display did not start at a native selector value")
    p.require(original["input_display_toggle"] == [int(i in (5, 9)) for i in range(16)],
              "card input-display chord was not R+D-pad Down")
    with taking(ctx, "display-strip-toggle", 75) as (proof, mark), restoring(ctx, proof) as adjust:
        # The grader independently keeps the strip drawing when Input Display is Off.
        adjust("spacing_grader", (1,), "toggle", DISPLAY)
        read = partial(roles, ctx)
        io = routes.BridgePickerIO(ctx)
        armed = False
        failure = None
        try:
            anchor = routes._tr_current(io, time.monotonic() + 6)
            p.require(restore_strip(ctx, before, io, anchor, qualify_only=True) == before,
                      "could not establish the initial Input Display fixture")
            armed = True
            if before != [0, 1]:
                toggle_strip(ctx, [0, 1], io, anchor)
            mark("Strip shown, before the chord")
            tap_action(ctx, "attack", 60)
            time.sleep(.30)
            proof["samples"]["visible"] = read()
            proof["hidden"] = toggle_strip(ctx, [1, 0], io, anchor)
            mark("R+Down 1500 ms; strip hidden, Training uninterrupted")
            proof["shown"] = toggle_strip(ctx, [0, 1], io, anchor)
            mark("R+Down 1500 ms; strip shown again")
            proof["samples"]["restored"] = read()
        except Exception as error:
            failure = error
            raise
        finally:
            try:
                if armed:
                    proof["restore"] = restore_strip(ctx, before, io, anchor)
            except Exception as cleanup:
                if failure is None:
                    raise
                failure.add_note(f"Input Display restoration unconfirmed: {cleanup}")
            finally:
                io.cursor.close()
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
               DISPLAY, INPUT_DISPLAY)
        if variant == "notice":
            adjust("spacing_grader", (1,), "toggle", DISPLAY)
            adjust("frame_advantage", (0,), "toggle", DISPLAY)
            baseline = reset(ctx, read)
            trial = jab_from(ctx, proof, mark, "Landed Jab with the strip hidden", approach(ctx, read), .35)
            proof["gate"] = {"before": baseline, "hit": p.contact(trial, 39)}
            proof["notice"] = state(ctx, "tr.menu", {"open": "0", "notice.header": "Frame Advantage",
                                                     "notice.body": "-10"}, cap=2)
            proof["notice_still"] = str(ctx.shot("frame-advantage-notice"))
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
    with training_fixture(ctx, "Battlefield", pair):
        with taking(ctx, "display-hit-hurt-grab", 150) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            adjust("hitbox_vis", (0, 1, 2, 6), "checklist", DISPLAY)
            reset(ctx, read)
            mark("Grey hurtboxes with both fighters idle")
            time.sleep(.65)
            label = "Shield bubble over hurtboxes"
            proof["samples"][label] = shield = [read()]
            mark(label)
            with held(ctx, action_button(ctx, "shield"), until=1500):
                observe(ctx, shield, partial(action_positions, ctx, shield[0]), .78)
                proof["shield"] = p.action(shield, 28)
            with recorded_quarter(ctx, proof, "normal"):
                proof["attack"] = fighter_action(ctx, proof, mark, read,
                                                 "Quarter speed grounded Jab", "attack", 39, 120, 3)
                proof["grab"] = fighter_action(ctx, proof, mark, read,
                                               "Quarter speed grounded Grab", "grab", 55, 150, 3)
            adjust("hitbox_vis", (6,), "checklist", DISPLAY)
            mark("Main hurtboxes and hitboxes Off; native shield and fighters remain")
            time.sleep(.65)
    return proof


def fireball(ctx):
    pair = ("Mario", "Link")
    read = partial(roles, ctx, "Battlefield", pair)
    with training_fixture(ctx, "Battlefield", pair):
        with taking(ctx, "display-mario-fireball", 150) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            proof["moves"] = []
            for on in (True, False):
                adjust("hitbox_vis", (0, 6) if on else (6,), "checklist", DISPLAY)
                reset(ctx, read)
                label = "Hitboxes On; Mario fireball" if on else "Hitboxes Off; stock fireball control"
                proof["moves"].append(fighter_action(ctx, proof, mark, read, label, "special", 476))
    return proof


def save_notice(ctx):
    from cloud import index, numbered_save, saves

    p.require(settings(ctx)["save_state_enable"] == [1, 0], "save state disabled")
    records = saves(ctx)
    old = index(ctx).get("bound_save")
    with taking(ctx, "display-save-notice", 90) as (proof, mark):
        notice_error = None

        def prepare():
            reset(ctx, partial(roles, ctx))
            mark("ZL+Down 120 ms; Save State")

        def observe_notice():
            nonlocal notice_error
            try:
                proof["native"] = state(ctx, "tr.menu", {
                    "open": "0", "notice.header": "Save State", "notice.body": "Saved",
                }, cap=3)
                mark("Save State / Saved on its own dark plate")
            except Exception as error:
                # Finish custody readback even when the short-lived notice is absent.
                notice_error = error

        with numbered_save(ctx, records, old, prepare=prepare, after_chord=observe_notice) as (scratch, digest):
            proof["saved_files"] = {f"saves/{scratch}.json": digest}
            if notice_error is not None:
                raise notice_error
        proof["binding_after"] = index(ctx).get("bound_save")
        p.require(proof["binding_after"] == old, "the original numbered Load binding changed")
    return proof


def ganondorf_wind(ctx):
    pair = ("Ganondorf", "Mario")
    read = partial(roles, ctx, "Training", pair)
    with training_fixture(ctx, "Training", pair):
        with taking(ctx, "display-ganondorf-wind", 150) as (proof, mark), restoring(ctx, proof) as adjust:
            quiet_options(adjust)
            proof["normal_control"] = routes.native_state(ctx, fresh=("speed",), cap=6)["speed"]
            p.require(abs(proof["normal_control"]["ratio"] - 1) < .08, "expected normal game speed")
            with recorded_quarter(ctx, proof, "restored_speed"):
                for enabled in (True, False):
                    adjust("hitbox_vis", (5,) if enabled else (), "checklist", DISPLAY)
                    reset(ctx, read)
                    ctx.stick(-1, 0, 300)
                    label = "Windboxes On" if enabled else "Windboxes Off"
                    proof["samples"][label] = trace = [idle(ctx, read)]
                    mark(label + "; grounded Up Tilt whiff")
                    with aimed(ctx, 0, .5, lease=1350):
                        time.sleep(.7)
                        tap_action(ctx, "attack", 100)
                        observe(ctx, trace, read, .4)
                    observe(ctx, trace, read, 4)
                proof["moves"] = p.wind_whiffs(proof["samples"]["Windboxes On"], proof["samples"]["Windboxes Off"])
    return proof


def gameplay_taunts(ctx, proof, mark, select_taunts, confirm_closed):
    reference = roles(ctx)
    for label, bits, buttons, status in (("off", [0, 1], ("up", "left", "down"), 0),
                                          ("on", [1, 0], ("up",), 471)):
        select_taunts(bits)
        for button in buttons:
            before = action_positions(ctx, reference)
            p.require(before[0]["status"] == 0 and before[0]["situation"] == 0,
                      "Taunt input needs an idle grounded fighter")
            mark(f"Taunts {label}, D-pad {button}")
            confirm_closed()
            ctx.press(button, 80)
            after = action_positions(ctx, reference)
            p.require(after[0]["frame"] > before[0]["frame"] and after[0]["status"] == status
                      and after[1]["status"] == 0, "Taunt or idle control was not observed")
            proof[f"{label}-{button}"] = {"before": before, "after": after}


def taunt_value(here):
    values = here.values
    p.require(values.get("open") == "1" and values.get("page") == DISPLAY
              and values.get("row_id") == "taunts" and values.get("list.value") in ("[ON]", "[OFF]"),
              "native Taunts focus or toggle value missing")
    return [1, 0] if values["list.value"] == "[ON]" else [0, 1]


def press_taunts(io, before, direction, wanted):
    ack = routes.native_picker.number(before, "ack")
    until = time.monotonic() + 6

    def applied(after):
        current = routes.native_picker.number(after, "ack")
        if current == ack:
            return False
        p.require(current == ack + 1 and after.values.get("ack.result") == "handled"
                  and taunt_value(after) == wanted, "Taunts did not publish one handled change to the intended value")
        return True

    # A delayed reply must never replay a binary toggle.
    io.send(f"main-menu-{direction}", until=until)
    after = routes._wait_tr_condition(io, before, until, applied, "Taunts toggle")
    io.finish()
    return after


def taunts(ctx, gameplay=False):
    with taking(ctx, "display-taunts", 70) as (proof, mark):
        io = routes.BridgePickerIO(ctx)
        armed = False
        failure = None

        def confirm_closed():
            here = strip_menu(io, anchor, time.monotonic() + 6)
            p.require(here.values["open"] == "0", "Taunts gameplay requires the closed menu")

        def select_taunts(wanted, *, expected=None, direction="right", label=None):
            nonlocal armed
            until = time.monotonic() + 25
            opened, _ = routes._open_menu(io, until, DISPLAY, after=anchor)
            focused = routes._navigate_menu(io, opened, DISPLAY, routes._tr_path(["taunts"]), until)
            initial = taunt_value(focused)
            expected_ack = routes.native_picker.number(focused, "ack")
            if label is not None:
                mark(focused.values["list.value"] + "; " + label)
            here = strip_menu(io, focused, until)
            live = taunt_value(here)
            p.require(routes.native_picker.number(here, "ack") == expected_ack and live == initial,
                      "Taunts focus changed before input dispatch")
            if expected is not None:
                p.require(live == expected, "live Taunts value differs from expected start")
            if live != wanted:
                armed = True
                here = press_taunts(io, here, direction, wanted)
                if label is not None:
                    mark(label + "; " + here.values["list.value"])
                writer = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), hold=False)
                try:
                    routes._close_menu(io, time.monotonic() + 20, after=anchor)
                    routes._wait_writer(ctx, writer, time.monotonic() + 8)
                finally:
                    writer.close()
            else:
                routes._close_menu(io, time.monotonic() + 20, after=anchor)
            result = await_setting(ctx, "taunts", wanted)
            confirm_closed()
            return result

        try:
            anchor = routes._tr_current(io, time.monotonic() + 6)
            before = settings(ctx)["taunts"]
            p.require(before in ([1, 0], [0, 1]), "Taunts did not start at a native toggle value")
            confirm_closed()
            for label, direction, wanted in (("Left changes Taunts", "left", before[::-1]),
                                              ("Right restores Taunts", "right", before)):
                proof[label] = select_taunts(wanted, expected=wanted[::-1], direction=direction, label=label)
            if gameplay:
                gameplay_taunts(ctx, proof, mark, select_taunts, confirm_closed)
        except Exception as error:
            failure = error
            raise
        finally:
            try:
                if armed:
                    # Resolve a possible lost reply against the original epoch and the visible value,
                    # including an uncommitted menu value that differs from the settings file.
                    strip_menu(io, anchor, time.monotonic() + 6)
                    io.finish()
                    proof["restore"] = select_taunts(before)
            except Exception as cleanup:
                if failure is None:
                    raise
                failure.add_note(f"Taunts restoration unconfirmed: {cleanup}")
            finally:
                io.cursor.close()
    return proof


def scrollback(ctx):
    read = partial(roles, ctx)
    with taking(ctx, "display-scrollback", 110) as (proof, mark), restoring(ctx, proof) as adjust:
        adjust("input_display_strip", (1,), "list", DISPLAY, INPUT_DISPLAY)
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
        with held(ctx, "rstick", until=3800):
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
            routes.tr_goto(ctx, page="cpu", path=[{"row": "P1 control"}])
            here = menu(ctx)
            p.require(here.values.get("row", "").casefold() == "p1 control", "read-only P1 control focus missing")
            p.require(here.values.get("list.value") == "CPU pilot plugin", "P1 control did not identify CPU pilot plugin")
            proof["row"] = dict(here.values)
            mark("Read-only P1 control; verify CPU pilot plugin wording in the original")
            time.sleep(.70)
        finally:
            routes.tr_close(ctx)
        p.require(settings(ctx) == before, "read-only P1 control browsing changed a setting")
        proof["closed"] = state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})
    return proof


@contextmanager
def aimed(ctx, x, y, lease=1300, *, stick="left"):
    failure = None
    try:
        ctx.call("input.stick", {"stick": stick, "x": x, "y": y, "lease_ms": lease})
        yield
    except Exception as error:
        failure = error
        raise
    finally:
        try:
            ctx.call("input.stick", {"stick": stick, "x": 0, "y": 0, "lease_ms": 100})
        except Exception as release:
            if failure is None:
                raise
            failure.add_note(f"Stick release unconfirmed: {release}")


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
    with training_fixture(ctx, "Training", pair):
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
                with recorded_quarter(ctx, proof, "normal_restored"):
                    trace = proof["samples"][label] = [idle(ctx, read)]
                    mark(label + "; matched grounded Grab")
                    tap_action(ctx, "grab", 167)
                    observe(ctx, trace, read, 5)
                    catch = p.action(trace, 55)
                    p.require(any(lead["status"] == 60 and cpu["status"] == 66 for lead, cpu in trace),
                              "Olimar Grab did not attain held victim status")
                    proof["gate"][label] = catch
            proof["visual_review"] = "Grade the separate follower pills and moving magenta disc before contact, vs Off."
    return proof


def mario_legend(ctx, comparator):
    pair = ("Mario", "Mario")
    read = partial(roles, ctx, "Training", pair)
    with training_fixture(ctx, "Training", pair):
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
                        with aimed(ctx, *aim, lease=300):
                            observe(ctx, trace, read, .30)
                    observe(ctx, trace, read, .8)
                    proof["gate"][label] = p.action(trace, action_status)
                    mark(label + "; posture returned to normal")
                proof["visual_review"] = "Grade yellow and grey only. Revival platform and green states require separate controls."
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
    is_samus = fighter == "Samus"
    with training_fixture(ctx, "Training", pair):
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
                with recorded_quarter(ctx, proof, "restored_speed") as slow:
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
            proof["visual_review"] = ("Distinguish the single tether capsule, sustained pull and Samus's own hurtboxes."
                                      if is_samus else "Review connected tail capsule at the matching active forward-tilt pose.")
    return proof


def strip_sticks(ctx):
    """Compare physical left-stick marks with a right-stick-only attack chip."""
    with taking(ctx, "display-stick-inputs", 90) as (proof, mark), restoring(ctx, proof) as adjust:
        adjust("input_display_strip", (1,), "list", DISPLAY, INPUT_DISPLAY)
        routes.tr_close(ctx)
        start = reset(ctx, lambda: roles(ctx))
        read = partial(action_positions, ctx, start)
        try:
            proof["samples"]["spawn"] = start
            # Walk inward off the near side platform before testing both directions.
            ctx.stick(1, 0, 400)
            time.sleep(.70)
            before = read()
            directions = proof["samples"]["directions"] = [before]
            p1 = before[0]
            p.require(p1["situation"] == 0 and p1["y"] < start[0]["y"]
                      and start[0]["x"] < p1["x"] < start[1]["x"],
                      "P1 did not reach the central Battlefield floor")
            ctx.stick(-1, 0, 180)
            left = read()
            directions.append(left)
            ctx.stick(1, 0, 180)
            right = read()
            directions.append(right)
            p.require(left[0]["x"] < before[0]["x"] and right[0]["x"] > left[0]["x"],
                      "P1 did not move left then right on Battlefield")
            ctx.stick(0, -1, 250)
            directions.append(read())
            mark("Left, right and down marks under the P1 lane")
            reset(ctx, read)
            ctx.call("input.reset", {})
            trial = proof["samples"]["c-stick"] = [read()]
            with aimed(ctx, 1, 0, lease=150, stick="right"):
                observe(ctx, trial, read, .15)
            mark("Right attack chip with no new left-stick direction")
            observe(ctx, trial, read, .5)
            # A configured tilt or smash stick can produce the forward attack.
            # Both require the right-facing attack chip in the actual strip.
            p.require(any(pair[0]["status"] in (42, 47) for pair in trial),
                      "no native forward attack under right-stick-only input")
        finally:
            proof["reset"] = reset(ctx, read)
    return proof


def strip_action_chips(ctx):
    """Use four measured actions even when X and Y both map to Attack."""
    with taking(ctx, "display-mapped-chips", 70) as (proof, mark), restoring(ctx, proof) as adjust:
        adjust("input_display_strip", (1,), "list", DISPLAY, INPUT_DISPLAY)
        routes.tr_close(ctx)
        read = lambda: roles(ctx)
        reset(ctx, read)
        try:
            actions = ("attack", "special", "jump", "shield")
            mapped = {action: action_button(ctx, action) for action in actions}
            p.require(len(set(mapped.values())) == len(actions),
                      "the boot did not qualify four distinct action buttons")
            proof["actions"] = mapped
            for action in actions:
                tap(ctx, mapped[action], 100)
                time.sleep(.20)
            mark("Four distinct mapped chips: Attack, Special, Jump, Shield")
            reset(ctx, read)
            with aimed(ctx, 1, 1, lease=220):
                time.sleep(.07)
                tap(ctx, mapped["attack"], 100)
                time.sleep(.10)
            mark("Green attack chip with an up-right direction")
        finally:
            proof["reset"] = reset(ctx, read)
    return proof

def held_direction_freeze(ctx):
    """A single Down mark survives more callbacks than fit on a scrolling strip."""
    with taking(ctx, "strip-held-direction", 100) as (proof, mark), restoring(ctx, proof) as adjust:
        adjust("input_display_strip", (1,), "list", DISPLAY, INPUT_DISPLAY)
        routes.tr_close(ctx)
        state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no"})
        tap_action(ctx, "attack", 88)
        # Wait for the jab to end before counting quiet frames. A partial downward tilt
        # registers in the stick lane without sending the fighter through a platform.
        idle(ctx, partial(roles, ctx))
        hold_ms = 10_000
        until = time.monotonic() + hold_ms / 1000
        with aimed(ctx, 0, -.45, lease=hold_ms):
            mark("Down begins after the attack")
            # strip.aims describes move directions. The held stick lane itself is visible on film.
            base = routes.fenced_positions(ctx)
            start = base["frame"]
            for offset, label in ((35, "Down after the idle freeze"), (100, "Same columns while Down stays held")):
                frame = start
                while frame - start < offset and time.monotonic() < until:
                    ctx.check_stop()
                    sample = routes.fenced_positions(ctx)
                    frame = sample["frame"]
                p.require(frame - start >= offset and time.monotonic() < until,
                          "insufficient fighter frames within the stick lease")
                mark(label)
                proof["samples"][str(offset)] = sample
            with aimed(ctx, 1, 0, lease=2500):
                mark("Right replaces Down; the newest stick column changes")
                time.sleep(.35)
                proof["samples"]["right"] = routes.fenced_positions(ctx)
    return proof


def deluxe_strip_speed(ctx):
    """L+R with each D-pad direction leaves the two TrainingRooms shortcuts alone."""
    with taking(ctx, "deluxe-strip-speed", 90) as (proof, mark), restoring(ctx, proof) as adjust:
        screen = state(ctx, "ssbu.ui", {"input.owner": "native", "dialog": "none"})
        if screen["screen"] == "pause":
            state(ctx, "ssbu.ui", {"screen.context": "training", "pause.panel": "base"})
            tap(ctx, "b")
        state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})
        baseline = settings(ctx)
        for chord, direction in (("game_speed", 8), ("input_display_toggle", 9)):
            p.require(baseline[chord] == [int(i in (5, direction)) for i in range(16)],
                      f"unexpected {chord} binding")
        adjust("input_display_strip", (1,), "list", DISPLAY, INPUT_DISPLAY)
        strip = settings(ctx)["input_display_strip"]
        routes.tr_close(ctx)
        with held(ctx, "r", "up"):
            speed_popup(ctx, "x1")
        speed_popup(ctx, None)
        for direction in ("up", "down"):
            with held(ctx, "l", "r", direction, until=5000):
                mark(f"Deluxe L + R + {direction}")
                end = time.monotonic() + 1.55
                samples = []
                while time.monotonic() < end:
                    # A new bridge reply can carry the same menu revision for the entire hold.
                    menu = state(ctx, "tr.menu", {"scene": "training", "open": "0"})
                    p.require(menu["notice.header"] != "Game speed", "Deluxe chord opened Game speed")
                    samples.append(menu["notice.header"])
                proof["samples"][direction] = samples
            p.require(settings(ctx)["input_display_strip"] == strip,
                      f"L + R + {direction} changed Input display")
            # The same chord closes the Deluxe view it opened.
            with held(ctx, "l", "r", direction):
                time.sleep(.15)
        with held(ctx, "r", "up"):
            proof["unchanged_speed"] = speed_popup(ctx, "x1")["values"]
        speed_popup(ctx, None)
        p.require(settings(ctx)["input_display_strip"] == strip,
                  "restoring the Deluxe views changed Input display")
        mark("TrainingRooms still reports the original speed and strip setting")
    return proof
