
"""CPU playback, one simultaneous native report, and the Hitstun → Jump interruption."""
import hashlib
import json
import sys
import time
from pathlib import Path

import routes
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
from hw_recordings import index, menu, pair, save, take, training
from recording_inputs import controls, option
from record_playback import loop


def flags(ctx, key):
    return json.loads(routes._fetch_settings(ctx))["menu"][key]


def checkboxes(ctx, label, key, wanted):
    current = flags(ctx, key)
    if current == wanted:
        return
    routes.tr_goto(ctx, page="cpu", path=[{"row":label}])
    ctx.press("a", 88)
    list_id = "popup/" + key
    from recording_library import at
    for i, (old, new) in enumerate(zip(current, wanted, strict=True)):
        if old != new:
            at(ctx, list_id, i)
            ctx.press("a", 88)
            menu(ctx, **{"list":list_id, "list.index":str(i)})
    ctx.press("b", 88)
    routes.tr_close(ctx)
    if flags(ctx, key) != wanted:
        raise RuntimeError(f"Physical {label} checkboxes did not produce requested bits")


def role_ids(ctx):
    selected = index(ctx)["active"]
    owned = batch.load(ctx)["roles"]
    for role in ("player","cpu"):
        if selected[role] != owned[role]:
            raise RuntimeError(f"Active {role} no longer matches this session's {owned[role]}")
    return selected


def joint(ctx):
    training(ctx)
    selected = role_ids(ctx)
    pc, cc = loop(ctx, "player", 1), loop(ctx, "cpu", 1)
    try:
        with take(ctx, "joint-native-play", 55) as cue:
            ctx.play("quick-reset")
            before = pair(ctx)
            ctx.play("play-both")
            both = menu(ctx, **{"playback.indicator":"both"})
            cue("both-indicated")
            samples = []
            seen_player = seen_cpu = False
            until = time.monotonic() + 7
            while time.monotonic() < until:
                s = pair(ctx)
                samples.append(s)
                seen_player |= int(s["positions"][0]["status"]) == 39
                seen_cpu |= int(s["positions"][1]["status"]) == 471
                if seen_player and seen_cpu:
                    break
            if not (seen_player and seen_cpu):
                raise RuntimeError("Did not observe both authored signatures, Pikachu jab and Link taunt")
            menu(ctx, **{"playback.indicator":""})
            cue("ended")
        return save(ctx, "both-role-effects", {"active":selected,"before":before,"both":both,"samples":samples})
    finally:
        loop(ctx, "cpu", cc)
        loop(ctx, "player", pc)
        batch.index_receipt(ctx, "recording-joint")


def interruption(ctx):
    training(ctx)
    selected = role_ids(ctx)
    earlier = routes._fetch_settings(ctx)
    menu_before = json.loads(earlier)["menu"]
    old_interrupt = option(ctx, "playback_mash", "ON")
    try:
        checkboxes(ctx, "Mash", "mash_state", [int(i == 1) for i in range(len(menu_before["mash_state"]))])
        checkboxes(ctx, "Mash Triggers", "mash_triggers", [int(i == 0) for i in range(len(menu_before["mash_triggers"]))])
        attack = controls(ctx)["attack"]
        with take(ctx, "cpu-mash-interrupt", 60) as cue:
            ctx.play("quick-reset")
            ctx.play("play-cpu")
            indicator = menu(ctx, **{"playback.indicator":"cpu"})
            samples = []
            phase = "taunt"
            until = time.monotonic() + 9
            while time.monotonic() < until:
                s = pair(ctx)
                samples.append(s)
                cpu = s["positions"][1]
                st, situation, damage = int(cpu["status"]), int(cpu["situation"]), float(cpu["dmg"])
                if phase == "taunt" and st == 471:
                    phase, initial = "impact", damage
                    ctx.call("input.button", {"button":attack,"state":"tap","duration_ms":133,"lease_ms":633})
                elif phase == "impact" and damage > initial:
                    phase = "jump"
                elif phase == "jump" and st in (11, 12) and situation != 0:
                    phase = "idle"
                elif phase == "idle" and st == situation == 0:
                    break
            else:
                raise RuntimeError(f"Missing ordered taunt, impact, jump, landing; last phase {phase}")
            ended = menu(ctx, **{"playback.indicator":""})
            cue("landed-and-stopped")
        return save(ctx, "mash-sequence", {"selected":selected,"playing":indicator,"samples":samples,"ended":ended})
    finally:
        checkboxes(ctx, "Mash Triggers", "mash_triggers", menu_before["mash_triggers"])
        checkboxes(ctx, "Mash", "mash_state", menu_before["mash_state"])
        option(ctx, "playback_mash", old_interrupt)
        after = routes._fetch_settings(ctx)
        save(ctx, "mash-settings-footprint", {"file":"settings.json","restore":"baseline",
            "before_sha":hashlib.sha256(earlier).hexdigest(),"preclose_sha":hashlib.sha256(after).hexdigest()})
        batch.index_receipt(ctx, "recording-mash-interrupt")
