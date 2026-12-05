"""Measure the same CPU changes with and without preload on the admitted roster."""
import json
import re
import sys
import time
from pathlib import Path

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roster


def slots(ctx, count):
    roster.root_row(ctx, "respawn_invincibility")
    roster.touch(ctx, "down")
    header = roster.menu(ctx, focus="fighters_stages/-/20/row")
    roster.touch(ctx, "down")
    following = roster.menu(ctx, page="fighters_stages")
    collapsed = following.get("row_id") != "cycle_preload_slots"
    if collapsed:
        if following.get("row") != "Eggs-ercise":
            raise RuntimeError(f"Unknown row following the Loading group: {following}")
        roster.touch(ctx, "up")
        roster.menu(ctx, focus=header["focus"])
        roster.touch(ctx, "a")
        roster.touch(ctx, "down")
    target = str(count) if count else "Off"
    visited = set()
    while True:
        current = roster.menu(ctx, row_id="cycle_preload_slots")["list.value"].strip(" <>[]")
        if current.casefold() == target.casefold():
            break
        if current in visited:
            raise RuntimeError(f"Cycle Preload has no {target} setting")
        visited.add(current)
        roster.touch(ctx, "right")
    if collapsed:
        roster.touch(ctx, "up")
        roster.menu(ctx, focus=header["focus"])
        roster.touch(ctx, "a")
    routes.tr_close(ctx)
    setting = json.loads(roster.settings(ctx))["menu"]["cycle_preload_slots"]
    if setting.count(1) != 1 or setting.index(1) != count:
        raise RuntimeError(f"Cycle Preload readback differs: {setting}")


def ready(current):
    body = current.get("notice.body", "")
    fill = re.search(r"\bReady (\d+)/(\d+)", body)
    cold = re.search(r"(\d+) stays? cold", body, re.I)
    limit = re.search(r"Ready Fighters (\d+)/(\d+)", body)
    return (current.get("notice.header", "").lower() == "fighters" and fill is not None
            and int(fill[1]) > 0 and fill[1] == fill[2]
            and ("cold" not in body.lower() or cold is not None and int(cold[1]) == 0)
            and (limit is None or int(limit[1]) >= int(limit[2])))


def residence(ctx):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        current = roster.menu(ctx, open=0)
        if ready(current):
            return current["notice.body"]
    raise RuntimeError(f"No fresh full-ready, zero-cold notice before the press: {current}")


def measured(ctx, previous, target, cue):
    cue(f"ZL+Left {previous} to {target}")
    trial = roster.cycle(ctx, 1, target, duration=100)
    second = roster.settled(ctx, [8, target])
    if int(second["positions"][1]["frame"]) <= int(trial["sample"]["positions"][1]["frame"]):
        raise RuntimeError("The second CPU observation did not advance")
    trial.update(previous=previous, confirmed=second)
    return trial


def original_preload(ctx, baseline):
    menu = json.loads(baseline)["menu"]
    if menu["cycle_preload_sources"] != [0, 0, 1] or menu["cycle_preload_ready_fighters"].index(1) != 6:
        raise RuntimeError("The physical comparison requires Preload Both and Ready Fighters 8")
    return menu["cycle_preload_slots"].index(1), menu["trio_practice"][0] == 1


def clearance(ctx):
    # The All list exceeds the resident budget. Observe loading end, not full residency.
    deadline = time.monotonic() + 90
    quiet = time.monotonic()
    while time.monotonic() < deadline:
        current = roster.menu(ctx, open=0)
        header = current.get("notice.header", "").lower()
        body = current.get("notice.body", "").lower()
        if "loading" in header or "loading" in body:
            quiet = time.monotonic()
        elif header == "fighters" or time.monotonic() - quiet >= 10:
            return current
    raise RuntimeError("The All-series preload did not clear")


def run(ctx, matched=False):
    baseline, result = roster.evidence_start(ctx)
    previous_slots, was_swapping = original_preload(ctx, baseline)
    names = ["Dark Samus", "Yoshi", "Kirby", "Fox"]
    with film.take(ctx, "cpu-preload", cap=720, stop_after_body=True) as cue:
        slots(ctx, 0)
        roster.swapping(ctx, False)
        roster.set_list(ctx, 0, ["Pikachu"] if matched else ["All"])
        roster.set_list(ctx, 1, names if matched else ["All"])
        roster.pick(ctx, 1, "Samus")
        slots(ctx, 5)
        if matched:
            # Prime the four named actors from the pad; these presses are excluded from measurement.
            result["preparatory"] = []
            for kind in (4, 5, 6, 7):
                result["preparatory"].append(roster.cycle(ctx, 1, kind, duration=100))
                if ready(roster.menu(ctx, open=0)):
                    break
            roster.pick(ctx, 1, "Samus")
        series = []
        for count in ((5, 0) if matched else (5,)):
            if count == 0:
                slots(ctx, 0)
                roster.pick(ctx, 1, "Samus")
            observations = []
            previous = 3
            for kind in (range(4, 8) if matched else range(4, 10)):
                roster.settled(ctx, [8, previous])
                if matched:
                    gate = residence(ctx) if count == 5 else None
                else:
                    gate = clearance(ctx)
                trial = measured(ctx, previous, kind, cue)
                trial["ready_before_press"] = gate
                if kind == 4:
                    trial["still"] = str(ctx.shot(f"preload-{count}-dark-samus"))
                observations.append(trial)
                previous = kind
                time.sleep(3)  # Inter-press interval from EF-FS-02.
            series.append(observations)
        result["series"] = series
        roster.pick(ctx, 1, "Link")
        roster.restore_lists(ctx, baseline)
        slots(ctx, previous_slots)
        roster.swapping(ctx, was_swapping)
        roster.evidence_end(ctx, baseline, result)
    return routes._save(ctx, "preload-comparison", result)
