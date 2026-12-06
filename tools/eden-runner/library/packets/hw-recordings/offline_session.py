"""Two ordinary one-stock matches with a bound practice save and automatic KO loading armed."""
import hashlib
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
from hw_recordings import file_bytes, save, take
from local_smash_route import LocalSmashRoute
from session_discard import index_state, observe, pose_matches, take_paths

QUIET = {"scene": "", "open": "0", "recording.popup.open": "0", "recording.capture.role": "",
         "recording.indicator": "", "playback.indicator": "", "notice.header": "", "notice.body": "",
         "strip.aims": ""}
EFFECT = re.compile(r'hub_run cause=SaveStateLoad|state placed entry=|state costume|'
                    r'notice_draw header="[^"]+|\[PracticeRecording\] screen=(?:recording|playback)\b')
SAVE_OPTIONS = {"save_state_enable": [1, 0], "save_state_autoload": [1, 0]}


def require_quiet(values):
    changed = {k: values.get(k) for k, v in QUIET.items() if k not in values or values[k] != v}
    if changed:
        raise RuntimeError(f"Practice state during ordinary Smash: {changed}")


def effect_lines(lines):
    return [line for line in lines if EFFECT.search(line)]


def live(state):
    scene = state.get("scene", {})
    return (scene.get("class") == "local_vs" and scene.get("netplay") is False
            and scene.get("ldn") in ("none", "off") and scene.get("battle") is True
            and scene.get("init") is True and type(scene.get("frame")) is int
            and set(state.get("fighters", {})) == {0, 1})


def prove_ko(first, last, loser):
    if loser not in (0, 1) or not live(first) or not live(last):
        raise RuntimeError("A KO needs two native offline local Smash observations")
    if any(first["scene"].get(k) != last["scene"].get(k) for k in ("mode", "melee", "stage")):
        raise RuntimeError("Native match changed before its KO")
    if first.get("stage") != last.get("stage") or last["scene"]["frame"] <= first["scene"]["frame"]:
        raise RuntimeError("Native stage or frame continuity was lost")
    for i in (0, 1):
        a, b = first["fighters"][i], last["fighters"][i]
        if (a["kind"] != b["kind"] or b["frame"] <= a["frame"] or (a["stock"], a["dead"]) != (1, 0)
                or (b["stock"], b["dead"]) != ((0, 1) if i == loser else (1, 0))):
            raise RuntimeError(f"Missing one-stock transition for seat {i}: {a} -> {b}")


def armed_library(ctx, paths):
    settings = json.loads(routes._fetch_settings(ctx))["menu"]
    if any(settings.get(k) != v for k, v in SAVE_OPTIONS.items()):
        raise RuntimeError("Bound-save use and automatic loading after a KO must both remain on")
    index = index_state(ctx)
    if not index.get("bound_save"):
        raise RuntimeError("No bound save for the KO control")
    hashes = {}
    for path in paths:
        data = file_bytes(ctx, path, missing=True)
        hashes[path] = hashlib.sha256(data).hexdigest() if data is not None else None
    if not hashes.get(f"saves/{index['bound_save']}.json"):
        raise RuntimeError("Bound save bytes are missing")
    return {"index": index, "files": hashes, "options": SAVE_OPTIONS}


def post_ko_landing(ctx, finish, expected):
    observation = routes.fenced_positions(ctx, entries=(0, 1), cap=8)
    actual = []
    for i in (0, 1):
        body = observation["positions"][i]
        if (int(body["kind"]) != finish["fighters"][i]["kind"]
                or int(body["frame"]) < finish["fighters"][i]["frame"]):
            raise RuntimeError(f"Seat {i} lacks a fresh position after the KO")
        actual.append((float(body["x"]), float(body["y"])))
    if pose_matches(actual, expected):
        raise RuntimeError("The two fighters returned to the measured save landing after the KO")
    return observation


def fight(ctx, first, loser, attack):
    """Approach with the left stick and attack by the qualified local binding."""
    end = time.monotonic() + 110
    state = first
    while time.monotonic() < end:
        ctx.check_stop()
        fighters = state["fighters"]
        if any(fighters[i]["stock"] == 0 for i in (0, 1)):
            prove_ko(first, state, loser)
            return state
        if not any(fighters[i]["dead"] for i in (0, 1)):
            if loser == 0:
                # Give the CPU its opportunity to score; Results must credit the KO.
                # Results count a self-destruct separately. Let the CPU land a hit before walking off.
                if float(fighters[0]["dmg"]) > 0:
                    direction = -1 if fighters[0]["x"] < 0 else 1
                    ctx.stick(direction, 0, ms=375)
            else:
                dx = fighters[1]["x"] - fighters[0]["x"]
                if abs(dx) > 12:
                    ctx.stick(1 if dx > 0 else -1, 0, ms=160)
                else:
                    ctx.call("input.stick", {"stick":"left", "x":1 if dx >= 0 else -1, "y":0,
                                             "lease_ms":220})
                    try:
                        ctx.press(attack, 145)
                    finally:
                        ctx.call("input.stick", {"stick":"left", "x":0, "y":0, "lease_ms":100})
        previous = state["scene"]["frame"]
        state = routes.wait_native(ctx, lambda s: live(s) and s["scene"]["frame"] > previous,
                                   cap=5, fresh=("scene","fighters","pos"), every=.08)
    raise RuntimeError("The bounded pad bout ended without the required one-stock KO")


def first_guard(ctx, start, cue, observer):
    button = routes.gameplay_button(ctx, "shield")
    cue("first-bout-guard")
    current = start
    ctx.call("input.button", {"button": button, "state": "press", "duration_ms": 9000, "lease_ms": 9000})
    try:
        end = time.monotonic() + 8
        while time.monotonic() < end and current["fighters"][0]["dead"] == 0:
            frame = current["scene"]["frame"]
            current = routes.wait_native(ctx, lambda s: live(s) and s["scene"]["frame"] > frame,
                                         cap=min(4, max(.1, end-time.monotonic())),
                                         fresh=("scene", "fighters", "pos"), every=.08)
            if observer is not None:
                observer(ctx, 1, current, cue)
    finally:
        ctx.call("input.button", {"button": button, "state": "release", "duration_ms": 1, "lease_ms": 150})
    return current


def run(ctx, on_match_start=None, on_pre_start=None, on_guard_sample=None, inventory=None, load_proof=None):
    original = inventory(ctx) if callable(inventory) else inventory
    paths = take_paths(ctx, index_state(ctx), original)
    before = armed_library(ctx, paths)
    previous = observe(ctx, "tr.menu", {})
    positive = Path(ctx.runner.out) / "recording-discard-load" / "recording-discard-load.json"
    proof = json.loads(positive.read_bytes()) if load_proof is None else load_proof
    landing = proof["transition"]["restored_poses"]
    bound_name = before["index"]["bound_save"]
    bound_file = f"saves/{bound_name}.json"
    if (proof["idle_clock"][0] != previous.clock[0] or proof["before"]["bound_save"] != bound_name
            or proof["before"]["files"].get(bound_file) != before["files"][bound_file]
            or len(landing) != 2 or any(len(seat) != 2 for seat in landing)):
        raise RuntimeError("Ordinary Smash needs this boot's accepted Load on the same bound save")
    trace = None
    if not routes.on_switch(ctx):
        source = routes.instance_path(ctx, "diag_log")
        if not proof["transition"].get("line") or not source.is_file():
            raise RuntimeError("Missing the positive diagnostic Load on the candidate boot")
        trace = routes.LogCursor(source)
    notes = []
    diagnostic_start = trace.offset if trace else None
    try:
        route = None
        for bout, loser in ((1, 0), (2, 1)):
            with take(ctx, f"ordinary-smash-bout-{bout}", 595) as cue:
                if route is None:
                    route = LocalSmashRoute(ctx, cue)
                route.cue = cue
                def before_plus(css):
                    if on_pre_start:
                        on_pre_start(ctx, bout, css, cue)
                initial = route.enter(first=bout == 1, on_pre_start=before_plus)
                quiet = observe(ctx, "tr.menu", {}, previous)
                require_quiet(quiet.values)
                if on_match_start:
                    on_match_start(ctx, bout, initial, cue)
                if bout == 1:
                    first_guard(ctx, initial, cue, on_guard_sample)
                for segment in ("record-popup", "record-cpu"):
                    ctx.play(segment, among=("record-popup", "record-cpu"))
                    quiet = observe(ctx, "tr.menu", {}, quiet)
                    require_quiet(quiet.values)
                routes.play(ctx, "tr-load")
                quiet = observe(ctx, "tr.menu", {}, quiet)
                require_quiet(quiet.values)
                finish = fight(ctx, initial, loser, routes.gameplay_button(ctx, "attack"))
                position = post_ko_landing(ctx, finish, landing)
                cue("p1-lost-stock" if loser == 0 else "cpu-lost-stock", still=True)
            with take(ctx, f"ordinary-smash-results-{bout}", 415) as cue:
                route.cue = cue
                result = route.results(1 - loser)
                previous = observe(ctx, "tr.menu", {}, quiet)
                require_quiet(previous.values)
                if callable(inventory) and original != inventory(ctx):
                    raise RuntimeError("Native recording or save inventory changed during ordinary Smash")
                if before != armed_library(ctx, paths):
                    raise RuntimeError("Bindings, capture files or the bound save changed across the match")
                window = None
                if trace:
                    lines = trace.read()
                    effects = effect_lines(lines)
                    if effects or trace.rotations or trace.unqualified:
                        raise RuntimeError(f"Practice acted during ordinary Smash, or diagnostic continuity was lost: {effects}")
                    window = {"start": diagnostic_start, "end": trace.offset, "lines": len(lines),
                              "accepted_loads": 0, "practice_effects": effects}
                    diagnostic_start = trace.offset
                notes.append({"bout": bout, "start": initial, "finish": finish, "post_ko_positions": position, "results": result,
                              "quiet": previous.values, "boot": previous.clock[0], "diagnostic_window": window})
        with take(ctx, "ordinary-smash-restore", 415) as cue:
            route.cue = cue
            restored = route.restore()
    finally:
        if trace:
            trace.close()
    return save(ctx, "ordinary-smash-session-gate", {"bouts": notes, "restored": restored, "library": before,
                "diagnostics": "continuous candidate log" if trace else "not exported in the physical session",
                "film_review": "Read the unobstructed native HUD at both stock losses and check for a practice strip or notice."})
