
"""CPU playback, one simultaneous native report, and the Hitstun → Jump interruption."""
import hashlib
import json
import sys
import threading
import time
from pathlib import Path

import routes
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from recording_inputs import controls, option
from record_playback import displaced, loop, same_f32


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


def cpu_moved_with_recorded_stick(previous_x, body, stick, start_damage):
    return (int(body["situation"]) == 0 and int(body["status"]) != 39
            and same_f32(body["dmg"], start_damage)
            and (float(body["x"]) - previous_x) * stick > 0)


def observe_both(ctx, cue):
    """Arm fresh native position callbacks before the real joint chord."""
    samples, errors = [], []
    ready, finished = threading.Event(), threading.Event()

    def sample():
        try:
            while not finished.is_set():
                samples.append(pair(ctx))
                ready.set()
        except Exception as exc:
            errors.append(exc)
            ready.set()

    worker = threading.Thread(target=sample)
    worker.start()
    try:
        if not ready.wait(8):
            raise RuntimeError("No native position fence before the joint chord")
        if errors:
            raise errors[0]
        ctx.play("play-both")
        both = menu(ctx, **{"playback.indicator":"both"})
        cue("both-indicated")
        time.sleep(3.5)  # The qualified take contains the complete 93-frame body recording.
    finally:
        finished.set()
        worker.join()
        save(ctx, "joint-fenced-samples", samples)
    if errors:
        raise errors[0]
    return both, samples


def joint(ctx):
    training(ctx)
    selected = role_ids(ctx)
    from record_chain import active, toggle
    from record_file import restore_active
    p1 = selected["player"]
    macro = json.loads(file_bytes(ctx, f"macros/{p1}.json"))
    start = json.loads(file_bytes(ctx, "saves/" + macro["start_save"] + ".json"))
    pc, cc = loop(ctx, "player", 1), loop(ctx, "cpu", 1)
    prompt = toggle(ctx,"recording","Ask before switching fighter","fighter_prompt",False)
    old_interrupt = option(ctx, "playback_mash", "OFF")
    old_mash = flags(ctx, "mash_state")
    try:
        checkboxes(ctx, "Mash", "mash_state", [0]*len(old_mash))
        active(ctx, p1, "cpu")
        with take(ctx, "cpu-only-native-play", 50) as cue:
            cpu_before = displaced(ctx,start)
            ctx.play("play-cpu")
            cpu_indicator = menu(ctx, **{"playback.indicator":"cpu"})
            cue("cpu-playing")
            cpu_samples = []
            until = time.monotonic()+7
            previous_x = float(start["cpu"]["x"])
            stick = next(frame["lstick_x"] for frame in macro["frames"] if frame["lstick_x"])
            moved = waited_at_start = jabbed = False
            while time.monotonic() < until:
                sample = pair(ctx)
                cpu_samples.append(sample)
                left,right = (sample["positions"][i] for i in (0,1))
                idle_at_start = (int(left["status"]) == 0 and same_f32(left["x"], start["player"]["x"])
                                 and same_f32(left["y"], start["player"]["y"]))
                waited_at_start |= idle_at_start
                if idle_at_start:
                    moved |= cpu_moved_with_recorded_stick(previous_x, right, stick, start["cpu"]["percent"])
                    jabbed |= moved and int(right["status"]) == 39
                previous_x = float(right["x"])
                if jabbed:
                    break
            save(ctx, "cpu-only-native-samples", cpu_samples)
            if not (waited_at_start and moved and jabbed):
                raise RuntimeError("Missing restored idle P1 or grounded CPU movement in the recorded direction followed by its jab")
            menu(ctx, **{"playback.indicator":""})
            cue("cpu-ended")
        with take(ctx, "joint-native-play", 55) as cue:
            before = displaced(ctx,start)
            both, samples = observe_both(ctx, cue)
            seen = [any(int(s["positions"][i]["status"]) == 39 for s in samples) for i in (0, 1)]
            same_frame = [s["positions"][0]["frame"] for s in samples
                          if s["positions"][0]["frame"] == s["positions"][1]["frame"]
                          and all(int(s["positions"][i]["status"]) == 39 for i in (0, 1))]
            if not all(seen) or not any(float(s["positions"][1]["dmg"]) > 0 for s in samples):
                raise RuntimeError("Joint playback lacked both native jabs and positive Link damage")
            menu(ctx, **{"playback.indicator":""})
            cue("ended", still=True)
        return save(ctx, "both-role-effects", {"macro":p1,"cpu_before":cpu_before,"cpu_indicator":cpu_indicator,
                    "cpu_samples":cpu_samples,"both_before":before,"both":both,"both_samples":samples,
                    "simultaneous_native_jab_frames":same_frame})
    finally:
        restore_active(ctx, selected)
        checkboxes(ctx, "Mash", "mash_state", old_mash)
        option(ctx, "playback_mash", old_interrupt)
        toggle(ctx,"recording","Ask before switching fighter","fighter_prompt",prompt)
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
            cue("landed-and-stopped", still=True)
        return save(ctx, "mash-sequence", {"selected":selected,"playing":indicator,"samples":samples,"ended":ended})
    finally:
        checkboxes(ctx, "Mash Triggers", "mash_triggers", menu_before["mash_triggers"])
        checkboxes(ctx, "Mash", "mash_state", menu_before["mash_state"])
        option(ctx, "playback_mash", old_interrupt)
        after = routes._fetch_settings(ctx)
        save(ctx, "mash-settings-footprint", {"file":"settings.json","restore":"baseline",
            "before_sha":hashlib.sha256(earlier).hexdigest(),"preclose_sha":hashlib.sha256(after).hexdigest()})
        batch.index_receipt(ctx, "recording-mash-interrupt")
