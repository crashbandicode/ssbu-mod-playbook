"""Native selected-hit and off-frame Review smoke through grouped Hitboxes."""
from contextlib import contextmanager, nullcontext
import sys
import time
from pathlib import Path

import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
import smoke_trace as native_review
import item_ram
import menu_steps as menu
from smoke_trace import grounded, close_review, trace_still
import smoke_common as common


def option(ctx, key, value, names):
    menu.action(ctx, "btt_hitboxes", key)
    io = routes.BridgePickerIO(ctx)
    deadline = time.monotonic() + 13
    before = routes._tr_current(io, deadline)
    after = routes._tr_input(io, before, "tap-a1", deadline)
    depth = routes._tr_depth(after)
    if depth != routes._tr_depth(before) + 1:
        raise RuntimeError(f"Native {key} editor did not open: {after.values}")
    row = routes._tr_editor_move(io, after, value, len(names), depth, deadline)
    data = {"selected": row.values, "still": common.still(ctx, key + "-" + names[value])}
    result = routes._tr_input(io, row, "tap-a1", deadline)
    if routes._tr_depth(result) != routes._tr_depth(before):
        raise RuntimeError(f"Native {key} did not commit: {result.values}")
    data["committed"] = result.values
    routes.tr_close(ctx)
    return data


def requirement(ctx, value):
    return option(ctx, "btt_requirement", value, ("any-selected", "random-per-target", "any-hit"))


def open_review(ctx, label):
    common.choose(ctx, "btt_hitboxes", "btt_review_trace")
    first = trace_still(ctx, label)
    if first["current"] != 0 or 0 in first["active"]:
        raise RuntimeError(f"Native Review did not open on off-frame 1: {first}")
    return first


def qualify_jab(ctx, target, facing):
    desired = target[0] - 6.4 * facing
    walked = []
    for _ in range(28):
        pose = grounded(ctx)
        walked.append(pose)
        delta = desired - pose["x"]
        gap = (target[0] - pose["x"]) * facing
        if 5.65 <= gap <= 7.05 and pose["lr"] == facing:
            return {"target": target, "actual_gap_x": gap, "pose": pose, "native_walk": walked}
        if abs(delta) < .65:
            delta = 1.9 * facing
        power = .44 if abs(delta) > 3 else .34
        duration = max(45, min(105, int(abs(delta) * 14)))
        ctx.stick(power if delta > 0 else -power, 0, duration)
        time.sleep(.2)
    raise RuntimeError(f"Could not enter proven grounded Pikachu contact corridor: {walked}")


def score(ctx, n):
    return common.observe(ctx, game="btt", phase="live", score=n, **{"target.count": 2})


def checked_ground(ctx):
    return routes.wait_native(ctx, lambda s: (
        s.get("stage") == 0 and s.get("fighters", {}).get(0, {}).get("situation") == 0
        and abs(s.get("fighters", {}).get(0, {}).get("y", 999)) < 1
    ), cap=8, fresh=("scene", "fighters"))["fighters"][0]


def upper_platform(ctx):
    def on_platform(state):
        p1 = state.get("fighters", {}).get(0, {})
        return (state.get("stage") == 0 and p1.get("kind") == 8
                and p1.get("status") == p1.get("situation") == 0
                and abs(p1.get("x", 999) + 40) < .9
                and abs(p1.get("y", 999) - 24.129) < .85)
    return routes.wait_native(ctx, on_platform, cap=8, fresh=("scene", "fighters"))["fighters"][0]


def stock_item_ids(checkpoint):
    return {(item["id"], item["kind"]) for item in checkpoint["items"]}


def require_two_helpers(baseline, *samples):
    identities = stock_item_ids(baseline)
    if len(identities) != 2 or len(baseline["items"]) != 2:
        raise RuntimeError(f"Expected two distinct native helpers before wrong Thunder: {identities}")
    for sample in samples:
        if len(sample["items"]) != 2 or stock_item_ids(sample) != identities:
            raise RuntimeError(f"Wrong-hit interval changed native helpers: {identities}, {sample}")


@contextmanager
def stock_creation_window(ctx, data):
    """Observe verified stock factory/lottery calls only across the wrong cast."""
    data.update(ids={}, errors=[])
    try:
        item_ram.attest(ctx)
        for label, address in (("factory", "main+0x15db0b0"), ("lottery", "main+0x15c0d50")):
            point = ctx.call("trace.arm", {"target": address, "registers": ["pc", "x0", "x1"],
                                           "max_hits": 32, "rate_limit": 64})
            data["ids"][label] = str(point["id"])
    except (RuntimeError, KeyError) as exc:
        data["errors"].append(str(exc))
    try:
        yield
    finally:
        try:
            status = ctx.call("trace.counters")
            data["result"] = {label: p for label, ident in data["ids"].items()
                              for p in status["points"] if str(p["id"]) == ident}
        except (RuntimeError, KeyError) as exc:
            data["errors"].append(str(exc))
        finally:
            for ident in data["ids"].values():
                try:
                    ctx.call("trace.disarm", {"id": ident})
                except RuntimeError as exc:
                    data["errors"].append(str(exc))
            common.save(ctx, "wrong-cast-stock-creation-window", data)


def requirements(ctx):
    data = {}
    with common.take(ctx, "selected-wrong-hit-then-any-hit", data, cap=230) as cue:
        cue("Review the recorded native Jab and choose exactly its first active hitbox")
        data["review_frame_one"] = open_review(ctx, "one-jab-choice-native-frame-1")
        data["active_frame"] = native_review.qualified_scan(ctx)
        routes.play(ctx, "tap-a1")
        data["one_selection_still"] = common.still(ctx, "selected-native-jab-number")
        close_review(ctx)
        data["setting_accuracy"] = option(ctx, "btt_accuracy", 1, ("off", "on"))
        data["setting_wrong"] = option(ctx, "btt_wrong_flash", 1, ("off", "on"))
        data["setting_projectiles"] = option(ctx, "btt_projectiles", 1, ("off", "on"))
        if routes._current_settings(ctx, 8)["menu"].get("btt_projectiles") != [0, 1]:
            raise RuntimeError("Native Projectiles On option did not remain committed")
        data["setting_selected"] = requirement(ctx, 0)
        common.stop(ctx)
        routes.play(ctx, "reset-lra")
        p1 = data["platform_before_placing"] = upper_platform(ctx)
        facing = p1["lr"]
        common.empty_course(ctx)
        first = (p1["x"] + 6.35 * facing, 7.01)
        other = (p1["x"], p1["y"] + 71)
        data["two_placements"] = [editor.place(ctx, first, 1), editor.place(ctx, other, 2)]
        actual_first = data["two_placements"][0]["cursor"]["xy"]
        data["first_ready"] = common.fresh_ready(ctx, 2)
        # This harmless cast and the following idle interval are the proven
        # route to two live native helpers on the same Battlefield setup.
        ctx.press("b", 90)
        time.sleep(.25)
        data["before_wrong_live"] = score(ctx, 0)
        data["wrong_upper_pose"] = upper_platform(ctx)
        data["stock_item_manager"] = item_ram.attest_factory(ctx)
        data["items_before_wrong"] = item_ram.snapshot(ctx)
        data["items_before_wrong_confirm"] = item_ram.snapshot(ctx)
        require_two_helpers(data["items_before_wrong"], data["items_before_wrong_confirm"])
        data["before_wrong_still"] = common.still(ctx, "two-discs-with-wrong-zero")
        diagnostics = ctx.runner.plan.get("eden_diagnostics", False) and not routes.on_switch(ctx)
        capture = (stock_creation_window(ctx, data.setdefault("eden_stock_creation_trace", {}))
                   if diagnostics else nullcontext())
        with capture:
            cue("Projectiles On: unselected upper Thunder contacts the high red and leaves both discs intact")
            ctx.play("attack-thunder")
            data["wrong_score"] = score(ctx, 0)
            data["wrong_still"] = common.still(ctx, "wrong-hit-and-two-discs")
            data["items_after_wrong"] = [item_ram.snapshot(ctx)]
            time.sleep(.45)
            data["wrong_accuracy_still"] = common.still(ctx, "two-discs-with-increased-wrong-count")
            data["items_after_wrong"].append(item_ram.snapshot(ctx))
        require_two_helpers(data["items_before_wrong"], *data["items_after_wrong"])
        data["visual_gate"] = "Whole native Thunder interval: Wrong starts at zero and increases, both discs and native helper IDs remain intact, no visible burst/drop"
        cue("Drop through the left platform to the low red")
        ctx.stick(0, -1, 135)
        data["floor_after_drop"] = checked_ground(ctx)
        data["before_real_jab"] = qualify_jab(ctx, actual_first, facing)
        cue("Pikachu's selected Jab breaks the low disc")
        ctx.play("attack-jab")
        data["right_hit"] = score(ctx, 1)
        data["right_still"] = common.still(ctx, "selected-jab-actual-break")
        common.stop(ctx)
        cue("Any hit bypasses the requirement, retaining the original key in the saved native course")
        data["any_option"] = requirement(ctx, 2)
        routes.play(ctx, "reset-lra")
        data["any_hit_pose"] = upper_platform(ctx)
        common.place_editor(ctx)
        data["retained_save"] = editor.save_native(ctx, "any-hit-with-retained-jab")
        data["retained"] = native_review.chosen(data["retained_save"], 1, True)
        data["any_ready"] = common.fresh_ready(ctx, 2)
        data["any_upper_ready_pose"] = upper_platform(ctx)
        data["any_ready_still"] = common.still(ctx, "any-hit-with-original-choice")
        ctx.play("attack-thunder")
        data["unselected_accepted"] = score(ctx, 1)
        data["any_hit_still"] = common.still(ctx, "any-hit-thunder-break")
        common.stop(ctx)
        cue("Restore Any selected and browse the retained choice on off-frame 1")
        data["restore_option"] = requirement(ctx, 0)
        data["restored_first"] = open_review(ctx, "restored-native-off-frame-one")
        ctx.press("r", 78)
        data["restored_selection"] = trace_still(ctx, "restored-original-choice")
        if data["restored_selection"]["current"] != 0:
            raise RuntimeError("Restored target selection moved the Review frame")
        close_review(ctx)
        common.stop(ctx)
        routes.play(ctx, "reset-lra")
        data["restored_platform"] = upper_platform(ctx)
        common.place_editor(ctx)
        data["ready_after_restore"] = common.fresh_ready(ctx, 2)
        data["same_thunder_pose_after_restore"] = upper_platform(ctx)
        ctx.play("attack-thunder")
        data["restored_reject"] = score(ctx, 0)
        data["restore_still"] = common.still(ctx, "restore-any-selected-same-thunder-rejected")
        common.stop(ctx)
    return data


def remove_clear(ctx):
    data = {}
    source = common.read_prior(ctx, "e1-requirements", "selected-wrong-hit-then-any-hit-witness")
    retained = source["retained"]
    with common.take(ctx, "off-frame-review-remove-confirm-clear", data, cap=210) as cue:
        data["reopen"] = open_review(ctx, "review-place-second-choice")
        data["active"] = native_review.qualified_scan(ctx)
        if data["active"]["frame"] != source["active_frame"]["frame"]:
            raise RuntimeError("Same native trace did not revisit the first selected frame")
        cue("Add a distinct second hitbox on the same active frame")
        ctx.press("down", 62)
        data["second_shape_still"] = common.still(ctx, "distinct-second-jab-shape")
        ctx.press("a", 62)
        data["added_still"] = common.still(ctx, "two-native-jab-choices")
        close_review(ctx)
        common.place_editor(ctx)
        data["pair_save"] = editor.save_native(ctx, "both-original-and-second-selection")
        pair = native_review.chosen(data["pair_save"], 2, False)
        if retained[0] not in pair:
            raise RuntimeError("Restoring Any selected or adding a second key lost the original")
        common.fresh_ready(ctx, 2)
        common.stop(ctx)
        data["off_frame"] = open_review(ctx, "review-off-frame-with-two-choices")
        cue("Browse two native selected identities with R, then backward with L and forward with R")
        items = data["off_frame_browse"] = []
        for i, button in enumerate(("r", "r", "l", "r")):
            ctx.press(button, 78)
            items.append(trace_still(ctx, f"off-frame-{i}-{button}"))
        if any(entry["current"] != 0 for entry in items):
            raise RuntimeError("Browsing selected identities moved the replay frame")
        cue("Remove only the highlighted selection with native A on off-frame 1")
        routes.play(ctx, "tap-a1")
        data["one_left"] = trace_still(ctx, "native-review-after-single-removal")
        if data["one_left"]["current"] != 0:
            raise RuntimeError("Removing one selection moved the replay frame")
        close_review(ctx)
        common.place_editor(ctx)
        data["single_save"] = editor.save_native(ctx, "after-exactly-one-direct-removal")
        if native_review.chosen(data["single_save"], 1, False) != retained:
            raise RuntimeError("Direct off-frame removal did not preserve the original identity")
        common.fresh_ready(ctx, 2)
        common.stop(ctx)
        data["before_two_y"] = open_review(ctx, "one-retained-before-Y")
        cue("First Y displays confirmation")
        ctx.press("y", 81)
        data["first_y_still"] = common.still(ctx, "first-Y-asks-to-confirm")
        time.sleep(.32)
        cue("Second Y confirms clearing all")
        ctx.press("y", 81)
        data["second_y_still"] = common.still(ctx, "second-Y-clears-remaining-selection")
        close_review(ctx)
        common.place_editor(ctx)
        data["clear_save"] = editor.save_native(ctx, "saved-with-no-remaining-selection")
        native_review.chosen(data["clear_save"], 0, False)
    return data
