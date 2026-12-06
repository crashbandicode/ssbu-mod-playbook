
"""P1 warp, repeat and explicit stop use the same short, pad-authored take."""
import json
import struct
import threading
import time

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))

import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, set_role, take, training


def same_f32(left, right):
    return struct.pack("<f", float(left)) == struct.pack("<f", float(right))


def loop(ctx, role, count):
    previous = index(ctx)["loop"][role]
    if previous == count:
        return previous
    ctx.play("record-popup")
    initial_role = menu(ctx, **{"recording.popup.open": "1"})["recording.popup.role"]
    try:
        popup = set_role(ctx, role)
        if popup["list"].startswith("recording/popup/9/"):
            ctx.press("r", 88)
            popup = menu(ctx, **{"recording.popup.open":"1"})
        if popup["list"] == "recording/popup/8/0":
            ctx.press("right", 88)
        menu(ctx, **{"recording.popup.open": "1", "list": "recording/popup/8/1"})
        visited = set()
        current = previous
        while current != count:
            if current in visited:
                raise RuntimeError(f"Loop did not reach {count} from {previous}")
            visited.add(current)
            ctx.press("x", 88)
            end = time.monotonic() + 4
            old = current
            while current == old:
                current = index(ctx)["loop"][role]
                if current == old and time.monotonic() >= end:
                    raise RuntimeError(f"{role} loop stayed at {current} after X")
    finally:
        set_role(ctx, initial_role)
        ctx.press("b", 88)
        menu(ctx, **{"recording.popup.open": "0"})
    return previous


def displaced(ctx, start):
    ctx.play("quick-reset")
    end = time.monotonic() + 6
    while time.monotonic() < end:
        data = pair(ctx)
        p1, cpu = (data["positions"][i] for i in (0, 1))
        if (float(p1["x"]) < 0 < float(cpu["x"]) and float(p1["dmg"]) == float(cpu["dmg"]) == 0
                and not same_f32(p1["x"], start["player"]["x"])):
            return data
    raise RuntimeError("Expected a displaced stock reset before testing native playback warp")


def sample_play(ctx, start, cue, stop_at_move=False):
    before = displaced(ctx, start)
    samples = []
    problems = []
    ready, walked, done, closing = (threading.Event() for _ in range(4))
    def observe():
        try:
            active = False
            while not closing.is_set():
                sample = pair(ctx)
                sample["playback"] = menu(ctx)["playback.indicator"]
                samples.append(sample)
                ready.set()
                active |= sample["playback"] == "player"
                if active and int(sample["positions"][0]["status"]) == 1:
                    walked.set()
                if active and sample["playback"] == "":
                    return
        except Exception as error:
            problems.append(error)
        finally:
            done.set()
    watcher = threading.Thread(target=observe)
    watcher.start()
    try:
        if not ready.wait(8):
            raise RuntimeError(f"No fresh two-seat sample before native playback: {problems}")
        cue("interrupt-trial-before-play" if stop_at_move else "before-first-play")
        ctx.play("play-player")
        if stop_at_move:
            if not walked.wait(5) or done.is_set() or samples[-1]["playback"] != "player":
                raise RuntimeError(f"Did not see native Player walking during playback: {problems}")
            ctx.play("play-player")
            cue("stopped-after-walk")
        else:
            cue("first-play-dispatched")
        if not done.wait(12):
            raise RuntimeError("Did not witness native active to idle playback")
    finally:
        closing.set()
        watcher.join()
    if problems:
        raise problems[0]
    if not any(same_f32(p["positions"][0]["x"], start["player"]["x"]) and
               same_f32(p["positions"][0]["y"], start["player"]["y"]) for p in samples):
        raise RuntimeError("Did not observe the native player warp to the named start")
    return {"displaced": before, "samples": samples, "pressed_stop": stop_at_move}


def replay(ctx):
    training(ctx)
    key = batch.load(ctx)["roles"]["player"]
    if index(ctx)["active"]["player"] != key:
        raise RuntimeError(f"Owned player fixture {key} is no longer selected")
    recording = json.loads(file_bytes(ctx, f"macros/{key}.json"))
    start = json.loads(file_bytes(ctx, "saves/" + recording["start_save"] + ".json"))
    prior = loop(ctx, "player", 1)
    try:
        with take(ctx, "player-replay", 85) as cue:
            once = sample_play(ctx, start, cue)
            cue("one-pass-complete", still=True)
            single = float(once["samples"][-1]["positions"][1]["dmg"])
            fixture = batch.load(ctx)
            fixture["player_single_damage"] = single
            batch.write(ctx, fixture)
            if single <= float(start["cpu"]["percent"]):
                raise RuntimeError("First pass did not damage CPU")
            stopped = sample_play(ctx, start, cue, stop_at_move=True)
            if float(stopped["samples"][-1]["positions"][1]["dmg"]) >= single:
                raise RuntimeError("Second Play did not interrupt the take before its complete damage")
        save(ctx, "player-replay-samples", {"id": key, "single": once, "stopped": stopped})
        loop(ctx, "player", 2)
        with take(ctx, "two-pass-loop", 55) as cue:
            twice = sample_play(ctx, start, cue)
            damage = [float(s["positions"][1]["dmg"]) for s in twice["samples"]]
            if not any(same_f32(v, single) for v in damage):
                raise RuntimeError("Did not observe the independently measured single-pass damage in Loop 2")
            boundary = next(i for i, v in enumerate(damage) if same_f32(v, single))
            if any(v < single for v in damage[boundary:]) or damage[-1] <= single:
                raise RuntimeError(f"No retained first-pass damage followed by a second hit: {damage}")
            cue("second-pass-complete")
        return save(ctx, "two-pass-samples", {"id": key, "first_pass_damage": single, "twice": twice})
    finally:
        loop(ctx, "player", prior)
        batch.index_receipt(ctx, "recording-player-replay")
