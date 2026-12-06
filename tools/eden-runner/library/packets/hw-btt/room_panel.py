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
        distances[name] = routes.ink_mismatch(pixels, routes._ink(frame.crop(reference["box"])))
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


def run(ctx):
    import room_controls as control
    import smoke_common as common
    data = {}
    owner = data["owner"] = control.idle(ctx, None)["identity"]
    initial = routes._current_settings(ctx, 8)["menu"]
    display = {"input_display_strip": [0, 1], "frame_advantage": [1, 0]}
    data["module"] = "Stock one-host Waiting; ssbu.ui does not expose the panel's fields"
    panel = False
    try:
        data["setup"] = {key: control.room_setting(ctx, key, value, owner)
                         for key, value in display.items()}
        with common.take(ctx, "solo-room-native-training-partner-panel", data, cap=130) as cue:
            data["before_panel"] = control.identity(ctx, owner)
            data["baseline"] = pair(ctx)
            cue("Open native Plus; read Training Partners 1 and Stop from the actual stock panel.")
            tap(ctx, "plus")
            panel = True
            data["stock"] = screen(ctx, "panel-native-one-and-stop",
                                   ("leave", "partners_selected", "one_selected", "stop_unselected"))
            for button in ("right", "down", "left"):
                tap(ctx, button)
            data["active_panel"] = screen(ctx, "panel-two-and-attack", ("leave", "two_unselected", "attack_selected"))
            tap(ctx, "b")
            panel = False
            data["after_panel_change"] = control.identity(ctx, owner)
            data["panel_closed"] = screen(ctx, "native-panel-closed", ("leave",), visible=False)
            data["two_cpu_before"] = pair(ctx, (0, 4, 5))
            cue("Close with B and capture four real attacks against the active training partners.")
            p1 = data["two_cpu_before"]["positions"][0]
            cpu = data["two_cpu_before"]["positions"][4]
            direction = 1 if float(cpu["x"]) > float(p1["x"]) else -1
            ctx.stick(.88 * direction, 0, 680)
            attack = common.mapped_button(ctx, "attack")
            for _ in range(4):
                ctx.press(attack, 80)
                time.sleep(.178)
            data["two_cpu_after"] = pair(ctx, (0, 4, 5))
            data["damage_delta"] = changed_damage(data["two_cpu_before"], data["two_cpu_after"])
            if not any(delta > 0 for seat, delta in data["damage_delta"].items() if seat in (4, 5)):
                raise RuntimeError("The panel changed to Attack but there was no qualified native exchange")
            data["after_exchange"] = control.identity(ctx, owner)
            data["exchange_still"] = common.still(ctx, "live-exchange-with-two-training-partners")

            cue("Restore Training Partners to 1 and behavior to Stop. Try native Reset with the panel open.")
            tap(ctx, "plus")
            panel = True
            data["panel_reopened"] = screen(ctx, "panel-reopened", ("leave", "two_unselected", "attack_selected"))
            for button in ("right", "up", "left"):
                tap(ctx, button)
            data["restored_panel"] = screen(ctx, "panel-restored-one-and-stop",
                                           ("leave", "partners_selected", "one_selected", "stop_unselected"))
            data["before_blocked_reset"] = pair(ctx)
            routes.play(ctx, "reset-lra")
            data["panel_still_after_reset"] = screen(ctx, "panel-retained-during-reset",
                                                    ("leave", "partners_selected", "one_selected", "stop_unselected"))
            data["after_blocked_reset"] = pair(ctx)
            if unchanged(data["baseline"], data["after_blocked_reset"], .75):
                raise RuntimeError("Blocked-reset control returned to the original pair with the panel still up")
            tap(ctx, "plus")
            panel = False
            data["before_fresh_reset"] = control.identity(ctx, owner)
            data["panel_closed_again"] = screen(ctx, "panel-closed-with-plus", ("leave",), visible=False)
            cue("Fresh Reset after Plus closes the panel; require the original stock poses and damage.")
            routes.play(ctx, "reset-lra")
            time.sleep(.42)
            data["after_fresh_reset"] = pair(ctx)
            data["after_reset_room"] = control.identity(ctx, owner)
            if not unchanged(data["baseline"], data["after_fresh_reset"], .75):
                raise RuntimeError("Fresh reset did not restore the admitted stock same-room pair")
            data["visual_to_verify"] = [
                "The stock Plus panel covers the frame strip and combo bar; closing restores both.",
                "TRUE exchange is visibly identified in the active-partner capture.",
                "Reset leaves the stock panel and displaced fighters intact while open.",
            ]
    finally:
        try:
            if panel:
                # A panel identified with a preceding native read cannot be
                # confused with the Training Rooms menu. Recheck before input.
                screen(ctx, "stop-stock-panel-identified", ("leave",))
                tap(ctx, "plus")
            data["restored_display"] = {key: control.room_setting(ctx, key, initial[key], owner)
                                        for key in display}
            if routes._current_settings(ctx, 8)["menu"] != initial:
                raise RuntimeError("Stock panel changed TrainingRooms settings")
        finally:
            common.save(ctx, "solo-room-panel", data)
    return data
