"""Native room stock panel: verify on-screen values before using D-pad."""
import json
import math
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes

GLYPHS = json.loads(Path(__file__).with_name("room-panel-glyphs.json").read_bytes())
LIMIT = .30


def caption_distances(path, names):
    from PIL import Image

    with Image.open(path) as source:
        frame = source.convert("RGB").resize((1280, 720), Image.Resampling.BOX)
    distances = {}
    for name in names:
        reference = GLYPHS[name]
        left, _, right, _ = reference["box"]
        width = right - left
        pixels = [bit == "1" for row in reference["rows"] for bit in f"{int(row, 16):0{width}b}"]
        actual = routes._ink(frame.crop(reference["box"]))
        if reference.get("dark") and actual is not None:
            actual = [not bit for bit in actual]
        distances[name] = routes.ink_mismatch(pixels, actual)
    return distances


def screen(ctx, label, names, *, visible=True):
    time.sleep(.24)
    path = str(ctx.shot(label))
    distances = caption_distances(path, names)
    if visible != all(value <= LIMIT for value in distances.values()):
        raise RuntimeError(f"Unqualified stock panel in {label}: {distances}")
    return {"still": path, "distance": distances, "limit": LIMIT,
            "references": {name: GLYPHS[name]["source_sha256"] for name in names}}


def tap(ctx, button):
    ctx.press(button, 88)
    time.sleep(.12)


def pair(ctx, entries=(0, 4)):
    return routes.fenced_positions(ctx, entries=entries)


def unchanged(before, after, epsilon):
    for entry, a in before["positions"].items():
        b = after["positions"][entry]
        if (math.dist((float(a["x"]), float(a["y"])), (float(b["x"]), float(b["y"]))) > epsilon
                or float(a["dmg"]) != float(b["dmg"])):
            return False
    return True


def changed_damage(before, after):
    return {entry: float(body["dmg"]) - float(before["positions"][entry]["dmg"])
            for entry, body in after["positions"].items()}


def stock_state(ctx, label):
    """Identify the stock overlay, its focus and both current values."""
    import smoke_common as common

    still = common.still(ctx, label)
    distances = caption_distances(still, GLYPHS)

    def one_of(*names):
        matches = [name for name in names if distances[name] <= LIMIT]
        if len(matches) != 1:
            raise RuntimeError(f"Ambiguous native stock panel {label}: {distances}")
        return matches[0].split("_")[0]

    one_of("leave")
    focus = one_of("partners_selected", "behavior_selected")
    count = one_of("one_selected", "two_selected") if focus == "partners" else one_of("one_dim", "two_dim")
    behavior = one_of("stop_selected", "attack_selected") if focus == "behavior" else one_of("stop_dim", "attack_dim")
    return {"focus": focus, "count": count, "behavior": behavior, "still": str(still),
            "distances": distances, "limit": LIMIT}


BASELINE = ("partners", "one", "stop")


def verified_stock(ctx, label, expected=None):
    state = stock_state(ctx, label)
    if expected is not None and tuple(state[key] for key in ("focus", "count", "behavior")) != expected:
        raise RuntimeError(f"Unexpected native stock panel {label}: {state}")
    return state


def move_stock(ctx, owner, button, label, expected):
    import room_controls as control

    control.identity(ctx, owner)
    tap(ctx, button)
    return verified_stock(ctx, label, expected)


def restore_stock(ctx, owner, closed):
    """Read the current overlay before every recovery sequence, including after a partial input."""
    import room_controls as control

    data = {}
    control.identity(ctx, owner)
    if closed:
        data["closed_before_reopen"] = screen(ctx, "native-restore-closed", ("leave",), visible=False)
        tap(ctx, "plus")
    state = data["before"] = verified_stock(ctx, "native-restore-stock-state")
    count, behavior = state["count"], state["behavior"]
    if behavior == "attack":
        if state["focus"] != "behavior":
            state = data["behavior_focused"] = move_stock(
                ctx, owner, "down", "native-restore-behavior-focus", ("behavior", count, "attack"))
        state = data["stopped"] = move_stock(
            ctx, owner, "right", "native-restore-stopped", ("behavior", count, "stop"))
    if state["focus"] != "partners":
        data["partners_focused"] = move_stock(
            ctx, owner, "up", "native-restore-partners-focus", ("partners", count, "stop"))
    data["baseline"] = (move_stock(ctx, owner, "left", "native-restore-one", BASELINE)
                        if count == "two" else verified_stock(ctx, "native-stock-baseline", BASELINE))
    return data


def close_stock(ctx, owner, label, button):
    import room_controls as control

    control.identity(ctx, owner)
    verified_stock(ctx, label + "-open")
    tap(ctx, button)
    closed = screen(ctx, label + "-closed", ("leave",), visible=False)
    control.identity(ctx, owner)
    return closed


def reset_pair(ctx, owner, baseline):
    import room_controls as control

    control.identity(ctx, owner)
    routes.play(ctx, "reset-lra")
    time.sleep(.42)
    after = pair(ctx)
    control.identity(ctx, owner)
    if not unchanged(baseline, after, .75):
        raise RuntimeError("Fresh reset did not restore the admitted stock same-room pair")
    return after


def run(ctx, qualified_chain=False):
    import room_controls as control
    import smoke_common as common

    data = {}
    owner = data["owner"] = control.idle(ctx, None)["identity"]
    initial = routes._current_settings(ctx, 8)["menu"]
    display = {"input_display_strip": [0, 1], "frame_advantage": [1, 0]}
    data["module"] = "Stock one-host Waiting; ssbu.ui does not expose the panel's fields"
    opened = False
    stock_changed = False
    moved = False
    display_attempted = []
    try:
        data["setup"] = {}
        for key, value in display.items():
            display_attempted.append(key)
            data["setup"][key] = control.room_setting(ctx, key, value, owner)
        with common.take(ctx, "solo-room-native-training-partner-panel", data, cap=130) as cue:
            data["before_panel"] = control.identity(ctx, owner)
            data["baseline"] = pair(ctx)
            cue("Open native Plus; read Training Partners 1 and Stop from the actual stock panel.")
            opened = True
            tap(ctx, "plus")
            data["stock"] = verified_stock(ctx, "panel-native-one-and-stop", BASELINE)
            stock_changed = True
            data["stock_two"] = move_stock(ctx, owner, "right", "panel-two-stop", ("partners", "two", "stop"))
            data["stock_behavior"] = move_stock(ctx, owner, "down", "panel-focus-stop", ("behavior", "two", "stop"))
            data["active_panel"] = move_stock(ctx, owner, "left", "panel-two-and-attack", ("behavior", "two", "attack"))
            data["panel_closed"] = close_stock(ctx, owner, "native-panel", "b")
            opened = False
            data["after_panel_change"] = control.identity(ctx, owner)
            data["two_cpu_before"] = pair(ctx, (0, 4, 5))
            cue("Close with B and capture four real attacks against the active training partners.")
            p1 = data["two_cpu_before"]["positions"][0]
            cpu = data["two_cpu_before"]["positions"][4]
            direction = 1 if float(cpu["x"]) > float(p1["x"]) else -1
            attack = common.mapped_button(ctx, "attack") if routes.on_switch(ctx) else None
            control.identity(ctx, owner)
            moved = True
            ctx.stick(.88 * direction, 0, 680)
            for _ in range(4):
                control.identity(ctx, owner)
                if attack is None:
                    common.attack_jab(ctx)
                else:
                    ctx.press(attack, 80)
                time.sleep(.178)
            data["two_cpu_after"] = pair(ctx, (0, 4, 5))
            data["damage_delta"] = changed_damage(data["two_cpu_before"], data["two_cpu_after"])
            if not any(delta > 0 for seat, delta in data["damage_delta"].items() if seat in (4, 5)):
                raise RuntimeError("The panel changed to Attack but there was no qualified native exchange")
            data["after_exchange"] = control.identity(ctx, owner)
            data["exchange_still"] = common.still(ctx, "live-exchange-with-two-training-partners")

            cue("Restore Training Partners to 1 and behavior to Stop. Try native Reset with the panel open.")
            control.identity(ctx, owner)
            opened = True
            tap(ctx, "plus")
            data["restored_panel"] = restore_stock(ctx, owner, closed=False)
            stock_changed = False
            data["before_blocked_reset"] = pair(ctx)
            control.identity(ctx, owner)
            routes.play(ctx, "reset-lra")
            data["panel_still_after_reset"] = verified_stock(ctx, "panel-retained-during-reset", BASELINE)
            data["after_blocked_reset"] = pair(ctx)
            if unchanged(data["baseline"], data["after_blocked_reset"], .75):
                raise RuntimeError("Blocked-reset control returned to the original pair with the panel still up")
            data["panel_closed_again"] = close_stock(ctx, owner, "panel-with-plus", "plus")
            opened = False
            cue("Fresh Reset after Plus closes the panel; require the original stock poses and damage.")
            data["after_fresh_reset"] = reset_pair(ctx, owner, data["baseline"])
            moved = False
            data["visual_to_verify"] = [
                "The stock Plus panel covers the frame strip and combo bar; closing restores both.",
                "TRUE exchange is visibly identified in the active-partner capture.",
                "Reset leaves the stock panel and displaced fighters intact while open.",
            ]
    finally:
        try:
            restore(ctx, owner, data, initial, display_attempted,
                    opened=opened, stock_changed=stock_changed, moved=moved)
        except Exception as error:
            data["restoration_error"] = str(error)
            if qualified_chain:
                ctx.runner.stop_input(ctx.runner.current_row, f"Stock panel restoration unverified: {error}")
            raise
        finally:
            common.save(ctx, "solo-room-panel", data)
    return data


def restore(ctx, owner, data, initial, display_attempted, *, opened, stock_changed, moved):
    import room_controls as control

    ctx.check_stop()
    errors = []
    try:
        if stock_changed:
            # A failed button acknowledgement can leave the overlay in either state.
            still = screen(ctx, "native-panel-restoration-state", ())
            closed = caption_distances(still["still"], ("leave",))["leave"] > LIMIT
            data["rollback_stock"] = restore_stock(ctx, owner, closed=closed)
            opened = True
        if opened:
            still = screen(ctx, "native-panel-before-handback", ())
            if caption_distances(still["still"], ("leave",))["leave"] <= LIMIT:
                data["rollback_close"] = close_stock(ctx, owner, "native-panel-handback", "plus")
        control.identity(ctx, owner)
        if moved:
            data["rollback_reset"] = reset_pair(ctx, owner, data["baseline"])
    except RuntimeError as error:
        errors.append(f"native panel/actors: {error}")

    # Only touch the independent fields with the stock overlay positively gone.
    ctx.check_stop()
    data["handoff_panel_closed"] = screen(ctx, "native-panel-before-display-handback", ("leave",), visible=False)
    control.identity(ctx, owner)
    data["restored_display"] = {}
    for key in display_attempted:
        try:
            data["restored_display"][key] = control.room_setting(ctx, key, initial[key], owner)
        except RuntimeError as error:
            errors.append(f"{key}: {error}")
    if routes._current_settings(ctx, 8)["menu"] != initial:
        errors.append("original TrainingRooms settings did not read back")
    if errors:
        raise RuntimeError(f"Stock panel restoration incomplete: {errors}")
    data["restored_idle"] = control.idle(ctx, owner)
