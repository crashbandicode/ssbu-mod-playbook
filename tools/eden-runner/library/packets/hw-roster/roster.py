"""Roster and form checks from the physical Training session, driven by the same pad on both hosts."""
import hashlib
import json
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import editor_hooks

SETTLE_SECONDS = 28  # The physical roster procedure's measured observation window.


def state(ctx, provider, **fields):
    return editor_hooks.state(ctx, provider, fields)["values"]


def touch(ctx, button, ms=88):
    ctx.press(button, ms=ms)
    time.sleep(.14)  # Together with StepContext.press's neutral 50 ms, the filmed 190 ms gap.


def menu(ctx, **fields):
    return state(ctx, "tr.menu", **fields)


def root_row(ctx, name):
    routes.tr_goto(ctx, page="fighters_stages", path=[name])
    return menu(ctx, open=1, page="fighters_stages", depth=0, row_id=name)


def menu_tap(ctx, before, button, **fields):
    ack = int(before["ack"]) + 1
    touch(ctx, button)
    return menu(ctx, **fields, ack=ack, **{"ack.result": "handled"})


def open_grid(ctx, row):
    before = root_row(ctx, row)
    return menu_tap(ctx, before, "a", open=1, page="fighters_stages", depth=1)


def cell(ctx, target, *, current=None):
    if current is None:
        current = menu(ctx, open=1, page="fighters_stages", depth=1)

    def move(direction):
        nonlocal current
        current = menu_tap(ctx, current, direction, open=1, page="fighters_stages", depth=1)
        return int(current["editor.sel"])

    routes.tr_grid_walk(int(current["editor.sel"]), target, move)
    return current


def pick_grid(ctx, seat, tile):
    current = open_grid(ctx, ("player_character", "cpu_character")[seat])
    return cell(ctx, tile, current=current)


def close_grid(ctx):
    before = menu(ctx, open=1, page="fighters_stages", depth=1)
    menu_tap(ctx, before, "b", open=1, page="fighters_stages", depth=0)
    routes.tr_close(ctx)


def apply(ctx, tile):
    focused = menu(ctx, open=1, page="fighters_stages", depth=1, **{"editor.sel": tile})
    menu_tap(ctx, focused, "a", open=1, page="fighters_stages", depth=1, **{"editor.sel": tile})
    close_grid(ctx)


def kinds(sample):
    return [int(sample["positions"][entry]["kind"]) for entry in (0, 1)]


def settled(ctx, expected):
    until = time.monotonic() + SETTLE_SECONDS
    sample = None
    while time.monotonic() < until:
        ctx.check_stop()
        sample = routes.fenced_positions(ctx, cap=min(8, max(.01, until-time.monotonic())))
        if kinds(sample) == expected:
            return sample
        time.sleep(.4)
    observed = kinds(sample) if sample is not None else None
    raise RuntimeError(f"Expected the settled native roster {expected}, observed {observed}")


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
    ctx.roster_entry = baseline
    ctx.roster_edits = {}
    return baseline, {"ui": ui, "practice": practice, "entry": settled(ctx, [8, 2]),
                      "settings_before_sha256": digest(baseline)}


def evidence_end(ctx, baseline, result, *, solo_seat=None):
    result["restored_fighters"] = settled(ctx, [8, 2])
    raw = settings(ctx)
    result["settings_after_sha256"] = digest(raw)
    if raw == baseline:
        return
    if solo_seat is not None:
        key = SOLO[solo_seat]
        before, after = json.loads(baseline), json.loads(raw)
        if (key in before["menu"]) != (key in after["menu"]):
            saved, explicit, absent = (after, raw, baseline) if key in after["menu"] else (before, baseline, raw)
            # The native writer emits a pretty JSON object. Removing only this Off member
            # must recover the original bytes, with the observed file also in that exact format.
            def native_bytes(value):
                return json.dumps(value, indent=2, ensure_ascii=False).encode()

            saved["menu"][key] = [0, 1]
            if native_bytes(saved) == explicit:
                del saved["menu"][key]
                if native_bytes(saved) == absent:
                    result["serialized_default_off"] = key
                    return
    raise RuntimeError("Roster procedure did not restore the original settings bytes")


@contextmanager
def restoring(ctx, restore):
    try:
        yield
    except Exception as failed:
        try:
            ctx.check_stop()
            state(ctx, "ssbu.ui", screen="training", **{"pause.open": "no"})
            menu(ctx, keyboard=0)
            routes.tr_close(ctx)
            restore()
        except Exception as cleanup_error:
            failed.add_note(f"In-session roster restore did not finish: {cleanup_error}")
        raise
    else:
        restore()


def advance_preview(ctx, tile):
    focused = menu(ctx, open=1, page="fighters_stages", depth=1, **{"editor.sel": tile})
    menu_tap(ctx, focused, "x", open=1, page="fighters_stages", depth=1, **{"editor.sel": tile})


def partner(ctx, seat, expected, *, settle=False):
    kind = routes.fighter_entry("Ice Climbers")["kind"]

    def matches(sample):
        body = sample["roster"][seat]
        return body["kind"] == kind and body["nana"] == expected

    if settle:
        sample = routes.wait_native(ctx, matches, fresh=("roster",), roster_entries=(seat,))
    else:
        sample = routes.native_state(ctx, fresh=("roster",), roster_entries=(seat,))
        if not matches(sample):
            raise RuntimeError(f"Native climber or partner on seat {seat} differed: {sample['roster'][seat]}")
    return {**sample["roster"][seat], "frame": sample["roster_frames"][seat]}


def partner_pair(ctx, seat, expected):
    first = partner(ctx, seat, expected)
    until = time.monotonic() + 6  # Native roster request deadline.
    while time.monotonic() < until:
        second = partner(ctx, seat, expected)
        if second["frame"] > first["frame"]:
            return [first, second]
    raise RuntimeError(f"Second climber callback did not advance from frame {first['frame']}")


def palette_pattern(build, role, kind, costume, previous):
    return re.compile(rf"\d+ hw=1 path=form\.palette build={build} role={role} "
                      rf"kind={kind:02x} costume={costume:02x} from={previous:02x}")


def observed_palette(ctx, before, role, kind, costume, previous):
    build = ctx.runner.plan["target"]["plugin"]["commit"][:8]
    pattern = palette_pattern(build, role, kind, costume, previous)
    try:
        return course_io.new_event(ctx, before, pattern)
    except RuntimeError as error:
        # Prior-run log entries can share a build, so they never qualify a fresh apply.
        if str(error).startswith("No new release event") and any(pattern.fullmatch(line) for line in before):
            raise RuntimeError(f"No fresh {role} {kind:02x}/{costume:02x} receipt. An earlier matching "
                               "event exists. A spent first-seen slot requires a fresh guest.") from error
        raise


def cpu_palette_fixture(ctx, boot, before, cue):
    """Start a donor at c00 even when stock Training assigned CPU Link another colour."""
    build = ctx.runner.plan["target"]["plugin"]["commit"][:8]
    pattern = re.compile(rf"\d+ hw=1 path=form\.palette build={build} role=cpu kind=3a costume=00 from=0[0-7]")
    marker = Path(ctx.runner.out) / "cpu-palette-first.json"
    previous = json.loads(marker.read_bytes()) if marker.is_file() else {}
    cue("stock CPU Link before palette setup")
    body = pick(ctx, 1, "Bowser Jr.")
    if previous.get("boot") == boot and previous.get("build") == build:
        event = previous["event"]
        if event not in before or not pattern.fullmatch(event):
            raise RuntimeError("The CPU singleton receipt is missing from this boot's guest event log")
        source = "same-boot-first-seen"
    else:
        event = course_io.new_event(ctx, before, pattern)
        source = "fresh-first-seen"
        tmp = marker.with_suffix(".next")
        tmp.write_text(json.dumps({"boot": boot, "build": build, "event": event}) + "\n")
        tmp.replace(marker)
    cue("CPU Bowser Jr. singleton c00 before the target character")
    return {"boot": boot, "event": event, "source": source, "body": body}


def palette(ctx, fighter, seat, costumes):
    baseline, result = evidence_start(ctx)
    ref = routes.fighter_entry(fighter)
    tile, kind = ref["tile"], ref["kind"]
    original = ("Pikachu", "Link")[seat]
    first = course_io.file_bytes(ctx, "events.log", missing_ok=True) or b""
    initial_lines = first.decode().splitlines()
    role = ("p1", "cpu")[seat]
    result.update(fighter=fighter, seat=seat, applications=[])
    attempted_pick = False

    def restore():
        if attempted_pick and fighter != original:
            pick(ctx, seat, original)
            if seat == 1:
                cue("stock CPU Link restored after the target palette")
        elif attempted_pick and "restored_palette" not in result:
            restore_pikachu_form(ctx, baseline, tile, kind)
        evidence_end(ctx, baseline, result)

    with film.take(ctx, "native-palette", cap=360, stop_after_body=True, sample_game=True) as cue, \
            restoring(ctx, restore):
        if seat == 1:
            attempted_pick = True
            result["cpu_palette_fixture"] = cpu_palette_fixture(ctx, result["ui"]["boot"], initial_lines, cue)
        if original != fighter:
            attempted_pick = True
            pick(ctx, seat, fighter)
        pick_grid(ctx, seat, tile)
        cue("initial picker portrait")
        result["initial_picker"] = str(ctx.shot("initial-picker"))
        for _ in costumes:
            advance_preview(ctx, tile)
        cue("wrapped picker portrait")
        result["wrapped_picker"] = str(ctx.shot("wrapped-picker"))
        for index, costume in enumerate([*costumes, costumes[0]]):
            returning = index == len(costumes)
            previous = costumes[index - 1] if index else costumes[0]
            if index:
                pick_grid(ctx, seat, tile)
                advance_preview(ctx, tile)
            before_apply = settled(ctx, seat_kinds(seat, kind))
            attempted_pick = True
            apply(ctx, tile)
            time.sleep(3.8)  # Settled portrait timestamp from the physical form procedure.
            sample = settled(ctx, seat_kinds(seat, kind))
            cue(f"{'restored' if returning else 'applied'} {role} {fighter} c{costume:02x} body and HUD")
            record = {"costume": costume, "from": previous, "preview_fighters": before_apply, "applied": sample}
            # The original P1 Pikachu has already been applied in this boot. Its c00
            # and all final returns are checked on film, as in the physical procedure.
            if not returning and (index or fighter != original):
                record["event"] = observed_palette(ctx, initial_lines, role, kind, costume, previous)
            if fighter == "Ice Climbers":
                record["partner"] = partner(ctx, seat, True)
            if returning:
                result["restored_palette"] = record
            else:
                result["applications"].append(record)
            if index == 1:
                result["applied_body"] = str(ctx.shot("applied-body"))
    return routes._save(ctx, "palette-evidence", result)


def restore_pikachu_form(ctx, baseline, tile, kind):
    key = "player_character"
    original = routes._roster_value(json.loads(baseline), key, kind)
    current = routes._roster_value(json.loads(settings(ctx)), key, kind)
    if current == original:
        return
    if {max(original), max(current)} != {2, 3}:
        raise RuntimeError("Cannot restore Pikachu's exact saved form through the native picker")
    pick_grid(ctx, 0, tile)
    advance_preview(ctx, tile)
    apply(ctx, tile)


def members(ctx, group, expected):
    baseline, result = evidence_start(ctx)
    tile = next(t["tile"] for t in routes.tables()["css_tiles"] if t.get("shared") == group)
    result["members"] = []
    attempted_pick = False

    def restore():
        if attempted_pick:
            pick(ctx, 0, "Pikachu")
        evidence_end(ctx, baseline, result)

    with film.take(ctx, "native-shared-members", cap=240, stop_after_body=True, sample_game=True) as cue, \
            restoring(ctx, restore):
        for index, kind in enumerate(expected):
            pick_grid(ctx, 0, tile)
            # Shared actor tiles start on the first member on every visit.
            for _ in range(len(expected) if index == 0 else index):
                advance_preview(ctx, tile)
            attempted_pick = True
            apply(ctx, tile)
            sample = settled(ctx, [kind, 2])
            active = routes.native_state(ctx, fresh=("roster",), roster_entries=(0,))["roster"][0]
            if active["kind"] != kind:
                raise RuntimeError(f"Expected member kind {kind}, saw {active}")
            result["members"].append({"kind": kind, "positions": sample, "roster": active})
            cue(f"active member {kind}")
            result["members"][-1]["still"] = str(ctx.shot(f"member-{kind}"))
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
    before = open_grid(ctx, "player_roster")
    if seat == 1:
        return menu_tap(ctx, before, "zr", open=1, page="fighters_stages", depth=1)
    return before


def modify_list(ctx, seat, operations):
    current = roster_grid(ctx, seat)
    for button, name in operations:
        target = 86 if name == "All" else routes.fighter_entry(name)["tile"]
        current = cell(ctx, target, current=current)
        current = menu_tap(ctx, current, button, open=1, page="fighters_stages", depth=1,
                           **{"editor.sel": target})
    close_grid(ctx)


def begin_list_edit(ctx, seat, current):
    key = ROLE_ROSTERS[seat]
    edits = vars(ctx).get("roster_edits")
    baseline = vars(ctx).get("roster_entry")
    if not isinstance(edits, dict) or not isinstance(baseline, bytes):
        raise RuntimeError("Roster edit lacks the row's admitted entry settings")
    expected = edits.get(key, json.loads(baseline)["menu"][key])
    if current[key] != expected:
        raise RuntimeError(f"{key} changed outside the row before its next edit")
    # Until the actual native result is verified, only stopped checkout can
    # recover a partially completed membership change.
    edits[key] = None
    return edits


def set_list(ctx, seat, choices):
    key, other = ROLE_ROSTERS[seat], ROLE_ROSTERS[1 - seat]
    before = json.loads(settings(ctx))["menu"]
    if names(before[key]) == choices:
        return
    sequence = ["All"] if choices == ["All"] else ["All", *choices]
    owned = begin_list_edit(ctx, seat, before)
    modify_list(ctx, seat, [("a", name) for name in sequence])
    after = json.loads(settings(ctx))["menu"]
    if names(after[key]) != choices or before[other] != after[other]:
        raise RuntimeError(f"Cycle membership did not match the requested role and order: {choices}")
    owned[key] = list(after[key])


def restore_lists(ctx, baseline):
    original = json.loads(baseline)["menu"]
    saved = json.loads(settings(ctx))
    current = saved["menu"]
    edits = vars(ctx).get("roster_edits", {}) if vars(ctx).get("roster_entry") == baseline else {}
    changed = [seat for seat, key in enumerate(ROLE_ROSTERS)
               if current[key] != original[key] and current[key] == edits.get(key)]
    unexplained = [key for seat, key in enumerate(ROLE_ROSTERS)
                   if current[key] != original[key] and seat not in changed]
    if not changed:
        if unexplained:
            raise RuntimeError("Unowned roster change requires stopped checkout: " + ", ".join(unexplained))
        return
    catalog = routes.tables()["roster_catalog"]
    rank_end = 1 + len(catalog)
    factory = [1] + [0] * (2 * len(catalog))
    defaults = saved.get("defaults_menu", {})
    if not unexplained and all(defaults.get(key, factory) == original[key] for key in ROLE_ROSTERS):
        before = root_row(ctx, "player_roster")
        fresh = json.loads(settings(ctx))
        if any(fresh["menu"][key] != current[key] or fresh.get("defaults_menu", {}).get(key, factory) != original[key]
               for key in ROLE_ROSTERS):
            raise RuntimeError("Roster membership or saved defaults changed before the shared reset")
        # The native Y action resets both packed rosters. Only use it when both targets are the entry bytes.
        menu_tap(ctx, before, "y", open=1, page="fighters_stages", depth=0, row_id="player_roster")
        routes.tr_close(ctx)
    else:
        # Plan all edits before opening a role. All can retain shared actor starts and costume bytes.
        plans = []
        for seat in changed:
            key = ROLE_ROSTERS[seat]
            old, wanted = names(current[key]), names(original[key])
            kept = [name for name in old if name in wanted]
            if old != ["All"] and kept and kept == wanted[:len(kept)]:
                edits = [("r", name) for name in old if name not in kept]
                additions = wanted[len(kept):]
            else:
                kept, edits = [], [("a", "All")]
                additions = wanted if wanted != ["All"] else []

            shared = {36, 37, 38, 90, 91}
            safe = True
            for index, fighter in enumerate(catalog):
                name, kind = fighter["name"], fighter["kind"]
                before_form = current[key][rank_end + index]
                wanted_form = original[key][rank_end + index]
                if wanted == ["All"]:
                    safe &= not (kind in shared and (current[key][index + 1] or original[key][index + 1]))
                    safe &= before_form == wanted_form
                elif name in kept:
                    safe &= kind not in shared and before_form == wanted_form
                elif name in additions:
                    # Confirming a costume tile with no saved preview stores explicit group one.
                    safe &= kind not in shared and (before_form or int(kind in routes.ROSTER_FORM_COUNTS)) == wanted_form
                elif name in old and edits[0][0] == "r":
                    safe &= kind not in shared
            if not safe:
                raise RuntimeError(f"Cannot restore exact {key} through this grid without resetting the other role")
            plans.append((seat, [*edits, *(("a", name) for name in additions)]))
        for seat, operations in plans:
            key = ROLE_ROSTERS[seat]
            if json.loads(settings(ctx))["menu"][key] != current[key]:
                raise RuntimeError(f"{key} changed before role-specific restoration")
            modify_list(ctx, seat, operations)
    after = json.loads(settings(ctx))["menu"]
    if any(after[key] != (current[key] if key in unexplained else original[key]) for key in ROLE_ROSTERS):
        raise RuntimeError("Roster handback did not preserve the two expected packed role vectors")
    if unexplained:
        raise RuntimeError("Unowned roster change requires stopped checkout: " + ", ".join(unexplained))


def swapping(ctx, enabled):
    wanted = "[ON]" if enabled else "[OFF]"
    current = root_row(ctx, "trio_practice")
    if current.get("list.value") != wanted:
        menu_tap(ctx, current, "a", row_id="trio_practice", **{"list.value": wanted})
    routes.tr_close(ctx)


def cycle(ctx, seat, expected, duration=88):
    name = f"cycle-{'cpu' if seat else 'player'}-{duration}"
    stamp = time.monotonic()
    ctx.play(name, among=("cycle-player-88", "cycle-cpu-88", "cycle-cpu-100"))
    after = settled(ctx, seat_kinds(seat, expected))
    return {"expected": expected, "chord_ms": duration, "press_monotonic": stamp,
            "observed_upper_seconds": time.monotonic() - stamp, "sample": after}


def unchanged_roster(ctx, expected):
    samples = []
    until = time.monotonic() + SETTLE_SECONDS
    while (remaining := until - time.monotonic()) >= .2:
        ctx.check_stop()
        sample = routes.fenced_positions(ctx, cap=min(8, remaining))
        if kinds(sample) != expected:
            raise RuntimeError(f"Disabled Player Swapping changed the roster to {kinds(sample)}")
        samples.append(sample)
        time.sleep(min(.2, max(0, until - time.monotonic())))
    if len(samples) < 2 or any(
        int(samples[-1]["positions"][seat]["frame"]) <= int(samples[0]["positions"][seat]["frame"])
        for seat in (0, 1)
    ):
        raise RuntimeError("Missing advancing roster observations with Player Swapping disabled")
    return samples


def player_switch(ctx, numbered=False):
    baseline, result = evidence_start(ctx)
    original = json.loads(baseline)["menu"]["trio_practice"][0] == 1

    def restore():
        if not numbered or "swaps" not in result:
            pick(ctx, 0, "Pikachu")
        restore_lists(ctx, baseline)
        swapping(ctx, original)
        evidence_end(ctx, baseline, result)

    with film.take(ctx, "named-player-cycle", cap=260, stop_after_body=True, sample_game=True) as cue, \
            restoring(ctx, restore):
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
            disabled = unchanged_roster(ctx, [0, 2])
            result["disabled"] = disabled[-1]
            result["disabled_observations"] = disabled
            swapping(ctx, True)
            settled(ctx, [0, 2])
            result["enabled"] = cycle(ctx, 0, 1)
            cue("same chord loads Donkey Kong with Player Swapping enabled")
            result["still"] = str(ctx.shot("enabled-donkey-kong"))
    return routes._save(ctx, "player-cycle", result)


def parked_cpu(ctx, boot):
    path = Path(ctx.runner.out) / "roster-training" / "routes-reach-training.json"
    setup = json.loads(path.read_bytes())
    if setup["bridge_boot"] != boot:
        raise RuntimeError("The CSS entry and singleton row have different bridge boots")
    arrival = setup["phases"].get("enter_training")
    if arrival is None:
        raise RuntimeError("Missing stock CSS arrival before the direct CPU pick")
    return arrival["roster"]["1"]["kind"]


def singleton(ctx):
    baseline, result = evidence_start(ctx)
    original = parked_cpu(ctx, ctx.runner.parity_boots[ctx.on])
    if original == 8:
        raise RuntimeError("Stock CSS resolved Pikachu, identical to the singleton; no distinct return is observable")
    result["css_original_cpu"] = original

    def restore():
        pick(ctx, 1, "Link")
        restore_lists(ctx, baseline)
        evidence_end(ctx, baseline, result)

    with film.take(ctx, "singleton-cpu", cap=220, stop_after_body=True, sample_game=True) as cue, \
            restoring(ctx, restore):
        set_list(ctx, 1, ["Pikachu"])
        result["first"] = cycle(ctx, 1, 8)
        result["parked"] = cycle(ctx, 1, original)["sample"]
        result["repeat"] = [cycle(ctx, 1, 8), cycle(ctx, 1, original)]
        cue("singleton and parked original repeated")
        result["still"] = str(ctx.shot("parked-original"))
    return routes._save(ctx, "singleton", result)


def solo_enabled(menu, seat):
    # The native roster editor enables an optional kept flag only for [1, 0].
    return menu.get(SOLO[seat]) == [1, 0]


def solo(ctx, seat, wanted):
    if solo_enabled(json.loads(settings(ctx))["menu"], seat) == wanted:
        return
    current = roster_grid(ctx, seat)
    tile = routes.fighter_entry("Ice Climbers")["tile"]
    before = cell(ctx, tile, current=current)
    menu_tap(ctx, before, "y", open=1, page="fighters_stages", depth=1, **{"editor.sel": tile})
    close_grid(ctx)
    if json.loads(settings(ctx))["menu"].get(SOLO[seat]) != [int(wanted), int(not wanted)]:
        raise RuntimeError("The chosen cycle's Solo mark did not change")


def climber_cycle(ctx, seat):
    baseline, result = evidence_start(ctx)
    original = json.loads(baseline)["menu"]
    result["cases"] = []
    returned = True

    def restore():
        if not returned:
            pick(ctx, seat, ("Pikachu", "Link")[seat])
        restore_lists(ctx, baseline)
        solo(ctx, seat, solo_enabled(original, seat))
        if seat == 0:
            swapping(ctx, original["trio_practice"][0] == 1)
        evidence_end(ctx, baseline, result, solo_seat=seat)

    with film.take(ctx, "ice-climber-pair-control", cap=320, stop_after_body=True, sample_game=True) as cue, \
            restoring(ctx, restore):
        set_list(ctx, seat, ["Ice Climbers"])
        if seat == 0:
            swapping(ctx, True)
        for marked in (True, False):
            solo(ctx, seat, marked)
            case = {"marked": marked}
            returned = False
            if seat == 0:
                pick(ctx, 0, "Ice Climbers")
                case["direct_pair"] = partner(ctx, 0, True)
                pick(ctx, 0, "Pikachu")
            case["numbered"] = cycle(ctx, seat, routes.fighter_entry("Ice Climbers")["kind"])
            case["partners"] = partner_pair(ctx, seat, not marked)
            result["cases"].append(case)
            cue("numbered Solo" if marked else "numbered pair")
            case["still"] = str(ctx.shot("numbered-solo" if marked else "numbered-pair"))
            pick(ctx, seat, ("Pikachu", "Link")[seat])
            returned = True
    return routes._save(ctx, "climber-cycle", result)


def grey_visits(ctx, *, current=None):
    current = cell(ctx, 82, current=current)  # Sora, immediately before the three Mii tiles.
    visits = [int(current["editor.sel"])]
    for expected in (83, 85, 86):
        current = menu_tap(ctx, current, "right", open=1, page="fighters_stages", depth=1,
                           **{"editor.sel": expected})
        visits.append(int(current["editor.sel"]))
    return visits


def grey_mii(ctx):
    baseline, result = evidence_start(ctx)
    original = parked_cpu(ctx, ctx.runner.parity_boots[ctx.on])

    def restore():
        restore_lists(ctx, baseline)
        pick(ctx, 1, "Link")
        evidence_end(ctx, baseline, result)

    with film.take(ctx, "grey-mii", cap=320, stop_after_body=True, sample_game=True) as cue, restoring(ctx, restore):
        set_list(ctx, 1, ["Mario", "Donkey Kong", "Ness"])
        numbered = settings(ctx)
        result["numbered_sha256"] = digest(numbered)
        result["visits"] = grey_visits(ctx, current=roster_grid(ctx, 1))
        cue("CPU grid at All after skipping grey Mii Swordfighter; inspect the unbadged tile")
        result["grid"] = str(ctx.shot("blue-mii-grid"))
        close_grid(ctx)
        observed = settings(ctx)
        result["after_focus_sha256"] = digest(observed)
        if observed != numbered:
            raise RuntimeError("Focus changed the numbered CPU list or another saved setting")
        result["parked_cpu"] = original
        result["steps"] = [cycle(ctx, 1, kind) for kind in (0, 1, 10, original)]
        cue("original stock CPU after Mario, Donkey Kong and Ness")
    return routes._save(ctx, "grey-mii", result)
