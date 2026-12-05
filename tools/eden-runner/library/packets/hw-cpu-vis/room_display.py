"""Display comparisons on the shared owned solo-room checkpoint."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import predicates as p
from native import DISPLAY, await_setting, play, settings, taking, tap_action
from rows_display import state
import routes


def read_lobby(ctx):
    return routes._tr_current(routes.BridgePickerIO(ctx), time.monotonic() + 8, "lobby")


def set_hitbox(ctx, expected):
    original = settings(ctx)["hitbox_vis"]
    routes.tr_menu_in_room(ctx, page=DISPLAY, path=["hitbox_vis"])
    current = read_lobby(ctx)
    p.require(current.values.get("row_id") == "hitbox_vis", "wrong room checklist focus")
    io = routes.BridgePickerIO(ctx)
    until = time.monotonic() + 30

    def press(name):
        nonlocal current
        current = routes._tr_input(io, current, name, until, scene="lobby")

    if original != expected:
        start_depth = routes._tr_depth(current)
        press("room-tap-a")
        depth = start_depth + 1
        p.require(routes._tr_depth(current) == depth, "room hitbox checklist did not open")
        visible = [i for i in range(len(original)) if i != 3]
        for index, (old, new) in enumerate(zip(original, expected)):
            if old == new:
                continue
            for _ in visible:
                if int(current.values["editor.sel"]) == visible.index(index):
                    break
                press("room-tap-down")
            p.require(int(current.values["editor.sel"]) == visible.index(index),
                      "wrong room hitbox checklist item")
            press("room-tap-a")
            p.require(routes._tr_depth(current) == depth, "room hitbox checklist lost ownership")
        press("room-tap-b")
    routes.tr_menu_in_room(ctx, then="close")
    return await_setting(ctx, "hitbox_vis", expected)


def exchange(ctx, mark, label, kind):
    mark(label)
    tap_action(ctx, "attack", 60)
    deadline = time.monotonic() + 1.6
    observations = []
    while time.monotonic() < deadline:
        native = routes.native_state(ctx, fresh=("fighters",), cap=4)
        body = native.get("fighters", {}).get(0, {})
        scene = native.get("scene", {})
        p.require(body.get("kind") == kind and native["stage"] == 0 and scene.get("netplay") is False
                  and scene.get("class") == "local_wireless", "private room actor or scene changed")
        observations.append(body)
        if body.get("status") == 39:
            return observations
    raise RuntimeError(f"no native room fighter Jab after A: {observations}")


def run(ctx, checkpoint, owner):
    """Use the caller's actual waiting(ctx, owner) check before and after native input."""
    start = checkpoint(ctx, owner, stock=True)
    kind = start["native"]["fighters"][0]["kind"]
    p.require(settings(ctx)["input_display_strip"] == [0, 1], "show the strip at this room checkpoint first")
    with taking(ctx, "room-strip-stock-plus", 40) as (strip, mark):
        initial = settings(ctx)
        strip["before"] = exchange(ctx, mark, "Room Jab; display strip visible", kind)
        time.sleep(.45)
        play(ctx, "tap-plus1")
        try:
            mark("Stock Plus panel must cover strip; inspect Leave Battle and Training Partners")
            strip["opened"] = state(ctx, "ssbu.ui", {"observation.active": "yes", "ldn.role": "host"})
            time.sleep(1.2)
        finally:
            play(ctx, "tap-plus1")
        strip["closed"] = checkpoint(ctx, owner, stock=True)
        strip["after"] = exchange(ctx, mark, "Fresh Jab after closing Plus; strip restored", kind)
        p.require(settings(ctx) == initial, "room pause changed TrainingRooms settings")
    with taking(ctx, "room-hitbox-on-off", 110) as (boxes, mark):
        original = settings(ctx)["hitbox_vis"]
        try:
            for enabled in (True, False):
                target = original.copy()
                target[0] = int(enabled)
                label = "Hitboxes On" if enabled else "Hitboxes Off"
                boxes["settings"].append(set_hitbox(ctx, target))
                checkpoint(ctx, owner, stock=True)
                boxes["samples"][label] = exchange(ctx, mark, label + "; matched grounded Jab", kind)
                time.sleep(.65)
        finally:
            boxes["restored"] = set_hitbox(ctx, original)
        boxes["after"] = checkpoint(ctx, owner, stock=True)
    return {"strip": strip, "hitboxes": boxes, "scope": "solo, same owned Battlefield waiting room",
            "review": ["Stock Plus suppresses strip; closing restores it.",
                       "Visualize the same actual Jab volume with Hitboxes On; stock-only with Hitboxes Off."]}
