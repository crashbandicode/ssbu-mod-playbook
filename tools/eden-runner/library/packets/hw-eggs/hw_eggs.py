"""Eggs-ercise parity procedures. All gameplay state is established with the pad."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import editor_hooks
import routes
import smoke_common as common
import smoke_trace
from eggs_contact import cpu, disc, prepare_jolt, settle
from eggs_menu import (GAME, HITBOXES, PRECISION, PROJECTILES, area, choose_trace, clear,
                       focus, menu, options, remember_selections, remove_second,
                       require, require_owned_round, require_owned_selections, rules, scalar, see, select,
                       settings, setup, start, stop)


def admit(ctx):
    ui = editor_hooks.state(ctx, "ssbu.ui", {"screen": "training"})
    see(ctx, game="none", phase="idle")
    pos = routes.fenced_positions(ctx)
    require([pos["positions"][i]["kind"] for i in (0, 1)] == ["8", "2"], "Pikachu and Link required")
    base = settings(ctx)
    m = base["file"]["menu"]
    require(m["input_record"] == [int(i in (7,9)) for i in range(16)], "Admit physical ZR+Down Record")
    require(not m.get(PRECISION, {}).get("selections"), "A pre-existing saved choice needs a separate fixture")
    return common.save(ctx, "baseline", {"boot": ui["boot"], "settings": base, "positions": pos})


def trace(ctx):
    data = {}
    with common.take(ctx, "eggs-jab-trace", data, cap=230) as cue:
        setup(ctx)
        cue("record native grounded Jab and choose its first two parts")
        trace = choose_trace(ctx, count=2)
        data["trace"] = trace
        remove_second(ctx, trace["selections"])
        data["chosen"] = options(ctx)
        cue("review saved first part after removing the second")
        select(ctx, *HITBOXES, "btt_review_trace")
        ctx.press("r", 75)
        time.sleep(.6)
        data["saved_list_capture"] = str(ctx.shot("saved-first-jab"))
        smoke_trace.close_review(ctx)
    return common.save(ctx, "kept", data["chosen"])


def selected(ctx):
    data = {"rule": rules(ctx)}
    require(data["rule"] == common.read_prior(ctx, "eggs-trace", "kept"), "Expected exact retained inner Jab")
    require_owned_selections(ctx, data["rule"]["selections"])
    with common.take(ctx, "eggs-same-disc", data, cap=420) as cue:
        disc(ctx, data, cue)
        stop(ctx)
    return common.save(ctx, "score", data["attacks"][-1]["after"])


def any_hit(ctx):
    data = {}
    keys = common.read_prior(ctx, "eggs-trace", "kept")["selections"]
    require_owned_selections(ctx, keys)
    with common.take(ctx, "eggs-any-special", data, cap=420) as cue:
        data["rule"] = options(ctx, "Any hit")
        require(data["rule"]["selections"] == keys, "Any hit changed the stored Jab key")
        disc(ctx, data, cue, weapon=True)
        stop(ctx)
    return common.save(ctx, "score", data["attacks"][-1]["after"])


def play_random_disc(ctx, data, cue):
    data["trace"] = choose_trace(ctx, count=2)
    data["rule"] = options(ctx, "Random per target")
    disc(ctx, data, cue)


def random(ctx, leave_live=False):
    data = {}
    with common.take(ctx, "eggs-two-random", data, cap=480) as cue:
        play_random_disc(ctx, data, cue)
        if not leave_live:
            stop(ctx)
    return common.save(ctx, "assignable", [e["number"] for e in data["rule"]["selections"]])


def live_disc_reset(ctx, cue):
    live = {"game": "eggs", "phase": "live", "step": "disc_target"}
    before = see(ctx, **live, score=1)
    positions_before = routes.fenced_positions(ctx)
    cue("live disc with one point before physical L+R+A")
    require_owned_round(ctx, before)
    routes.play(ctx, "reset-lra")
    after = see(ctx, **live, score=0)
    positions_after = routes.fenced_positions(ctx)
    require(positions_after["frame"] > positions_before["frame"], "Reset observations did not advance")
    settled_positions = settle(ctx)
    settled = see(ctx, **live, score=0)
    cue("settled disc at zero after L+R+A; read its assigned number")
    return {"before": before, "after": after, "positions_before": positions_before,
            "positions_after": positions_after, "settled_positions": settled_positions,
            "settled": settled, "new_disc": str(ctx.shot("reset-fresh-disc"))}


def reset(ctx):
    entry = settings(ctx)
    require(entry["file"]["menu"]["lra_reset"] == [1, 0], "The physical reset fixture enables L+R+A Reset")
    current = see(ctx)
    data = {"entry_sha256": entry["sha256"]}
    data["fullscreen"] = common.film.fullscreen(ctx)
    with common.film.take(ctx, "live-disc-reset", cap=common.film.NATIVE_MP4_MAX_SECONDS, stop_after_body=True, sample_game=True) as cue:
        if current["game"] == "none" and current["phase"] == "idle":
            setup(ctx)
            play_random_disc(ctx, data, cue)
        rule = rules(ctx)
        require(rule.get("options", {}).get("random") and
                [(s["number"], s["key"]["kind"], s["key"]["slot"], s["key"]["part"])
                 for s in rule.get("selections", [])] == [(0, 8, 0, 0), (1, 8, 1, 0)],
                "Expected the two numbered Pikachu jab parts under Random per target")
        require_owned_selections(ctx, rule["selections"])
        before = settings(ctx)
        data["reset"] = live_disc_reset(ctx, cue)
        after = settings(ctx)
        require(after["sha256"] == before["sha256"], "Reset changed saved Eggs settings")
        data["before_reset_sha256"], data["after_reset_sha256"] = before["sha256"], after["sha256"]
        stop(ctx)
        data["stopped"] = see(ctx, game="none", phase="idle")
        data["stopped_sha256"] = settings(ctx)["sha256"]
    return common.save(ctx, "reset", data)


def cpu_jab(ctx):
    data = {}
    with common.take(ctx, "eggs-cpu-jab", data, cap=420) as cue:
        setup(ctx, target="CPU")
        data["trace"] = choose_trace(ctx)
        data["rule"] = options(ctx)
        cpu(ctx, data, cue)
        stop(ctx)
    return common.save(ctx, "score", data["cpu_attacks"][-1]["after"])


def projectile(ctx):
    data = {}
    with common.take(ctx, "eggs-jolt-pair", data, cap=520) as cue:
        setup(ctx, target="CPU")
        data["recording_pose"] = prepare_jolt(ctx)
        data["trace"] = choose_trace(ctx, weapon=True)
        for enabled in (False, True):
            name = "On" if enabled else "Off"
            rule = options(ctx, projectiles=name)
            require(rule["selections"] == data["trace"]["selections"], "The two halves must keep the identical Jolt")
            half = data[name] = {"settings": settings(ctx)["sha256"], "rule": rule}
            cpu(ctx, half, cue, weapon=True, enabled=enabled)
            stop(ctx)
    return common.save(ctx, "jolt", data["trace"])


def terminal(ctx):
    deadline = time.monotonic()+100
    while time.monotonic() < deadline:
        current = see(ctx, game="eggs")
        if current["phase"] == "result":
            require(current.get("remaining.frames") == "0" and current.get("last.outcome") == "time",
                    "Timed Eggs ended without the timer result")
            require("Time!" in menu(ctx)["notice.body"], "Missing Time! notice")
            return current
        require(current["phase"] == "live", f"Timer left live play: {current}")
        time.sleep(max(.15, min(4.0, int(current["remaining.frames"])/60-.25)))
    raise RuntimeError("Timed round did not reach Time!")


def timed(ctx):
    data = {}
    key = common.read_prior(ctx, "eggs-projectile", "jolt")["selections"]
    require_owned_selections(ctx, key)
    with common.take(ctx, "eggs-three-timers", data, cap=510) as cue:
        setup(ctx, target="CPU", clock="1 minute")
        for n, enabled in enumerate((True, False, True)):
            rule = options(ctx, projectiles="On" if enabled else "Off")
            require(rule["selections"] == key, "Timed filter changed its Jolt")
            if n == 0:
                cpu(ctx, data, cue, weapon=True, firing_gaps=(9.65, 8.2, 7, 6, 5, 4))
            else:
                start(ctx, "cpu_target")
            state = terminal(ctx)
            data[str(n)] = state
            data[f"round_{n}_capture"] = str(ctx.shot(f"timed-{n}-result"))
            cue(f"Time! score {state['score']}, best {state['best']}")
            stop(ctx)
        a, b, again = (data[str(n)] for n in range(3))
        require(int(a["best"]) >= int(a["score"]) >= 1 and b["score"] == b["best"] == "0"
                and again["score"] == "0" and again["best"] == a["best"],
                f"Three timed filter groups differ: {a}, {b}, {again}")
    return common.save(ctx, "best-pair", {"first": a, "off": b, "again": again})


def cold_set(ctx):
    data = {}
    with common.take(ctx, "eggs-save-defaults", data, cap=260) as cue:
        setup(ctx)
        data["trace"] = choose_trace(ctx)
        options(ctx, "Random per target", "Off")
        prior = settings(ctx)["file"]["menu"]
        fields = {key: prior[key] for key in (PRECISION, PROJECTILES)}
        routes.tr_open(ctx, page="fighters_stages")
        menu(ctx, open=1, depth=0)
        ctx.press("x", 88)
        routes.tr_close(ctx)
        saved = settings(ctx)
        require(all(saved["file"]["defaults_menu"].get(k)==v for k,v in fields.items()), "X defaults differ")
        options(ctx, feedback=False)
        clear(ctx)
        changed = settings(ctx)["file"]
        require(all(changed["menu"].get(k)!=v and changed["defaults_menu"].get(k)==v for k,v in fields.items()),
                "Y needs two changed fields and two preserved defaults")
        focus(ctx, *HITBOXES)
        ctx.press("y", 88)
        routes.tr_close(ctx)
        restored = settings(ctx)
        require(all(restored["file"][section].get(k)==v for k,v in fields.items()
                    for section in ("menu", "defaults_menu")), "Y did not restore both owned fields")
        remember_selections(ctx, fields[PRECISION]["selections"])
        select(ctx, *HITBOXES, "btt_review_trace")
        cue("review the restored jab")
        ctx.press("r", 75)
        time.sleep(.6)
        data["restored_list_capture"] = str(ctx.shot("restored-jab"))
        smoke_trace.close_review(ctx)
        result = settings(ctx)
        require(restored == result, "Reading Review changed settings")
        data["prior_boot"] = editor_hooks.state(ctx, "ssbu.ui")["boot"]
        data["preclose_sha"], data["fields"] = result["sha256"], fields
    return common.save(ctx, "departure", {k:data[k] for k in ("preclose_sha","prior_boot","fields")})


def cold_admission(ctx):
    prior = common.read_prior(ctx, "eggs-cold-set", "departure")

    def check(screen):
        now = editor_hooks.state(ctx, "ssbu.ui", {"screen": screen})
        actual = settings(ctx)["sha256"]
        require(now["boot"] != prior["prior_boot"], "Cold admission requires a distinct native boot")
        require(actual == prior["preclose_sha"], f"{screen}: cold settings differ before the read")
        return {"boot": now["boot"], "screen": now["values"].get("screen"), "sha256": actual}

    def at_main(_):
        common.save(ctx, "cold-main", check("main_menu"))
        routes.record_parity_main(ctx)

    arrival = routes.parity_training(ctx, after_main=at_main)
    entered = check("training")
    common.save(ctx, "cold-training", entered)
    return arrival


def cold_read(ctx):
    prior = common.read_prior(ctx, "eggs-cold-set", "departure")
    ui = editor_hooks.state(ctx, "ssbu.ui", {"screen": "training"})
    require(ui["boot"] != prior["prior_boot"], "Cold read requires an independently admitted fresh boot")
    received = settings(ctx)
    require(received["sha256"] == prior["preclose_sha"] and all(received["file"][s].get(k)==v
            for k,v in prior["fields"].items() for s in ("menu","defaults_menu")), "Cold bytes or fields differ")
    data = {"boot": ui["boot"], "prior": prior, "actual": received["sha256"]}
    with common.take(ctx, "eggs-cold-no-review", data, cap=420) as cue:
        focus(ctx, *HITBOXES, "btt_record_trace")
        expected = ("btt_record_trace","btt_requirement","btt_projectiles","btt_wrong_flash","btt_accuracy")
        data["rows"] = []
        for row in expected:
            data["rows"].append(menu(ctx, action=row))
            ctx.press("down", 88)
        menu(ctx, action=expected[0])
        routes.tr_close(ctx)
        disc(ctx, data, cue)
        stop(ctx)
    return common.save(ctx, "cold-score", data["attacks"][-1]["after"])
