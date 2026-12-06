"""Film release-visible warm-up and at-capacity behaviour after a cycle edit."""

import json
import re
from pathlib import Path
import sys
import time

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))

import preload
import roster
import roster_custody


_NAME = "fighters-cycle-warmup"
_READY_FIGHTERS = "cycle_preload_ready_fighters"
_INITIAL_CAP = 6
_PROBE_CAP = 5
_START = ["Mario", "Link"]
_WARM_FIGHTER = "Donkey Kong"
_COLD_FIGHTER = "Samus"


def _fighters_notice(menu):
    if menu.get("notice.header", "").casefold() != "fighters":
        return {}
    return {"body": menu.get("notice.body", ""), **{
        key: menu[key] for key in ("frame", "epoch", "ack") if key in menu
    }}


def _ready_count(body):
    match = re.fullmatch(r"Ready (\d+)/(\d+)", body)
    return int(match[1]) if match and 0 < int(match[1]) == int(match[2]) else 0


def _full(body, capacity):
    match = re.search(r"\bReady Fighters (\d+)/(\d+): 1 stays cold\b", body)
    return bool(match and (int(match[1]), int(match[2])) == (capacity, capacity + 1))


def _shortfall(body, capacity):
    match = re.search(r" · Ready Fighters (\d+)/(\d+): (\d+) stays? cold$", body)
    if match and int(match[1]) == capacity < int(match[2]) and int(match[3]) > 0:
        return int(match[2])
    return 0


def _wait_for_notice(ctx, accept, error):
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        ctx.check_stop()
        notice = _fighters_notice(roster.menu(ctx, open=0))
        if accept(notice.get("body", "")):
            return notice
        time.sleep(.1)
    raise RuntimeError(f"{error}: {notice}")


def _prepare_capacity(ctx, arm):
    # Ready n/n includes parked Training seats. Only the shortfall suffix
    # reports the planner's budget and whole-cycle body demand.
    preload.loading_choice(ctx, _READY_FIGHTERS, _PROBE_CAP - 2)
    probe = _wait_for_notice(
        ctx, lambda body: _shortfall(body, _PROBE_CAP),
        "No native notice reported the current Ready Fighters demand",
    )
    arm["capacity_probe"] = probe
    demand = arm["demand_before_edit"] = _shortfall(probe["body"], _PROBE_CAP)
    capacity = arm["capacity"] = demand + (0 if arm["full"] else 1)
    if capacity - 2 >= len(preload.CHOICES[_READY_FIGHTERS]):
        raise RuntimeError(f"Requested Ready Fighters {capacity} exceeds the menu range")
    preload.loading_choice(ctx, _READY_FIGHTERS, capacity - 2)
    arm["before_notice"] = _wait_for_notice(
        ctx, _ready_count, "No settled Fighters Ready notice for the unedited list",
    )
    saved = arm["capacity_setting"] = json.loads(roster.settings(ctx))["menu"][_READY_FIGHTERS]
    if saved.count(1) != 1 or saved.index(1) != capacity - 2:
        raise RuntimeError(f"Pre-edit warm-up requires Ready Fighters {capacity}")


def _notice_after_edit(ctx, arm, before):
    deadline = time.monotonic() + 18
    samples = arm["after_close_notices"] = []
    while time.monotonic() < deadline:
        ctx.check_stop()
        notice = _fighters_notice(roster.menu(ctx, open=0))
        body = notice.get("body", "")
        if not body or (samples and samples[-1]["body"] == body):
            time.sleep(.1)
            continue
        notice["seconds_after_menu_close"] = time.monotonic() - arm["closed_monotonic"]
        samples.append(notice)
        if arm["full"] and _full(body, arm["capacity"]) and body != before["body"]:
            return notice
        if not arm["full"] and _ready_count(body) == _ready_count(before["body"]) + 1:
            return notice
        time.sleep(.1)
    raise RuntimeError(f"{arm['fighter']} did not produce a fresh pre-press Fighters notice: {samples}")


def _arm(ctx, cue, arm):
    fighter = arm["fighter"]
    label = "Full" if arm["full"] else "Room"
    current = _WARM_FIGHTER if arm["full"] else "Mario"
    start = _START + [_WARM_FIGHTER] if arm["full"] else _START
    key, other = roster.ROLE_ROSTERS
    kinds = [routes.fighter_entry(current)["kind"], 2]
    before = json.loads(roster.settings(ctx))["menu"]
    expected = start + [fighter]
    if (roster.names(before[key]) != start or roster.names(before[other]) != ["Link"]
            or fighter in start or fighter == "Link"):
        raise RuntimeError(f"{label} start lists must be Player {start} and CPU [Link], without {fighter}")
    if before["cycle_preload_group_swap"] != [1, 0] or before["cycle_preload_bank_members"][0] != 0:
        raise RuntimeError(f"{label} Ready Fighters needs Group Swap On and an active body bank")
    _prepare_capacity(ctx, arm)
    arm["before"] = roster.settled(ctx, kinds)
    cue(f"{label}: Ready Fighters {arm['capacity']}; current cycle needs {arm['demand_before_edit']}")
    roster.roster_grid(ctx, 0)
    arm["focused_tile"] = roster.cell(ctx, routes.fighter_entry(fighter)["tile"])
    cue(f"{label}: read the existing cycle numbers; {fighter} is unnumbered")
    time.sleep(.5)
    owned = roster.begin_list_edit(ctx, 0, before)
    roster.touch(ctx, "a")
    arm["added_tile"] = roster.menu(ctx, open=1, depth=1, **{
        "editor.sel": routes.fighter_entry(fighter)["tile"]
    })
    cue(f"{label}: {fighter} is newly numbered")
    time.sleep(.5)
    cue(f"{label}: close Character Cycles without cycling")
    roster.close_grid(ctx)
    arm["closed_monotonic"] = time.monotonic()
    try:
        arm["before_cycle_notice"] = _notice_after_edit(ctx, arm, arm["before_notice"])
    finally:
        after = json.loads(roster.settings(ctx))["menu"]
        arm["ordered_cycle"] = roster.names(after[key])
        if arm["ordered_cycle"] != expected or after[other] != before[other]:
            raise RuntimeError(f"{label} cycle edit did not append only {fighter} to Player 1")
        owned[key] = list(after[key])
    arm["before_cycle"] = roster.settled(ctx, kinds)
    cue(f"{label}: read Fighters notice with {current} still on screen, before any cycle press")
    time.sleep(.7)
    arm["cycles"] = []
    for name in ([fighter] if arm["full"] else ["Link", fighter]):
        cue(f"{label}: one ZL+Right cycle press to {name}")
        arm["cycles"].append(roster.cycle(ctx, 0, routes.fighter_entry(name)["kind"]))
    cue(f"{label}: {fighter} now on screen; Link unchanged")
    time.sleep(.7)


def _restore(ctx, baseline, initial, result):
    routes.tr_close(ctx)
    preload.slots(ctx, 0)
    roster.pick(ctx, 0, "Pikachu")
    roster.restore_lists(ctx, baseline)
    for key in (_READY_FIGHTERS, "cycle_preload_sources", "cycle_preload_slots"):
        preload.loading_choice(ctx, key, initial[key].index(1))
    roster.swapping(ctx, initial["trio_practice"][0] == 1)
    roster.evidence_end(ctx, baseline, result)


def cycle_warmup(ctx):
    baseline, result = roster.evidence_start(ctx)
    initial = json.loads(baseline)["menu"]
    result["player_selector_before"] = roster_custody.require_ordinary_pikachu(initial)
    result["roster_custody"] = roster_custody.admit(ctx, baseline, result["ui"]["boot"])
    result["arms"] = []
    original_error = None
    try:
        preload.slots(ctx, 0)
        roster.set_list(ctx, 0, _START)
        roster.set_list(ctx, 1, ["Link"])
        roster.swapping(ctx, True)
        preload.loading_choice(ctx, "cycle_preload_sources", 0)  # Fighters
        preload.loading_choice(ctx, _READY_FIGHTERS, _INITIAL_CAP - 2)
        preload.slots(ctx, 2)
        result["prime_mario"] = roster.cycle(ctx, 0, routes.fighter_entry("Mario")["kind"])
        with film.take(ctx, _NAME, cap=260, stop_after_body=True, sample_game=True) as cue:
            room = {"fighter": _WARM_FIGHTER, "full": False}
            result["arms"].append(room)
            _arm(ctx, cue, room)
            full = {"fighter": _COLD_FIGHTER, "full": True}
            result["arms"].append(full)
            _arm(ctx, cue, full)
    except BaseException as error:
        original_error = error
        raise
    finally:
        try:
            _restore(ctx, baseline, initial, result)
        except BaseException as error:
            result["restore_failure"] = repr(error)
            if original_error is None:
                original_error = error
                raise
            original_error.add_note(f"Cycle warm-up checkout also failed: {error!r}")
        finally:
            try:
                routes._save(ctx, _NAME, result)
            except BaseException as error:
                if original_error is None:
                    raise
                original_error.add_note(f"Cycle warm-up receipt write also failed: {error!r}")
                if "restore_failure" in result:
                    try:
                        ctx.log({"row": _NAME, "restore_failure": result["restore_failure"],
                                 "receipt_error": repr(error)})
                    except OSError as log_error:
                        original_error.add_note(f"Cycle warm-up action log also failed: {log_error!r}")
    return result
