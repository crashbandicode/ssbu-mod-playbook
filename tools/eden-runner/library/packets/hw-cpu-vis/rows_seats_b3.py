"""Ledger #58: give seats 2 and 3 their ranked CPU members on one stock Pause close."""

from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes
from native import P1_CPU, save, state, taking
from rows_grid import CPU_COUNT


STAGE = 0
NATIVE_TRAINING = {"screen.context": "training", "input.owner": "native",
                   "input.ready": "yes", "dialog": "none", "observation.active": "yes"}
CLOSED = {**NATIVE_TRAINING, "screen": "training", "pause.open": "no"}
COUNT_FOCUS = {**NATIVE_TRAINING, **CPU_COUNT, "focus.source": "native",
               "focus.index": "0", "pause.row": "0"}
MEMBERS = ("Mario", "Donkey Kong")


def seat_kinds(snapshot):
    if snapshot.get("scene", {}).get("class") != "training" or snapshot.get("stage") != STAGE:
        return None
    return {entry: body.get("kind") for entry, body in snapshot.get("fighters", {}).items()}


def snapshot(ctx):
    return routes.native_state(ctx, fresh=("scene", "fighters"))


def change_count(ctx, proof, cue, start, steps, *, boot, recovery=False):
    """Drive the stock count picker twice under one positively owned Pause."""
    direction = "right" if steps > 0 else "left"
    label = "recovery" if recovery else "raise" if steps > 0 else "lower"
    target = start + steps
    ui = proof[label] = {"pause": None, "changes": []}
    ui["before"] = state(ctx, "ssbu.ui", {**CLOSED, "boot": boot})
    ui["open_attempted"] = True
    ctx.press("plus", 100)
    ui["pause"] = state(ctx, "ssbu.ui", {**COUNT_FOCUS, "boot": boot})
    cue(f"{label}: stock CPU count focused, starting from {start} live CPUs")
    for offset in range(1, abs(steps) + 1):
        ctx.press(direction, 88)
        count = start + (offset if steps > 0 else -offset)
        ui["changes"].append(state(ctx, "ssbu.ui", {**COUNT_FOCUS, "boot": boot}))
        cue(f"{label}: selected {count} CPUs in stock Pause")
    if not recovery:
        ctx.shot(f"{label}-count-{target}")
    cue(f"{label}: close stock Pause once after choosing {target}")
    ctx.press("plus", 100)
    ui["closed"] = state(ctx, "ssbu.ui", {**CLOSED, "boot": boot})


def await_seats(ctx, expected, observations):
    def check(observed):
        observed_kinds = seat_kinds(observed)
        frame = observed.get("frame")
        sample = {"frame": frame, "kinds": observed_kinds}
        if not observations or sample["kinds"] != observations[-1]["kinds"]:
            observations.append(sample)
        return observed_kinds == expected

    return routes.wait_native(ctx, check, cap=60, fresh=("scene", "fighters"))


def recover_count(ctx, proof, primary, boot):
    recovery = proof["count_checkout"] = {}
    current_ui = recovery["ui"] = state(ctx, "ssbu.ui", {**NATIVE_TRAINING, "boot": boot})
    if all(current_ui.get(key) == value for key, value in COUNT_FOCUS.items()):
        # The provider has no selected-count field. Commit the focused count editor
        # and read native seats, so rollback does not depend on which inputs were ACKed.
        ctx.press("plus", 100)
        recovery["closed"] = state(ctx, "ssbu.ui", {**CLOSED, "boot": boot})
    elif not all(current_ui.get(key) == value for key, value in CLOSED.items()):
        raise RuntimeError(f"Cannot restore CPU count from unqualified native UI: {current_ui}")

    previous = None
    samples = recovery["observed"] = []

    def live_count(observed):
        nonlocal previous
        kinds = seat_kinds(observed)
        frame = observed.get("frame")
        samples.append({"frame": frame, "kinds": kinds})
        if (frame is None or kinds is None or any(kinds.get(entry) != kind for entry, kind in primary.items())
                or set(kinds) not in ({0, 1}, {0, 1, 2}, {0, 1, 2, 3})):
            previous = None
            return False
        matched = previous is not None and frame > previous[0] and kinds == previous[1]
        previous = (frame, kinds)
        return matched

    actual = routes.wait_native(ctx, live_count, cap=60, fresh=("scene", "fighters"))
    count = len(seat_kinds(actual)) - 1
    recovery["active_count"] = count
    if count != 1:
        change_count(ctx, proof, lambda _: None, count, 1 - count, boot=boot, recovery=True)
    recovery["restored"] = await_seats(ctx, primary, proof["samples"].setdefault("recovery", []))


def run(ctx):
    # Imported here so the shared dependency is needed only by this variant.
    import preload
    import roster
    import roster_custody

    primary = {entry: routes.fighter_entry(name)["kind"] for entry, name in enumerate(P1_CPU)}
    raised = {**primary, **{entry: routes.fighter_entry(name)["kind"] for entry, name in enumerate(MEMBERS, 2)}}
    original, baseline = roster.evidence_start(ctx)
    boot = baseline["ui"]["boot"]
    if seat_kinds(snapshot(ctx)) != primary:
        raise RuntimeError("Expected stock Battlefield Training with one active CPU")
    original_menu = json.loads(original)["menu"]
    custody = roster_custody.admit(ctx, original, boot)
    slots = original_menu["cycle_preload_slots"].index(1)
    with taking(ctx, "cpu-fixed-seats", 260) as (proof, cue):
        proof.update(baseline=baseline, roster_custody=custody, expected={"initial": primary, "raised": raised},
                     scope=["fixed seats", "raise and lower on one close"])
        try:
            roster.set_list(ctx, 1, list(MEMBERS))
            if slots == 0:
                preload.slots(ctx, 5)
            change_count(ctx, proof, cue, 1, 2, boot=boot)
            proof["raised_fighters"] = await_seats(ctx, raised, proof["samples"].setdefault("raise", []))
            cue("seats 2 and 3 settle as Mario and Donkey Kong; original CPU 1 remains Link")
            ctx.shot("cpu-fixed-seat-three-bodies")
            change_count(ctx, proof, cue, 3, -2, boot=boot)
            proof["lowered_fighters"] = await_seats(ctx, primary, proof["samples"].setdefault("lower", []))
            cue("only the original CPU 1 remains after one close")
        finally:
            if proof.get("raise", {}).get("open_attempted") and "lowered_fighters" not in proof:
                recover_count(ctx, proof, primary, boot)
            state(ctx, "ssbu.ui", {**CLOSED, "boot": boot})
            if json.loads(roster.settings(ctx))["menu"]["cpu_roster"] != original_menu["cpu_roster"]:
                roster.restore_lists(ctx, original)
            if json.loads(roster.settings(ctx))["menu"]["cycle_preload_slots"] != original_menu["cycle_preload_slots"]:
                preload.slots(ctx, slots)
            roster.evidence_end(ctx, original, proof)
            proof["checkout_seats"] = await_seats(ctx, primary, proof["samples"].setdefault("checkout", []))
    return save(ctx, "cpu-fixed-seats", proof)
