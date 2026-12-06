
"""Create the ordered P1/CPU chain on the pad, then witness its two signatures."""
import json
import sys
import time
from pathlib import Path

import routes
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from record_file import active_row, focus_macro, macros, open_active_control, restore_active, wait_active
from record_drills import new_name
from record_playback import displaced, loop, same_f32
from recording_library import at, keyboard_cursor, require_unique_name, section, type_name


def active(ctx, identifier, target_role="player"):
    lib = macros(ctx)
    before = index(ctx)["active"].copy()
    previous = before[target_role]
    if previous is not None and previous != identifier:
        # The old target must remain identifiable after Set active moves its role away.
        with focus_macro(ctx, previous, target_role, lib):
            open_active_control(ctx, previous, target_role, lib, must_reopen=True)
    with focus_macro(ctx, identifier, target_role, lib):
        open_active_control(ctx, identifier, target_role, lib)
        if index(ctx)["active"] != before:
            raise RuntimeError("Active roles changed before Set active")
        if previous != identifier:
            ctx.press("right", 88)
            wait_active(ctx, {**before, target_role: identifier})


def toggle(ctx, page, label, key, enabled):
    before = json.loads(routes._fetch_settings(ctx))["menu"][key]
    if bool(before[0]) != enabled:
        if page == "recording":
            from recording_inputs import focus_option
            focus_option(ctx, key)
        else:
            routes.tr_goto(ctx, page=page, path=[{"row":label}])
        menu(ctx, row_id=key)
        ctx.press("a", 88)
        routes.tr_close(ctx)
        after = json.loads(routes._fetch_settings(ctx))["menu"][key]
        if bool(after[0]) != enabled:
            raise RuntimeError(f"{label} did not reach requested state")
    return bool(before[0])


def picker(ctx):
    state = section(ctx, 8, 1)
    at(ctx, "recording/page/8/1", int(state["list.count"])-1)
    ctx.press("a", 88)
    return menu(ctx, **{"list":"recording/picker"})


def make(ctx):
    training(ctx)
    roles = batch.load(ctx)["roles"]
    expected = [roles["player"], roles["cpu"]]
    lib = macros(ctx)
    recordings = {key: file for key, file in lib.items() if file.get("kind") != "chain"}
    for key in expected:
        require_unique_name(recordings, key)
    eligible = sorted(recordings, key=lambda key: (recordings[key]["name"].lower(), key))
    name = new_name(ctx, "macros", "chain", library=lib)
    path = "macros/" + name + ".json"
    batch.reserve(ctx, "recording-chain", (path,), batch.originals(ctx))
    with take(ctx, "chain-picker", 80) as cue:
        selection = picker(ctx)
        if int(selection["list.count"]) != len(eligible):
            raise RuntimeError("Native picker count differs from the admitted recordings")
        for key in expected:
            at(ctx, "recording/picker", eligible.index(key))
            ctx.press("a", 88)
        cue("ordered-two", still=True)
        ctx.press("x", 88)
        cue("name")
    cursor = keyboard_cursor(ctx)
    with take(ctx, "chain-name", 70) as cue:
        type_name(ctx, cursor, name)
        stored = json.loads(batch.readback(ctx, (path,))[path])
        if stored.get("name") != name or stored.get("kind") != "chain" or stored["recordings"] != expected:
            raise RuntimeError(f"Native chain file does not preserve the requested order: {stored}")
        batch.remember(ctx, "chain", name)
        cue("chain-saved")
    previous = index(ctx)["active"]
    routes.tr_close(ctx)
    prior_loop = loop(ctx, "player", 1)
    prior_taunts = toggle(ctx,"display_controls","Taunts","taunts",True)
    try:
        active(ctx, name)
        with take(ctx, "chain-playback", 60) as cue:
            original = json.loads(file_bytes(ctx, "saves/" + lib[expected[0]]["start_save"] + ".json"))
            single = batch.load(ctx)["player_single_damage"]
            before = displaced(ctx, original)
            ctx.play("play-player")
            menu(ctx, **{"playback.indicator":"player"})
            samples = []
            first_warp = boundary = taunted = False
            until = time.monotonic()+12
            while time.monotonic()<until:
                snap = pair(ctx)
                samples.append(snap)
                p1,cpu = (snap["positions"][i] for i in (0,1))
                value = float(cpu["dmg"])
                first_warp |= (same_f32(p1["x"], original["player"]["x"])
                               and same_f32(p1["y"], original["player"]["y"]))
                if boundary and value < single:
                    raise RuntimeError("Damage reset between the first and second chain elements")
                boundary |= same_f32(value, single)
                if int(p1["status"]) == 471 and boundary and same_f32(value, single):
                    taunted = True
                    cue("taunt-after-jabs")
                    break
            if not first_warp or not taunted or float(before["positions"][1]["dmg"]) != 0:
                raise RuntimeError("Missing ordered jab damage, then P1 taunt with retained CPU damage")
            menu(ctx, **{"playback.indicator":""})
            post = picker(ctx)
            if int(post["list.count"]) != len(eligible):
                raise RuntimeError("New chain became eligible in the next native picker")
            cue("eligible-recordings-only")
            ctx.press("b", 88)
            routes.tr_close(ctx)
        return save(ctx, "chain-effects", {"file":path,"stored":stored,"eligible":eligible,"before":before,"samples":samples,"picker":post})
    finally:
        if menu(ctx)["open"] == "1":
            routes.tr_close(ctx)
        restore_active(ctx, previous)
        loop(ctx, "player", prior_loop)
        toggle(ctx,"display_controls","Taunts","taunts",prior_taunts)
        batch.index_receipt(ctx,"recording-chain")
