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


_NAME = "fighters-cycle-warmup"
_WARM_CAP = 6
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


def _settled_ready(ctx):
    deadline = time.monotonic() + 18
    while time.monotonic() < deadline:
        ctx.check_stop()
        notice = _fighters_notice(roster.menu(ctx, open=0))
        if _ready_count(notice.get("body", "")):
            return notice
        time.sleep(.1)
    raise RuntimeError("No settled Fighters Ready notice for the unedited list")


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
    capacity, fighter = arm["capacity"], arm["fighter"]
    label = "Full" if arm["full"] else "Room"
    current = _WARM_FIGHTER if arm["full"] else "Mario"
    start = _START + [_WARM_FIGHTER] if arm["full"] else _START
    key, other = roster.ROLE_ROSTERS
    kinds = [routes.fighter_entry(current)["kind"], 2]
    arm["before"] = roster.settled(ctx, kinds)
    before = json.loads(roster.settings(ctx))["menu"]
    expected = start + [fighter]
    if roster.names(before[key]) != start or roster.names(before[other]) != ["Link"]:
        raise RuntimeError(f"{label} start lists must be Player {start} and CPU [Link]")
    if before["cycle_preload_ready_fighters"].index(1) != capacity - 2:
        raise RuntimeError(f"{label} warm-up requires Ready Fighters {capacity}")
    arm["before_notice"] = _settled_ready(ctx)
    if arm["full"] and _ready_count(arm["before_notice"]["body"]) + 2 != capacity:
        raise RuntimeError("Ready Fighters did not remain full after applying its capacity")
    roster.roster_grid(ctx, 0)
    arm["focused_tile"] = roster.cell(ctx, routes.fighter_entry(fighter)["tile"])
    cue(f"{label}: read the existing cycle numbers; {fighter} is unnumbered")
    time.sleep(.5)
    roster.touch(ctx, "a")
    arm["added_tile"] = roster.menu(ctx, open=1, depth=1, **{
        "editor.sel": routes.fighter_entry(fighter)["tile"]
    })
    cue(f"{label}: {fighter} is newly numbered")
    time.sleep(.5)
    cue(f"{label}: close Character Cycles without cycling")
    roster.close_grid(ctx)
    arm["closed_monotonic"] = time.monotonic()
    arm["before_cycle_notice"] = _notice_after_edit(ctx, arm, arm["before_notice"])
    after = json.loads(roster.settings(ctx))["menu"]
    if roster.names(after[key]) != expected or after[other] != before[other]:
        raise RuntimeError(f"{label} cycle edit did not append only {fighter} to Player 1")
    arm["ordered_cycle"] = roster.names(after[key])
    arm["before_cycle"] = roster.settled(ctx, kinds)
    cue(f"{label}: read Fighters notice with {current} still on screen, before any cycle press")
    time.sleep(.7)
    arm["cycles"] = []
    for name in ([fighter] if arm["full"] else ["Link", fighter]):
        cue(f"{label}: one ZL+Right cycle press to {name}")
        arm["cycles"].append(roster.cycle(ctx, 0, routes.fighter_entry(name)["kind"]))
    cue(f"{label}: {fighter} now on screen; Link unchanged")
    time.sleep(.7)


def cycle_warmup(ctx):
    baseline, result = roster.evidence_start(ctx)
    initial = json.loads(baseline)["menu"]
    result["arms"] = []
    try:
        preload.slots(ctx, 0)
        roster.set_list(ctx, 0, _START)
        roster.set_list(ctx, 1, ["Link"])
        roster.swapping(ctx, True)
        preload.loading_choice(ctx, "cycle_preload_sources", 0)  # Fighters
        preload.loading_choice(ctx, "cycle_preload_ready_fighters", _WARM_CAP - 2)
        preload.slots(ctx, 2)
        result["prime_mario"] = roster.cycle(ctx, 0, routes.fighter_entry("Mario")["kind"])
        with film.take(ctx, _NAME, cap=260, stop_after_body=True, sample_game=True) as cue:
            room = {"capacity": _WARM_CAP, "fighter": _WARM_FIGHTER, "full": False}
            result["arms"].append(room)
            _arm(ctx, cue, room)
            # The Fighters notice counts ready extras, while Ready Fighters
            # capacity also includes the two visible native bodies.
            result["before_capacity_change"] = _settled_ready(ctx)
            used = _ready_count(result["before_capacity_change"]["body"]) + 2
            preload.loading_choice(ctx, "cycle_preload_ready_fighters", used - 2)
            full = {"capacity": used, "fighter": _COLD_FIGHTER, "full": True}
            result["arms"].append(full)
            _arm(ctx, cue, full)
    finally:
        # Keep observations even when a pre-press notice or a later cleanup gate fails.
        routes._save(ctx, _NAME, result)
        routes.tr_close(ctx)
        preload.slots(ctx, 0)
        roster.pick(ctx, 0, "Pikachu")
        roster.restore_lists(ctx, baseline)
        for key in ("cycle_preload_ready_fighters", "cycle_preload_sources", "cycle_preload_slots"):
            preload.loading_choice(ctx, key, initial[key].index(1))
        roster.swapping(ctx, initial["trio_practice"][0] == 1)
        roster.evidence_end(ctx, baseline, result)
    return routes._save(ctx, _NAME, result)
