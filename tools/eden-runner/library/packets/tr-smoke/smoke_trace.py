"""Read the native Trace HUD from an Eden or physical capture."""
import struct
import subprocess
import time

import film
import routes


def classify_timeline(path):
    with path.open("rb") as still:
        header = still.read(24)
    if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
        raise RuntimeError(f"Expected a native PNG still: {path}")
    w, h = struct.unpack(">II", header[16:24])
    if not (640 <= w <= 4096 and 360 <= h <= 2160):
        raise RuntimeError(f"Unexpected native still dimensions {w}×{h}")
    decode = subprocess.run([film.ffmpeg_path(), "-nostdin", "-v", "error", "-threads", "1",
                             "-i", str(path), "-frames:v", "1", "-f", "rawvideo",
                             "-pix_fmt", "rgb24", "-threads", "1", "pipe:1"],
                            capture_output=True, timeout=10)
    if decode.returncode or len(decode.stdout) != w*h*3:
        raise RuntimeError(f"Native still decode failed: {decode.stderr.decode(errors='replace')}")
    y = round(873 * h / 1080)
    samples = []
    for i in range(24):
        x = round((201 + i * 66) * w / 1920)
        start = (y*w+x)*3
        samples.append(tuple(decode.stdout[start:start+3]))
    green = [i for i, (r,g,b) in enumerate(samples) if g >= 135 and g > r+65 and g > b+46]
    active = [i for i, (r,g,b) in enumerate(samples) if r >= 135 and r > g+55 and r > b+55]
    if len(green) != 1:
        raise RuntimeError(f"Could not see the native Trace timeline: {path}: {samples}")
    return {"current": green[0], "active": active, "samples": samples, "still": str(path), "size": [w,h]}


def trace_still(ctx, name):
    failure = None
    for attempt in range(6):
        try:
            return classify_timeline(ctx.shot(f"{name}-{attempt}"))
        except RuntimeError as error:
            failure = error
            time.sleep(.22)
    raise failure


def close_review(ctx):
    ctx.press("b", 76)
    io = routes.BridgePickerIO(ctx)
    routes._wait_tr_menu(io, time.monotonic()+5, opened=True)
    routes.tr_close(ctx)
    deadline = time.monotonic()+8
    current = routes._wait_tr_menu(io, deadline, opened=False)
    return routes._wait_training_owner(io, current, deadline, "native")


def grounded(ctx):
    native = routes.wait_native(ctx, lambda s: s.get("fighters", {}).get(0, {}).get("status") == 0,
                                cap=8, fresh=("fighters",), every=.05)
    p1 = native["fighters"][0]
    if (p1.get("kind") != routes.fighter_entry("Pikachu")["kind"]
            or p1.get("situation") != 0 or abs(float(p1["y"])) >= 1):
        raise RuntimeError(f"Expected native main-floor Pikachu: {p1}")
    return p1


def chosen(layout, count, any_hit):
    value = layout["layout"].get("precision", {})
    entries = value.get("selections", [])
    if len(entries) != count or bool(value.get("options", {}).get("any")) != any_hit:
        raise RuntimeError(f"native saved course differs: count={count} any_hit={any_hit}; {value}")
    return entries


def wait_timeline_change(ctx, before, stem):
    for attempt in range(7):
        time.sleep(.20)
        now = trace_still(ctx, f"{stem}-{attempt}")
        if (now["current"], now["active"]) != (before["current"], before["active"]):
            return now
    raise RuntimeError(f"native timeline did not advance after the physical input: {before}")


def qualified_scan(ctx):
    current = 0
    before = trace_still(ctx, "qualified-at-frame-1")
    if before["current"] != 0:
        raise RuntimeError("qualified scan must begin at Frame 1")
    scans = [before]
    steps = []
    for i in range(3):
        first = current - before["current"]
        if before["active"]:
            goal = first + before["active"][0]
            break
        ctx.play("scrub-fast-right")
        before = wait_timeline_change(ctx, before, f"qualified-fast-{i}")
        current += 20
        scans.append(before)
        steps.append({"input": "ZR+Right", "to": current + 1})
    else:
        raise RuntimeError("native Review showed no active frame")
    for i in range(24):
        if current == goal:
            return {"frame": goal + 1, "steps": steps, "scans": scans, "before": before}
        direction = 1 if goal > current else -1
        button = "right" if direction > 0 else "left"
        ctx.press(button, 38)
        after = wait_timeline_change(ctx, before, f"qualified-nudge-{i}")
        first = current - before["current"]
        known = {first+j for j in before["active"]}
        matches = []
        for amount in range(1, 5):
            new = current + direction*amount
            start = new - after["current"]
            if not 0 <= start or not min(first, first+direction*amount) <= start <= max(first, first+direction*amount):
                continue
            red = {start+j for j in after["active"]}
            both = set(range(max(first,start), min(first+24,start+24))) - {current,new}
            if known & both == red & both:
                matches.append(new)
        if len(matches) != 1:
            raise RuntimeError(f"ambiguous native direction {button}: {matches}, {before}, {after}")
        steps.append({"input": button, "from": current+1, "to": matches[0]+1})
        current,before = matches[0],after
    raise RuntimeError(f"native cursor did not settle on captured active frame {goal+1}")


def first_active(ctx):
    """Walk only through known blank cells, then take the first visible red cell."""
    sample = trace_still(ctx, "new-trace-frame-one")
    if sample["current"] != 0:
        raise RuntimeError(f"The new recording did not open at Frame 1: {sample}")
    steps = []
    until = time.monotonic() + 80
    while time.monotonic() < until:
        current = sample["current"]
        right = [i for i in sample["active"] if i > current]
        # Retain one blank cell before the goal so that the next press samples
        # the actual leading edge, even once the timeline begins scrolling.
        distance = min(right) - current if right else 23 - current
        if distance <= 0:
            raise RuntimeError(f"Reached the trace end without an active hitbox: {sample}")
        if right and distance == 1:
            ctx.press("right", 38)
            time.sleep(.20)
            return {"inputs": steps, "requested_frame": 2 + sum(s["presses"] for s in steps),
                    "before_first_red": sample,
                    "first_active": trace_still(ctx, "first-active")}
        advance = distance - 1 if right else distance
        for _ in range(advance):
            ctx.press("right", 38)
            time.sleep(.20)
        steps.append({"from_cell": current, "presses": advance, "red_cells": sample["active"]})
        sample = trace_still(ctx, "seek-" + str(len(steps)))
    raise RuntimeError(f"First active cell never appeared: {steps}")
