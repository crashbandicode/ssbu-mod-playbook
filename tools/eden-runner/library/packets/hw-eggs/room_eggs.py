"""Replay the distinct solo host and joined guest Eggs exercises inside native Waiting."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import eggs_menu as eggs
import routes
import smoke_common as common
import smoke_trace as trace


PIKACHU_JAB = {"number": 0, "key": {"kind": 8, "line": 262685448891185,
    "motion": 41277334910, "ordinal": 1, "part": 0, "slot": 0}}
MARIO_JAB = {"number": 1, "key": {"kind": 0, "line": 191298741802318,
    "motion": 41277334910, "ordinal": 1, "part": 0, "slot": 0}}
HISTORICAL_MENU = {"eggsercise": [0, 0, 0, 0, 1], "eggsercise_area": [0, 1, 0],
                   "eggsercise_break": [1, 0, 0], "practice_cpu": [1, 0]}
LIVE = {"game": "eggs", "phase": "live", "step": "cpu_target"}
STILL = ("kind", "x", "y", "lr", "dmg", "status", "situation")


def baseline_rules(rules, *, allow_empty=False):
    eggs.require(rules.get("selections", []) in ([[], [PIKACHU_JAB]] if allow_empty else [[PIKACHU_JAB]]),
                 "Room Eggs requires the retained, single historical Pikachu Jab #0")
    eggs.require(rules.get("options") == {"counters": True, "flash": True, "random": True},
                 "Room Eggs requires the historical counter, flash and assignment options")
    return rules.get("selections", [])


def added_mario(selections):
    return selections == [PIKACHU_JAB, MARIO_JAB]


def selection(ctx):
    return eggs.rules(ctx).get("selections", [])


def review(ctx, label):
    eggs.select(ctx, *eggs.HITBOXES, "btt_review_trace", room=True)
    return trace.trace_still(ctx, label)


def close_review(ctx):
    ctx.press("b", 88)
    eggs.menu(ctx, open=1, scene="lobby")
    eggs.close(ctx, room=True)
    eggs.menu(ctx, open=0, scene="lobby")


def record_jab(ctx, attack):
    eggs.select(ctx, *eggs.HITBOXES, "btt_record_trace", room=True)
    eggs.menu(ctx, open=0, scene="lobby")
    ctx.play("record-start")
    ctx.press(attack, 133)
    time.sleep(.09)
    ctx.play("record-stop")
    return trace.first_active(ctx)


def select_cell(ctx, label, *, before_press=None):
    if before_press is not None:
        before_press()
    ctx.press("a", 70)
    time.sleep(.25)
    return trace.trace_still(ctx, label)


def toggle_guest_jab(ctx, attack, *, adding, before_toggle=None, after_toggle=None):
    recorded = record_jab(ctx, attack)
    if adding:
        eggs.require(not selection(ctx), "Guest Jab needs an empty live selection list")
    else:
        eggs.require_owned_selections(ctx, [PIKACHU_JAB])
    label = "guest-created-pikachu-key" if adding else "guest-removed-pikachu-key"
    before, wanted = ([], [PIKACHU_JAB]) if adding else ([PIKACHU_JAB], [])
    picture = select_cell(ctx, label, before_press=(
        lambda: before_toggle(before, wanted)) if before_toggle is not None else None)
    close_review(ctx)
    eggs.require(selection(ctx) == wanted, "Guest Jab did not toggle its exact native key")
    if after_toggle is not None:
        after_toggle(wanted)
    eggs.remember_selections(ctx, wanted)
    return recorded, picture


def guest_review(ctx, attack, *, before_toggle=None, after_toggle=None):
    recorded, removed = toggle_guest_jab(ctx, attack, adding=False, before_toggle=before_toggle,
                                         after_toggle=after_toggle)
    removed_reopen = review(ctx, "guest-unselected-review-reopen")
    eggs.require(not selection(ctx), "Guest Jab changed before its restoration")
    restored = select_cell(ctx, "guest-retained-pikachu-key-restored", before_press=(
        lambda: before_toggle([], [PIKACHU_JAB])) if before_toggle is not None else None)
    close_review(ctx)
    eggs.require(selection(ctx) == [PIKACHU_JAB], "Guest native trace key did not round-trip")
    if after_toggle is not None:
        after_toggle([PIKACHU_JAB])
    eggs.remember_selections(ctx, [PIKACHU_JAB])
    reopened = review(ctx, "guest-restored-review-reopen")
    close_review(ctx)
    return {"recorded": recorded, "removed": removed, "removed_reopen": removed_reopen,
            "restored": restored, "reopened": reopened}


def positions(ctx, kind, after_arm=None):
    sample = routes.fenced_positions(ctx, entries=(0, 4), after_arm=after_arm)["positions"]
    eggs.require(tuple(sample[index]["kind"] for index in (0, 4)) == (kind, kind),
                 "Expected the local room fighter and its same-kind practice CPU proxy")
    return sample


def firing_pose(local, target):
    dx = float(target["x"]) - float(local["x"])
    # The native target is planted on the collision line; a body stands 0.01 above that line.
    dy = float(local["y"]) - float(target["y"])
    return (local["frame"] == target["frame"] and local["situation"] == target["situation"] == "0"
            and local["status"] == "0" and float(target["y"]) > 1 and abs(dy) <= .011
            and 2 <= dx * int(local["lr"]) <= 11.3)


def approach(ctx, kind, jump, data):
    for _ in range(15):
        sample = positions(ctx, kind)
        data.append(sample)
        p, t = sample[0], sample[4]
        if firing_pose(p, t):
            return sample
        if p["situation"] != "0":
            time.sleep(.3)
            continue
        dx = float(t["x"]) - float(p["x"])
        dy = float(t["y"]) - float(p["y"])
        if dy > 1 and abs(dx) <= 14:
            ctx.press(jump, 130)
            time.sleep(.54)
        elif dy < -1 and abs(dx) <= 14:
            ctx.stick(0, -1, 260)
            time.sleep(.65)
        else:
            side = 1 if dx >= 0 else -1
            ctx.stick(side * .65, 0, round(max(44, min(400, (abs(dx) - 8.2) * 16))))
            time.sleep(.4)
    raise RuntimeError("No same-platform grounded local fighter facing the observed Eggs CPU target")


def down_attack(ctx, attack):
    # The historical wrong input produced native Down Smash status 50. Verify that
    # status independently instead of inferring it from the tested stick.
    ctx.call("input.stick", {"stick": "left", "x": 0, "y": -1, "lease_ms": 180})
    try:
        ctx.press(attack, 100)
    finally:
        ctx.call("input.stick", {"stick": "left", "x": 0, "y": 0, "lease_ms": 100})


def attack_sample(ctx, kind, press, statuses):
    outputs = [positions(ctx, kind, after_arm=press)]
    until = time.monotonic()+1.1
    while time.monotonic() < until and all(int(value[0]["status"]) not in statuses for value in outputs):
        outputs.append(positions(ctx, kind))
    eggs.require(any(int(value[0]["status"]) in statuses for value in outputs),
                 f"Expected native attack status {statuses}")
    return outputs


def trial(ctx, cue, kind, controls, data, solo, guard):
    wrong, statuses = (lambda: down_attack(ctx, controls["attack"]), {50}) if solo else (
        lambda: ctx.press(controls["special"], 90), {476})
    # Choose a real spawn on an upper support and qualify every contact from the current callbacks.
    for _ in range(5):
        eggs.start(ctx, "cpu_target", room=True, guard=guard)
        time.sleep(.8)
        try:
            poses = approach(ctx, kind, controls["jump"], data.setdefault("approach", []))
        except RuntimeError as error:
            data.setdefault("discarded_spawns", []).append(str(error))
            eggs.stop(ctx, room=True, guard=guard)
            continue
        break
    else:
        raise RuntimeError("No qualified same-platform Eggs CPU target in five native starts")
    cue("Same-platform Eggs CPU target; use the unmatched attack")
    data["wrong_before"] = poses
    data["before_zero"] = eggs.see(ctx, **LIVE, score=0)
    data["wrong_attack"] = attack_sample(ctx, kind, wrong, statuses)
    data["wrong_state"] = eggs.see(ctx, **LIVE, score=0)
    data["wrong_picture"] = common.still(ctx, "wrong-status-counter")
    data["jab_before"] = approach(ctx, kind, controls["jump"], data["approach"])
    eggs.require(all(data["jab_before"][4][key] == poses[4][key] for key in ("kind", "x", "y")),
                 "The selected Jab must compare against the same retained CPU target pose")
    cue("Use the selected grounded Jab on the same CPU target")
    data["jab_attack"] = attack_sample(ctx, kind, lambda: ctx.press(controls["attack"], 133), {39})
    data["jab_state"] = eggs.see(ctx, **LIVE, score=1)
    data["jab_picture"] = common.still(ctx, "selected-jab-counter")


def controls(ctx, guard, names):
    import console_mapping

    observer = routes._control_observer(ctx)
    def tap(button, ms):
        ctx.call("input.button", {"button": button, "state": "tap",
                                  "duration_ms": ms, "lease_ms": ms+500})
    receipt = console_mapping.measure(observer, tap, Path(ctx.row_dir) / "room-eggs-controls.json",
                                      required=names, joined_guest=guard)
    return {name: console_mapping.qualified_button(receipt, observer.boot, name) for name in names}


def restore_visit(ctx, guard, input_guard, solo, original_keys, initial, attack, owned, data, cue):
    ctx.check_stop()
    input_guard()
    eggs.stop(ctx, room=True, guard=input_guard)
    current = selection(ctx)
    if current != original_keys:
        eggs.require(current in owned, "Room selection changed without this visit's exact dispatched selection input")

    def before_restore(before, _after):
        input_guard()
        eggs.require(selection(ctx) == before, "Room keys changed before restoration input")

    if solo:
        if current != original_keys:
            eggs.require(added_mario(current), "Unexpected Solo keys during restoration")
            cue("Remove only this visit's Mario Jab and retain the original Pikachu key")
            data["solo_reopened"] = review(ctx, "solo-review-mario-jab-again")
            data["solo_removed"] = select_cell(ctx, "solo-removed-mario-jab",
                                               before_press=lambda: before_restore(current, original_keys))
            close_review(ctx)
    elif current != original_keys:
        eggs.require(current in ([], [PIKACHU_JAB]), "Unexpected guest keys during restoration")
        if current:
            # The selection can commit even if the close acknowledgement was lost.
            eggs.remember_selections(ctx, current)
        toggle_guest_jab(ctx, attack, adding=bool(original_keys), before_toggle=before_restore)

    guard()
    eggs.require(baseline_rules(eggs.rules(ctx), allow_empty=not solo) == original_keys,
                 "Room selection state differs from admission")
    data["after_settings"] = eggs.settings(ctx)
    original_page = initial["file"].get("last_page")
    if original_page != data["after_settings"]["file"].get("last_page") and original_page in routes.TR_PAGES:
        routes.tr_menu_in_room(ctx, page=original_page)
        eggs.close(ctx, room=True)
        data["after_settings"] = eggs.settings(ctx)
    eggs.require(data["after_settings"]["sha256"] == initial["sha256"],
                 "Original room Eggs settings bytes were not restored")


def run(ctx, kind, guard, *, solo, input_guard=None):
    data = {"role": "host" if solo else "guest", "initial_visit": guard()}
    data["native_scene"] = routes.wait_native(ctx, lambda state: (
        state.get("stage") == 2 and (scene := state.get("scene", {})).get("class") == "local_wireless"
        and scene.get("battle") is True and scene.get("netplay") is False),
        cap=9, fresh=("scene",))

    initial = data["before_settings"] = eggs.settings(ctx)
    menu = initial["file"]["menu"]
    original_keys = baseline_rules(menu[eggs.PRECISION], allow_empty=not solo)
    if not solo and original_keys:
        eggs.require_owned_selections(ctx, original_keys)
    eggs.require(all(menu.get(key) == value for key, value in HISTORICAL_MENU.items()),
                 "The historical room Eggs fixture requires Free practice, CPU Pops, Any attack and CPU Show")
    expected_record = [int(index in (7, 9)) for index in range(16)]
    eggs.require(menu.get("input_record") == expected_record, "Guest lacks the live pinned ZR+Down Record chord")
    eggs.see(ctx, game="none", phase="idle")
    data["before_positions"] = positions(ctx, kind)
    with common.take(ctx, data["role"]+"-room-eggs", data, cap=600, sample_game=True) as cue:
        bound = data["buttons"] = controls(ctx, None if solo else lambda _: guard(),
                                           ("attack", "jump") if solo else ("attack", "jump", "special"))

        def same_visit(check=guard):
            current = check()
            eggs.require(current == data["initial_visit"], "Room Eggs crossed the admitted visit")
            return current

        def input_visit():
            return same_visit(input_guard or guard)

        same_visit()
        owned = []
        failure = None

        def before_toggle(before, after):
            input_visit()
            expected = owned or [original_keys]
            eggs.require(selection(ctx) == before and before in expected,
                         "Room keys changed before this visit's selection input")
            owned[:] = [before, after]

        def after_toggle(after):
            same_visit()
            owned[:] = [after]

        try:
            if solo:
                cue("Record the new local Mario Jab while the original Pikachu key stays retained")
                data["solo_recorded"] = record_jab(ctx, bound["attack"])
                eggs.require(selection(ctx) == original_keys, "Solo keys changed before the Mario selection")
                mario_keys = [PIKACHU_JAB, MARIO_JAB]
                data["solo_picked"] = select_cell(ctx, "solo-added-mario-jab",
                                                 before_press=lambda: before_toggle(original_keys, mario_keys))
                close_review(ctx)
                eggs.require(added_mario(selection(ctx)), "Mario Jab was not added independently of Pikachu")
                after_toggle(mario_keys)
            elif not original_keys:
                toggle_guest_jab(ctx, bound["attack"], adding=True, before_toggle=before_toggle,
                                 after_toggle=after_toggle)
            trial(ctx, cue, kind, bound, data, solo, input_visit)
            eggs.stop(ctx, room=True, guard=input_visit)
            same_visit()
            if not solo:
                cue("Record a fresh room-local Pikachu Jab, remove and restore the retained key")
                data["fresh_review"] = guest_review(ctx, bound["attack"], before_toggle=before_toggle,
                                                   after_toggle=after_toggle)
        except BaseException as error:
            failure = error
            raise
        finally:
            try:
                restore_visit(ctx, same_visit, input_visit, solo, original_keys, initial,
                              bound["attack"], owned, data, cue)
            except Exception as error:
                if failure is None:
                    raise
                failure.add_note(f"Room Eggs requires terminal checkout: {error}")
        if solo:
            same_visit()
            routes.play(ctx, "reset-lra")
            until = time.monotonic() + 6
            while time.monotonic() < until:
                data["actors_reset"] = positions(ctx, kind)
                if all(data["actors_reset"][entry][key] == data["before_positions"][entry][key]
                       for entry in (0, 4) for key in STILL):
                    break
                time.sleep(.20)
            else:
                raise RuntimeError("Solo stock actors did not return to their original poses")
        data["after_visit"] = same_visit()
        data["review_required"] = ("Wrong becomes 1 and Valid 1 of 2 on the solo HUD; "
                                   "guest neutral Special leaves Wrong 0 and selected Jab gives Valid 1. "
                                   "Read native movie marks; tr.practice publishes score only.")
    return data


def solo(ctx):
    import solo_room_effects as solo_room
    import smoke_room

    owner = solo_room.admitted(ctx, stage=2)

    def menu_visit():
        block = common.editor.state(ctx, "ssbu.ui", smoke_room.SOLO_HOST)
        return smoke_room.identity(block)

    return run(ctx, "0", lambda: smoke_room.waiting(ctx, owner, stage=2)["identity"],
               solo=True, input_guard=menu_visit)


def guest(ctx):
    import paired
    from runner import StepContext

    host = StepContext(ctx.runner, "peer")
    visit = paired.joined(paired._ui(host), paired._ui(ctx))

    def guard():
        current = paired.joined(paired._ui(host), paired._ui(ctx))
        eggs.require(current == visit, "Guest Eggs crossed the original native room or either boot")
        return current

    def menu_visit():
        host_state, guest_state = paired._ui(host), paired._ui(ctx)
        paired.waiting(host_state, "host")
        paired.same_visit(host_state, visit, "host")
        paired.same_visit(guest_state, visit, "guest")
        values = guest_state["values"]
        eggs.require((values.get("screen"), values.get("observation.active"), values.get("ldn.role"))
                     == (paired.WAITING, "yes", "guest")
                     and values.get("input.owner") in ("native", "unknown", "tr.menu")
                     and values.get("dialog") in ("none", "unknown"),
                     "Guest Eggs selection requires the admitted native Waiting room")
        return visit

    return run(ctx, "8", guard, solo=False, input_guard=menu_visit)
