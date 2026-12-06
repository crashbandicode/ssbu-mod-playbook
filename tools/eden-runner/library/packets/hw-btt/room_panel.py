"""Native room stock panel: verify on-screen values before using D-pad."""
import json
import math
import re
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes

GLYPHS = json.loads(Path(__file__).with_name("room-panel-glyphs.json").read_bytes())
LIMIT = .30
PARTNER_COUNTS = ("automatic", "one", "two")
STOCK_FIELDS = ("focus", "count", "behavior")


def glyph_rows(reference):
    left, _, right, _ = reference["box"]
    return tuple(bytes(int(bit) for bit in f"{int(row, 16):0{right - left}b}")
                 for row in reference["rows"])


def player_arrow_matches(frame):
    """Look for the stock red P1 marker; its screen position follows the fighter."""
    from PIL import ImageChops

    rows = glyph_rows(GLYPHS["player_arrow"])
    mark = tuple(bit for row in rows for bit in row)
    anchor = max(range(len(rows)), key=lambda row: rows[row].count(1))
    offset = rows[anchor].index(1)
    # The center of the broad top edge remains a red run after pixel rounding.
    middle = rows[anchor].count(1) // 2
    runs = re.compile(rb"\x01{%d,}" % middle)
    red, green, blue = frame.split()
    chroma = ImageChops.darker(ImageChops.subtract(red, green), ImageChops.subtract(red, blue))
    pixels = chroma.point([0, *([1] * 255)]).tobytes()
    width, height = frame.size
    for top in range(height - len(rows) + 1):
        start = (top + anchor) * width
        for run in runs.finditer(pixels[start:start + width]):
            left = run.start() - offset
            if not 0 <= left <= width - len(rows[0]):
                continue
            actual = [bit for row in range(top, top + len(rows))
                      for bit in pixels[row * width + left:row * width + left + len(rows[0])]]
            distance = routes.ink_mismatch(mark, actual)
            if distance <= LIMIT:
                return {"box": [left, top, left + len(rows[0]), top + len(rows)], "distance": distance,
                        "reference": GLYPHS["player_arrow"]["source_sha256"]}
    return None


def picture(path):
    from PIL import Image

    with Image.open(path) as source:
        return source.convert("RGB").resize((1280, 720), Image.Resampling.BOX)


def fixed_distances(frame, names):
    distances = {}
    for name in names:
        reference = GLYPHS[name]
        pixels = [bit for row in glyph_rows(reference) for bit in row]
        actual = routes._ink(frame.crop(reference["box"]))
        if reference.get("dark") and actual is not None:
            actual = [not bit for bit in actual]
        distances[name] = routes.ink_mismatch(pixels, actual)
    return distances


def caption_distances(path, names):
    return fixed_distances(picture(path), names)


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


class UnqualifiedStockPicture(RuntimeError):
    """The current picture does not yet show a complete stock panel."""


def panel_state(ctx, label):
    """Distinguish an open panel, a positively witnessed closed room, and transitions."""
    import smoke_common as common

    still = common.still(ctx, label)
    frame = picture(still)
    distances = fixed_distances(frame, (name for name in GLYPHS if name != "player_arrow"))
    state = {"visibility": "unknown", "still": str(still), "distances": distances, "limit": LIMIT}
    if distances["leave"] <= LIMIT and distances["move_list"] <= LIMIT:
        try:
            state.update(open_values(distances))
        except UnqualifiedStockPicture:
            return state
        state["visibility"] = "open"
    elif (distances["leave"] > LIMIT and distances["move_list"] > LIMIT
          and distances["waiting_banner"] <= LIMIT):
        arrow = player_arrow_matches(frame)
        if arrow is not None:
            state.update(visibility="closed", player_arrow=arrow)
    return state


def open_values(distances):
    def one_of(*names):
        matches = [name for name in names if distances[name] <= LIMIT]
        if len(matches) != 1:
            raise UnqualifiedStockPicture(f"Ambiguous native stock panel values: {names}")
        return matches[0].split("_")[0]

    focus = one_of("partners_selected", "behavior_selected")
    count = (one_of("automatic_selected", "one_selected", "two_selected")
             if focus == "partners" else one_of("one_dim", "two_dim"))
    behavior = one_of("stop_selected", "attack_selected") if focus == "behavior" else one_of("stop_dim", "attack_dim")
    return {"focus": focus, "count": count, "behavior": behavior}


BASELINE = ("partners", "one", "stop")


def stock_values(state):
    return tuple(state[key] for key in STOCK_FIELDS)


def verified_panel(ctx, label, *, visibility=None, expected=None):
    """Use the existing closed-loop locate bound for read-only qualification."""
    loop = routes.closed_loop
    last = None

    def observe():
        nonlocal last
        ctx.check_stop()
        last = panel_state(ctx, label)
        if last["visibility"] == "unknown" or visibility is not None and last["visibility"] != visibility:
            return loop.NO_READ
        if expected is not None and stock_values(last) != expected:
            return loop.NO_READ
        return last

    step = loop.Step(label, at=lambda _: False, done=bool, macro=None, cap=0, sends=0)
    try:
        loop.run("native partner panel", [step], observe, None, None)
    except loop.RouteStopped as error:
        wanted = visibility or "open or closed"
        raise UnqualifiedStockPicture(f"Stock panel not proved {wanted} in {label}: {last}") from error
    return last


def verified_stock(ctx, label, expected=None):
    return verified_panel(ctx, label, visibility="open", expected=expected)



def move_stock(ctx, owner, button, label, expected):
    import room_controls as control

    control.identity(ctx, owner)
    tap(ctx, button)
    return verified_stock(ctx, label, expected)


def set_stock(ctx, owner, label, expected, *, current=None):
    """Change only positively read native values, confirming each D-pad input."""
    state = current if current is not None else verified_stock(ctx, label + "-before")
    data = {"before": state}

    def move(button, step, expected_next):
        nonlocal state
        state = data[step] = move_stock(ctx, owner, button, f"{label}-{step}", expected_next)

    focus, count, behavior = expected
    if state["count"] == "automatic" and state["behavior"] != behavior:
        # Automatic has a witnessed selected glyph. Move to an explicit count
        # before focusing behavior, and restore Automatic with partners focused.
        move("right", "explicit-count", ("partners", "one", state["behavior"]))

    if state["behavior"] != behavior:
        if state["focus"] != "behavior":
            move("down", "behavior-focus", ("behavior", state["count"], state["behavior"]))
        move("right" if behavior == "stop" else "left", "behavior", ("behavior", state["count"], behavior))

    if state["count"] != count:
        if state["focus"] != "partners":
            move("up", "partners-focus", ("partners", state["count"], behavior))
        start, end = PARTNER_COUNTS.index(state["count"]), PARTNER_COUNTS.index(count)
        step = 1 if end > start else -1
        for index in range(start + step, end + step, step):
            next_count = PARTNER_COUNTS[index]
            move("right" if step > 0 else "left", f"count-{next_count}", ("partners", next_count, behavior))

    if state["focus"] != focus:
        move("up" if focus == "partners" else "down", "focus", expected)
    data["baseline"] = verified_stock(ctx, label + "-confirmed", expected)
    return data


def open_stock(ctx, owner, label, expected=None):
    import room_controls as control

    control.identity(ctx, owner)
    verified_panel(ctx, label + "-before-plus", visibility="closed")
    control.identity(ctx, owner)
    tap(ctx, "plus")
    return verified_stock(ctx, label, expected)


def close_stock(ctx, owner, label, button):
    import room_controls as control

    control.identity(ctx, owner)
    verified_stock(ctx, label + "-open")
    control.identity(ctx, owner)
    tap(ctx, button)
    closed = verified_panel(ctx, label + "-closed", visibility="closed")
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


def run(ctx, qualified_chain=False, reenter=False):
    import room_controls as control
    import smoke_common as common

    data = {}
    admitted = control.room.entered_identity(ctx, "solo-room-items-entry") if reenter else None
    owner = data["owner"] = control.idle(ctx, admitted)["identity"]
    initial = routes._current_settings(ctx, 8)["menu"]
    display = {"input_display_strip": [0, 1], "frame_advantage": [1, 0]}
    data["module"] = "Stock one-host Waiting; ssbu.ui does not expose the panel's fields"
    panel_attempted = False
    body_error = None
    stock_changed = False
    moved = False
    display_attempted = []
    try:
        control.identity(ctx, owner)
        data["initial_closed"] = verified_panel(ctx, "panel-at-entry", visibility="closed")
        control.identity(ctx, owner)
        panel_attempted = True
        tap(ctx, "plus")
        data["original_stock"] = original_stock = verified_stock(ctx, "panel-inherited-values")
        stock_changed = stock_values(original_stock) != BASELINE
        data["stock_fixture"] = set_stock(ctx, owner, "panel-fixture", BASELINE, current=original_stock)
        data["fixture_closed"] = close_stock(ctx, owner, "panel-fixture", "b")

        data["setup"] = {}
        for key, value in display.items():
            display_attempted.append(key)
            data["setup"][key] = control.room_setting(ctx, key, value, owner)
        with common.take(ctx, "solo-room-native-training-partner-panel", data, cap=130) as cue:
            data["before_panel"] = control.identity(ctx, owner)
            data["baseline"] = pair(ctx)
            cue("Open native Plus; read Training Partners 1 and Stop from the actual stock panel.")
            data["stock"] = open_stock(ctx, owner, "panel-native-one-and-stop", BASELINE)
            stock_changed = True
            data["stock_two"] = move_stock(ctx, owner, "right", "panel-two-stop", ("partners", "two", "stop"))
            data["stock_behavior"] = move_stock(ctx, owner, "down", "panel-focus-stop", ("behavior", "two", "stop"))
            data["active_panel"] = move_stock(ctx, owner, "left", "panel-two-and-attack", ("behavior", "two", "attack"))
            data["panel_closed"] = close_stock(ctx, owner, "native-panel", "b")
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
            live = open_stock(ctx, owner, "panel-before-blocked-reset")
            data["restored_panel"] = set_stock(ctx, owner, "panel-before-blocked-reset", BASELINE, current=live)
            stock_changed = stock_values(original_stock) != BASELINE
            data["before_blocked_reset"] = pair(ctx)
            control.identity(ctx, owner)
            routes.play(ctx, "reset-lra")
            data["panel_still_after_reset"] = verified_stock(ctx, "panel-retained-during-reset", BASELINE)
            data["after_blocked_reset"] = pair(ctx)
            if unchanged(data["baseline"], data["after_blocked_reset"], .75):
                raise RuntimeError("Blocked-reset control returned to the original pair with the panel still up")
            data["panel_closed_again"] = close_stock(ctx, owner, "panel-with-plus", "plus")
            cue("Fresh Reset after Plus closes the panel; require the original stock poses and damage.")
            data["after_fresh_reset"] = reset_pair(ctx, owner, data["baseline"])
            moved = False
            data["visual_to_verify"] = [
                "The stock Plus panel covers the frame strip and combo bar; closing restores both.",
                "TRUE exchange is visibly identified in the active-partner capture.",
                "Reset leaves the stock panel and displaced fighters intact while open.",
            ]
    except BaseException as error:
        body_error = error
        data["effect_error"] = str(error)
        raise
    finally:
        try:
            restore(ctx, owner, data, initial, display_attempted,
                    panel_attempted=panel_attempted, stock_changed=stock_changed, moved=moved)
        except Exception as error:
            data["restoration_error"] = str(error)
            if qualified_chain:
                ctx.runner.stop_input(ctx.runner.current_row, f"Stock panel restoration unverified: {error}")
            if body_error is None:
                raise
            body_error.add_note(f"Stock panel restoration unverified: {error}")
        finally:
            common.save(ctx, "solo-room-panel", data)
    return data


def restore(ctx, owner, data, initial, display_attempted, *, panel_attempted, stock_changed, moved):
    import room_controls as control

    ctx.check_stop()
    control.identity(ctx, owner)
    overlay = data["rollback_overlay"] = verified_panel(
        ctx, "native-panel-at-rollback", visibility=None if panel_attempted else "closed")
    if stock_changed:
        if overlay["visibility"] == "closed":
            overlay = open_stock(ctx, owner, "native-panel-restore-reopen")
        data["rollback_stock"] = set_stock(
            ctx, owner, "native-restore-stock", stock_values(data["original_stock"]), current=overlay)
        overlay = data["rollback_stock"]["baseline"]
    if overlay["visibility"] == "open":
        data["rollback_close"] = close_stock(ctx, owner, "native-panel-handback", "b")

    errors = []
    if moved:
        try:
            data["rollback_reset"] = reset_pair(ctx, owner, data["baseline"])
        except RuntimeError as error:
            errors.append(f"native actors: {error}")

    ctx.check_stop()
    data["handoff_panel_closed"] = verified_panel(
        ctx, "native-panel-before-display-handback", visibility="closed")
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
