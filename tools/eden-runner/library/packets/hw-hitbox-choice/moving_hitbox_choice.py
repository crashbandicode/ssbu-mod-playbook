"""Matched neutral-special and retained-jab controls on one native moving red."""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import editor_hooks as editor
import hw_hitbox_choice as choice
import native_settings
import routes
import smoke_common as common
import smoke_terrain as terrain


JAB = {"number": 0, "key": {"kind": 8, "motion": 41277334910, "slot": 0, "part": 0,
                            "line": 262685448891185, "ordinal": 1}}


def verify_course(layout, *, any_hit, feedback, accuracy=None, original=None):
    targets, paths = layout["targets"], layout.get("paths", [])
    if (layout["schema_version"] != 4 or layout["stage"] != 0 or len(targets) != 2
            or len(paths) != 1 or paths[0]["slot"] != 0):
        raise RuntimeError("Expected two Battlefield reds with a path on T1 alone")
    path = paths[0]
    x, y = (round(v * 10) for v in targets[0])
    if (len(path["via"]) != 1 or path["via"][0][0] <= x or path["via"][0][1] != y
            or path["speed"] != 1024 or path["back_and_forth"] is not True):
        raise RuntimeError(f"T1 requires a rightward horizontal stroke at 1×, back and forth: {path}")
    if original and (targets != original["targets"] or paths != original["paths"]):
        raise RuntimeError("The selected and ordinary controls have different native geometry")
    rules = layout["precision"]
    # CourseOptions serializes Any hit in place of the random field.
    expected_options = {"flash": feedback, "counters": feedback if accuracy is None else accuracy}
    expected_options["any" if any_hit else "random"] = any_hit
    if rules["selections"] != [JAB] or rules["options"] != expected_options:
        raise RuntimeError(f"Saved Jab or course options differ: {rules}")


def pose(ctx, original=None):
    choice.player(ctx, floor=True)
    fence = routes.fenced_positions(ctx)
    p, cpu = (fence["positions"][index] for index in (0, 1))
    if (int(p["kind"]) != 8 or int(cpu["kind"]) != routes.fighter_entry("Link")["kind"]
            or int(p["status"]) != 0 or int(p["situation"]) != 0
            or abs(float(p["y"])) >= 1 or float(p["lr"]) != 1):
        raise RuntimeError(f"Expected idle, right-facing Pikachu on the main floor and Link: {fence}")
    if original:
        prior = {k:float(original[k]) for k in ("x", "y", "lr")}
        actual = {k:float(p[k]) for k in prior}
        if not common.same_pose(prior, actual):
            raise RuntimeError(f"Changed grounded origin: {prior} -> {actual}")
    return fence


def first_player(fence):
    # JSON object keys are strings after reading a previous row's saved fence.
    bodies = fence["positions"]
    return bodies[0] if 0 in bodies else bodies["0"]


def prepared(ctx):
    return common.read_prior(ctx, "moving-prepare", "moving-course-witness")


def setup(ctx):
    d = {}
    prior = common.read_prior(ctx, "choice-jab", "jab-record-review-clear-witness")
    with choice.take(ctx, "moving-course", d, cap=275) as cue:
        d["cpu_baseline"] = json.loads(routes._fetch_settings(ctx))["menu"]["practice_cpu"]
        d["cpu_show"] = native_settings.apply(ctx, {"practice_cpu": [0, 1]})
        retained = prior["retained"]
        if choice.selected(retained) != [JAB] or choice.selected(prior["cleared"]):
            raise RuntimeError("The preceding trace must supply its native retained Jab and cleared course")
        terrain.load_saved_course(ctx, retained, d, cue)
        choice.clear_course(ctx, retained["layout"]["targets"])
        common.stop(ctx)
        d["original_options"] = {
            key:choice.option(ctx, key, value) for key,value in (
                ("btt_start_save", "Off"), ("btt_projectiles", "On"), ("btt_requirement", "Any selected"),
                ("btt_wrong_flash", "On"), ("btt_accuracy", "On"))}
        d["floor_arrival"] = terrain.ensure_floor(ctx)
        d["origin"] = pose(ctx)
        body = first_player(d["origin"])
        x, y = float(body["x"]), float(body["y"])
        common.place_editor(ctx)
        editor.placement(ctx, 0)
        d["t1"] = editor.place(ctx, (x + 10, y + 7), 1)
        cue("Draw T1 right, then place the static spare")
        with editor.hold_r(ctx):
            ctx.stick(.35, 0, 34)
        d["t2"] = editor.place(ctx, (x + 36, y + 18), 2)
        d["saved"] = editor.save_native(ctx, "moving-selected")
        verify_course(d["saved"]["layout"], any_hit=False, feedback=True)
        common.stop(ctx)
    return d


def arm(ctx, d, any_hit, feedback, *, accuracy=None):
    if accuracy is None:
        accuracy = feedback
    base = prepared(ctx)
    common.stop(ctx)
    for key, value in (("btt_requirement", "Any hit" if any_hit else "Any selected"),
                       ("btt_wrong_flash", "On" if feedback else "Off"),
                       ("btt_accuracy", "On" if accuracy else "Off")):
        choice.option(ctx, key, value)
    d["arrival"] = terrain.ensure_floor(ctx)
    common.place_editor(ctx)
    editor.placement(ctx, 2)
    d["saved"] = editor.save_native(ctx, "active-" + ("any" if any_hit else "selected") +
                                     ("-on" if feedback else "-off"))
    verify_course(d["saved"]["layout"], any_hit=any_hit, feedback=feedback, accuracy=accuracy, original=base["saved"]["layout"])
    ctx.press("plus", 88)
    d["ready"] = common.ready_zero(ctx, 2)
    d["fence"] = pose(ctx, first_player(base["origin"]))


def timed_strike(ctx, button, hold, cue_ms, name):
    start = time.monotonic()
    ctx.press(button, hold)
    remaining = start + cue_ms / 1000 - time.monotonic()
    if remaining > 0:
        time.sleep(remaining)
    requested = time.monotonic()
    return {"button":button, "hold_ms":hold, "cue_ms":cue_ms, "press_monotonic":start,
            "shot_request_monotonic":requested, "still":str(ctx.shot(name))}


def selected(ctx):
    d = {}
    with choice.take(ctx, "moving-selected-contact", d, cap=180) as cue:
        arm(ctx, d, False, True)
        before = course_io.events(ctx)
        cue("Unselected Thunder Jolt at moving T1")
        d["wrong"] = timed_strike(ctx, "b", 90, 660, "wrong-jolt-intact-t1")
        d["survived"] = common.observe(ctx, game="btt", phase="live", score=0, **{"target.count":2})
        d["pre_jab"] = pose(ctx, first_player(d["fence"]))
        cue("Grounded retained Jab on the surviving moving red")
        ctx.press(routes.gameplay_button(ctx, "attack"), 133)
        d["scored"] = common.observe(ctx, game="btt", phase="live", score=1, **{"target.count":2})
        d["selected_event"] = terrain.event(ctx, before, "path_break", r" rule=selected")
        d["positive"] = str(ctx.shot("selected-t1-gone-spare-intact"))
        d["retry"] = common.retry(ctx, 2)
        common.stop(ctx)
        d["stopped"] = common.observe(ctx, game="none", phase="idle")
    return d


def ordinary(ctx):
    d = {}
    with choice.take(ctx, "moving-any-contact", d, cap=150) as cue:
        arm(ctx, d, True, True)
        before = course_io.events(ctx)
        cue("Neutral B reaches moving T1, then the farther static spare")
        d["contact"] = timed_strike(ctx, "b", 90, 530, "ordinary-jolt-at-t1")
        d["done"] = common.observe(ctx, game="btt", phase="done", score=2,
                                   fields=("attempt.frames",), **{"target.count": 2})
        if int(d["done"]["attempt.frames"]) <= 0:
            raise RuntimeError("Ordinary two-target completion requires advancing attempt frames")
        d["ordinary_event"] = terrain.event(ctx, before, "path_break", r" rule=any")
        d["complete"] = str(ctx.shot("ordinary-both-broken"))
        common.stop(ctx)
        choice.option(ctx, "btt_requirement", "Any selected")
    return d


def feedback(ctx):
    d = {}
    with choice.take(ctx, "moving-feedback-floor", d, cap=220) as cue:
        for flash, accuracy, name in ((False, False, "off"), (False, True, "flash-off"), (True, True, "on")):
            leg = d[name] = {}
            arm(ctx, leg, False, flash, accuracy=accuracy)
            cue(f"Feedback {name}, same floor Jab rule, neutral B and matched 660 ms cue")
            leg["contact"] = timed_strike(ctx, "b", 90, 660, f"matched-{name}-jolt-at-t1")
            leg["survived"] = common.observe(ctx, game="btt", phase="live", score=0, **{"target.count":2})
            common.stop(ctx)
        original = prepared(ctx)
        d["cpu_restored"] = native_settings.apply(ctx, {"practice_cpu": original["cpu_baseline"]})
    return d


def restore(ctx, finish_session=False):
    d = {}
    prior = common.read_prior(ctx, "choice-jab", "jab-record-review-clear-witness")
    with choice.take(ctx, "moving-restore", d, cap=160) as cue:
        for key,value in prepared(ctx)["original_options"].items():
            choice.option(ctx, key, value)
        # The full family continues from the post-Jab scratch course into Thunder.
        # A targeted moving-only run instead returns the original native draft.
        source = "original_course" if finish_session else "cleared"
        terrain.load_saved_course(ctx, prior[source], d, cue)
        restored = dict(prior)
        if not finish_session:
            restored["original_targets"] = len(prior["cleared"]["layout"]["targets"])
            restored["original_course"] = prior["cleared"]
        choice.finish_restore(ctx, restored, d)
    return d
