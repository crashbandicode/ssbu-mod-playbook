"""Same-guest historical placement calibration and passive cache sample."""
import sys
import time
from pathlib import Path

import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
import item_ram
import smoke_c_battlefield as terrain
import smoke_common as common


RELEASE = "5bcdf660259de221dea55382eb607001be82cf98b0f9bd30512b29695969b868"
CACHE = (("lock", 0x5828b8, 4, False), ("segment_count", 0x582cc0, 8, False),
         ("body_stage", 0x582cc8, 4, True), ("tag", 0x582cf6, 1, False),
         ("cached_epoch", 0x582cf8, 4, False), ("live_epoch", 0x57aebc, 4, False))


def cache(ctx):
    """Keep raw paired reads, explicitly independent of an A transaction."""
    target = ctx.runner.plan["target"]["plugin"]
    if target["nro_sha256"] != RELEASE:
        raise RuntimeError("Historical cache offsets require the exact 14330 Ally link")
    build_id = "a97f129eee8b8a90dcfdc32891a37a07ba1131586483d20e04fc3c3e4411dbd5"
    matches = [m for m in ctx.call("modules.list")["modules"] if m["build_id"] == build_id]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one exact historical live module: {matches}")
    base = int(matches[0]["base"], 16)
    data = {"module": matches[0], "scope": "stable placement idle, separate from physical A", "samples": []}
    for _ in range(2):
        p1 = editor.player(ctx)
        before = time.time_ns()
        replies = item_ram.reads(ctx, [f"peek {base+offset:#x} {size}" for _, offset, size, _ in CACHE])
        vals = {name: {**replies[base+offset], "offset": offset,
                        "value": int.from_bytes(item_ram.raw(replies[base+offset]), "little", signed=signed)}
                for name, offset, _, signed in CACHE}
        data["samples"].append({"p1": p1, "requested_ns": before,
                                "collected_ns": time.time_ns(), "words": vals})
    snapshots = [{name: v["value"] for name, v in record["words"].items()} for record in data["samples"]]
    data["stable_free_snapshots"] = snapshots[0] == snapshots[1] and snapshots[0]["lock"] == 0
    return common.save(ctx, "historical-outline-cache", data)


def aim_exact(ctx, nominal):
    coarse = editor.steer(ctx, nominal)
    tuning = []
    for strength in (.44, .54, .66, .44, .54, .66, .44, .54):
        xy = editor.cursor(ctx)
        residual = terrain.PLATFORM_Y - terrain.f32(xy[1])
        if not residual:
            break
        direction = 1 if residual < 0 else -1
        first_power = strength * direction
        ctx.stick(0, first_power, 18)
        midpoint = editor.cursor(ctx)
        first_change = terrain.f32(midpoint[1]) - terrain.f32(xy[1])
        if first_change == 0:
            tuning.append({"before": xy, "power": first_power, "after": midpoint,
                           "first_change": first_change})
            continue
        gain = abs(first_change / first_power)
        trim = (terrain.PLATFORM_Y - terrain.f32(midpoint[1])) / gain
        second_power = max(-.98, min(.98, trim))
        if abs(second_power) < .31:
            second_power = .31 if second_power >= 0 else -.31
        ctx.stick(0, second_power, 18)
        after = editor.cursor(ctx)
        tuning.append({"before": xy, "powers": [first_power, second_power],
                       "midpoint": midpoint, "after": after, "first_change": first_change,
                       "second_change": terrain.f32(after[1]) - terrain.f32(midpoint[1]),
                       "remaining": terrain.PLATFORM_Y - terrain.f32(after[1])})
    return {"coarse": coarse, "opposing_pulses": tuning, "xy": editor.cursor(ctx)}


def witness(ctx):
    data = {}
    common.stop(ctx)
    routes.tr_settings(ctx, values=terrain.SETTINGS)
    routes.tr_close(ctx)
    with common.take(ctx, "historical-platform-centre-calibration", data, cap=130) as cue:
        common.empty_course(ctx)
        mark = editor.place(ctx, (0, 72), 1)
        if (ctx.runner.plan.get("eden_diagnostics") and not routes.on_switch(ctx)
                and ctx.runner.plan["target"]["plugin"]["nro_sha256"] == RELEASE):
            data["outline"] = cache(ctx)
        data["point"] = terrain.point_attempt(
            ctx, cue, "platform-exact-centre", (-43, terrain.PLATFORM_Y),
            "On a platform · target not placed", terrain.course_point(mark["cursor"]["xy"]), aim=aim_exact)
        common.stop(ctx)
        common.empty_course(ctx)
        common.stop(ctx)
        routes.tr_settings(ctx, values={"practice_cpu": [1, 0], "btt_start_save": [1, 0]})
        routes.tr_close(ctx)
    return data
