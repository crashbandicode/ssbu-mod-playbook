"""Stock Training effect checks for the Kirby Copy and stage rotation rows."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import sys
import time

import console_fixtures
import eden_checkout
import native_picker
from physical_bridge import atomic_json
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))

from native import (DISPLAY, P1_CPU, action_positions, await_setting, digest, frontend, menu, roles, save,
                    select_train, set_option, settings, taking)
from predicates import require

KIRBY_FALCO = ("Kirby", "Falco")
FIGHTERS_PAGE = "fighters_stages"
ON = [1, 0]
OFF = [0, 1]
HAT_CONFIRMATION = r"\[KirbyHats\] confirmed role=0 kind=0x14 body=0x[0-9a-f]+$"
TAUNT_MASK = r"\[TrainingRooms\] cpu_event taunts entry=0 slot=0 kind=6 mask={mask} practice=true$"
CSS_HOLD_SECONDS = 1.0


def prepare_and_boot(ctx):
    """Seed only the declared preferences in this lifecycle's stopped title."""
    run = Path(ctx.runner.out).parent
    checkout = getattr(ctx.runner, "session_checks", None)
    require(isinstance(checkout, eden_checkout.EdenRowChecks) and checkout.instance == ctx.on,
            "stock partials require --fixture-session on the owned private Eden seat")
    disk, identity = eden_checkout.closed_profile(run / "state/instances.json", ctx.on)
    baseline = checkout.session / "data"
    enrolled = json.loads((baseline / "fixture-footprint.json").read_bytes())
    require("settings.json" in enrolled.get("boot", []), "boot has no settings restore declaration")
    require(Path(identity["profile"]).is_relative_to(run.resolve() / "work"),
            "fixture must belong to the run's private work directory")
    path = disk.file(console_fixtures.ROOT + "/settings.json")
    original = json.loads((baseline / "baseline.json").read_bytes())["files"].get("settings.json")
    present = digest(path) if path.is_file() else None
    require(present == (original["sha256"] if original else None),
            "closed profile differs from its original settings bytes")
    value = json.loads(path.read_bytes()) if present else {}
    value.setdefault("menu", {}).update(ctx.runner.plan["stock_partials"])
    prefs = value.setdefault("stage_preferences", {})
    forms = prefs.setdefault("rotation_forms", ["normal"] * 117)
    require(len(forms) == 117, "unrecognized native stage form catalog")
    for index in (1, 3):
        forms[index] = "normal"
    prefs["mode"] = "rotation"
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(path, value)
    save(ctx, "stock-partials-preboot", {"original": present, "seeded": digest(path),
                                        "preferences": ctx.runner.plan["stock_partials"]})
    return frontend(ctx)


def _option_on_film(ctx, proof, mark, page, row, wanted):
    routes.tr_goto(ctx, page=page, path=[row])
    here = menu(ctx)
    label = "On" if wanted == ON else "Off"
    require(routes._fields_match(here, {"open": "1", "page": page, "row_id": row,
                                       "list.value": f"[{label.upper()}]"}),
            f"{row} did not visibly read {label}: {here.values}")
    proof[row] = here.values
    mark(f"{here.values.get('row', row)}: {label}")
    time.sleep(.65)
    routes.tr_close(ctx)
    require(await_setting(ctx, row, wanted) == wanted, f"{row} readback failed")


def _idle(pair):
    return all(actor["status"] == 0 and actor["situation"] == 0 and actor["dmg"] == 0
               for actor in pair)


def _idle_for(ctx, reference, seconds, *, cap=6):
    """Obtain a continuous grounded idle span on the two fixed roles."""
    deadline = time.monotonic() + cap
    start = None
    first = None
    last = None
    while time.monotonic() < deadline:
        ctx.check_stop()
        pair = action_positions(ctx, reference)
        now = time.monotonic()
        if not _idle(pair):
            start = first = last = None
        elif last is None or pair[0]["frame"] > last[0]["frame"]:
            last = pair
            if start is None:
                start, first = now, pair
            if now - start >= seconds and last[0]["frame"] > first[0]["frame"]:
                return {"first": first, "last": last, "seconds": now - start}
    raise RuntimeError("idle fighters did not settle within the native observation window")


def _bare_up_control(ctx, reference):
    """Any non-idle actual callback fails the bare-head control immediately."""
    before = action_positions(ctx, reference)
    require(_idle(before), "bare Kirby was not grounded and idle before Up")
    ctx.press("up", 80)
    deadline = time.monotonic() + .8
    seen = []
    while time.monotonic() < deadline:
        ctx.check_stop()
        pair = action_positions(ctx, reference)
        require(_idle(pair), "bare Kirby left idle to taunt with Taunts Off")
        if pair[0]["frame"] > (seen[-1] if seen else before)[0]["frame"]:
            seen.append(pair)
    require(seen and seen[-1][0]["frame"] - before[0]["frame"] >= 20,
            "bare-head Up control did not observe enough advancing native frames")
    return {"before": before, "after": seen}


@contextmanager
def _return_to_battlefield(ctx, proof, row, prior, page):
    """Return the native option before restoring the admitted stock stage and actors."""
    try:
        yield
    finally:
        # These normal routes requalify the live UI before issuing any input.
        # If the current owner or input is unconfirmed, let guarded Down restore
        # the checkout rather than continuing the row beyond that boundary.
        routes.tr_close(ctx)
        if settings(ctx)[row] != prior:
            proof["restore_option"] = set_option(ctx, page, row, "toggle", prior)
        require(await_setting(ctx, row, prior) == prior, f"{row} was not restored")
        proof["restore_roles"] = select_train(ctx)


def kirby_copy(ctx):
    fixture = ctx.runner.plan["stock_partials"]["player_kirby_hats"]
    options = settings(ctx)
    hats = options.get("player_kirby_hats")
    require(hats == fixture and all(type(rank) is int for rank in hats),
            "the admitted Player 1 Falco-only hat preference is missing")
    before = options["taunts"]
    require(before in (ON, OFF), "Taunts requires a restorable native toggle")
    roles(ctx)
    with taking(ctx, "display-taunts-kirby-copy", 150) as (proof, mark):
        proof["fixture"] = {"hats": options["player_kirby_hats"], "taunts_before": before}
        with _return_to_battlefield(ctx, proof, "taunts", before, DISPLAY):
            reference = select_train(ctx, pair=KIRBY_FALCO)
            proof["setting"] = set_option(ctx, DISPLAY, "taunts", "toggle", OFF)
            _option_on_film(ctx, proof, mark, DISPLAY, "taunts", OFF)
            proof["before_hat"] = _idle_for(ctx, reference, .35)
            mark("Bare Kirby, then P1 B + left-stick click")
            with (closing(routes._log_cursor(ctx, "diag_log")) as diagnostics,
                  closing(routes._log_cursor(ctx, "diag_log")) as mask):
                ctx.play("stock-kirby-falco-hat")
                proof["native_copy_confirmation"] = diagnostics.wait(HAT_CONFIRMATION, 24, ctx).string
                proof["native_hat_mask"] = mask.wait(TAUNT_MASK.format(mask=6), 4, ctx).string
            proof["before_drop"] = _idle_for(ctx, reference, .35)
            mark("P1 has Falco Copy, one D-pad Up")
            proof["hat_still"] = str(ctx.shot("falco-copy-before-up"))
            with closing(routes._log_cursor(ctx, "diag_log")) as mask:
                ctx.press("up", 80)
                proof["native_bare_mask"] = mask.wait(TAUNT_MASK.format(mask=7), 6, ctx).string
            proof["after_drop"] = _idle_for(ctx, reference, .45)
            mark("After discarding Copy, bare Kirby stands idle")
            proof["bare_still"] = str(ctx.shot("bare-kirby-after-up"))
            require(await_setting(ctx, "taunts", OFF) == OFF, "Taunts changed during the hat drop")
            mark("One separate D-pad Up, bare Kirby, Taunts still Off")
            proof["bare_control"] = _bare_up_control(ctx, reference)
            require(await_setting(ctx, "taunts", OFF) == OFF, "Taunts changed during the idle control")
        require(settings(ctx)["player_kirby_hats"] == options["player_kirby_hats"],
                "the declared Kirby hat preference changed")
    return proof


def _settled_css(ctx, quit_receipt, *, cap=15):
    """Hold one full second of fresh, same-boot native Training CSS owner samples."""
    io = routes.BridgePickerIO(ctx)
    deadline = time.monotonic() + cap
    previous = None
    first = None
    start = None
    last_values = None
    active_count = 0
    generation = None
    highest = (0, 0)
    while time.monotonic() < deadline:
        ctx.check_stop()
        current = native_picker.check_sample(
            io.read(native_picker.UI, deadline - time.monotonic()), native_picker.UI, loading_ui=True)
        boot, rev, observation = current.clock
        require(boot == quit_receipt["boot"], "Training CSS bridge boot changed after Quit")
        if previous is not None:
            native_picker.same_epoch(previous, current, in_flight=True)
            prev_rev, prev_observation = previous.clock[1:]
        else:
            prev_rev, prev_observation = quit_receipt["revision"], quit_receipt["observation"]
        require(rev >= prev_rev and observation >= prev_observation
                and (previous is None or rev != prev_rev or current.values == previous.values),
                "Training CSS observation went backwards or contradicted a prior revision")
        native_generation = tuple(native_picker.number(current, key) for key in ("screen.gen", "screen.gap"))
        require(all(new >= old for new, old in zip(native_generation, highest)),
                "Training CSS screen generation or gap counter reset")
        highest = native_generation
        last_values = current.values
        qualified = current.values.get("observation.active") == "yes" and routes._fields_match(
            current, routes.TRAINING_CSS)
        settling = routes._fields_match(current, routes._TRAINING_CSS_SETTLING)
        inactive = (current.values.get("observation.active") == "no"
                    and all(current.values.get(key) == "unknown" for key in native_picker.UI_FOCUS_FIELDS)
                    and current.values.get("ack") == "0" and current.values.get("ack.result") == "unsupported")
        require(qualified or settling or inactive, f"Quit reached a different native screen: {last_values}")
        now = time.monotonic()
        if now >= deadline:
            break
        if not qualified or generation != native_generation:
            first = start = None
            active_count = 0
        generation = native_generation
        if qualified and rev > prev_rev and observation > prev_observation:
            if start is None:
                start, first = now, current
            active_count += 1
            if now - start >= CSS_HOLD_SECONDS:
                return io, current, {"first": first.block, "last": current.block,
                                     "seconds": now - start, "sample_count": active_count}
        previous = current
    raise RuntimeError(f"Training fighter select failed to hold native ownership: {last_values}")


def _same_css_fighters(io, ui):
    tile = native_picker.wait_sample(io, native_picker.TILE, time.monotonic() + 5)
    native_picker.same_epoch(ui, tile, in_flight=True)
    native_picker.context(tile, "css")
    require(tile.values.get("local.token") == "placed" and tile.values.get("carried") == "none"
            and tile.values.get("cpu.token") == "placed",
            "Training CSS does not hold both placed fighters")
    for name, prefix in zip(P1_CPU, ("placed.", "cpu.placed.")):
        expected = routes.fighter_entry(name)
        target = native_picker.Target.read(tile, prefix)
        require(target.name == name and target.kind == str(expected["kind"]),
                f"native Training CSS did not keep {name}")
    current = native_picker.wait_sample(io, native_picker.UI, time.monotonic() + 5, ui, in_flight=True)
    require(routes._fields_match(current, routes.TRAINING_CSS)
            and all(current.values.get(key) == ui.values.get(key) for key in ("screen.gen", "screen.gap")),
            "native CSS ownership changed during the placed-fighter proof")
    return {"tile": tile.block, "ui": current.block}


def _check_stage_fixture(ctx):
    original = routes._current_settings(ctx, 8)
    wanted = ctx.runner.plan["stock_partials"]["lobby_stages"]
    saved = original["menu"].get("lobby_stages")
    prefs = original.get("stage_preferences") or {}
    forms = prefs.get("rotation_forms", [])
    require(saved == wanted and prefs.get("mode", "rotation") == "rotation"
            and all(len(forms) <= index or forms[index] == "normal" for index in (1, 3)),
            "saved native list must be Big Battlefield 1, Battlefield 2, both Normal")
    return {"lobby_stages": saved, "stage_preferences": prefs}


def stage_rotation(ctx):
    fixture = _check_stage_fixture(ctx)
    before = settings(ctx)["training_stage_rotation"]
    require(before == OFF, "fresh stock rotation requires the originally disabled rotation")
    roles(ctx)
    with taking(ctx, "stock-training-stage-rotation", 360) as (proof, mark):
        proof["fixture"] = fixture
        with _return_to_battlefield(ctx, proof, "training_stage_rotation", before, FIGHTERS_PAGE):
            routes.tr_goto(ctx, page=FIGHTERS_PAGE, path=["lobby_stages"])
            row = menu(ctx)
            require(routes._fields_match(row, {"open": "1", "page": FIGHTERS_PAGE, "row_id": "lobby_stages"}),
                    "Lobby Stages row lost menu focus")
            depth = routes._tr_depth(row) + 1
            grid = routes._tr_input(routes.BridgePickerIO(ctx), row, "tap-a1", time.monotonic() + 7,
                                    source=("editor.sel",))
            require(routes._fields_match(grid, {"open": "1", "page": FIGHTERS_PAGE, "depth": str(depth),
                                                "row_id": "", "editor": "", "editor.sel": "0"}),
                    f"native Lobby Stages grid failed to open at cell 0: {grid.values}")
            proof["stage_grid"] = grid.values
            mark("Lobby Stages: Big Battlefield 1, Battlefield 2")
            time.sleep(.9)
            routes.tr_close(ctx)
            proof["setting"] = set_option(ctx, FIGHTERS_PAGE, "training_stage_rotation", "toggle", ON)
            _option_on_film(ctx, proof, mark, FIGHTERS_PAGE, "training_stage_rotation", ON)
            mark("Return through stock Main to Training Stage Select")
            quit_receipt = routes.quit_training(ctx)
            _, _, proof["starting_css"] = _settled_css(ctx, quit_receipt)
            proof["back_to_main"] = routes.back_to_main(ctx)
            proof["stage_select"] = routes.main_to_stage(ctx)
            mark("Explicitly pick Small Battlefield at stock Stage Select")
            proof["stage_pick"] = routes.pick_stage(ctx, "Small Battlefield",
                                                    topology=routes.library_topology("sss-training"))
            proof["fighter_pick"] = routes.pick_fighters(ctx, *P1_CPU)
            fighter_names = dict(zip(("p1", "cpu"), P1_CPU))
            proof["first_entry"] = routes.enter_training(ctx, stage_ids={347}, fighters=fighter_names)
            proof["first_stage"] = routes.native_state(ctx, fresh=("pos",), cap=4)["stage"]
            require(proof["first_stage"] == 347, "Small Battlefield was not active")
            require(proof["first_entry"]["stage_event"]["boot"] == quit_receipt["boot"],
                    "the first entry was not in the admitted Training boot")
            mark("First native Training load: Small Battlefield, Pikachu and Link")
            proof["small_still"] = str(ctx.shot("small-battlefield-first-entry"))
            time.sleep(.9)
            mark("Stock Training Pause and Quit, then the same fighter select")
            second_quit = routes.quit_training(ctx)
            io, ui, proof["return_css"] = _settled_css(ctx, second_quit)
            proof["return_fighters"] = _same_css_fighters(io, ui)
            mark("Same placed Pikachu and Link, native Start")
            proof["second_entry"] = routes.enter_training(ctx, stage_ids={2}, fighters=fighter_names)
            proof["second_stage"] = routes.native_state(ctx, fresh=("pos",), cap=4)["stage"]
            require(proof["second_stage"] == 2, "Big Battlefield was not active")
            first_event = proof["first_entry"]["stage_event"]
            second_event = proof["second_entry"]["stage_event"]
            require(second_event["boot"] == first_event["boot"]
                    and second_event["sequence"] > first_event["sequence"],
                    "second stage load must be a later native event on the same boot")
            mark("Second native Training load: Big Battlefield, same fighters")
            proof["big_still"] = str(ctx.shot("big-battlefield-after-css"))
            require(_check_stage_fixture(ctx) == fixture, "the ordered native list changed")
            require(await_setting(ctx, "training_stage_rotation", ON) == ON,
                    "the stage rotation setting changed between entries")
        proof["restored_fixture"] = _check_stage_fixture(ctx)
        require(proof["restored_fixture"] == fixture, "the original rotation list was not restored")
    return proof