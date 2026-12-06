"""One forward aerial on a moving red, followed by a grounded Jolt on a moving purple."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import moving_hitbox_choice as moving

choice = moving.choice
common = moving.common
editor = moving.editor
routes = moving.routes
terrain = moving.terrain


def tenths(point):
    return [round(v * 10) for v in point]


def fair_anchor(ctx, origin):
    # The retained Pikachu Fair route reached +17.1 X and +29.8 Y at card precision.
    # Approach by the donor's one-poll tilt and D-pad steps; compare the saved grid.
    wanted = (origin["x"] + 17.1, origin["y"] + 29.79)
    editor.steer(ctx, wanted)
    for _ in range(18):
        here = editor.cursor(ctx)
        if tenths(here) == tenths(wanted):
            return here
        delta = [goal - actual for goal, actual in zip(wanted, here, strict=True)]
        axis = max(range(2), key=lambda i: abs(delta[i]))
        if abs(delta[axis]) < .602:
            routes.play(ctx, editor.STEP_NAMES[axis, delta[axis] < 0], among=editor.STEPS)
        else:
            tilt = [0, 0]
            tilt[axis] = max(-1, min(1, delta[axis] / 2))
            ctx.stick(*tilt, 17)
    raise RuntimeError(f"Fair anchor did not reach its saved coordinate: {here} -> {wanted}")


def verify_layout(layout, anchors):
    if (layout.get("stage") != 0 or layout.get("schema_version") != 4
            or layout.get("purple") != [1] or list(map(tenths, layout.get("targets", ()))) != list(map(tenths, anchors))
            or layout.get("precision") != {"selections": [moving.JAB],
                                            "options": {"random": False, "counters": True, "flash": True}}):
        raise RuntimeError(f"Expected the authored red and purple with retained Jab: {layout}")
    paths = layout.get("paths", [])
    if len(paths) != 2:
        raise RuntimeError(f"Both targets require a native stroke: {paths}")
    for slot, speed in enumerate((2048, 1024)):
        path = next((entry for entry in paths if entry.get("slot") == slot), {})
        x, y = tenths(anchors[slot])
        via = path.get("via", [])
        if (path.get("speed") != speed or path.get("back_and_forth") is not True
                or len(via) != 1 or via[0][1] != y or via[0][0] <= x):
            raise RuntimeError(f"T{slot+1} requires the authored rightward reversing path: {path}")


def forward_aerial(ctx, jump, attack):
    # Two held polls, four released polls, then Attack with forward stick.
    # The film checks that this was an aerial and that this single input rehit.
    def tap(button):
        ctx.call("input.button", {"button": button, "state": "tap", "duration_ms": 33, "lease_ms": 533})
    tap(jump)
    time.sleep(6 / 60)
    try:
        common.hold_stick(ctx, "left", .69, 533)
        tap(attack)
        time.sleep(2 / 60)
    finally:
        common.hold_stick(ctx, "left", 0, 100)


def run(ctx):
    data = {}
    original = moving.prepared(ctx)["saved"]
    with choice.take(ctx, "moving-fair-purple", data, cap=275) as cue:
        common.stop(ctx)
        terrain.load_saved_course(ctx, original, data, cue)
        choice.clear_course(ctx, original["layout"]["targets"])
        common.stop(ctx)
        data["origin"] = terrain.ensure_floor(ctx)["grounded"]
        body = data["origin"]
        if body["kind"] != routes.fighter_entry("Pikachu")["kind"] or body["lr"] != 1:
            raise RuntimeError(f"Expected the right-facing grounded Pikachu from moving-prepare: {body}")
        data["controls"] = {action: routes.gameplay_button(ctx, action) for action in ("jump", "attack")}
        common.place_editor(ctx)
        editor.placement(ctx, 0)
        red = fair_anchor(ctx, body)
        ctx.press("a", 88)
        editor.placement(ctx, 1)
        ctx.play("fair-tight-right")
        editor.steer(ctx, red)
        ctx.press("zr", 66)
        routes.play(ctx, "main-menu-right")
        routes.play(ctx, "tap-b1")
        editor.placement(ctx, 1)
        # target.count counts reds only. The native Save identifies T2's colour.
        ctx.press("x", 88)
        purple = editor.place(ctx, (body["x"] + 10, body["y"] + 7), 1)["cursor"]["xy"]
        with editor.hold_r(ctx):
            ctx.stick(.35, 0, 34)
        ctx.press("x", 88)
        data["course"] = editor.save_native(ctx, "fair-and-purple")
        verify_layout(data["course"]["layout"], [red, purple])
        data["ready"] = common.fresh_ready(ctx, 1)
        cue("One mapped Jump and forward Attack at the reversing red")
        forward_aerial(ctx, **data["controls"])
        data["after_aerial"] = common.observe(ctx, game="btt", phase="live", score=0,
                                              fields=("attempt.frames",), **{"target.count": 1})
        landed = routes.wait_native(ctx, lambda state: (
            state.get("stage") == 0 and state.get("fighters", {}).get(0, {}).get("status") == 0
            and state["fighters"][0]["situation"] == 0 and abs(state["fighters"][0]["y"]) < 1),
            cap=9, fresh=("scene", "fighters"))
        data["landing"] = landed["fighters"][0]
        if int(data["after_aerial"]["attempt.frames"]) <= 0 or data["landing"]["lr"] != 1:
            raise RuntimeError(f"Expected a running attempt and right-facing landing: {data['after_aerial']}, {data['landing']}")
        cue("Grounded neutral Special hits the moving purple without Retry")
        ctx.press("b", 90)
        data["reset"] = common.ready_zero(ctx, 1)
        data["purple_reset_picture"] = str(ctx.shot("purple-start-over"))
        common.stop(ctx)
        terrain.load_saved_course(ctx, original, data.setdefault("restore", {}), cue)
        common.stop(ctx)
        data["idle"] = common.observe(ctx, game="none", phase="idle")
    return data
