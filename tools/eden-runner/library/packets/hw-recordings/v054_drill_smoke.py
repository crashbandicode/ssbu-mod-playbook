"""Run the integrated release's foreign-fighter Drill smoke with the native pad and recorder."""
from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes
import fighter_question
import recording_batch as batch
from hw_recordings import file_bytes, pair, save, take, training
from record_connections import COMBO_1_ID, KIRBY_ID, LABELS, DRILL_ROW, calibrated_combo, check_focus, focus_combo
from record_drills import change, roster
from record_fighter_choices import kinds, settings, swapping_off, verify_fighter_choice
from record_other_fighter import close_drill_view, press_once, snapshot
from record_placement import admitted_index, reset
from recording_inputs import combo_approach_step, controls, temporary_option


def approach_platform(ctx):
    """Start from the shared platform fixture before a Drill is active."""
    reset(ctx)
    ctx.stick(1, 0, ms=610)
    ctx.stick(.55, 0, ms=240)
    ctx.press(controls(ctx)["jump"], 155)
    time.sleep(1.1)
    save(ctx, "pre-drill-position", pair(ctx))


def approach_for_jabs(ctx):
    """Use the live Mario pair without resetting the active drill."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        sample = pair(ctx)
        p1, cpu = (sample["positions"][seat] for seat in (0, 1))
        if kinds(sample) != (0, 2):
            raise RuntimeError("The verified Mario/Link pair changed during positioning")
        if p1["frame"] != cpu["frame"] or any(int(v["status"]) or int(v["situation"]) for v in (p1, cpu)):
            continue
        action, direction = combo_approach_step(sample["positions"])
        if action == "ready":
            return save(ctx, "jab-position", sample)
        if action == "walk":
            ctx.stick(direction * .55, 0, ms=240)
        elif action == "jump":
            ctx.press(controls(ctx)["jump"], 155)
            time.sleep(1.1)
        elif action == "turn":
            ctx.stick(direction * .48, 0, ms=75)
    raise RuntimeError("The shared approach did not put Mario in jab position after the answer")


def keep_with_ab(ctx, io, asked, cue):
    """A single physical A+B edge must answer Keep and leave the underlying File open."""
    until = time.monotonic() + 8
    selected = fighter_question.wait_choice(ctx, io, asked, "keep", until, "keep-question-initial")
    cue("keep-question", still=True)
    choice, fresh, _ = fighter_question.observed(ctx, io, selected, until, "keep-before-ab")
    check_focus(selected, fresh)
    if choice != "keep":
        raise RuntimeError("Keep lost selection before A+B")
    ctx.play("drill-answer-ab")
    until = time.monotonic() + 8
    while time.monotonic() < until:
        current = routes._tr_current(io, until)
        routes.native_picker.same_epoch(fresh, current, in_flight=True)
        if current.values.get("question") == current.values.get("question.answer") == "":
            if any(current.values.get(key) != value for key, value in DRILL_ROW.items()):
                raise RuntimeError("The A+B answer backed out of the recording file")
            save(ctx, "ab-file-handback", {"before": fresh.values, "after": current.values,
                 "boot": current.block["boot"], "frame": current.block["frame"]})
            cue("ab-kept-file-open", still=True)
            return
    raise RuntimeError("A+B did not dismiss the fighter question")


def choose(ctx, io, anchor, identifier, answer, cue):
    batch.reserve(ctx, "recording-v054-drill-smoke", (batch.INDEX,), batch.originals(ctx))
    raw, previous = admitted_index(ctx)
    combo = calibrated_combo(ctx, identifier, LABELS[identifier][0])
    target = {"kind": "combo", "id": identifier}
    if previous["drill"] == target:
        raise RuntimeError("The admitted file is already the drill")
    fields = focus_combo(ctx, identifier)
    page = snapshot(io, anchor)
    if any(page.values[k] != fields[k] for k in ("list", "list.index", "list.count", "ack", "recording.page.role")):
        raise RuntimeError("Selected card lost its native focus")
    routes._wait_training_owner(io, page, time.monotonic() + 8, "tr.menu")
    cue(answer + "-recorded-card", still=True)
    check_focus(page, snapshot(io, page))
    opened = press_once(ctx, io, page)
    if any(opened.values.get(k) != v for k, v in DRILL_ROW.items()):
        raise RuntimeError("The physical file-open did not reach Drill")
    cue(answer + "-file-drill", still=True)
    check_focus(opened, snapshot(io, opened))
    before = pair(ctx)
    options = settings(ctx)
    if kinds(before) != (9, 2) or options["fighter_prompt"] != [1, 0] or options["trio_practice"] != [0, 1]:
        raise RuntimeError("Expected Luigi/Link, Ask On and Player Swapping Off")
    if file_bytes(ctx, batch.INDEX, missing=True) != raw:
        raise RuntimeError("The native index changed while reading the file")
    asked = press_once(ctx, io, opened)
    if answer == "keep":
        keep_with_ab(ctx, io, asked, cue)
    else:
        fighter_question.answer(ctx, io, asked, answer, cue, answer + "-question")
    routes._close_menu(io, time.monotonic() + 20, after=anchor)
    routes._wait_training_owner(io, anchor, time.monotonic() + 8, "native")
    recorded = routes.fighter_entry(combo["recorded_on"])["kind"]
    roster.settled(ctx, [9 if answer == "keep" else recorded, 2])
    after = pair(ctx)
    actual = file_bytes(ctx, batch.INDEX)
    expected = deepcopy(previous)
    expected["drill"] = target
    selected = batch.verify_index_transition(ctx, actual, expected, "Unexpected native Drill write",
                                             uses=batch.selection_uses(expected, expected["bound_save"]))
    batch.index_receipt(ctx, "recording-v054-drill-smoke", expected=actual)
    verify_fighter_choice(answer, before, after, recorded, identifier, selected["drill"], settings(ctx)["trio_practice"])
    cue(answer + "-result", still=True)
    save(ctx, answer + "-pair", {"before": before, "after": after, "id": identifier, "sha256": LABELS[identifier][0],
         "recorded_on": combo["recorded_on"], "file": opened.values, "boot": opened.block["boot"]})


def smoke(ctx):
    training(ctx)
    initial = pair(ctx)
    if kinds(initial) != (8, 2):
        raise RuntimeError("Expected the shared Pikachu/Link Training admission")
    io = routes.BridgePickerIO(ctx)
    anchor = routes._tr_current(io, time.monotonic() + 8)
    original = settings(ctx)
    try:
        with ExitStack() as setup:
            setup.enter_context(swapping_off(ctx, original["trio_practice"]))
            for key, value in (("fighter_prompt", "ON"), ("combo_helper", "ON"), ("combo_after", "Keep playing")):
                setup.enter_context(temporary_option(ctx, key, value))
            if original["input_display_strip"] != [0, 1]:
                import native_settings
                setup.callback(native_settings.apply, ctx, {"input_display_strip": original["input_display_strip"]})
                native_settings.apply(ctx, {"input_display_strip": [0, 1]})
            routes._close_menu(io, time.monotonic() + 20, after=anchor)
            try:
                change(ctx, 0, "Luigi", 2)
                approach_platform(ctx)
                with take(ctx, "integrated-drill", 180) as cue:
                    choose(ctx, io, anchor, KIRBY_ID, "keep", cue)
                    choose(ctx, io, anchor, COMBO_1_ID, "switch", cue)
                    cue("first-prompt", still=True)
                    before = approach_for_jabs(ctx)
                    attack = controls(ctx)["attack"]
                    ctx.play("two-jabs-" + attack, among=("two-jabs-a", "two-jabs-x", "two-jabs-y"))
                    until = time.monotonic() + 4
                    while time.monotonic() < until:
                        after = pair(ctx)
                        if kinds(after) != (0, 2):
                            raise RuntimeError("Mario/Link changed during the drill")
                        if float(after["positions"][1]["dmg"]) > float(before["positions"][1]["dmg"]):
                            break
                    else:
                        raise RuntimeError("The two physical jabs did not damage Link")
                    time.sleep(.65)
                    cue("grade", still=True)
                    save(ctx, "jab-contact", {"before": before, "hit": after,
                         "visual_review": "Read the first drill prompt and the actual displayed grade in the film."})
            finally:
                close_drill_view(ctx, io, anchor)
                current = kinds(pair(ctx))
                if current in ((9, 2), (0, 2)):
                    change(ctx, 0, "Pikachu", 2)
                elif current != kinds(initial):
                    raise RuntimeError("Unexpected fighter pair at live checkout")
    finally:
        io.cursor.close()
        with take(ctx, "return-to-stock-main", 100) as cue:
            result = routes.back_to_main(ctx)
            cue("stock-main", still=True)
            save(ctx, "returned-main", result)
