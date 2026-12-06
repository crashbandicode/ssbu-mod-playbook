"""Answer the same native fighter question for two qualified recordings."""
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fighter_question
import routes
from hw_recordings import pair, save, take, training
from record_connections import COMBO_1_ID, KIRBY_ID, LABELS, calibrated_combo, check_focus
from record_drills import roster
from recording_inputs import temporary_option


def verify_fighter_choice(choice, before, after, recorded, identifier, drill, swapping):
    players = [int(body[0]["kind"]) for body in (before["positions"], after["positions"])]
    if choice not in ("keep", "switch") or players[0] == recorded:
        raise RuntimeError("The starting player must differ from the recorded fighter")
    expected = players[0] if choice == "keep" else recorded
    if players[1] != expected or int(before["positions"][1]["kind"]) != int(after["positions"][1]["kind"]):
        raise RuntimeError("The native fighter pair does not match the selected mismatch answer")
    if any(int(after["positions"][seat]["frame"]) <= int(before["positions"][seat]["frame"]) for seat in (0, 1)):
        raise RuntimeError("Both native fighter samples must advance after the answer")
    if swapping != [0, 1] or drill != {"kind": "combo", "id": identifier}:
        raise RuntimeError("The drill selection or Player Swapping Off setting differs from the trial")


def kinds(sample):
    return tuple(int(sample["positions"][seat]["kind"]) for seat in (0, 1))


def qualify_index(original, current, attempted):
    # Publishing a drill re-stamps its combo, the active macros and the bound save.
    # All other index fields, including slots, loop settings and the migration receipt, stay owned by their origin.
    defaults = {"schema_version": 1, "migrated": False, "loop": {"player": 1, "cpu": 1}}
    def stable(index):
        return defaults | {k: v for k, v in index.items() if k not in ("drill", "hot", "last_used")}
    if stable(original) != stable(current):
        raise RuntimeError("An unrelated recording selection changed during the fighter choices")
    combos = {target["id"] for target in attempted}
    prior = original.get("drill")
    if prior:
        combos.add(prior["id"])
    allowed = {"macro": set(original["active"].values()), "save": {original.get("bound_save")},
               "combo": combos, "sequence": set()}
    for kind, owners in allowed.items():
        old = original.get("last_used", {}).get(kind, {})
        new = current.get("last_used", {}).get(kind, {})
        if not old.keys() <= new.keys() or any(new[key] != old.get(key) for key in new.keys() - owners):
            raise RuntimeError(f"A different {kind} file changed its last-use time")
        old_hot = original.get("hot", {}).get(kind, [])
        hot = current.get("hot", {}).get(kind, [])
        if hot != old_hot:
            ordered = sorted(new, key=lambda key: (-new[key], key))[:5]
            if not owners - {None} or hot != ordered:
                raise RuntimeError(f"The {kind} hot list changed independently of this selection")


def checkout_target(original, current, attempted, initial_pair, current_pair, switched_kind):
    qualify_index(original, current, attempted)
    drill = current.get("drill")
    if drill != original.get("drill") and drill not in attempted:
        raise RuntimeError("The active drill was not selected by this row")
    if current_pair != initial_pair and current_pair != (switched_kind, initial_pair[1]):
        raise RuntimeError(f"Unexpected fighter pair during choice checkout: {current_pair}")
    return drill


def settings(ctx):
    return json.loads(routes._fetch_settings(ctx))["menu"]


@contextmanager
def swapping_off(ctx, original):
    if original not in ([1, 0], [0, 1]):
        raise RuntimeError("Unrecognized Player Swapping setting")
    try:
        if original == [1, 0]:
            roster.swapping(ctx, False)
        yield
    finally:
        if original == [1, 0] and settings(ctx)["trio_practice"] == [0, 1]:
            roster.swapping(ctx, True)


def fighter_choices(ctx, *, switch_id=None):
    from record_other_fighter import (close_drill_view, open_qualified_drill, press_once,
                                      qualify_prior_drill, read_selection, record_index_if_present,
                                      restore_drill, restore_fighter, snapshot)

    training(ctx)
    initial = pair(ctx)
    initial_pair = kinds(initial)
    player, cpu = map(routes.fighter_entry, initial_pair)
    previous = read_selection(ctx)
    original_settings = settings(ctx)
    order = [KIRBY_ID, COMBO_1_ID]
    if previous.get("drill") == {"kind": "combo", "id": KIRBY_ID}:
        order.reverse()
    if switch_id is not None and order[1] != switch_id:
        raise RuntimeError("The starting drill cannot present both questions with Mario as the Switch donor")
    donors = {key: calibrated_combo(ctx, key, LABELS[key][0]) for key in order}
    fighters = {key: routes.fighter_entry(combo["recorded_on"]) for key, combo in donors.items()}
    if any(f["kind"] == player["kind"] for f in fighters.values()):
        raise RuntimeError("Both recorded fighters must differ from the original player")

    attempted = []
    switch_fighter = None
    results = {}
    prior_to_choice = previous
    checkout = "unchanged"
    io = routes.BridgePickerIO(ctx)

    def restore_live():
        nonlocal checkout
        snapshot(io, anchor)
        current = read_selection(ctx)
        trial = checkout_target(previous, current, attempted, initial_pair, kinds(pair(ctx)),
                                switch_fighter["kind"] if switch_fighter else None)
        if attempted:
            close_drill_view(ctx, io, anchor)
        else:
            routes._close_menu(io, time.monotonic() + 20, after=anchor)
        restore_fighter(ctx, player, cpu, switch_fighter or player)
        if attempted:
            checkout = restore_drill(ctx, io, anchor, previous, trial)
            audited = read_selection(ctx)
            checkout_target(previous, audited, attempted, initial_pair, kinds(pair(ctx)), None)
            if audited != previous:
                record_index_if_present(ctx)
        save(ctx, "drill-choices-checkout", {"restore": checkout, "prior": previous.get("drill"),
                                             "preclose": read_selection(ctx)})

    @contextmanager
    def live_checkout():
        try:
            yield
        except BaseException as failure:
            try:
                restore_live()
            except Exception as cleanup_error:
                failure.add_note(f"Fighter or drill awaits terminal checkout: {cleanup_error}")
            raise
        else:
            restore_live()

    try:
        anchor = routes._tr_current(io, time.monotonic() + 8)
        routes._wait_training_owner(io, anchor, time.monotonic() + 8, "native")
        with take(ctx, "drill-fighter-choices", 240) as cue, ExitStack() as cleanup:
            qualify_prior_drill(ctx, io, anchor, previous)
            cleanup.enter_context(swapping_off(ctx, original_settings["trio_practice"]))
            cleanup.enter_context(temporary_option(ctx, "fighter_prompt", "ON"))
            cleanup.enter_context(live_checkout())
            for choice, identifier in zip(("keep", "switch"), order, strict=True):
                fighter = fighters[identifier]
                digest = LABELS[identifier][0]
                focused = open_qualified_drill(ctx, io, anchor, identifier, prior_to_choice)
                before = pair(ctx)
                options = settings(ctx)
                if (kinds(before) != initial_pair or options["trio_practice"] != [0, 1]
                        or options["fighter_prompt"] != [1, 0]):
                    raise RuntimeError("Drill needs the original pair, Player Swapping Off and fighter prompt On")
                check_focus(focused, snapshot(io, focused))
                # Keep ownership across a lost activation acknowledgement.
                attempted.append({"kind": "combo", "id": identifier})
                prompted = press_once(ctx, io, focused)

                def answer_dispatched():
                    nonlocal switch_fighter
                    if choice == "switch":
                        switch_fighter = fighter

                fighter_question.answer(ctx, io, prompted, choice, cue, choice + "-answer",
                                        before_press=answer_dispatched)
                routes._close_menu(io, time.monotonic() + 20, after=anchor)
                routes._wait_training_owner(io, anchor, time.monotonic() + 8, "native")
                expected = player["kind"] if choice == "keep" else fighter["kind"]
                roster.settled(ctx, [expected, cpu["kind"]])
                after = pair(ctx)
                selected = read_selection(ctx)
                swapping = settings(ctx)["trio_practice"]
                verify_fighter_choice(choice, before, after, fighter["kind"], identifier,
                                      selected.get("drill"), swapping)
                qualify_index(previous, selected, attempted)
                if calibrated_combo(ctx, identifier, digest) != donors[identifier]:
                    raise RuntimeError("Answering Fighter Mismatch changed the combo source file")
                cue(choice + "-native-pair")
                results[choice] = {"id": identifier, "combo_sha256": digest, "recorded_on": donors[identifier]["recorded_on"],
                                   "before": before, "after": after, "swapping": swapping, "drill": selected["drill"]}
                prior_to_choice = selected
    finally:
        io.cursor.close()
    returned = pair(ctx)
    final = settings(ctx)
    if kinds(returned) != initial_pair or any(final[key] != original_settings[key] for key in ("fighter_prompt", "trio_practice")):
        raise RuntimeError("The original pair or fighter options did not return")
    return save(ctx, "drill-fighter-choice-proof", {"choices": results, "restored": returned,
                "capture": json.loads((Path(ctx.row_dir) / "drill-fighter-choices-take.json").read_bytes()),
                "index_checkout": checkout})


def luigi_switch(ctx):
    """Run both qualified dialog answers as Luigi, then restore the admitted fighter pair."""
    from record_drills import change
    from record_other_fighter import read_selection, restore_fighter

    training(ctx)
    original = pair(ctx)
    player, cpu = map(routes.fighter_entry, kinds(original))
    luigi = routes.fighter_entry("Luigi")
    if read_selection(ctx).get("drill") == {"kind": "combo", "id": KIRBY_ID}:
        raise RuntimeError("Kirby is already active and cannot open the required first Keep question")
    for identifier in (KIRBY_ID, COMBO_1_ID):
        calibrated_combo(ctx, identifier, LABELS[identifier][0])
    try:
        if player["kind"] != luigi["kind"]:
            change(ctx, 0, luigi["name"], cpu["kind"])
        if kinds(pair(ctx)) != (luigi["kind"], cpu["kind"]):
            raise RuntimeError("Luigi and the original CPU must be present before the two answers")
        proof = fighter_choices(ctx, switch_id=COMBO_1_ID)
    finally:
        restore_fighter(ctx, player, cpu, luigi)
    restored = pair(ctx)
    if kinds(restored) != kinds(original):
        raise RuntimeError("The original two fighters did not return after the Luigi trial")
    return save(ctx, "luigi-switch-checkout", {"original": original, "restored": restored, "answers": proof})
