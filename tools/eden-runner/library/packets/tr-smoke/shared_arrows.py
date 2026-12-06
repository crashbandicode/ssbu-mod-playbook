"""Three stills in the existing exact-release Training smoke."""
import hashlib
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import time

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
import smoke_common as common

HDR = {"guard_edge": ("6", "Edge · 1/3"), "juggler": ("7", "Juggle · 1/4")}
LEFT_GOAL = -157.
LEFT_VIEW_REFERENCE = -139.32985172362103
LEFT_BODY = -79.98560333251953


def settings(ctx):
    return routes._current_settings(ctx, 8)["menu"]


def training(ctx):
    value = routes.native_state(ctx, fresh=("scene", "fighters"), cap=8)
    if value.get("stage") != 0 or value["scene"]["class"] != "training":
        raise RuntimeError(f"Need same-boot Battlefield Training: {value}")
    if not {0, 1} <= value["fighters"].keys():
        raise RuntimeError("Native Battlefield did not report both fighters")
    return value


def renderer_shot(ctx, name):
    # Some admitted Vulkan hosts produce black render-window screenshots.
    # Use a short native recording of the already settled wizard and retain
    # exactly one unscaled full frame. The original and sidecar are evidence.
    path = Path(ctx.row_dir) / (name + ".png")
    if path.exists():
        raise RuntimeError(f"Preserve original still, use a new retry row: {path}")
    witness = {}
    with common.take(ctx, name, witness, cap=12) as cue:
        cue("Native cursor is already off view and the controls are neutral")
        time.sleep(.6)
    take = Path(ctx.row_dir) / (name + "-take.json")
    native = json.loads(take.read_bytes())
    movie = Path(native["source"])
    info = native["film_probe"]
    frame_time = f'{float(info["duration"]) / 2:.6f}'
    subprocess.run([str(film.ffmpeg_path()), "-nostdin", "-hide_banner", "-loglevel", "error",
                    "-ss", frame_time, "-i", str(movie), "-frames:v", "1", "-threads", "1",
                    str(path)], check=True, timeout=12)
    raw = path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n" or raw[12:16] != b"IHDR":
        raise RuntimeError("The native recorder frame is not a complete PNG")
    width, height = struct.unpack_from(">II", raw, 16)
    if (width, height) != (info["width"], info["height"]) or height * 16 != width * 9:
        raise RuntimeError(f"The recorder frame is not the expected full 16:9 game view: {width} x {height}")
    with movie.open("rb") as stream:
        movie_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest(), "size": [width, height],
            "native_movie": str(movie), "native_movie_sha256": movie_sha256,
            "native_take_receipt": str(take), "seek_seconds": frame_time}


def xy(game, start):
    values = start["values"]
    if game == "recording":
        mode, x, y, _, _ = values["place.p1"].split()
        if mode != "off":
            raise RuntimeError("Expected P1 Spot in the Off stage mode")
    else:
        x, y = (values[f"wizard.{axis}"] for axis in "xy")
    at = (float(x), float(y))
    if not all(map(math.isfinite, at)):
        raise RuntimeError(f"Non-finite {game} wizard position {at}")
    return at

def at(ctx, game, **kwargs):
    if game == "recording":
        provider, wanted = "tr.menu", {"open": 0, "place.phase": "pages", "place.page": "spot",
                                       "place.edit": "p1"}
    else:
        provider, wanted = "tr.practice", {"game": game, "phase": "wizard", "wizard.step": "cpu"}
    return editor.state(ctx, provider, wanted, **kwargs)


def move_past_left(ctx, game):
    strokes = []
    for _ in range(12):
        start = at(ctx, game)
        x, y = xy(game, start)
        if x < LEFT_GOAL:
            return strokes, start
        ms = min(230, max(46, int((x - LEFT_GOAL + 2) * 8)))
        ctx.stick(-1, 0, ms)
        end = at(ctx, game)
        strokes.append({"before": [x, y], "after": xy(game, end), "input": [-1, 0, ms]})
    raise RuntimeError(f"{game}: ordinary cursor never reached the requested corridor: {strokes}")


def capture(ctx, game, receipt):
    strokes, first = move_past_left(ctx, game)
    point = xy(game, first)
    receipt.update(strokes=strokes, world_xy=point, before=first,
                   historical_fixed_view_left=LEFT_VIEW_REFERENCE, stock_stage_body_left=LEFT_BODY,
                   expected_arrow="left", visual_review=None)
    receipt["native_before"] = native = training(ctx)
    if game == "recording":
        body = native["fighters"][0]
        if body["x"] >= LEFT_GOAL or body["situation"] != 2:
            raise RuntimeError(f"Edited P1 has not reached the real outside-air position: {body}")
    else:
        receipt["notice"] = common.menu_state(ctx, open=0, **{"notice.header": HDR[game][1]})
    time.sleep(.20)
    receipt["still"] = renderer_shot(ctx, f"shared-arrow-{game}")
    second = at(ctx, game)
    if first["boot"] != second["boot"] or xy(game, second) != point:
        raise RuntimeError(f"{game}: the wizard or raw XY changed during the still")
    receipt["after"] = second
    receipt["native_after"] = training(ctx)


def drill(ctx, game, native):
    number, header = HDR[game]
    receipt = {"build": ctx.runner.plan["target"]["plugin"], "initial_native": native}
    try:
        receipt["menu"] = routes.tr_goto(ctx, "fighters_stages", [f"game.{number}", {"row": "Set up…"}])
        routes.play(ctx, "tap-a1")
        at(ctx, game, cap=10)
        common.menu_state(ctx, open=0, **{"notice.header": header})
        try:
            capture(ctx, game, receipt)
        finally:
            routes.play(ctx, "tap-b1")
            routes.tr_close(ctx)
            receipt["closed"] = common.observe(ctx, game="none", phase="idle")
    finally:
        common.save(ctx, "shared-arrow-" + game + "-witness", receipt)
    return receipt

def chord(ctx, direction):
    ctx.call("input.button", {"button": "zr", "state": "press", "duration_ms": 550, "lease_ms": 550})
    try:
        time.sleep(.07)
        ctx.press(direction, 85)
    finally:
        ctx.call("input.button", {"button": "zr", "state": "release"})


def record_preferences(ctx, want_first, want_role):
    for field, wanted, button in (("place.first", want_first, "y"),
                                  ("place.role", want_role, "l" if want_role == "p1" else "r")):
        before = common.menu_state(ctx, open=0, **{"place.phase": "idle", "place.popup": 0})
        if before[field] == wanted:
            continue
        chord(ctx, "right")
        common.menu_state(ctx, **{"place.popup": 1})
        ctx.press(button, 65)
        routes.play(ctx, "tap-b1")
        common.menu_state(ctx, open=0, **{"place.popup": 0, field: wanted})


def record_close(ctx):
    for _ in range(5):
        seen = common.menu_state(ctx)
        phase, popup = seen["place.phase"], seen["place.popup"]
        if phase == "idle" and popup == "0":
            return seen
        if phase != "pages" and (phase, popup) != ("idle", "1"):
            raise RuntimeError(f"Refuse to advance a Recording session: {seen}")
        routes.play(ctx, "tap-b1")
    return common.menu_state(ctx, open=0, **{"place.phase": "idle", "place.popup": 0})


def record(ctx, native):
    menu = settings(ctx)
    for key, indices in (("input_record", {7, 9}), ("recording_popup", {7, 11})):
        bits = menu[key]
        if len(bits) != 16 or {i for i, value in enumerate(bits) if value} != indices:
            raise RuntimeError(f"Wrong native Recording chord {key}: {bits}")
    start = common.menu_state(ctx, open=0, **{"place.phase": "idle", "place.popup": 0})
    receipt = {"build": ctx.runner.plan["target"]["plugin"], "initial_native": native, "record_settings_before": start}
    try:
        record_preferences(ctx, "1", "p1")
        chord(ctx, "down")
        first = at(ctx, "recording", cap=10)
        if first["values"]["place.p1"].split()[0] == "on":
            ctx.press("y", 65)
            first = at(ctx, "recording")
        xy("recording", first)
        capture(ctx, "recording", receipt)
    finally:
        try:
            receipt["closed"] = record_close(ctx)
            record_preferences(ctx, start["place.first"], start["place.role"])
        finally:
            common.save(ctx, "shared-arrow-recording-witness", receipt)
    return receipt


def stills(ctx):
    common.stop(ctx)
    common.observe(ctx, game="none", phase="idle")
    native = training(ctx)
    original = settings(ctx)["hud"]
    if original != [0, 1]:
        common.configure_settings(ctx, values={"hud": [0, 1]})
        routes.tr_close(ctx)
    try:
        if settings(ctx)["hud"] != [0, 1]:
            raise RuntimeError("HUD Off did not persist before the magnifier witness")
        result = {game: drill(ctx, game, native) for game in HDR}
        result["recording"] = record(ctx, native)
        common.observe(ctx, game="none", phase="idle")
        return result
    finally:
        if original != [0, 1]:
            common.configure_settings(ctx, values={"hud": original})
            routes.tr_close(ctx)
