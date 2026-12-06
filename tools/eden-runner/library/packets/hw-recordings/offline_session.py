"""Two ordinary one-stock matches with a bound practice save and automatic KO loading armed."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import release_load
from hw_recordings import file_bytes, save, take
from local_smash_route import LocalSmashRoute
from session_discard import battle_state, index_state, observe, pose_matches, take_paths, wait_battle

QUIET = {"scene": "", "open": "0", "recording.popup.open": "0", "recording.capture.role": "",
         "recording.indicator": "", "playback.indicator": "", "notice.header": "", "notice.body": "",
         "strip.aims": ""}
SAVE_OPTIONS = {"save_state_enable": [1, 0], "save_state_autoload": [1, 0]}


def require_quiet(values):
    changed = {k: values.get(k) for k, v in QUIET.items() if k not in values or values[k] != v}
    if changed:
        raise RuntimeError(f"Practice state during ordinary Smash: {changed}")


def live(state):
    scene = state.get("scene", {})
    return (scene.get("class") == "local_vs" and scene.get("netplay") is False
            and scene.get("ldn") in ("none", "off") and scene.get("battle") is True
            and scene.get("init") is True and type(scene.get("frame")) is int
            and set(state.get("fighters", {})) == {0, 1})


def same_match(first, last):
    return (live(first) and live(last) and first.get("stage") == last.get("stage")
            and all(first["scene"].get(k) == last["scene"].get(k) for k in ("mode", "melee", "stage")))


def prove_ko(first, last, loser):
    if loser not in (0, 1) or not live(first) or not live(last):
        raise RuntimeError("A KO needs two native offline local Smash observations")
    if not same_match(first, last) or last["scene"]["frame"] <= first["scene"]["frame"]:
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
    state = battle_state(ctx, cap=8)
    if not same_match(finish, state) or state["scene"]["frame"] <= finish["scene"]["frame"]:
        raise RuntimeError("Post-KO positions do not belong to the terminal offline match")
    observation = {"scene": state["scene"], "positions": state["fighters"]}
    actual = []
    for i in (0, 1):
        body = observation["positions"][i]
        if (int(body["kind"]) != finish["fighters"][i]["kind"]
                or int(body["frame"]) <= finish["fighters"][i]["frame"]):
            raise RuntimeError(f"Seat {i} lacks a fresh position after the KO")
        actual.append((float(body["x"]), float(body["y"])))
    if pose_matches(actual, expected):
        raise RuntimeError("The two fighters returned to the measured save landing after the KO")
    return observation


def fight(ctx, first, loser, attack, on_frame):
    """Approach with the left stick and attack by the qualified local binding."""
    end = time.monotonic() + 110
    state = first
    while time.monotonic() < end:
        ctx.check_stop()
        fighters = state["fighters"]
        if any(fighters[i]["stock"] == 0 for i in (0, 1)):
            prove_ko(first, state, loser)
            return state
        on_frame(state)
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
        state = wait_battle(ctx, lambda s: live(s) and s["scene"]["frame"] > previous,
                                   cap=5, every=.08)
    raise RuntimeError("The bounded pad bout ended without the required one-stock KO")


def first_guard(ctx, start, cue, observer):
    button = routes.gameplay_button(ctx, "shield")
    cue("first-bout-guard")
    current = start
    end = time.monotonic() + 8
    ctx.call("input.button", {"button": button, "state": "press", "duration_ms": 8000, "lease_ms": 8000})
    try:
        while time.monotonic() < end and all(body["stock"] == 1 for body in current["fighters"].values()):
            ctx.check_stop()
            observed = battle_state(ctx, cap=4)
            if time.monotonic() >= end:
                break
            if not same_match(start, observed):
                raise RuntimeError("Local match changed during the eight-second guard")
            if observed["scene"]["frame"] > current["scene"]["frame"]:
                current = observed
                if observer is not None:
                    observer(ctx, 1, current, cue)
        if current is start:
            raise RuntimeError("No fresh native match frame during the eight-second guard")
    finally:
        ctx.call("input.button", {"button": button, "state": "release", "duration_ms": 1, "lease_ms": 150})
    return current


def shield_sample(ctx, predicate, state, boot, actors=None):
    sample = predicate(ctx, 1, state)
    ids = sample["actor_ids"]
    if (sample.get("boot") != boot or not isinstance(ids, (list, tuple)) or len(ids) != 2
            or any(type(actor) not in (int, str) or actor == "" for actor in ids)
            or ids[0] == ids[1] or (actors is not None and tuple(ids) != tuple(actors))
            or any(type(sample.get(key)) is not bool for key in ("cpu_hit","shield_damage","native_break"))):
        raise RuntimeError("Shield observation lacks this boot's two native actors and evidence flags")
    return sample


def shield_proved(sample):
    return all(sample[key] for key in ("cpu_hit", "shield_damage", "native_break"))


def guard_trials(ctx, start, cue, observer, predicate, boot, next_film):
    if predicate is None:
        first_guard(ctx, start, cue, observer)
        return cue
    baseline = shield_sample(ctx, predicate, start, boot)
    actors = baseline["actor_ids"]
    finish = first_guard(ctx, start, cue, observer)
    outcome = shield_sample(ctx, predicate, finish, boot, actors)
    save(ctx, "ordinary-smash-guard-1", {"start":start, "finish":finish, "evidence":outcome,
                                        "baseline":baseline, "film":"ordinary-smash-bout-1"})
    if shield_proved(outcome):
        return cue

    def same_one_stock_pair(state):
        return (same_match(start, state)
                and all(state["fighters"][i]["kind"] == start["fighters"][i]["kind"]
                        and (state["fighters"][i]["stock"], state["fighters"][i]["dead"]) == (1, 0) for i in (0,1)))

    if not same_one_stock_pair(finish):
        raise RuntimeError("No second guard after a stock, fighter or match change")
    cue = next_film()
    again = battle_state(ctx)
    if (not same_one_stock_pair(again) or again["scene"]["frame"] <= finish["scene"]["frame"]
            or any(again["fighters"][i]["frame"] <= finish["fighters"][i]["frame"] for i in (0,1))):
        raise RuntimeError("Second guard needs a fresh, stable one-stock pair in the same bout")
    rechecked = shield_sample(ctx, predicate, again, boot, actors)
    finish = first_guard(ctx, again, cue, observer)
    outcome = shield_sample(ctx, predicate, finish, boot, actors)
    save(ctx, "ordinary-smash-guard-2", {"start":again, "finish":finish, "evidence":outcome,
                                        "before":rechecked, "film":"ordinary-smash-guard-2-and-ko"})
    if not shield_proved(outcome):
        raise RuntimeError("CPU contact, shield damage and native break unproved after two guard intervals")
    return cue


def run(ctx, on_match_start=None, on_pre_start=None, on_guard_sample=None, inventory=None, load_proof=None, load_counter=None,
        on_ready_timeout=None, guard_evidence=None):
    route = LocalSmashRoute(ctx, lambda *args, **kwargs: None)
    interrupted = RuntimeError("previous ordinary Smash row ended before ruleset checkout")
    if route.recover_ruleset(interrupted):
        raise RuntimeError("Previous ordinary Smash ruleset restored; the interrupted row remains failed") from interrupted
    try:
        return _run(ctx, route, on_match_start, on_pre_start, on_guard_sample, inventory, load_proof,
                    load_counter, on_ready_timeout, guard_evidence)
    except BaseException as failure:
        # Requalify the current screen and check the stop signal before any recovery pad input.
        route.cue = lambda *args, **kwargs: None
        route.recover_ruleset(failure)
        raise


def _run(ctx, route, on_match_start, on_pre_start, on_guard_sample, inventory, load_proof, load_counter,
         on_ready_timeout, guard_evidence):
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
    if load_counter is None and not routes.on_switch(ctx):
        load_counter = release_load.read
    start_count = None
    if load_counter is not None:
        control = proof["transition"]["release_load"]
        if release_load.delta(control["before"], control["after"]) == 0:
            raise RuntimeError("The release monitor has no positive Load witness")
        start_count = release_load.sample(load_counter(ctx))
        release_load.delta(control["after"], start_count)
    notes = []
    loss_takes = {}
    for bout, loser in ((1, 0), (2, 1)):
        with ExitStack() as films:
            movie = f"ordinary-smash-bout-{bout}"
            cue = films.enter_context(take(ctx, movie, 595))

            def next_film():
                nonlocal movie
                films.close()
                movie = "ordinary-smash-guard-2-and-ko"
                return films.enter_context(take(ctx, movie, 595))

            route.cue = cue
            def before_plus(css):
                if on_pre_start:
                    on_pre_start(ctx, bout, css, cue)
            initial = route.enter(first=bout == 1, on_pre_start=before_plus, on_ready_timeout=on_ready_timeout)
            quiet = previous
            samples = []

            def sample_quiet(state):
                nonlocal quiet
                quiet = observe(ctx, "tr.menu", {}, quiet)
                require_quiet(quiet.values)
                samples.append({"match_frame":state["scene"]["frame"], "clock":quiet.clock,
                                "fields":{name:quiet.values[name] for name in QUIET}})

            def guard_sample(ctx, bout, state, cue):
                sample_quiet(state)
                if on_guard_sample:
                    on_guard_sample(ctx, bout, state, cue)

            sample_quiet(initial)
            if on_match_start:
                on_match_start(ctx, bout, initial, cue)
            if bout == 1:
                cue = guard_trials(ctx, initial, cue, guard_sample, guard_evidence, quiet.clock[0], next_film)
                route.cue = cue
            for segment in ("record-popup", "record-cpu"):
                ctx.play(segment, among=("record-popup", "record-cpu"))
                quiet = observe(ctx, "tr.menu", {}, quiet)
                require_quiet(quiet.values)
            routes.play(ctx, "tr-load")
            quiet = observe(ctx, "tr.menu", {}, quiet)
            require_quiet(quiet.values)
            finish = fight(ctx, initial, loser, routes.gameplay_button(ctx, "attack"), sample_quiet)
            loss = "p1-lost-stock" if loser == 0 else "cpu-lost-stock"
            cue(loss)
            loss_takes[loss] = movie
            position = post_ko_landing(ctx, finish, landing)
            sample_quiet(finish)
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
            if load_counter is not None:
                end_count = release_load.sample(load_counter(ctx))
                if release_load.delta(start_count, end_count):
                    raise RuntimeError("The release Load point fired during ordinary Smash")
                window = {"before": start_count, "after": end_count}
                start_count = end_count
            notes.append({"bout": bout, "start": initial, "finish": finish, "post_ko_positions": position, "results": result,
                          "quiet": previous.values, "match_samples": samples, "boot": previous.clock[0], "release_load_window": window})
    with take(ctx, "ordinary-smash-restore", 415) as cue:
        route.cue = cue
        restored = route.restore()
    return save(ctx, "ordinary-smash-session-gate", {"bouts": notes, "restored": restored, "library": before,
                "visual_film_takes": loss_takes,
                "release_trace": "same counter as the positive Load" if start_count else "not exported on the physical console",
                "film_review": "Read the unobstructed native HUD at both stock losses and check for a practice strip or notice."})
