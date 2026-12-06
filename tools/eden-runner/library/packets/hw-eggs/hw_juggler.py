"""Native Juggler landing, Retry and aerial contact from the two physical procedures."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks
import routes
import smoke_common as common
from eggs_menu import focus, menu, require, round_identity, round_menu, see, settings, toggle_round


def landed(state):
    return (state.get("phase") == "result" and state.get("last.outcome") == "landed"
            and state.get("attempts") == "1" and state.get("hits") == "0"
            and int(state.get("attempt.frames", 0)) > 0 and int(state.get("best", 0)) > 0)


def positive_contact(start, after, pair):
    player, cpu = (pair["positions"][i] for i in (0, 1))
    return (start["phase"] == after["phase"] == "live" and start["attempts"] == after["attempts"]
            and int(after["hits"]) > int(start["hits"]) and (player["kind"], cpu["kind"]) == ("8", "2")
            and float(cpu["dmg"]) > 60)


def juggler(ctx, **wanted):
    return see(ctx, game="juggler", **wanted)


JUGGLER = "Juggler"
START = ("game.7", "start.7")


def juggler_rounds(ctx):
    receipts = getattr(ctx.runner, "juggler_rounds", None)
    if not isinstance(receipts, dict):
        receipts = ctx.runner.juggler_rounds = {}
    return receipts


def arm(ctx, path):
    see(ctx, game="none", phase="idle")
    receipt = toggle_round(ctx, starting=True, title=JUGGLER, path=path)
    juggler_rounds(ctx)[ctx.on] = receipt


def owned_juggler(ctx):
    receipt = juggler_rounds(ctx).get(ctx.on)
    require(receipt is not None, "Active Juggler has no run-owned Start receipt")
    return receipt


def require_owned_wizard(ctx):
    receipt = owned_juggler(ctx)
    state = round_menu(routes.BridgePickerIO(ctx), time.monotonic() + 5, "training")
    require(round_identity(state) == receipt and state.values.get("game") == JUGGLER
            and state.values.get("open") == "0",
            "Juggler wizard no longer matches this run's boot and Start ACK")


def setup_page(ctx):
    arm(ctx, ("game.7", {"row": "Set up…"}))
    return juggler(ctx, phase="wizard", **{"wizard.step": "cpu"})


def point(ctx, step, x, y):
    for axis, target in (("x", x), ("y", y)):
        for _ in range(32):
            state = juggler(ctx, phase="wizard", **{"wizard.step":step})
            gap = target - round(float(state["wizard." + axis]))
            if not gap:
                break
            sign = 1 if gap > 0 else -1
            if abs(gap) > 16:
                ctx.stick(sign if axis == "x" else 0, sign if axis == "y" else 0, min(350, max(60, abs(gap)*5)))
            else:
                key = ("right" if sign > 0 else "left") if axis == "x" else ("up" if sign > 0 else "down")
                ctx.press(key, 88)
        else:
            raise RuntimeError(f"Wizard {step} did not reach {axis}={target}")
    return state


def preview(ctx, cpu_y, player_x):
    point(ctx, "cpu", 0, cpu_y)
    ctx.press("a", 88)
    juggler(ctx, phase="wizard", **{"wizard.step":"percent", "wizard.value":60})
    ctx.press("a", 88)
    point(ctx, "player", player_x, 0)
    ctx.press("a", 88)
    value = juggler(ctx, phase="wizard", **{"wizard.step":"preview", "wizard.value":60})
    coords = tuple(round(float(value["wizard." + key])) for key in ("x","y","player.x","player.y"))
    require(coords == (0, cpu_y, player_x, 0), f"Incorrect native preview: {value}")
    return value


def geometry(values):
    return tuple(values[key] for key in ("wizard.x", "wizard.y", "wizard.player.x", "wizard.player.y", "wizard.value"))


def initial_preview(ctx):
    juggler(ctx, phase="wizard", **{"wizard.step": "cpu"})
    for step in ("percent", "player", "preview"):
        ctx.press("a", 88)
        before = juggler(ctx, phase="wizard", **{"wizard.step":step})
    return before


def cancel_wizard(ctx, current):
    steps = ("cpu", "percent", "player", "preview")
    for step in reversed(steps[:steps.index(current["wizard.step"])]):
        require_owned_wizard(ctx)
        ctx.press("b", 88)
        juggler(ctx, phase="wizard", **{"wizard.step":step})
    require_owned_wizard(ctx)
    ctx.press("b", 88)
    see(ctx, game="none", phase="idle")
    juggler_rounds(ctx).pop(ctx.on, None)


def qualify_training(ctx, boot=None):
    current = editor_hooks.state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no"})["boot"]
    require(boot is None or current == boot, "Juggler cleanup requires the admitted bridge boot")
    return current


def original_preview(ctx, boot):
    prior = getattr(ctx.runner, "juggler_restored", None)
    if isinstance(prior, dict) and prior.get("boot") == boot:
        setup_page(ctx)
    else:
        # Set up always opens a default draft. Start proves whether this floor already has a kept start.
        arm(ctx, START)
        current = juggler(ctx)
        require(current["phase"] == "wizard" and current.get("wizard.step") == "cpu",
                "Juggler already has a remembered start on this floor")
        prior = None
    original = initial_preview(ctx)
    if prior is not None:
        require(geometry(original) == prior["geometry"], "Juggler default geometry changed in this boot")
    require(int(original["wizard.value"]) == 60, "Juggler default preview must start at 60%")
    cancel_wizard(ctx, original)
    return original


def level(ctx, wanted):
    current = settings(ctx)["file"]["menu"]["juggle_cpu_level"].index(1) + 1
    if current != wanted:
        focus(ctx, "game.7", "juggle_difficulty")
        ctx.press("a", 88)
        grid = {"open": 1, "editor": "PracticeCpu(Juggler)", "editor.sel": 86, "editor.sel_key": ""}
        menu(ctx, **grid)
        ctx.press("a", 88)
        popup = {"open": 1, "editor": "PracticeCpu(Juggler)", "editor.sel": 0}
        menu(ctx, **popup, **{"editor.sel_key": f"CPU {current}"})
        for step in range((wanted - current) % 9):
            ctx.press("x", 88)
            menu(ctx, **popup, **{"editor.sel_key": f"CPU {(current + step) % 9 + 1}"})
        ctx.press("b", 88)
        menu(ctx, **grid)
        ctx.press("b", 88)
        menu(ctx, open=1, action="juggle_difficulty", **{"list.value":f"Current CPU · CPU {wanted}  >"})
        routes.tr_close(ctx)
        require(settings(ctx)["file"]["menu"]["juggle_cpu_level"].index(1) + 1 == wanted,
                "Game settings did not save the selected CPU level")
    return current


def stop(ctx):
    toggle_round(ctx, starting=False, title=JUGGLER, path=START, owned=owned_juggler(ctx))
    juggler_rounds(ctx).pop(ctx.on, None)
    routes.tr_close(ctx)
    see(ctx, game="none", phase="idle")


def reset(ctx):
    routes.play(ctx, "reset-lra")


def stock_pair(ctx):
    pair = routes.fenced_positions(ctx)["positions"]
    return [[pair[i][k] for k in ("kind","x","y","dmg")] for i in (0,1)]


def restore_row(ctx, boot, original, original_pair, data, attempted_level, attempted_geometry):
    ctx.check_stop()
    qualify_training(ctx, boot)
    current = see(ctx)
    if current["game"] == "juggler":
        if current["phase"] == "wizard":
            cancel_wizard(ctx, current)
        else:
            stop(ctx)
    else:
        require(current["game"] == "none" and current["phase"] == "idle", "Another game owns the session")
    menu(ctx, keyboard=0)
    routes.tr_close(ctx)
    if attempted_level:
        level(ctx, original["file"]["menu"]["juggle_cpu_level"].index(1) + 1)
    if attempted_geometry:
        reset(ctx)
        require(stock_pair(ctx) == original_pair, "Stock reset did not restore the wizard's original floor")
        setup_page(ctx)
        data["restored_preview"] = initial_preview(ctx)
        if geometry(data["restored_preview"]) != geometry(data["original_geometry"]):
            cancel_wizard(ctx, data["restored_preview"])
            raise RuntimeError("The native default draft did not reproduce the original preview")
        ctx.press("a", 88)
        juggler(ctx, phase="ready")
        stop(ctx)
    reset(ctx)
    data["pair_after"] = stock_pair(ctx)
    require(data["pair_after"] == original_pair, "Stock reset did not restore both original poses and damage")
    data["settings_after"] = settings(ctx)["sha256"]
    require(data["settings_after"] == original["sha256"], "Original Juggler settings changed")
    if attempted_geometry:
        ctx.runner.juggler_restored = {"boot": boot, "geometry": geometry(data["restored_preview"])}


def idle_attempt(ctx, data, cue):
    data["live"] = juggler(ctx, phase="live", attempts=0, hits=0)
    result = editor_hooks.state(ctx, "tr.practice", {"game":"juggler", "phase":"result"}, cap=20)["values"]
    require(landed(result), f"Unassisted first landing was not observed: {result}")
    data["result"] = result
    cue("First neutral landing at zero hits")
    ctx.shot("landed")
    with ThreadPoolExecutor(max_workers=1) as pad:
        retry = pad.submit(reset, ctx)
        data["retry"] = juggler(ctx, phase="ready", attempts=0, hits=0)
        retry.result()


def aerial_attempt(ctx, data, cue, controls):
    tested = set()
    observations = data["strikes"] = []
    # Physical mapped-phase and mapped-contact donors sample three early live attempts at most.
    for _ in range(165):
        live = juggler(ctx)
        attempt = live.get("attempts")
        if live["phase"] == "done":
            break
        if live["phase"] != "live" or attempt in tested or int(live["attempt.frames"]) > 7:
            continue
        require(live["hits"] == "0", "Attempt already scored before Jump")
        tested.add(attempt)
        start = time.monotonic()
        ctx.call("input.button", {"button":controls["jump"], "state":"tap", "duration_ms":155, "lease_ms":155})
        time.sleep(max(0, .077 - (time.monotonic() - start)))
        offset = (time.monotonic() - start) * 1000
        ctx.call("input.button", {"button":controls["attack"], "state":"tap", "duration_ms":60, "lease_ms":60})
        for _ in range(4):
            after = juggler(ctx)
            pair = routes.fenced_positions(ctx)
            observations.append({"before":live, "offset_ms":offset, "after":after, "pair":pair})
            if positive_contact(live, after, pair):
                cue("Airborne strike raises native hits and Link damage within the same attempt")
                ctx.shot("mapped-hit")
                return
            if after["phase"] in ("ready", "result", "done"):
                break
        if len(tested) == 3:
            break
    raise RuntimeError("No measured mapped strike raised both native hits and CPU damage in its live attempt")


def run(ctx, strike=False):
    boot = qualify_training(ctx)
    see(ctx, game="none", phase="idle")
    controls = {k:routes.gameplay_button(ctx, k) for k in ("jump","attack")} if strike else {}
    reset(ctx)
    original_pair = stock_pair(ctx)
    original = settings(ctx)
    options = original["file"]["menu"]
    require(options["juggle_cpu_fighter"][0] == options["juggle_attempts"][0] == options["juggle_difficulty"][0] == 1,
            "Original current CPU, 10 attempts and CPU-level mode required")
    data = {"settings_before":original["sha256"], "pair_before":original_pair, "mapped":controls}
    with common.take(ctx, "juggler-airborne-hit" if strike else "juggler-neutral-retry", data, cap=210, sample_game=True) as cue:
        attempted_level = attempted_geometry = False
        failed = None
        try:
            data["original_geometry"] = original_preview(ctx, boot)
            routes.tr_close(ctx)
            reset(ctx)
            require(stock_pair(ctx) == original_pair, "Stock reset did not restore the wizard's original floor")
            attempted_level = True
            level(ctx, 1 if strike else 9)
            setup_page(ctx)
            cpu_y, player_x = (28,-1) if strike else (65,0)
            data["preview"] = preview(ctx, cpu_y, player_x)
            cue("CPU and player positions on the native Preview")
            ctx.shot("preview")
            attempted_geometry = True
            ctx.press("a", 88)
            data["ready"] = juggler(ctx, phase="ready")
            pair = routes.fenced_positions(ctx)
            p, c = (pair["positions"][i] for i in (0,1))
            require((p["kind"],c["kind"],p["situation"],c["situation"]) == ("8","2","0","2")
                    and float(c["dmg"]) == 60, f"Ready did not launch the admitted pair: {pair}")
            data["ready_pair"] = pair
            if strike:
                aerial_attempt(ctx, data, cue, controls)
            else:
                idle_attempt(ctx, data, cue)
        except Exception as error:
            failed = error
            raise
        finally:
            try:
                restore_row(ctx, boot, original, original_pair, data, attempted_level, attempted_geometry)
            except Exception as error:
                data["restore_error"] = repr(error)
                if failed is None:
                    raise
                failed.add_note(f"Juggler in-session restore did not finish: {error}")
        cue("Idle native Training after restoring settings and both fighters")
    return common.save(ctx, "juggler-result", data)
