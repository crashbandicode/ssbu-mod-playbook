
"""Create the ordered P1/CPU chain on the pad, then witness its two signatures."""
from contextlib import contextmanager
import json
import sys
import time
from pathlib import Path

import routes
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
from hw_recordings import index, menu, pair, save, take, training
from record_file import active_row, focus_macro, macros, open_active_control, restore_active, wait_active
from record_drills import new_name
from record_playback import displaced, load_owned_macro, same_f32, temporary_loop
from recording_inputs import focus_option, handled, require_roster, restore_on_exit, settings_edit, training_epoch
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


def toggle_value(ctx, key):
    return bool(json.loads(routes._fetch_settings(ctx))["menu"][key][0])


def toggle(ctx, page, label, key, enabled, *, observe):
    observe()
    before = toggle_value(ctx, key)
    if before != enabled:
        with settings_edit(ctx, observe, label) as arm_writer:
            if page == "recording":
                focus_option(ctx, key)
            else:
                routes.tr_goto(ctx, page=page, path=[{"row":label}])
            state = observe()
            if (state.get("open"), state.get("page"), state.get("row_id")) != ("1", page, key):
                raise RuntimeError(f"Lost {label} focus before changing it")
            arm_writer()
            ctx.press("a", 88)
        if toggle_value(ctx, key) != enabled:
            raise RuntimeError(f"{label} did not reach requested state")


@contextmanager
def temporary_toggle(ctx, page, label, key, enabled):
    with training_epoch(ctx) as observe:
        observe()
        before = toggle_value(ctx, key)

        def apply(value):
            toggle(ctx, page, label, key, value, observe=observe)

        with restore_on_exit(lambda: apply(before), label):
            apply(enabled)
            yield before


@contextmanager
def temporary_active(ctx, identifier, role):
    with training_epoch(ctx) as observe:
        observe()
        original = index(ctx)["active"]
        expected = {**original, role: identifier}

        def restore():
            observe()
            actual = index(ctx)["active"]
            if actual == original:
                return
            if actual != expected:
                raise RuntimeError("Unrecognized active IDs during recording checkout")
            restore_active(ctx, original)

        with restore_on_exit(restore, f"{role} active recording"):
            active(ctx, identifier, role)
            yield


def picker(ctx, observe, count):
    state = section(ctx, 8, 1)
    list_id = "recording/page/8/1"
    if int(state["list.count"]) != count + 2:
        raise RuntimeError("Native macro page does not match the admitted library")
    at(ctx, list_id, count + 1)
    state = observe()
    if (state["list"], state["list.count"], state["list.index"]) != (list_id, str(count + 2), str(count + 1)):
        raise RuntimeError("Lost the native New chain action before input")
    return handled(ctx, observe, state, "a", "New chain")


def make(ctx):
    training(ctx)
    require_roster(ctx, "Pikachu", "Link")
    roles = batch.load(ctx)["roles"]
    expected = [roles["player"], roles["cpu"]]
    lib = macros(ctx)
    recordings = {key: file for key, file in lib.items() if file.get("kind") != "chain"}
    for key in expected:
        require_unique_name(recordings, key)
        load_owned_macro(ctx, key)
    eligible = sorted(recordings, key=lambda key: (recordings[key]["name"].lower(), key))
    name = new_name(ctx, "macros", "chain", library=lib)
    path = "macros/" + name + ".json"
    batch.reserve(ctx, "recording-chain", (path,), batch.originals(ctx))
    with training_epoch(ctx) as observe:
        def close_chain_menu():
            if observe()["open"] == "1":
                routes.tr_close(ctx)
                observe()

        with restore_on_exit(close_chain_menu, "Chain menu"):
            with take(ctx, "chain-picker", 80) as cue:
                selection = picker(ctx, observe, len(lib))
                if (selection["list"], selection["list.count"]) != ("recording/picker", str(len(eligible))):
                    raise RuntimeError("Native picker count differs from the admitted recordings")
                for key in expected:
                    ordinal = eligible.index(key)
                    at(ctx, "recording/picker", ordinal)
                    state = observe()
                    if (state["list"], state["list.count"], state["list.index"]) != (
                            "recording/picker", str(len(eligible)), str(ordinal)):
                        raise RuntimeError(f"Lost the qualified picker position for {key}")
                    handled(ctx, observe, state, "a", "chain member")
                cue("ordered-two", still=True)
                state = observe()
                if (state["list"], state["list.count"]) != ("recording/picker", str(len(eligible))):
                    raise RuntimeError("Lost the native member picker before opening its naming keyboard")
                ctx.press("x", 88)
                cue("name")
            cursor = keyboard_cursor(ctx)
            with take(ctx, "chain-name", 70) as cue:
                type_name(ctx, cursor, name)

                def validate(payloads):
                    doc = json.loads(payloads[path])
                    if doc.get("name") != name or doc.get("kind") != "chain" or doc["recordings"] != expected:
                        raise RuntimeError(f"Native chain file does not preserve the requested order: {doc}")

                stored = json.loads(batch.readback(ctx, (path,), validate=validate)[path])
                batch.remember(ctx, "chain", name)
                cue("chain-saved")
    with (training_epoch(ctx) as observe,
          restore_on_exit(lambda: batch.index_receipt(ctx, "recording-chain"), "Index receipt"),
          temporary_loop(ctx, "player", 1),
          temporary_toggle(ctx, "display_controls", "Taunts", "taunts", True),
          temporary_active(ctx, name, "player")):
        with take(ctx, "chain-playback", 60) as cue:
            original = json.loads(batch.owned_bytes(ctx, f"saves/{lib[expected[0]]['start_save']}.json"))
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
            post = picker(ctx, observe, len(lib) + 1)
            if (post["list"], post["list.count"]) != ("recording/picker", str(len(eligible))):
                raise RuntimeError("New chain became eligible in the next native picker")
            cue("eligible-recordings-only")
            routes.tr_close(ctx)
        return save(ctx, "chain-effects", {"file":path,"stored":stored,"eligible":eligible,"before":before,"samples":samples,"picker":post})
