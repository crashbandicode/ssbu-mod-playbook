"""Practise the recorded Mario jab link as Luigi after choosing Keep."""
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import file_bytes, index, pair, save, take, training
from record_connections import (COMBO_1_ID, DRILL_ROW, LABELS, PAGE, calibrated_combo, check_focus,
                                focus_combo, verify_combo_label)
from record_drills import change
import fighter_question
from record_fighter_choices import verify_fighter_choice
from recording_inputs import contact_setup, controls, temporary_option


ROW = "recording-other-fighter"


def check_attempt(identifier, kinds, before, hit, drill):
    if drill != {"kind": "combo", "id": identifier}:
        raise RuntimeError("The native active drill is not the selected foreign combo")
    for sample in (before, hit):
        if tuple(int(sample["positions"][seat]["kind"]) for seat in (0, 1)) != kinds:
            raise RuntimeError("Keep did not retain both fighters throughout the attempt")
    if float(hit["positions"][1]["dmg"]) <= float(before["positions"][1]["dmg"]):
        raise RuntimeError("The two physical jabs did not damage the CPU")


def jab_contact(before, after, kinds):
    a, b = (before["positions"][i] for i in (0, 1))
    c, d = (after["positions"][i] for i in (0, 1))
    dx = float(b["x"]) - float(a["x"])
    if (tuple(int(v["kind"]) for v in (a, b)) != kinds or tuple(int(v["kind"]) for v in (c, d)) != kinds
            or int(c["frame"]) <= int(a["frame"]) or c["frame"] != d["frame"] or a["frame"] != b["frame"]
            or a["y"] != b["y"] or dx * float(a["lr"]) <= 0 or dx * float(b["lr"]) >= 0
            or any(int(v["status"]) or int(v["situation"]) for v in (a, b))
            or float(d["dmg"]) <= float(b["dmg"])):
        return None
    return abs(dx)


def calibrate_jab(ctx, characters):
    kinds = tuple(routes.fighter_entry(name)["kind"] for name in characters)
    stage = routes.wait_native(ctx, lambda state: state.get("stage") == 0, fresh=("fighters",))["stage"]
    def probe(before, until):
        ctx.press(controls(ctx)["attack"], 133)
        while True:
            after = pair(ctx)
            reach = jab_contact(before, after, kinds)
            if reach is not None:
                return save(ctx, "foreign-jab-calibration", {"characters": characters, "stage_id": stage,
                            "build": ctx.runner.plan["target"]["plugin"], "before": before, "hit": after,
                            "separation": reach, "attack_ms": 133})
            if time.monotonic() >= until or int(after["positions"][0]["status"]) == 0:
                return None
    return contact_setup(ctx, characters, face_target=True, probe=probe)["separation"]


def restore_fighter(ctx, original, cpu, trial):
    current = pair(ctx)["positions"]
    kinds = tuple(int(current[seat]["kind"]) for seat in (0, 1))
    if kinds == (original["kind"], cpu["kind"]):
        return
    if kinds != (trial["kind"], cpu["kind"]):
        raise RuntimeError(f"Unexpected fighter pair before drill checkout: {kinds}")
    change(ctx, 0, original["name"], cpu["kind"])


def record_index_if_present(ctx):
    if file_bytes(ctx, "recording-index.json", missing=True) is not None:
        batch.index_receipt(ctx, Path(ctx.row_dir).name)


def snapshot(io, anchor):
    current = routes._tr_current(io, time.monotonic() + 8)
    routes.native_picker.same_epoch(anchor, current, in_flight=True)
    return current


def press_once(ctx, io, before):
    """Require one acknowledged menu A and never repeat an unconfirmed dispatch."""
    wanted = routes.native_picker.number(before, "ack") + 1
    until = time.monotonic() + 8
    ctx.press("a", 88)
    while time.monotonic() < until:
        after = routes._tr_current(io, until)
        routes.native_picker.same_epoch(before, after, in_flight=True)
        value = routes.native_picker.number(after, "ack")
        if value == wanted and after.values["ack.result"] == "handled":
            return after
        if value != wanted - 1:
            break
    raise RuntimeError("The native menu A did not receive exactly one handled acknowledgement")


def open_qualified_drill(ctx, io, anchor, identifier, expected_selection):
    """Follow an independently named selected card into its read-only file actions."""
    digest, _ = LABELS[identifier]
    calibrated_combo(ctx, identifier, digest)
    before_index = file_bytes(ctx, "recording-index.json", missing=True)
    if decode_selection(before_index) != expected_selection:
        raise RuntimeError("The recording index differs from the admitted selection")
    expected = focus_combo(ctx, identifier)
    selected = snapshot(io, anchor)
    fields = {"open": "1", "page": "recording", "depth": "0", "list": PAGE,
              "list.index": expected["list.index"], "list.count": expected["list.count"],
              "recording.page.role": "player", "ack": expected["ack"]}
    if any(selected.values.get(key) != value for key, value in fields.items()):
        raise RuntimeError("The native player combo row lost its observed focus")
    routes._wait_training_owner(io, selected, time.monotonic() + 8, "tr.menu")
    selected = verify_combo_label(ctx, io, selected, identifier, "page")
    actions = press_once(ctx, io, selected)
    if any(actions.values.get(key) != value for key, value in DRILL_ROW.items()):
        raise RuntimeError("The acknowledged file open did not focus the native Drill action")
    # The released Mario file exposes its exact name in the breadcrumb even when its footer is stale.
    # For the qualified Kirby restore, the selected-name proof and exact A provide file identity.
    if identifier == COMBO_1_ID:
        actions = verify_combo_label(ctx, io, actions, identifier, "file-crumb")
    calibrated_combo(ctx, identifier, digest)
    if file_bytes(ctx, "recording-index.json", missing=True) != before_index:
        raise RuntimeError("The native index changed while qualifying the drill")
    routes._wait_training_owner(io, actions, time.monotonic() + 8, "tr.menu")
    current = snapshot(io, actions)
    check_focus(actions, current)
    return current


def decode_selection(raw):
    return json.loads(raw) if raw is not None else {"active": {"player": None, "cpu": None}}


def read_selection(ctx):
    return decode_selection(file_bytes(ctx, "recording-index.json", missing=True))


def close_drill_view(ctx, io, anchor):
    before = snapshot(io, anchor)
    if before.values["open"] == "1":
        until = time.monotonic() + 8
        choice, observed, proof = fighter_question.observed(ctx, io, before, until, "checkout-fighter-answer")
        if choice is None and proof.get("panel"):
            raise RuntimeError("Cannot dismiss an unidentified native panel during checkout")
        if choice in ("keep", "switch"):
            check_focus(observed, snapshot(io, anchor))
            ctx.press("b", 88)
            after = snapshot(io, anchor)
            if after.values["open"] == "1":
                active, _, _ = fighter_question.observed(ctx, io, after, until, "checkout-answer-cancelled")
                if active is not None:
                    raise RuntimeError("The native fighter question still owns the controls after B")
    routes._close_menu(io, time.monotonic() + 20, after=anchor)


def qualify_prior_drill(ctx, io, anchor, previous):
    prior = previous.get("drill")
    if prior is None:
        rows = ctx.runner.plan.get("rows", ())
        if not any(row["id"] == Path(ctx.row_dir).name and row["on"] == ctx.on and
                   {"path": "recording-index.json", "restore": "baseline"} in row.get("footprint", ())
                   for row in rows):
            raise RuntimeError("No declared terminal checkout for restoring the original empty drill")
        return
    if prior["kind"] != "combo" or prior["id"] not in LABELS:
        raise RuntimeError("The existing active drill cannot be qualified for live restoration")
    try:
        open_qualified_drill(ctx, io, anchor, prior["id"], previous)
    finally:
        routes._close_menu(io, time.monotonic() + 20, after=anchor)


def restore_drill(ctx, io, anchor, previous, trial):
    current = read_selection(ctx)
    if current["active"] != previous["active"]:
        raise RuntimeError("The active recording roles changed during the drill row")
    prior = previous.get("drill")
    if current.get("drill") == prior:
        return "unchanged"
    if current.get("drill") != trial:
        raise RuntimeError("The current drill differs from the row's selected file")
    if prior is None:
        # v0.5.3 offers no Clear Drill action. A current drill must never be deleted to clear it.
        return "closed-title recording-index baseline"
    with temporary_option(ctx, "fighter_prompt", "OFF"):
        focused = open_qualified_drill(ctx, io, anchor, prior["id"], current)
        press_once(ctx, io, focused)
        routes._close_menu(io, time.monotonic() + 20, after=anchor)
        restored = read_selection(ctx)
        if restored.get("drill") != prior or restored["active"] != previous["active"]:
            raise RuntimeError("The prior drill or original recording roles were not restored")
    return "native prior drill"


def exercise(ctx, io, anchor, identifier, combo, selection):
    links = combo["links"]
    initial = pair(ctx)
    p1, cpu = (routes.fighter_entry(initial["positions"][seat]["kind"]) for seat in (0, 1))
    luigi = routes.fighter_entry("Luigi")
    trial = {"kind": "combo", "id": identifier}
    activated = False
    checkout = "unchanged"

    def restore_live():
        nonlocal checkout
        snapshot(io, anchor)
        try:
            if activated:
                close_drill_view(ctx, io, anchor)
            else:
                routes._close_menu(io, time.monotonic() + 20, after=anchor)
            restore_fighter(ctx, p1, cpu, luigi)
            if activated:
                checkout = restore_drill(ctx, io, anchor, selection, trial)
                save(ctx, "foreign-drill-checkout", {"restore": checkout, "prior_drill": selection.get("drill")})
        finally:
            if activated:
                record_index_if_present(ctx)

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

    with take(ctx, "other-fighter-drill", 240) as cue, ExitStack() as cleanup:
        qualify_prior_drill(ctx, io, anchor, selection)
        cleanup.enter_context(temporary_option(ctx, "combo_helper", "ON"))
        cleanup.enter_context(temporary_option(ctx, "combo_after", "Keep playing"))
        cleanup.enter_context(temporary_option(ctx, "fighter_prompt", "ON"))
        cleanup.enter_context(live_checkout())
        if p1["kind"] != luigi["kind"]:
            change(ctx, 0, "Luigi", cpu["kind"])
        # Set up contact before accepting the drill. A reset afterwards can reset the grade state.
        characters = ("Luigi", cpu["name"])
        reach = calibrate_jab(ctx, characters)
        ready = contact_setup(ctx, characters, face_target=True, measured_reach=reach)
        focused = open_qualified_drill(ctx, io, anchor, identifier, selection)
        activated = True  # Cleanup owns this attempt even if the transport or bridge loses its acknowledgement.
        prompted = press_once(ctx, io, focused)
        fighter_question.answer(ctx, io, prompted, "keep", cue, "keep-current-luigi")
        routes._close_menu(io, time.monotonic() + 20, after=anchor)
        drill = index(ctx).get("drill")
        if drill != trial or calibrated_combo(ctx, identifier) != combo:
            raise RuntimeError("The kept drill differs from the qualified combo before the attack")
        cue("foreign-drill-ready", still=True)
        attack = controls(ctx)["attack"]
        ctx.play("two-jabs-" + attack, among=("two-jabs-a", "two-jabs-x", "two-jabs-y"))
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            hit = pair(ctx)
            if float(hit["positions"][1]["dmg"]) > float(ready["positions"][1]["dmg"]):
                break
        else:
            raise RuntimeError("Luigi's two-jab attempt did not make native contact")
        check_attempt(identifier, (luigi["kind"], cpu["kind"]), ready, hit, drill)
        graded = index(ctx)
        if graded.get("drill") != trial or graded["active"] != selection["active"]:
            raise RuntimeError("The grade changed the active recording roles or lost the drill")
        time.sleep(.65)  # The original combo grade row lets the two-hit grade settle here.
        cue("foreign-drill-grade", still=True)
    restored = pair(ctx)
    if any(int(restored["positions"][seat]["kind"]) != original["kind"] for seat, original in enumerate((p1, cpu))):
        raise RuntimeError("Original fighter roster was not restored")
    return save(ctx, "foreign-drill-proof", {"id": identifier, "name": combo["name"], "recorded_on": "Mario",
                "kept": "Luigi", "grade_link": links[0], "before": ready, "hit": hit, "original_roster": initial,
                "restored_roster": restored, "index_before": selection, "index_at_grade": graded,
                "index_preclose": read_selection(ctx), "restore": checkout,
                "review": "At keep-current-luigi confirm Fighter Mismatch and Keep. At foreign-drill-ready and "
                          "foreign-drill-grade read the named Mario combo and its actual 1-link attempt on Luigi."})


def other_fighter(ctx, identifier=None, sha256=None):
    training(ctx)
    identifier = identifier or batch.load(ctx)["roles"]["combo"]
    combo = calibrated_combo(ctx, identifier, sha256)
    links = combo["links"]
    if (combo["recorded_on"] != "Mario" or len(links) != 1 or
            (links[0]["from"], links[0]["to"], links[0]["from_shown"]["variant"], links[0]["to_shown"]["variant"])
            != ("jab", "jab", 1, 2)):
        raise RuntimeError("The admitted drill is not the pad-authored Mario Jab 1 to Jab 2")
    selection = read_selection(ctx)
    if selection.get("drill") == {"kind": "combo", "id": identifier}:
        raise RuntimeError("The combo is already active; selecting it again does not request Fighter Mismatch")
    io = routes.BridgePickerIO(ctx)
    try:
        anchor = routes._tr_current(io, time.monotonic() + 8)
        routes._wait_training_owner(io, anchor, time.monotonic() + 8, "native")
        return exercise(ctx, io, anchor, identifier, combo, selection)
    finally:
        io.cursor.close()
