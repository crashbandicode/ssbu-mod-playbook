"""Verify the joined guest can save, remove and reload its own waiting-room target."""
import math
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import film
import layout_load
import paired
import routes
from runner import StepContext


def check_layout(doc, point, stage):
    targets = doc.get("targets", [])
    if (doc.get("stage") != stage or len(targets) != 1 or doc.get("purple") or doc.get("paths")
            or struct.pack("<2f", *targets[0]) != struct.pack("<2f", *point)):
        raise RuntimeError("owned layout does not contain the one observed red target on this stage")


def sample(ctx, provider, *, boot=None, advancing_attempt=False, **expected):
    io = routes.BridgePickerIO(ctx)
    until = time.monotonic() + 5
    try:
        while (left := until - time.monotonic()) > 0:
            ctx.check_stop()
            block = io.read(provider, left).block
            if boot is not None and block.get("boot") != boot:
                raise RuntimeError(f"{provider} did not come from the admitted guest boot")
            if block["schema"] == provider + "/1" and block.get("filtered") is False and (not advancing_attempt or
                    int(block["values"].get("attempt.frames", -1)) > 0) and all(
                    block["values"].get(key) == str(wanted) for key, wanted in expected.items()):
                return block
    finally:
        io.cursor.close()
    raise RuntimeError(f"{provider} did not show {expected}")


def qualified_visit(ctx, original=None):
    peer = StepContext(ctx.runner, "peer")
    visit = paired.joined(paired._ui(peer), paired._ui(ctx))
    if original is not None and visit != original:
        raise RuntimeError("joined course crossed a room or boot")
    return visit


def action(ctx, key):
    return routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", key], then="press")


def ready_handback(ctx, visit):
    qualified_visit(ctx, visit)
    ctx.press("plus", 88)
    expected = {"game":"btt", "phase":"ready", "score":0, "attempt.frames":0, "target.count":1}
    evidence = {"before":sample(ctx, "tr.practice", **expected)}
    routes.tr_menu_in_room(ctx, page="fighters_stages")
    sample(ctx, "tr.menu", open=1, scene="lobby")
    evidence["while_open"] = sample(ctx, "tr.practice", **expected)
    routes.tr_menu_in_room(ctx, then="close")
    evidence["after_close"] = sample(ctx, "tr.practice", **expected)
    qualified_visit(ctx, visit)
    ctx.press("a", 88)
    live = sample(ctx, "tr.practice", advancing_attempt=True, game="btt", phase="live", **{"target.count":1})
    if live["boot"] != visit["boots"]["guest"]:
        raise RuntimeError("fresh gameplay A did not start the native attempt on the same guest")
    evidence["live"] = live
    return evidence


def run(ctx, check_ready=False):
    visit = qualified_visit(ctx)
    state = routes.native_state(ctx, fresh=("scene", "pos"), cap=6)
    stage = state.get("stage")
    if stage not in (0, 2) or not {0, 4} <= set(state.get("pos", {})):
        raise RuntimeError("expected local waiting-room fighters on Battlefield or Big Battlefield")
    if any(doc["stage"] == stage for doc in course_io.inventory(ctx).values()):
        raise RuntimeError("the historical joined Save row requires an initially empty layout list for this stage")
    sample(ctx, "tr.practice", game="none", phase="idle")
    out = {"visit": visit, "stage": stage}
    with film.take(ctx, "joined-guest-save-load", 180, stop_after_body=True, sample_game=not film.physical_instance(ctx)) as cue:
        action(ctx, "btt_place")
        ready = {"game":"btt", "phase":"placing", "wizard.step":"targets"}
        sample(ctx,"tr.practice", **ready, **{"target.count":0})
        ctx.stick(0, 1, 180)
        cursor = sample(ctx,"tr.practice", **ready)["values"]
        point = [float(cursor[key]) for key in ("wizard.x","wizard.y")]
        if not all(map(math.isfinite,point)):
            raise RuntimeError("guest cursor is unavailable")
        ctx.press("a", 88)
        sample(ctx,"tr.practice", **ready, **{"target.count":1})
        out["point"] = point
        cue("Guest placed one red target")
        path = course_io.prepare_save(ctx, stage)
        ctx.call("input.button", {"button":"zl", "state":"press", "lease_ms":650})
        try:
            ctx.press("down",120)
        finally:
            ctx.call("input.button", {"button":"zl", "state":"release", "lease_ms":100})
        saved = out["saved"] = course_io.collected(ctx, path, "guest-saved")
        check_layout(saved["layout"], point, stage)
        ctx.press("b", 88)
        sample(ctx, "tr.practice", **ready, **{"target.count":0})
        cue("Removed the target, course is empty")
        def open_layouts():
            qualified_visit(ctx, visit)
            action(ctx, "btt_layouts")

        def observe_layouts():
            return sample(ctx, "tr.menu", boot=visit["boots"]["guest"],
                          open=1, editor="Layouts", scene="lobby", keyboard=0)

        layout_load.select_owned_course(ctx, saved, out, cue, stage=stage, scene="lobby",
                                        open_layouts=open_layouts, observe_layouts=observe_layouts,
                                        tap=lambda button: ctx.press(button, 88))
        routes.tr_menu_in_room(ctx, then="close")
        action(ctx, "btt_place")
        out["restored"] = sample(ctx, "tr.practice", **ready, **{"target.count":1})
        out["picture"] = str(ctx.shot("guest-restored-target"))
        cue("Guest reloaded the named target")
        if check_ready:
            cue("Opening and closing the room menu leaves Ready at zero until a fresh gameplay A")
            out["ready_handback"] = ready_handback(ctx, visit)
        action(ctx,"start.2")
        sample(ctx,"tr.practice", game="none", phase="idle")
        routes.tr_menu_in_room(ctx, then="close")
        out["after"] = qualified_visit(ctx, visit)
    return routes._save(ctx, "guest-course-result", out)
