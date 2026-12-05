"""Roster and form checks from the physical Training session, driven by the same pad on both hosts."""
import hashlib
import json
import re
import sys
import time
from pathlib import Path

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import editor_hooks


def state(ctx, provider, **fields):
    return editor_hooks.state(ctx, provider, fields)["values"]


def touch(ctx, button, ms=88):
    ctx.press(button, ms=ms)
    time.sleep(.14)  # Together with StepContext.press's neutral 50 ms, the filmed 190 ms gap.


def menu(ctx, **fields):
    return state(ctx, "tr.menu", **fields)


def root_row(ctx, name):
    routes.tr_open(ctx, page="fighters_stages")
    seen = set()
    while True:
        current = menu(ctx, open=1, page="fighters_stages", depth=0)
        if name in (current.get("row_id"), current.get("row")):
            return current
        key = (current["cursor"], current.get("focus"))
        if key in seen:
            raise RuntimeError(f"{name} did not occur on the Fighters & Stages page")
        seen.add(key)
        touch(ctx, "down")


def open_grid(ctx, row):
    root_row(ctx, row)
    touch(ctx, "a")
    return menu(ctx, open=1, page="fighters_stages", depth=1)


def cell(ctx, target):
    def move(direction):
        touch(ctx, direction)
        return int(menu(ctx, open=1, depth=1)["editor.sel"])

    start = int(menu(ctx, open=1, depth=1)["editor.sel"])
    routes.tr_grid_walk(start, target, move)
    return menu(ctx, open=1, depth=1, **{"editor.sel": target})


def pick_grid(ctx, seat, tile):
    open_grid(ctx, ("player_character", "cpu_character")[seat])
    cell(ctx, tile)


def close_grid(ctx):
    touch(ctx, "b")
    menu(ctx, open=1, depth=0)
    routes.tr_close(ctx)


def apply(ctx, tile):
    menu(ctx, open=1, depth=1, **{"editor.sel": tile})
    touch(ctx, "a")
    menu(ctx, open=1, depth=1)
    close_grid(ctx)


def kinds(sample):
    return [int(sample["positions"][entry]["kind"]) for entry in (0, 1)]


def settled(ctx, expected):
    until = time.monotonic() + 28  # Physical roster procedure's measured observation window.
    while time.monotonic() < until:
        sample = routes.fenced_positions(ctx, cap=min(8, max(.01, until-time.monotonic())))
        if kinds(sample) == expected:
            return sample
        time.sleep(.4)
    raise RuntimeError(f"Expected the settled native roster {expected}, observed {kinds(sample)}")


def seat_kinds(seat, kind):
    result = [8, 2]  # Admitted Pikachu/Link Battlefield Training fixture.
    result[seat] = kind
    return result


def pick(ctx, seat, name):
    fighter = routes.fighter_entry(name)
    pick_grid(ctx, seat, fighter["tile"])
    apply(ctx, fighter["tile"])
    return settled(ctx, seat_kinds(seat, fighter["kind"]))


def settings(ctx):
    return routes._fetch_settings(ctx, cap=12)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def evidence_start(ctx):
    ui = state(ctx, "ssbu.ui", screen="training")
    menu(ctx, open=0)
    practice = state(ctx, "tr.practice", phase="idle")
    baseline = settings(ctx)
    return baseline, {"ui": ui, "practice": practice, "entry": settled(ctx, [8, 2]),
                      "settings_before_sha256": digest(baseline)}


def evidence_end(ctx, baseline, result):
    result["restored_fighters"] = settled(ctx, [8, 2])
    raw = settings(ctx)
    result["settings_after_sha256"] = digest(raw)
    if raw != baseline:
        raise RuntimeError("Roster procedure did not restore the original settings bytes")


def advance_preview(ctx, tile):
    touch(ctx, "x")
    menu(ctx, open=1, depth=1, **{"editor.sel": tile})


def partner(ctx, seat, expected):
    roster = routes.native_state(ctx, fresh=("roster",), roster_entries=(seat,))["roster"]
    if roster[seat]["nana"] != expected:
        raise RuntimeError(f"Native climber partner state differed: {roster}")
    return roster[seat]


def observed_palette(ctx, initial_lines, role, kind, costume):
    build = ctx.runner.plan["target"]["plugin"]["commit"][:8]
    pattern = re.compile(rf"\d+ hw=1 path=form\.palette build={build} role={role} "
                         rf"kind={kind:02x} costume={costume:02x} from=[0-9a-f]{{2}}")
    return course_io.new_event(ctx, initial_lines, pattern)


def palette(ctx, fighter, seat, costumes):
    baseline, result = evidence_start(ctx)
    ref = routes.fighter_entry(fighter)
    tile, kind = ref["tile"], ref["kind"]
    original = ("Pikachu", "Link")[seat]
    first = course_io.file_bytes(ctx, "events.log", missing_ok=True) or b""
    initial_lines = first.decode().splitlines()
    role = ("p1", "cpu")[seat]
    result.update(fighter=fighter, seat=seat, applications=[])

    with film.take(ctx, "native-palette", cap=360, stop_after_body=True) as cue:
        if original != fighter:
            pick(ctx, seat, fighter)
        pick_grid(ctx, seat, tile)
        cue("initial picker portrait")
        result["initial_picker"] = str(ctx.shot("initial-picker"))
        for _ in costumes:
            advance_preview(ctx, tile)
        cue("wrapped picker portrait")
        result["wrapped_picker"] = str(ctx.shot("wrapped-picker"))
        for index, costume in enumerate(costumes[1:], start=1):
            if index > 1:
                pick_grid(ctx, seat, tile)
            advance_preview(ctx, tile)
            before_apply = settled(ctx, seat_kinds(seat, kind))
            apply(ctx, tile)
            sample = settled(ctx, seat_kinds(seat, kind))
            record = {"costume": costume, "preview_fighters": before_apply, "applied": sample,
                      "event": observed_palette(ctx, initial_lines, role, kind, costume)}
            if fighter == "Ice Climbers":
                record["partner"] = partner(ctx, seat, True)
            result["applications"].append(record)
            if index == 1:
                time.sleep(3.8)  # Settled portrait timestamp from the physical form procedure.
                settled(ctx, seat_kinds(seat, kind))
                cue("applied variant on the selected seat and HUD")
                result["applied_body"] = str(ctx.shot("applied-body"))
        pick_grid(ctx, seat, tile)
        advance_preview(ctx, tile)
        apply(ctx, tile)
        if fighter != original:
            pick(ctx, seat, original)
        evidence_end(ctx, baseline, result)
    return routes._save(ctx, "palette-evidence", result)


def members(ctx, group, expected):
    baseline, result = evidence_start(ctx)
    tile = next(t["tile"] for t in routes.tables()["css_tiles"] if t.get("shared") == group)
    result["members"] = []
    with film.take(ctx, "native-shared-members", cap=240, stop_after_body=True) as cue:
        for index, kind in enumerate(expected):
            pick_grid(ctx, 0, tile)
            # Shared actor tiles start on the first member on every visit.
            for _ in range(len(expected) if index == 0 else index):
                advance_preview(ctx, tile)
            apply(ctx, tile)
            sample = settled(ctx, [kind, 2])
            active = routes.native_state(ctx, fresh=("roster",), roster_entries=(0,))["roster"][0]
            if active["kind"] != kind:
                raise RuntimeError(f"Expected member kind {kind}, saw {active}")
            result["members"].append({"kind": kind, "positions": sample, "roster": active})
            cue(f"active member {kind}")
            result["members"][-1]["still"] = str(ctx.shot(f"member-{kind}"))
        pick(ctx, 0, "Pikachu")
        evidence_end(ctx, baseline, result)
    return routes._save(ctx, "shared-members", result)


ROLE_ROSTERS = ("player_roster", "cpu_roster")
SOLO = ("solo_popo_player_cycle", "solo_popo_cpu")


def names(packed):
    catalog = routes.tables()["roster_catalog"]
    if len(packed) != 1 + 2 * len(catalog):
        raise ValueError("Cycle list and native roster table differ")
    if packed[0]:
        return ["All"]
    ranks = packed[1:1 + len(catalog)]
    return [name for _, name in sorted((rank, fighter["name"])
                                       for fighter, rank in zip(catalog, ranks) if rank)]


def roster_grid(ctx, seat):
    open_grid(ctx, "player_roster")
    if seat == 1:
        touch(ctx, "zr")
        menu(ctx, open=1, depth=1)


def modify_list(ctx, seat, operations):
    roster_grid(ctx, seat)
    for button, name in operations:
        target = 86 if name == "All" else routes.fighter_entry(name)["tile"]
        cell(ctx, target)
        touch(ctx, button)
        menu(ctx, open=1, depth=1, **{"editor.sel": target})
    close_grid(ctx)


def set_list(ctx, seat, choices):
    key, other = ROLE_ROSTERS[seat], ROLE_ROSTERS[1 - seat]
    before = json.loads(settings(ctx))["menu"]
    if names(before[key]) == choices:
        return
    sequence = ["All"] if choices == ["All"] else ["All", *choices]
    modify_list(ctx, seat, [("a", name) for name in sequence])
    after = json.loads(settings(ctx))["menu"]
    if names(after[key]) != choices or before[other] != after[other]:
        raise RuntimeError(f"Cycle membership did not match the requested role and order: {choices}")


def restore_lists(ctx, baseline):
    original = json.loads(baseline)["menu"]
    root_row(ctx, "player_roster")
    touch(ctx, "y")  # restores the saved defaults, preserving implicit costume slots
    routes.tr_close(ctx)
    for seat, key in enumerate(ROLE_ROSTERS):
        current = json.loads(settings(ctx))["menu"][key]
        if current == original[key]:
            continue
        old, wanted = names(current), names(original[key])
        # Retain the default prefix in its stored representation whenever possible.
        kept = [name for name in old if name in wanted]
        if old != ["All"] and kept and kept == wanted[:len(kept)]:
            edits = [("r", name) for name in old if name not in kept]
            edits.extend(("a", name) for name in wanted[len(kept):])
            modify_list(ctx, seat, edits)
        else:
            set_list(ctx, seat, wanted)
    after = json.loads(settings(ctx))["menu"]
    if any(after[key] != original[key] for key in ROLE_ROSTERS):
        raise RuntimeError("The two ranked cycle lists and stored forms did not return to baseline")


def swapping(ctx, enabled):
    wanted = "[ON]" if enabled else "[OFF]"
    current = root_row(ctx, "trio_practice")
    if current.get("list.value") != wanted:
        touch(ctx, "a")
        menu(ctx, row_id="trio_practice", **{"list.value": wanted})
    routes.tr_close(ctx)


def cycle(ctx, seat, expected, duration=88):
    name = f"cycle-{'cpu' if seat else 'player'}-{duration}"
    stamp = time.monotonic()
    ctx.play(name, among=("cycle-player-88", "cycle-cpu-88", "cycle-cpu-100"))
    after = settled(ctx, seat_kinds(seat, expected))
    return {"expected": expected, "chord_ms": duration, "press_monotonic": stamp,
            "observed_upper_seconds": time.monotonic() - stamp, "sample": after}


def player_switch(ctx, numbered=False):
    baseline, result = evidence_start(ctx)
    original = json.loads(baseline)["menu"]["trio_practice"][0] == 1
    with film.take(ctx, "named-player-cycle", cap=260, stop_after_body=True) as cue:
        if numbered:
            set_list(ctx, 0, ["Donkey Kong", "Link", "Ness"])
            swapping(ctx, True)
            result["swaps"] = [cycle(ctx, 0, kind) for kind in (1, 2, 10, 8)]
            cue("verified return to the original Pikachu")
            result["still"] = str(ctx.shot("stock-pikachu"))
        else:
            set_list(ctx, 0, ["All"])
            pick(ctx, 0, "Mario")
            swapping(ctx, False)
            ctx.play("cycle-player-88")
            result["disabled"] = settled(ctx, [0, 2])
            swapping(ctx, True)
            result["enabled"] = cycle(ctx, 0, 1)
            cue("same chord loads Donkey Kong with Player Swapping enabled")
            result["still"] = str(ctx.shot("enabled-donkey-kong"))
            pick(ctx, 0, "Pikachu")
        restore_lists(ctx, baseline)
        swapping(ctx, original)
        evidence_end(ctx, baseline, result)
    return routes._save(ctx, "player-cycle", result)


def singleton(ctx):
    baseline, result = evidence_start(ctx)
    with film.take(ctx, "singleton-cpu", cap=220, stop_after_body=True) as cue:
        set_list(ctx, 1, ["Pikachu"])
        result["first"] = cycle(ctx, 1, 8)
        ctx.play("cycle-cpu-88")
        # A direct CPU pick differs from the fighter parked by the stock CSS.
        until = time.monotonic() + 28
        while time.monotonic() < until:
            sample = routes.fenced_positions(ctx)
            if kinds(sample)[0] == 8 and kinds(sample)[1] != 8:
                break
        else:
            raise RuntimeError("Singleton CPU did not return to the parked original")
        original = kinds(sample)[1]
        result["parked"] = sample
        result["repeat"] = [cycle(ctx, 1, 8), cycle(ctx, 1, original)]
        cue("singleton and parked original repeated")
        result["still"] = str(ctx.shot("parked-original"))
        pick(ctx, 1, "Link")
        restore_lists(ctx, baseline)
        evidence_end(ctx, baseline, result)
    return routes._save(ctx, "singleton", result)


def solo(ctx, seat, wanted):
    key = SOLO[seat]
    before = json.loads(settings(ctx))["menu"][key]
    if before == [int(wanted), int(not wanted)]:
        return
    roster_grid(ctx, seat)
    cell(ctx, routes.fighter_entry("Ice Climbers")["tile"])
    touch(ctx, "y")
    close_grid(ctx)
    if json.loads(settings(ctx))["menu"][key] != [int(wanted), int(not wanted)]:
        raise RuntimeError("The chosen cycle's Solo mark did not change")


def climber_cycle(ctx, seat):
    baseline, result = evidence_start(ctx)
    original = json.loads(baseline)["menu"]
    result["cases"] = []
    with film.take(ctx, "ice-climber-pair-control", cap=320, stop_after_body=True) as cue:
        set_list(ctx, seat, ["Ice Climbers"])
        if seat == 0:
            swapping(ctx, True)
        for marked in (True, False):
            solo(ctx, seat, marked)
            case = {"marked": marked}
            if seat == 0:
                pick(ctx, 0, "Ice Climbers")
                case["direct_pair"] = partner(ctx, 0, True)
                pick(ctx, 0, "Pikachu")
            case["numbered"] = cycle(ctx, seat, routes.fighter_entry("Ice Climbers")["kind"])
            case["partners"] = [partner(ctx, seat, not marked), partner(ctx, seat, not marked)]
            result["cases"].append(case)
            cue("numbered Solo" if marked else "numbered pair")
            case["still"] = str(ctx.shot("numbered-solo" if marked else "numbered-pair"))
            pick(ctx, seat, ("Pikachu", "Link")[seat])
        restore_lists(ctx, baseline)
        solo(ctx, seat, original[SOLO[seat]][0] == 1)
        if seat == 0:
            swapping(ctx, original["trio_practice"][0] == 1)
        evidence_end(ctx, baseline, result)
    return routes._save(ctx, "climber-cycle", result)
