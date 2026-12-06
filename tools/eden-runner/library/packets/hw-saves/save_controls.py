"""Numbered-save and real-time speed controls flown on the December 4 Switch."""
from contextlib import contextmanager
import json
import re
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cloud
import native
import routes
from predicates import require
from save_support import claim, near_pose, observed_file, reserve

MIRROR = ("None", "Alternate", "Random")
DAMAGE = ("Default", "Save State", "Random Value")
LOAD_EVENT = re.compile(r"^\[TrainingRooms\] save_state loaded .*?\bframe=(\d+)\b")


@contextmanager
def disposable(ctx, proof):
    records = cloud.saves(ctx)
    old = cloud.index(ctx).get("bound_save")
    name = cloud.next_save(records)
    path = "saves/" + name + ".json"
    reserve(ctx, path)
    attempted_input = False
    try:
        if old is not None:
            attempted_input = True
            cloud.binding(ctx, records, old, False)
        require(cloud.index(ctx).get("bound_save") is None, "a numbered Save is still bound")
        ctx.check_stop()
        attempted_input = True
        cloud.chord(ctx, "down")
        end = time.monotonic() + 8
        while (bound := cloud.index(ctx).get("bound_save")) is None and time.monotonic() < end:
            ctx.check_stop()
            time.sleep(.08)
        require(bound == name, "native Save did not bind the reserved name")
        raw = observed_file(ctx, path)
        proof["numbered_save"] = {"path":path, "sha256":claim(ctx, path, raw), "before_binding":old}
        records[name] = json.loads(raw)
        yield name, records
        require(observed_file(ctx, path) == raw, "disposable Save bytes changed after Load")
    finally:
        if attempted_input:
            bound = cloud.index(ctx).get("bound_save")
            require(bound in (None, old, name), "another Save owns the binding during checkout")
            if bound == name and name in records:
                cloud.binding(ctx, records, name, False)
            if old is not None and bound != old:
                cloud.binding(ctx, records, old, True)
            require(cloud.index(ctx).get("bound_save") == old, "original binding did not return")


def expected_pair(saved, flip):
    result = []
    for role in ("player", "cpu"):
        body = dict(saved[role])
        if flip:
            body.update(x=-body["x"], lr=-body["lr"])
        result.append(body)
    return result


def load_pair(ctx, expected):
    end = time.monotonic() + 8
    cursor = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), hold=False)
    try:
        ctx.check_stop()
        cloud.chord(ctx, "up")
        loaded = int(cursor.wait(LOAD_EVENT, max(0, end - time.monotonic()), ctx)[1])
    finally:
        cursor.close()
    last_error = None
    while time.monotonic() < end:
        ctx.check_stop()
        actual = native.roles(ctx)
        if time.monotonic() >= end:
            break
        if any(actor["frame"] <= loaded for actor in actual):
            continue
        try:
            diff = [near_pose(a, b) for a, b in zip(actual, expected)]
        except RuntimeError as error:
            last_error = error
        else:
            return {"bodies": actual, "residual": diff, "loaded_frame": loaded}
    raise RuntimeError(f"no matching native positions after Load at frame {loaded}") from last_error


def mirroring(ctx):
    with native.taking(ctx, "numbered-save-mirror", 240) as (proof, cue), native.restoring(ctx, proof) as set_value:
        set_value("save_state_enable", (0,), "toggle", "saves")
        set_value("save_state_mirroring", (0,), "list", "saves", MIRROR)
        native.reset(ctx, lambda: native.roles(ctx))
        ctx.stick(.85, 0, 540)
        with disposable(ctx, proof) as (name, records):
            saved = records[name]
            require(any(saved[r]["x"] != 0 for r in ("player","cpu")), "mirrored positions coincide")
            for label, flip in (("normal",False),("alternate-first",True),("alternate-second",False)):
                if label == "alternate-first":
                    set_value("save_state_mirroring", (1,), "list", "saves", MIRROR)
                before = native.roles(ctx)
                ctx.stick(-.82 if before[0]["x"] > 0 else .82,0,540)
                away = native.roles(ctx)
                require(away[0]["x"] != before[0]["x"], "control motion did not move P1")
                proof["samples"][label] = load_pair(ctx, expected_pair(saved, flip))
                cue(label)
        native.reset(ctx, lambda: native.roles(ctx))
    return proof


def units(values):
    if len(values) not in (2,4) or len(values) == 4 and any(v not in (0,1) for v in values[2:]):
        raise ValueError("unexpected native half-percent range")
    return [v*2 + (values[i+2] if len(values)==4 else 0) for i,v in enumerate(values[:2])]


def set_range(ctx, desired):
    key = "save_damage_limits_cpu"
    old = units(native.settings(ctx)[key])
    if old == desired:
        return
    # Expand the appropriate endpoint first so moving the other cannot cross it.
    order = (1,0) if desired[0] > old[1] else (0,1)
    for side in order:
        now = units(native.settings(ctx)[key])
        if now[side] == desired[side]:
            continue
        routes.tr_goto(ctx, page="saves", path=[key])
        menu = native.tap_menu(ctx, native.menu(ctx), "tap-a1")
        if side:
            menu = native.tap_menu(ctx, menu, "main-menu-down")
        menu = native.tap_menu(ctx, menu, "tap-a1")
        delta = desired[side] - now[side]
        for _ in range(abs(delta)):
            menu = cloud.press(ctx, menu, "up" if delta > 0 else "down")
        slider = {"page": "saves", "depth": "1", "row_id": key}
        require(all(menu.values.get(k) == v for k, v in slider.items()), "CPU damage range editor lost focus")
        # Back deselects the numeric handle at the same depth. The normal close then pops the slider.
        menu = native.tap_menu(ctx, menu, "tap-b1")
        require(all(menu.values.get(k) == v for k, v in slider.items()), "CPU damage range did not return to slider hover")
        routes.tr_close(ctx)
        require(units(native.settings(ctx)[key])[side] == desired[side], "damage bound did not reach native value")


def jab(ctx):
    read = lambda: native.roles(ctx)
    start = native.approach(ctx, read, distance=7)
    native.tap_action(ctx, "attack", 88)
    samples = [start]
    native.observe(ctx, samples, read, 2)
    require(samples[-1][1]["dmg"] > start[1]["dmg"], "jab did not damage the CPU")
    return samples


def damage(ctx):
    with native.taking(ctx, "numbered-save-cpu-damage", 420) as (proof, cue), native.restoring(ctx, proof) as set_value:
        set_value("save_state_enable", (0,), "toggle", "saves")
        set_value("save_state_mirroring", (0,), "list", "saves", MIRROR)
        native.reset(ctx, lambda: native.roles(ctx))
        proof["native_jab"] = jab(ctx)
        with disposable(ctx, proof) as (name, records):
            saved = records[name]
            proof["additional_jab"] = jab(ctx)
            require(native.roles(ctx)[1]["dmg"] > saved["cpu"]["percent"], "second hit did not distinguish the save")
            proof["load_frames"] = []
            def load_percent():
                sample = load_pair(ctx, expected_pair(saved, False))
                proof["load_frames"].append(sample["loaded_frame"])
                return sample["bodies"][1]["dmg"]
            for i, label in enumerate(DAMAGE[:2]):
                set_value("save_damage_cpu", (i,), "list", "saves", DAMAGE)
                expected = 0 if i == 0 else saved["cpu"]["percent"]
                actual = load_percent()
                require(actual == expected, f"{label}: native damage {actual} differs from saved {expected}")
                proof["samples"][label] = actual
                cue(label)
            set_value("save_damage_cpu",(2,),"list","saves",DAMAGE)
            original = units(native.settings(ctx)["save_damage_limits_cpu"])
            try:
                set_range(ctx, [160,160])
                fixed = [load_percent() for _ in range(2)]
                require(fixed == [80,80], "fixed random damage did not give 80 twice")
                set_range(ctx, [160,172])
                spread = [load_percent() for _ in range(4)]
                require(all(80 <= n <= 86 for n in spread) and len(set(spread)) > 1,
                        "random damage did not show distinct in-range values")
                proof["samples"].update(fixed=fixed, random=spread)
                cue("Random Value")
            finally:
                set_range(ctx, original)
        native.reset(ctx, lambda: native.roles(ctx))
    return proof


def speed_chord(ctx, direction):
    for button in ("r","up"):
        ctx.call("input.button", {"button":button,"state":"press","lease_ms":3000})
    try:
        time.sleep(.24)
        for _ in range(3):
            native.tap(ctx,direction,100)
            time.sleep(.35)
    finally:
        for button in ("up","r"):
            ctx.call("input.button", {"button":button,"state":"release","lease_ms":100})


def rate(ctx):
    def sample():
        # This counts simulated CPU logic only in running Training. A One Frame step has its own callback fence.
        state = native.state(ctx, "tr.practice", {"game":"none","phase":"idle"})
        pos = routes.fenced_positions(ctx)
        return {"counter":int(state["cpu.1.ai_thinks"]), "pair":pos,
                "wall":int(pos["positions"][1]["wall"])}
    start = sample()
    native.tap_action(ctx, "attack", 88)
    time.sleep(2)
    end = sample()
    require(end["counter"] > start["counter"] and end["wall"] > start["wall"], "no measured native progression")
    return {"start":start, "end":end, "logic_per_s":1000*(end["counter"]-start["counter"])/(end["wall"]-start["wall"])}


def game_speed(ctx):
    with native.taking(ctx, "quarter-speed-and-normal", 100) as (proof, cue):
        native.roles(ctx)
        original = native.settings(ctx)["game_speed"]
        require(original == [int(i in (5,8)) for i in range(16)], "the physical speed chord is not R+Up")
        speed_chord(ctx, "left")
        try:
            cue("Quarter speed and stopwatch")
            quarter = proof["samples"]["quarter"] = rate(ctx)
        finally:
            speed_chord(ctx, "right")
        cue("Normal speed and stopwatch removed")
        normal = proof["samples"]["normal"] = rate(ctx)
        require(quarter["logic_per_s"] < normal["logic_per_s"], "native CPU cadence did not slow")
    return proof


def ko_effect(pairs, saved, bound, loads=()):
    bodies = [pair[0] for pair in pairs]
    lowest = min(range(len(bodies)), key=lambda i: bodies[i]["y"])
    low = bodies[lowest]
    settled = bodies[-1]
    require(low["y"] < 0 and settled["situation"] == 0 and settled["status"] == 0,
            "P1 did not fall below the stage and settle")
    if bound:
        require(len(loads) == 1 and loads[0] <= settled["frame"],
                "the fall did not trigger one native load before P1 settled")
        falling = [body for body in bodies if body["y"] < 0 and body["situation"] == 2
                   and body["status"] not in (181, 182) and body["frame"] < loads[0]]
        require(falling, "no airborne fall was seen before the native load")
        return {"lowest":low, "fall": min(falling, key=lambda body: body["y"]),
                "loaded_frame":loads[0], "settled":settled,
                "residuals":[near_pose(a,b) for a,b in zip(pairs[-1],expected_pair(saved,False))]}
    require(not loads, "a native load occurred without a bound Save")
    respawn = next((i for i, a in enumerate(bodies) if i >= lowest and a["status"] in (181,182)), None)
    require(respawn is not None and respawn < len(bodies)-1, "stock KO and respawn were not observed")
    after = bodies[respawn+1:]
    require(all(a["x"] != saved["player"]["x"] for a in after) and after[-1]["x"] == 0,
            "unbound P1 did not take the stock Battlefield respawn route")
    return {"lowest":bodies[lowest],"respawn":bodies[respawn],"settled":after[-1]}


def walk_off(ctx):
    read = lambda: native.roles(ctx)
    pairs = [native.reset(ctx, read)]
    for ms in (1550,1350):
        ctx.call("input.stick", {"stick":"left","x":-1,"y":0,"lease_ms":ms})
        try:
            native.observe(ctx, pairs, read, ms/1000)
        finally:
            ctx.call("input.stick", {"stick":"left","x":0,"y":0,"lease_ms":100})
        native.observe(ctx, pairs, read, .15)
    native.observe(ctx, pairs, read, 6)
    return pairs


def auto_load(ctx):
    with native.taking(ctx,"ko-with-and-without-bound-save",240) as (proof,cue), native.restoring(ctx,proof) as set_value:
        set_value("save_state_enable",(0,),"toggle","saves")
        set_value("save_state_autoload",(0,),"toggle","saves")
        set_value("save_state_mirroring",(0,),"list","saves",MIRROR)
        native.reset(ctx,lambda:native.roles(ctx))
        # The stock Battlefield spawn is already distinct from the center KO respawn.
        with disposable(ctx,proof) as (name,records):
            require(records[name]["player"]["x"] != 0, "the saved point coincides with the stock respawn")
            for bound in (True,False):
                if not bound:
                    cloud.binding(ctx,records,name,False)
                cue("Bound KO" if bound else "Unbound KO")
                cursor = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), hold=False)
                try:
                    samples = walk_off(ctx)
                    loads = [int(m[1]) for line in cursor.read() if (m := LOAD_EVENT.match(line))]
                finally:
                    cursor.close()
                proof["samples"]["bound" if bound else "unbound"] = {
                    "trace":samples,"effect":ko_effect(samples,records[name],bound,loads)}
        native.reset(ctx,lambda:native.roles(ctx))
    return proof
