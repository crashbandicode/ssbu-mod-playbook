"""Measure the same CPU changes with and without preload on the admitted roster."""
from concurrent.futures import Future, ThreadPoolExecutor
import json
import re
import sys
import time
from pathlib import Path

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roster


CHOICES = {
    "cycle_preload_slots": ["Off", "1", "2", "3", "4", "5"],
    "cycle_preload_sources": ["Fighters", "Hats", "Both"],
    "cycle_preload_ready_fighters": [str(n) for n in range(2, 13)],
}


def focus_loading(ctx, key, field="row_id"):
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
    visited = set()
    while (following := roster.menu(ctx, open=1, depth=0)).get(field) != key:
        if following["focus"] in visited:
            raise RuntimeError(f"Loading group has no {key} setting")
        visited.add(following["focus"])
        roster.touch(ctx, "down")
    return header, collapsed


def close_loading(ctx, header, collapsed):
    if collapsed:
        visited = set()
        while (current := roster.menu(ctx, open=1, depth=0))["focus"] != header["focus"]:
            if current["focus"] in visited:
                raise RuntimeError("Could not return to the Loading group header")
            visited.add(current["focus"])
            roster.touch(ctx, "up")
        roster.touch(ctx, "a")
    routes.tr_close(ctx)


def loading_choice(ctx, key, selected):
    target = CHOICES[key][selected]
    menu = json.loads(roster.settings(ctx))["menu"]
    if menu[key].index(1) == selected:
        return
    header, collapsed = focus_loading(ctx, key)
    try:
        choices = [label.casefold() for label in CHOICES[key]]
        current = roster.menu(ctx, row_id=key)
        index = choices.index(current["list.value"].strip(" <>[]").casefold())
        while index != selected:
            step = 1 if index < selected else -1
            ack = int(current["ack"]) + 1
            roster.touch(ctx, "right" if step == 1 else "left")
            current = roster.menu(ctx, row_id=key, ack=ack, **{"ack.result": "handled"})
            index += step
            if current["list.value"].strip(" <>[]").casefold() != choices[index]:
                raise RuntimeError(f"{key} expected {CHOICES[key][index]} on the way to {target}, got {current['list.value']}")
    finally:
        close_loading(ctx, header, collapsed)
    setting = json.loads(roster.settings(ctx))["menu"][key]
    if setting.count(1) != 1 or setting.index(1) != selected:
        raise RuntimeError(f"{key} readback differs: {setting}")


def slots(ctx, count):
    loading_choice(ctx, "cycle_preload_slots", count)


def ready(current):
    body = current.get("notice.body", "")
    fill = re.search(r"\bReady (\d+)/(\d+)", body)
    cold = re.search(r"(\d+) stays? cold", body, re.I)
    limit = re.search(r"Ready Fighters (\d+)/(\d+)", body)
    return (current.get("notice.header", "").lower() == "fighters" and fill is not None
            and int(fill[1]) > 0 and fill[1] == fill[2]
            and ("cold" not in body.lower() or cold is not None and int(cold[1]) == 0)
            and (limit is None or int(limit[1]) >= int(limit[2])))


def prepress_class(current):
    body = current.get("notice.body", "")
    if ready(current) and re.search(r"\bReady 8/8\b", body):
        return "resident"
    if current.get("notice.header", "").lower() == "fighters" and re.search(r"\bLoading \d+/8\b", body):
        return "refill"
    return "unconfirmed"


def residence(ctx):
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        current = roster.menu(ctx, open=0)
        if prepress_class(current) == "resident":
            return current
    raise RuntimeError(f"No fresh full-ready, zero-cold notice before the press: {current}")


def press_cpu(ctx):
    ctx.play("cycle-cpu-100")


def prime_cpu(ctx, kind):
    """The physical donor tracked the native notice and fighters for five seconds per chord."""
    dispatched = Future()

    def play():
        dispatched.set_result(time.monotonic())
        press_cpu(ctx)

    samples = []
    with ThreadPoolExecutor(max_workers=1) as controller:
        press = controller.submit(play)
        stamp = dispatched.result()
        while not samples or time.monotonic() < stamp + 5:
            positions = routes.fenced_positions(ctx)
            menu = roster.menu(ctx, open=0)
            samples.append({"elapsed_s": time.monotonic() - stamp, "positions": positions,
                            "notice": {k: menu[k] for k in ("notice.header", "notice.body")}})
            if press.done():
                press.result()
        press.result()
    if roster.kinds(samples[-1]["positions"]) != [8, kind]:
        raise RuntimeError(f"Preparatory CPU cycle expected Pikachu and kind {kind}, got {samples[-1]}")
    return {"expected": kind, "chord_ms": 100, "press_monotonic": stamp, "samples": samples,
            "notice_after": samples[-1]["notice"]}


def measured(ctx, previous, target, cue):
    # The pad call waits through its neutral gap. Observe in parallel so its return
    # time cannot be mistaken for the first native change on a warm swap.
    cue(f"ZL+Left {previous} to {target}")
    samples = []
    stamp = time.monotonic()
    deadline = stamp + 28
    with ThreadPoolExecutor(max_workers=1) as controller:
        press = controller.submit(press_cpu, ctx)
        while time.monotonic() < deadline:
            frame = routes.fenced_positions(ctx, cap=min(8, deadline - time.monotonic()))
            observed = time.monotonic() - stamp
            kinds = roster.kinds(frame)
            if kinds[0] != 8 or kinds[1] not in (previous, target):
                raise RuntimeError(f"Unexpected native bodies during the CPU cycle: {kinds}")
            if kinds[1] == target:
                if not samples or int(frame["positions"][1]["frame"]) > int(samples[-1]["sample"]["positions"][1]["frame"]):
                    samples.append({"upper_seconds": observed, "sample": frame})
                if len(samples) == 2:
                    break
            elif samples:
                raise RuntimeError("CPU returned to the previous fighter before the second confirmation")
            if press.done():
                press.result()
        press.result()
    if len(samples) != 2:
        raise RuntimeError(f"CPU transition {previous} to {target} did not settle")
    return {"previous": previous, "expected": target, "chord_ms": 100, "press_monotonic": stamp,
            "observed_upper_seconds": samples[0]["upper_seconds"], "observations": samples}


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
    initial = json.loads(baseline)["menu"]
    names = ["Dark Samus", "Yoshi", "Kirby", "Fox"]

    def restore():
        roster.pick(ctx, 1, "Link")
        roster.restore_lists(ctx, baseline)
        for key in ("cycle_preload_ready_fighters", "cycle_preload_sources", "cycle_preload_slots"):
            loading_choice(ctx, key, initial[key].index(1))
        roster.swapping(ctx, initial["trio_practice"][0] == 1)
        roster.evidence_end(ctx, baseline, result)

    with film.take(ctx, "cpu-preload", cap=film.NATIVE_MP4_MAX_SECONDS, stop_after_body=True,
                   sample_game=True) as cue, roster.restoring(ctx, restore):
        slots(ctx, 0)
        loading_choice(ctx, "cycle_preload_sources", 2)  # Both
        loading_choice(ctx, "cycle_preload_ready_fighters", 6)  # Ready Fighters 8
        roster.swapping(ctx, False)
        roster.set_list(ctx, 0, ["Pikachu"] if matched else ["All"])
        roster.set_list(ctx, 1, names + ["Pikachu"] if matched else ["All"])
        roster.pick(ctx, 1, "Samus")
        slots(ctx, 5)
        if matched:
            # The physical four-name control reduced a live five-name list after cycling
            # through its parked original. Keep that bank history out of the timed pairs.
            parked = roster.parked_cpu(ctx, ctx.runner.parity_boots[ctx.on])
            result["five_name_preparatory"] = []
            for kind in (4, 5, 6, 7, 8, parked):
                result["five_name_preparatory"].append(prime_cpu(ctx, kind))
            routes._save(ctx, "preload-five-name-prime", result["five_name_preparatory"])
            roster.set_list(ctx, 1, names)
            roster.pick(ctx, 1, "Samus")
            result["preparatory"] = []
            for kind in (4, 5, 6, 7):
                trial = prime_cpu(ctx, kind)
                result["preparatory"].append(trial)
                if any(prepress_class(sample["notice"]) == "resident" for sample in trial["samples"]):
                    break
            routes._save(ctx, "preload-four-name-prime", result["preparatory"])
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
                    gate = residence(ctx) if count == 5 and not observations else roster.menu(ctx, open=0)
                else:
                    gate = clearance(ctx)
                trial = measured(ctx, previous, kind, cue)
                trial["ready_before_press"] = gate
                if matched:
                    trial["cohort"] = prepress_class(gate) if count == 5 else "off"
                if kind == 4:
                    trial["still"] = str(ctx.shot(f"preload-{count}-dark-samus"))
                observations.append(trial)
                previous = kind
                time.sleep(3)  # Inter-press interval from EF-FS-02.
            series.append(observations)
        result["series"] = series
    if matched:
        result["native_pairs"] = [
            {"kind": warm["expected"], "cohort": warm["cohort"], "ready": warm["ready_before_press"],
             "warm_upper_seconds": warm["observed_upper_seconds"], "off_upper_seconds": cold["observed_upper_seconds"]}
            for warm, cold in zip(*result["series"], strict=True)]
    return routes._save(ctx, "preload-comparison", result)

def capacity_help(ctx):
    baseline, result = roster.evidence_start(ctx)
    original = json.loads(baseline)["menu"]["cycle_preload_ready_fighters"].index(1)
    with film.take(ctx, "swap-capacity-help", cap=180, stop_after_body=True, sample_game=True) as cue:
        try:
            loading_choice(ctx, "cycle_preload_ready_fighters", 0)  # two total, both on screen
            header, collapsed = focus_loading(ctx, "Swap groups", "row")
            try:
                result["cap"] = json.loads(roster.settings(ctx))["menu"]["cycle_preload_ready_fighters"]
                if result["cap"].index(1) != 0:
                    raise RuntimeError("Ready Fighters must be two")
                cue("Read the free-body counts beside Swap groups: PT 3, Aegis 2")
                time.sleep(1)
                roster.touch(ctx, "a")
                for index in range(5):
                    if index:
                        roster.touch(ctx, "down")
                    focused = roster.menu(ctx, **{"list": "swap_groups", "list.index": index})
                result["focus"] = focused
                cue("PT / Aegis groups selected under the limited capacity")
                time.sleep(1)
            finally:
                try:
                    if roster.menu(ctx).get("list") == "swap_groups":
                        roster.touch(ctx, "b")
                        roster.menu(ctx, row="Swap groups")
                finally:
                    close_loading(ctx, header, collapsed)
        finally:
            routes.tr_close(ctx)
            loading_choice(ctx, "cycle_preload_ready_fighters", original)
    roster.evidence_end(ctx, baseline, result)
    result["capture"] = json.loads((Path(ctx.row_dir) / "swap-capacity-help-take.json").read_bytes())
    return routes._save(ctx, "capacity-help-evidence", result)
