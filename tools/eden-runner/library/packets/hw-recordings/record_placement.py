"""Move a pad-recorded start, play from the same reset, undo and replay."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from record_chain import active
from record_file import active_row, close_file, enter_macro, focus_macro, wait_active
from record_notices import owned_bytes
from record_playback import loop, same_f32
from record_take import output_ids, set_popup_role
from recording_inputs import focus_option, option
from recording_library import at


def check_step(before, after, dx):
    p, q = before["place.p1"].split(), after["place.p1"].split()
    if (before["place.cpu"] != after["place.cpu"] or p[0] != q[0] or p[2:] != q[2:]
            or not same_f32(float(p[1]) + dx, q[1])):
        raise RuntimeError(f"Expected one P1-only step {dx}: {before['place.p1']} to {after['place.p1']}")


def check_replay(before, after, dx):
    for phase in ("reset", "play"):
        for seat in (0, 1):
            a, b = (sample[phase]["positions"][seat] for sample in (before, after))
            for key in ("kind", "x", "y", "lr", "dmg"):
                delta = dx if (phase, seat, key) == ("play", 0, "x") else 0
                if not same_f32(float(a[key]) + delta, b[key]):
                    raise RuntimeError(f"{phase} seat {seat}: expected {key}={a[key]} + {delta}, got {b[key]}")


def reset(ctx):
    ctx.play("quick-reset")
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        snap = pair(ctx)
        a, b = (snap["positions"][i] for i in (0, 1))
        if (float(a["x"]) < 0 < float(b["x"]) and a["frame"] == b["frame"]
                and all(int(s["status"]) == int(s["situation"]) == 0 and float(s["dmg"]) == 0 for s in (a,b))):
            return snap
    raise RuntimeError("Quick Reset did not return both fighters to their grounded idle positions")


def neutral(recording):
    return bool(recording.get("frames")) and all(f["buttons"] in (0, 0x8000) and
        not any(f[a] for a in ("lstick_x", "lstick_y", "rstick_x", "rstick_y")) for f in recording["frames"])


def interior(saved, initial):
    player, cpu = saved["player"], saved["cpu"]
    p, c = (initial["positions"][i] for i in (0, 1))
    return (player["fighter_kind"] == int(p["kind"]) and cpu["fighter_kind"] == int(c["kind"])
            and player["x"] + 5 < float(p["x"]) and same_f32(cpu["x"], c["x"])
            and player["situation_kind"] == cpu["situation_kind"] == 0)


def restore_active(ctx, key, original):
    if original.get("player"):
        active(ctx, original["player"])
    else:
        _, role = focus_macro(ctx, key)
        info = enter_macro(ctx)
        at(ctx, "recording/file", active_row(int(info["list.count"]), False))
        ctx.press("left", 88)
        wait_active(ctx, {**original, "player": None})
        close_file(ctx, role)
    wait_active(ctx, {**original, "player": original.get("player")})


def stationary(ctx, cleanup, baseline):
    raw = file_bytes(ctx, "recording-index.json", missing=True)
    previous = json.loads(raw)["active"] if raw else {"player": None, "cpu": None}
    old = previous.get("player")
    if old and f"macros/{old}.json" in batch.shared_owners(ctx):
        payload = json.loads(owned_bytes(ctx, f"macros/{old}.json"))
        start = payload.get("start_save")
        if start and neutral(payload) and f"saves/{start}.json" in batch.shared_owners(ctx):
            if interior(json.loads(owned_bytes(ctx, f"saves/{start}.json")), baseline):
                return old, start

    original_crop = option(ctx, "recording_crop", "Off")
    cleanup.callback(option, ctx, "recording_crop", original_crop)
    originals = batch.originals(ctx)
    key, start = output_ids(ctx, originals)
    paths = [f"macros/{key}.json", f"macros/{key}.pos", f"saves/{start}.json"]
    if raw is None:
        paths.append("recording-index.json")
    batch.reserve(ctx, "recording-edit-placement", paths, originals)
    # Record on the left platform. The picker will put the disposable baseline seven units left
    # of this stock reset, so even the measured five-unit edit has a distinct playback start.
    baseline = reset(ctx)
    ctx.play("record-player")
    try:
        menu(ctx, **{"recording.capture.role": "player"})
        first = pair(ctx)["frame"]
        deadline = time.monotonic() + 12
        while pair(ctx)["frame"] - first < 240:
            if time.monotonic() >= deadline:
                raise RuntimeError("The stationary recording did not span 240 native frames")
    finally:
        if menu(ctx)["recording.capture.role"] == "player":
            ctx.play("record-player")
    menu(ctx, **{"recording.capture.role": ""})
    files = batch.readback(ctx, paths)
    cleanup.callback(restore_active, ctx, key, previous)
    macro, saved = (json.loads(files[paths[i]]) for i in (0, 2))
    reset_start = all(same_f32(saved[role]["x"], baseline["positions"][seat]["x"])
                      for seat, role in ((0, "player"), (1, "cpu")))
    if (not neutral(macro) or not files[paths[1]] or macro["start_save"] != start or not reset_start
            or index(ctx)["active"] != {**previous, "player": key}):
        raise RuntimeError("Native take did not save an active, stationary macro at the reset")
    # The native picker stores the terrain surface; a newly recorded grounded body stores its settled Y.
    # Establish and retain the disposable fixture's canonical surface before the first measured playback.
    canonical, _ = edit(ctx, paths[2], -1, steps=7)
    surface = json.loads(canonical)
    check_saved_move(saved, surface, -7, surface_y=True)
    if not interior(surface, baseline):
        raise RuntimeError("The qualified fixture did not start on the left of the reset")
    save(ctx, "placement-fixture", {"raw": saved, "baseline": surface, "macro": key,
             "raw_sha": hashlib.sha256(files[paths[2]]).hexdigest(),
             "baseline_sha": hashlib.sha256(canonical).hexdigest()})
    return key, start


def check_saved_move(before, after, dx, *, surface_y=False):
    expected = {**before, "player": dict(before["player"])}
    if not same_f32(float(before["player"]["x"]) + dx, after["player"]["x"]):
        raise RuntimeError("The written P1 X does not equal the observed picker displacement")
    expected["player"]["x"] = after["player"]["x"]
    if surface_y:
        expected["player"]["y"] = after["player"]["y"]
    if expected != after:
        raise RuntimeError("The native write changed unrelated saved data")


def replay(ctx, saved, cue, name):
    initial = reset(ctx)
    ctx.play("play-player")
    menu(ctx, **{"playback.indicator": "player"})
    observed = pair(ctx)
    for seat, role in ((0, "player"), (1, "cpu")):
        body = observed["positions"][seat]
        if (not same_f32(body["x"], saved[role]["x"]) or int(body["kind"]) != saved[role]["fighter_kind"]
                or not same_f32(body["lr"], saved[role]["lr"]) or int(body["situation"]) != 0):
            raise RuntimeError(f"{name}: seat {seat} did not play at its saved start: {body}")
    if same_f32(initial["positions"][0]["x"], observed["positions"][0]["x"]):
        raise RuntimeError(f"{name}: playback start was indistinguishable from the reset")
    cue(name, still=True)
    menu(ctx, **{"playback.indicator": ""})
    return {"reset": initial, "play": observed}


def edit(ctx, start_path, direction, steps=5):
    owned_bytes(ctx, start_path)
    focus_option(ctx, "fighter_prompt")
    ctx.press("down", 88)
    menu(ctx, row="Change placement")
    ctx.press("a", 88)
    menu(ctx, **{"place.page": "ask", "place.edit": "p1"})
    ctx.press("a", 88)
    menu(ctx, **{"place.page": "where", "place.edit": "p1"})
    ctx.press("a", 88)
    snap = menu(ctx, **{"place.page": "spot", "place.edit": "p1"})
    points = [snap["place.p1"]]
    for _ in range(steps):
        # The qualified segment held each direction for two 60 Hz polls.
        ctx.press("right" if direction == 1 else "left", 33)
        time.sleep(.15)
        after = menu(ctx, **{"place.page": "spot", "place.edit": "p1"})
        check_step(snap, after, direction)
        snap = after
        points.append(snap["place.p1"])
    ctx.press("plus", 88)
    menu(ctx, **{"place.phase": "idle", "notice.header": "Change placement"})
    raw = batch.readback(ctx, [start_path])[start_path]
    player = json.loads(raw)["player"]
    _, px, py, *_ = points[-1].split()
    if not same_f32(player["x"], px) or not same_f32(player["y"], py):
        raise RuntimeError("The native save differs from the last P1 picker coordinates")
    return raw, points


def placement(ctx):
    training(ctx)
    settings = json.loads(routes._fetch_settings(ctx))["menu"]
    with ExitStack() as cleanup, take(ctx, "recorded-start-placement", 240) as cue:
        initial = reset(ctx)
        previous = set_popup_role(ctx, "player")
        cleanup.callback(set_popup_role, ctx, previous)
        if settings.get("shared_start_save", [1])[0] != 1:
            old = option(ctx, "shared_start_save", "Prompt")
            cleanup.callback(option, ctx, "shared_start_save", old)
        key, start = stationary(ctx, cleanup, initial)
        path = f"saves/{start}.json"
        original = owned_bytes(ctx, path)
        macro = owned_bytes(ctx, f"macros/{key}.json")
        loops = loop(ctx, "player", 1)
        cleanup.callback(loop, ctx, "player", loops)
        before = replay(ctx, json.loads(original), cue, "original-play")
        changed, moved = edit(ctx, path, 1)
        try:
            altered = json.loads(changed)
            check_saved_move(json.loads(original), altered, 5)
            after = replay(ctx, altered, cue, "edited-play")
            check_replay(before, after, 5)
        finally:
            restored, undone = edit(ctx, path, -1)
        if restored != original or owned_bytes(ctx, f"macros/{key}.json") != macro:
            raise RuntimeError("Undo did not restore the complete original start save and keep its macro")
        final = replay(ctx, json.loads(restored), cue, "restored-play")
        check_replay(before, final, 0)
    batch.index_receipt(ctx, "recording-edit-placement")
    return save(ctx, "placement-proof", {"macro": key, "start": start, "before": before, "after": after,
                "restored": final, "right": moved, "left": undone, "original_sha": hashlib.sha256(original).hexdigest(),
                "edited_sha": hashlib.sha256(changed).hexdigest(), "restored_sha": hashlib.sha256(restored).hexdigest()})

