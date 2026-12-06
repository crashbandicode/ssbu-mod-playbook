"""Move a pad-recorded start, play from the same reset, undo and replay."""
from contextlib import ExitStack
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, set_role, take, training
from record_file import macros, restore_active as restore_roles
from record_notices import owned_bytes
from record_playback import loop, same_f32
from record_take import output_ids, set_popup_role
from recording_inputs import focus_option, temporary_option


ROW = "recording-edit-placement"
ROLES = {"p1": "player", "cpu": "cpu"}
SPOT = {"place.phase": "pages", "place.page": "spot", "place.edit": "p1", "place.recorded": "p1"}
IDLE = {"place.phase": "idle", "recording.capture.role": "", "playback.indicator": ""}
CLOSED = {"open": "0", "recording.popup.open": "0"}
LOOP_TO_ONE = (2, 3, 5, 10, "infinite", 1)


def check_step(before, after, dx):
    p, q = before["place.p1"].split(), after["place.p1"].split()
    if (before["place.cpu"] != after["place.cpu"] or p[0] != q[0] or p[2:] != q[2:]
            or not same_f32(float(p[1]) + dx, q[1])):
        raise RuntimeError(f"Expected one P1-only step {dx}: {before['place.p1']} to {after['place.p1']}")


def check_replay(before, after, dx):
    for phase in ("reset", "play"):
        for seat in (0, 1):
            a, b = (sample[phase]["positions"][seat] for sample in (before, after))
            for key in ("kind", "x", "y", "lr", "dmg"):
                delta = dx if (phase, seat, key) == ("play", 0, "x") else 0
                if not same_f32(float(a[key]) + delta, b[key]):
                    raise RuntimeError(f"{phase} seat {seat}: expected {key}={a[key]} + {delta}, got {b[key]}")


def reset(ctx):
    ctx.play("quick-reset")
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        snap = pair(ctx)
        a, b = (snap["positions"][i] for i in (0, 1))
        if (float(a["x"]) < 0 < float(b["x"]) and a["frame"] == b["frame"]
                and all(int(s["status"]) == int(s["situation"]) == 0 and float(s["dmg"]) == 0 for s in (a,b))):
            return snap
    raise RuntimeError("Quick Reset did not return both fighters to their grounded idle positions")


def neutral(recording):
    return bool(recording.get("frames")) and all(f["buttons"] in (0, 0x8000) and
        not any(f[a] for a in ("lstick_x", "lstick_y", "rstick_x", "rstick_y")) for f in recording["frames"])


def interior(saved, initial):
    player, cpu = saved["player"], saved["cpu"]
    p, c = (initial["positions"][i] for i in (0, 1))
    return (player["fighter_kind"] == int(p["kind"]) and cpu["fighter_kind"] == int(c["kind"])
            and player["x"] + 5 < float(p["x"]) and same_f32(cpu["x"], c["x"])
            and player["situation_kind"] == cpu["situation_kind"] == 0)


def index_doc(raw):
    """Apply the pinned native index's defaults before comparing a transition."""
    def unique(items):
        doc = dict(items)
        if len(doc) != len(items):
            raise RuntimeError("Recording index contains duplicate fields")
        return doc

    doc = json.loads(raw, object_pairs_hook=unique) if raw is not None else {}
    if not isinstance(doc, dict) or type(doc.get("schema_version", 1)) is not int or doc.get("schema_version", 1) != 1:
        raise RuntimeError("Placement requires a native recording index")
    kinds = ("macro", "save", "sequence", "combo")
    normalized = {
        "schema_version": 1, "migrated": False, "bound_save": None, "drill": None, "migration": None,
        "chord_notice_seen": False, "slots": [None] * 5, **doc,
    }
    for field, defaults in (
            ("active", {"player": None, "cpu": None}), ("loop", {"player": 1, "cpu": 1}),
            ("hot", {kind: [] for kind in kinds}), ("last_used", {kind: {} for kind in kinds})):
        if not isinstance(doc.get(field, {}), dict):
            raise RuntimeError(f"Invalid recording index {field}")
        normalized[field] = {**defaults, **doc.get(field, {})}
    return normalized


def admitted_index(ctx):
    raw = file_bytes(ctx, batch.INDEX, missing=True)
    current = hashlib.sha256(raw).hexdigest() if raw is not None else None
    recorded = batch.load(ctx)["files"].get(batch.INDEX, {})
    expected = recorded["preclose_sha"] if "preclose_sha" in recorded else batch.originals(ctx).get(batch.INDEX)
    if current != expected:
        batch.protect_pre_dispatch(ctx, batch.INDEX, raw)
        raise RuntimeError("Placement index differs from its last verified bytes")
    return raw, index_doc(raw)


def apply_index_uses(expected, actual, updates):
    """Verify the exact native uses and the resulting hot lists on one clock."""
    stamp = None
    for (kind, identifier), offset in updates.items():
        observed = actual["last_used"].get(kind, {}).get(identifier)
        if (type(observed) is not int or not offset <= observed < 2**64
                or (stamp is not None and observed != min(stamp + offset, 2**64 - 1))):
            raise RuntimeError("Placement index has unexpected native use timestamps")
        stamp = observed - offset if stamp is None else stamp
        expected["last_used"][kind][identifier] = observed
    for kind in {kind for kind, _ in updates}:
        uses = expected["last_used"][kind]
        expected["hot"][kind] = sorted(uses, key=lambda item: (-uses[item], item))[:5]


def confirm_index(ctx, before, *, recording=None, loop_count=None, notice=False, restore=None, label=ROW):
    raw = file_bytes(ctx, batch.INDEX, missing=True)
    if raw is None:
        raise RuntimeError("No recording index after the native placement action")
    validate_index(raw, before, recording=recording, loop_count=loop_count, notice=notice, restore=restore)
    return batch.index_receipt(ctx, label, expected=raw)


def validate_index(raw, before, *, recording=None, loop_count=None, notice=False, restore=None):
    """Check the whole native transition without publishing a custody receipt."""
    current = index_doc(raw)
    expected = deepcopy(before)
    updates = {}
    if notice or recording is not None:
        expected["chord_notice_seen"] = True
    if recording is not None:
        key, start = recording
        expected["active"]["player"] = key
        updates = {("save", start): 0, ("macro", key): 2}
    if loop_count is not None:
        expected["loop"]["player"] = loop_count
    if restore is not None and restore != expected["active"]:
        expected["active"] = restore
        drill = expected["drill"]
        # Set active republishes the already verified bindings with one timestamp.
        selection = (("macro", restore["player"], 0), ("macro", restore["cpu"], 1),
                     ("save", expected["bound_save"], 2))
        updates = {(kind, identifier): offset for kind, identifier, offset in selection if identifier is not None}
        if drill is not None:
            updates[drill["kind"], drill["id"]] = 3
    apply_index_uses(expected, current, updates)
    if json.dumps(current, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise RuntimeError("Recording index changed outside the qualified placement action")
    return current


def restore_active(ctx, key, original, *, io, anchor, start=None):
    raw = file_bytes(ctx, "recording-index.json", missing=True)
    current = {"player": None, "cpu": None} if raw is None else json.loads(raw)["active"]
    if current == original:
        return
    if current != {**original, "player": key}:
        raise RuntimeError("The recording roles changed outside the placement fixture")
    macro_path = f"macros/{key}.json"
    if start is not None and macro_path not in batch.shared_owners(ctx):
        # A lost acknowledgement may finish Record before the normal readback.
        paths = (macro_path, f"macros/{key}.pos", f"saves/{start}.json")
        journal = batch.load(ctx)["files"]
        originals = batch.originals(ctx)
        if any(journal.get(path, {}).get("row") != ROW or path in originals for path in paths):
            raise RuntimeError("The stranded recording does not match the placement reservation")
        retained = {path: file_bytes(ctx, path) for path in paths}
        macro = json.loads(retained[macro_path])
        if not neutral(macro) or macro.get("start_save") != start or not retained[paths[1]]:
            raise RuntimeError("The stranded recording does not match the stationary placement fixture")
        batch.readback(ctx, paths, expected=retained)
    # Only this reserved, newly recorded macro may be displaced.
    owned_bytes(ctx, macro_path)
    if index(ctx)["active"] != current:
        raise RuntimeError("The recording roles changed before cleanup")
    picker_menu(io, anchor, **CLOSED, **IDLE)
    restore_roles(ctx, original)


def stationary(ctx, cleanup, baseline, io, anchor):
    raw, before = admitted_index(ctx)
    previous = before["active"]
    old = previous.get("player")
    if old and f"macros/{old}.json" in batch.shared_owners(ctx):
        payload = json.loads(owned_bytes(ctx, f"macros/{old}.json"))
        start = payload.get("start_save")
        if start and neutral(payload) and f"saves/{start}.json" in batch.shared_owners(ctx):
            if interior(json.loads(owned_bytes(ctx, f"saves/{start}.json")), baseline):
                return old, start

    cleanup.enter_context(temporary_option(ctx, "recording_crop", "Off"))
    originals = batch.originals(ctx)
    key, start = output_ids(ctx, originals)
    paths = [f"macros/{key}.json", f"macros/{key}.pos", f"saves/{start}.json"]
    reserved = paths + ([batch.INDEX] if raw is None else [])
    batch.reserve(ctx, ROW, reserved, originals)
    cleanup.callback(restore_active, ctx, key, previous, io=io, anchor=anchor, start=start)
    # Record on the left platform. The picker will put the disposable baseline seven units left
    # of this stock reset, so even the measured five-unit edit has a distinct playback start.
    baseline = reset(ctx)
    batch.reserve(ctx, ROW, reserved, originals)
    try:
        ctx.play("record-player")
        menu(ctx, **{"recording.capture.role": "player"})
        first = pair(ctx)["frame"]
        deadline = time.monotonic() + 12
        while pair(ctx)["frame"] - first < 240:
            if time.monotonic() >= deadline:
                raise RuntimeError("The stationary recording did not span 240 native frames")
    finally:
        if menu(ctx)["recording.capture.role"] == "player":
            ctx.play("record-player")
    menu(ctx, **{"recording.capture.role": ""})

    def qualify_take(files):
        macro, saved = (json.loads(files[paths[i]]) for i in (0, 2))
        reset_start = all(same_f32(saved[role]["x"], baseline["positions"][seat]["x"])
                          for seat, role in ((0, "player"), (1, "cpu")))
        if (not neutral(macro) or not files[paths[1]] or macro.get("start_save") != start
                or not macro.get("start_save_on", True) or not reset_start
                or index(ctx)["active"] != {**previous, "player": key}):
            raise RuntimeError("Native take did not save an active, stationary macro at the reset")
        picker_menu(io, anchor, **CLOSED, **IDLE)

    files = batch.readback(ctx, paths, validate=qualify_take)
    confirm_index(ctx, before, recording=(key, start))
    saved = json.loads(files[paths[2]])
    # The native picker stores the terrain surface; a newly recorded grounded body stores its settled Y.
    # Establish and retain the disposable fixture's canonical surface before the first measured playback.
    canonical, _ = edit(ctx, key, paths[2], -1, steps=7, surface_y=True)
    surface = json.loads(canonical)
    check_saved_move(saved, surface, -7, surface_y=True)
    if not interior(surface, baseline):
        raise RuntimeError("The qualified fixture did not start on the left of the reset")
    save(ctx, "placement-fixture", {"raw": saved, "baseline": surface, "macro": key,
             "raw_sha": hashlib.sha256(files[paths[2]]).hexdigest(),
             "baseline_sha": hashlib.sha256(canonical).hexdigest()})
    return key, start


def check_saved_move(before, after, dx, *, surface_y=False):
    expected = {**before, "player": dict(before["player"])}
    if not same_f32(float(before["player"]["x"]) + dx, after["player"]["x"]):
        raise RuntimeError("The written P1 X does not equal the observed picker displacement")
    expected["player"]["x"] = after["player"]["x"]
    if surface_y:
        expected["player"]["y"] = after["player"]["y"]
    if expected != after:
        raise RuntimeError("The native write changed unrelated saved data")


def replay(ctx, saved, cue, name, *, key):
    initial = reset(ctx)
    _, before = admitted_index(ctx)
    if before["active"]["player"] != key:
        raise RuntimeError("The active player recording differs from the placement fixture")
    ctx.play("play-player")
    menu(ctx, **{"playback.indicator": "player"})
    observed = pair(ctx)
    for seat, role in ((0, "player"), (1, "cpu")):
        body = observed["positions"][seat]
        if (not same_f32(body["x"], saved[role]["x"]) or int(body["kind"]) != saved[role]["fighter_kind"]
                or not same_f32(body["lr"], saved[role]["lr"]) or int(body["situation"]) != 0):
            raise RuntimeError(f"{name}: seat {seat} did not play at its saved start: {body}")
    if same_f32(initial["positions"][0]["x"], observed["positions"][0]["x"]):
        raise RuntimeError(f"{name}: playback start was indistinguishable from the reset")
    cue(name, still=True)
    menu(ctx, **{"playback.indicator": ""})
    if not before["chord_notice_seen"]:
        confirm_index(ctx, before, notice=True)
    return {"reset": initial, "play": observed}


def check_active_target(ctx, key, linked):
    active = index(ctx)
    if active["active"].get("player") != key:
        raise RuntimeError("The active player recording differs from the placement fixture")
    if active.get("bound_save") == linked or key in active.get("slots", ()):
        raise RuntimeError("Placement cannot edit a bound save or a macro in a playback slot")


def placement_target(ctx, key, start_path, *, picker=False):
    # The native action opens the popup role's active macro, by ID, even from the full menu.
    state = menu(ctx)
    if picker:
        if (state["place.phase"], state["place.page"], state["place.edit"]) != ("pages", "spot", "p1"):
            raise RuntimeError("The native picker is not editing the P1 spot")
    elif state["recording.popup.role"] != "player":
        raise RuntimeError("The open recording menu does not own the player role")
    macro = json.loads(owned_bytes(ctx, f"macros/{key}.json"))
    linked = macro.get("start_save")
    if ("recordings" in macro or not linked or start_path != f"saves/{linked}.json"
            or not macro.get("start_save_on", True)):
        raise RuntimeError("Active recording does not enable the specified run-owned start")
    if any(other != key and item.get("start_save") == linked for other, item in macros(ctx).items()):
        raise RuntimeError("Another recording shares this start save")
    check_active_target(ctx, key, linked)
    absent_transaction_files(ctx, start_path, pre_dispatch=True)
    return owned_bytes(ctx, start_path)


def absent_transaction_files(ctx, start_path, *, pre_dispatch=False):
    originals = batch.originals(ctx)
    occupied = []
    for suffix in (".bak", ".tmp"):
        sidecar = start_path + suffix
        existing = None if sidecar in originals else file_bytes(ctx, sidecar, missing=True)
        if sidecar in originals or existing is not None:
            if pre_dispatch and existing is not None:
                batch.protect_pre_dispatch(ctx, sidecar, existing)
            occupied.append(sidecar)
    if occupied:
        raise RuntimeError("Placement cannot overwrite the existing save transaction file " + ", ".join(occupied))


def reserve_transaction_files(ctx, start_path):
    paths = (start_path + ".bak", start_path + ".tmp")
    batch.reserve(ctx, ROW, paths, batch.originals(ctx))


def picker_menu(io, anchor=None, **expected):
    end = time.monotonic() + 8
    while True:
        current = routes._tr_current(io, end)
        if anchor is not None:
            routes.native_picker.same_epoch(anchor, current, in_flight=True)
        if all(current.values.get(name) == value for name, value in expected.items()):
            return current
        if time.monotonic() >= end:
            raise RuntimeError(f"Placement expected {expected}, observed {current.values}")
        io.ctx.check_stop()


def ask_target(ctx, io, anchor, start_path, saved):
    name = saved["name"]
    hashes = {**batch.originals(ctx), **batch.shared_owners(ctx)}
    for path, expected in hashes.items():
        if path != start_path and path.startswith("saves/") and path.endswith(".json"):
            raw = file_bytes(ctx, path)
            if hashlib.sha256(raw).hexdigest() != expected:
                raise RuntimeError(f"Save differs from the admitted inventory: {path}")
            if json.loads(raw)["name"] == name:
                raise RuntimeError(f"Placement cannot distinguish the native save title {name!r}")
    body = (f"{name} · 1 macro starts here\n> Change it for its macro\n"
            "  Copy it for this macro\n↑ ↓ choose · A next · B cancel")
    return picker_menu(io, anchor, **{"place.phase": "pages", "place.page": "ask", "place.edit": "p1",
                                     "place.recorded": "p1", "notice.header": "Change placement",
                                     "notice.body": body})


def edit(ctx, key, start_path, direction, steps=5, *, surface_y=False):
    io = routes.BridgePickerIO(ctx)
    try:
        origin = picker_menu(io, **CLOSED, **IDLE)
        try:
            focus_option(ctx, "fighter_prompt")
            ctx.press("down", 88)
            picker_menu(io, origin, open="1", page="recording", row="Change placement")
            original = placement_target(ctx, key, start_path)
            anchor = picker_menu(io, origin, open="1", page="recording", row="Change placement",
                                 **{"recording.popup.role": "player", "place.phase": "idle"})
        except Exception as error:
            try:
                state = picker_menu(io, origin, **IDLE).values
                if state["open"] == "1" and state["page"] == "recording":
                    routes.tr_close(ctx)
            except Exception as cleanup_error:
                error.add_note(f"Closing the recording menu: {cleanup_error}")
            raise
        opened = False
        try:
            ctx.press("a", 88)
            opened = True
            return write_picker(ctx, io, anchor, key, start_path, original, direction, steps, surface_y)
        except Exception as error:
            try:
                cancel_picker(ctx, io, anchor, opening=not opened)
            except Exception as cleanup_error:
                error.add_note(f"Native picker cancellation: {cleanup_error}")
            raise
    finally:
        io.cursor.close()


def cancel_picker(ctx, io, anchor, *, opening=False):
    state = picker_menu(io, anchor).values
    if opening:
        # A missing pad ACK can precede the work queue's first visible picker page.
        until = time.monotonic() + 2
        while state["place.phase"] == "idle" and time.monotonic() < until:
            time.sleep(.05)
            state = picker_menu(io, anchor).values
        if state["place.phase"] == "idle":
            raise RuntimeError("Opening input did not leave a verified picker to cancel")
    if state["place.phase"] == "idle":
        return
    if state["place.phase"] != "pages" or state["place.edit"] != "p1" or state["place.recorded"] != "p1":
        raise RuntimeError("The owned P1 placement picker is no longer active")
    if state["place.page"] == "spot":
        ctx.press("b", 88)
        state = picker_menu(io, anchor, **{"place.page": "where", "place.edit": "p1",
                                          "place.recorded": "p1"}).values
    if state["place.page"] not in ("ask", "where"):
        raise RuntimeError("Unexpected page during placement cancellation")
    ctx.press("b", 88)
    picker_menu(io, anchor, **{"place.phase": "idle"})


def write_picker(ctx, io, anchor, key, start_path, original, direction, steps, surface_y):
    saved = json.loads(original)
    question = ask_target(ctx, io, anchor, start_path, saved)
    ctx.press("a", 88)
    picker_menu(io, question, **{"place.page": "where", "place.edit": "p1", "place.recorded": "p1"})
    ctx.press("a", 88)
    snap = picker_menu(io, question, **SPOT).values
    for seat, role in (("p1", "player"), ("cpu", "cpu")):
        if not same_f32(snap[f"place.{seat}"].split()[1], saved[role]["x"]):
            raise RuntimeError(f"Native picker {seat} started at a different save position")
    points = [snap["place.p1"]]
    for _ in range(steps):
        # The qualified segment held each direction for two 60 Hz polls.
        ctx.press("right" if direction == 1 else "left", 33)
        time.sleep(.15)
        after = picker_menu(io, question, **SPOT).values
        check_step(snap, after, direction)
        snap = after
        points.append(snap["place.p1"])
    if placement_target(ctx, key, start_path, picker=True) != original:
        raise RuntimeError("Linked Save changed while the picker was open")
    macro_path, track_path = f"macros/{key}.json", f"macros/{key}.pos"
    macro, track = (owned_bytes(ctx, path) for path in (macro_path, track_path))
    if not track or json.loads(macro).get("start_save") != Path(start_path).stem:
        raise RuntimeError("Placement lost the verified macro link or position track")
    reserve_transaction_files(ctx, start_path)
    # Retain exact pre-write bytes separately from the game profile and terminal ownership journal.
    archive = Path(ctx.row_dir) / ("placement-before-" + hashlib.sha256(original).hexdigest() + ".json")
    archive.write_bytes(original)
    if archive.read_bytes() != original:
        raise RuntimeError("Placement archive differs from the original Save")
    save(ctx, "placement-input-" + hashlib.sha256(original).hexdigest(), {
        "macro": key, "start": start_path, "macro_sha": hashlib.sha256(macro).hexdigest(),
        "track_sha": hashlib.sha256(track).hexdigest(), "ask": question.block,
        "spot": {field: snap[field] for field in ("place.p1", "place.cpu")},
    })
    absent_transaction_files(ctx, start_path, pre_dispatch=True)
    check_active_target(ctx, key, Path(start_path).stem)
    picker_menu(io, question, **SPOT, **{field: snap[field] for field in ("place.p1", "place.cpu")})

    try:
        ctx.press("plus", 88)
    except Exception as error:
        # An acknowledged native completion and matching bytes can settle a lost pad ACK.
        try:
            confirm_write(ctx, io, question, key, start_path, saved, direction * steps, surface_y, points[-1], macro, track)
        except Exception as recovery:
            error.add_note(f"Placement write could not be reconciled: {recovery}")
        raise
    raw = confirm_write(ctx, io, question, key, start_path, saved, direction * steps, surface_y, points[-1], macro, track)
    return raw, points


def confirm_write(ctx, io, question, key, start_path, saved, dx, surface_y, point, macro, track):
    picker_menu(io, question, **{"place.phase": "idle", "notice.header": "Change placement",
                                "notice.body": f"Saved · {saved['name']} · 1 macro starts here"})
    raw = file_bytes(ctx, start_path)
    written = json.loads(raw)
    player = written["player"]
    check_saved_move(saved, written, dx, surface_y=surface_y)
    _, px, py, *_ = point.split()
    if not same_f32(player["x"], px) or not same_f32(player["y"], py):
        raise RuntimeError("The native save differs from the last P1 picker coordinates")
    check_active_target(ctx, key, Path(start_path).stem)
    if owned_bytes(ctx, f"macros/{key}.json") != macro or owned_bytes(ctx, f"macros/{key}.pos") != track:
        raise RuntimeError("The active macro or position track changed during placement")
    absent_transaction_files(ctx, start_path)
    batch.readback(ctx, [start_path], expected={start_path: raw})
    return raw


def restore_popup_role(ctx, role, io, anchor):
    state = picker_menu(io, anchor, **IDLE).values
    if state["recording.popup.open"] == "1":
        set_role(ctx, role)
        ctx.press("b", 100)
        picker_menu(io, anchor, **CLOSED, **IDLE, **{"place.role": {"player": "p1", "cpu": "cpu"}[role]})
    elif ROLES[state["place.role"]] != role:
        training(ctx)
        picker_menu(io, anchor, **CLOSED, **IDLE)
        set_popup_role(ctx, role)


def restore_loop(ctx, prior, io, anchor):
    current = index(ctx)["loop"]["player"]
    if current == prior:
        return
    # v0.5.3 cycles these native marks with X. A lost ACK can strand an intermediate mark.
    if prior not in LOOP_TO_ONE or current not in LOOP_TO_ONE[LOOP_TO_ONE.index(prior) + 1:]:
        raise RuntimeError("The player loop changed outside the placement row")
    state = picker_menu(io, anchor, **IDLE).values
    if state["recording.popup.open"] == "1":
        if state["recording.popup.role"] != "player":
            raise RuntimeError("The player loop popup changed role during the placement row")
        ctx.press("b", 88)
    training(ctx)
    picker_menu(io, anchor, **CLOSED, **IDLE)
    loop(ctx, "player", prior)


def placement(ctx):
    training(ctx)
    settings = json.loads(routes._fetch_settings(ctx))["menu"]
    with ExitStack() as cleanup, take(ctx, "recorded-start-placement", 240) as cue:
        io = routes.BridgePickerIO(ctx)
        cleanup.callback(io.cursor.close)
        anchor = picker_menu(io, **CLOSED, **IDLE)
        previous = ROLES[anchor.values["place.role"]]
        _, initial_index = admitted_index(ctx)
        initial = reset(ctx)
        cleanup.callback(restore_popup_role, ctx, previous, io, anchor)
        set_popup_role(ctx, "player")
        if settings.get("shared_start_save", [1])[0] != 1:
            cleanup.enter_context(temporary_option(ctx, "shared_start_save", "Prompt"))
        key, start = stationary(ctx, cleanup, initial, io, anchor)
        path = f"saves/{start}.json"
        original = owned_bytes(ctx, path)
        macro = owned_bytes(ctx, f"macros/{key}.json")
        _, before_loop = admitted_index(ctx)
        prior_loop = before_loop["loop"]["player"]
        cleanup.callback(restore_loop, ctx, prior_loop, io, anchor)
        picker_menu(io, anchor, **CLOSED, **IDLE)
        if loop(ctx, "player", 1) != prior_loop:
            raise RuntimeError("The player loop changed before its placement action")
        if prior_loop != 1:
            confirm_index(ctx, before_loop, loop_count=1)
        before = replay(ctx, json.loads(original), cue, "original-play", key=key)
        failure = None
        try:
            changed, moved = edit(ctx, key, path, 1)
            altered = json.loads(changed)
            check_saved_move(json.loads(original), altered, 5)
            after = replay(ctx, altered, cue, "edited-play", key=key)
            check_replay(before, after, 5)
        except Exception as error:
            failure = error
            raise
        finally:
            try:
                current = file_bytes(ctx, path)
                if current == original:
                    restored, undone = original, []
                else:
                    # Undo only a write positively witnessed and claimed for this Save.
                    if owned_bytes(ctx, path) != current:
                        raise RuntimeError("Edited Save changed before undo")
                    check_saved_move(json.loads(original), json.loads(current), 5)
                    training(ctx)
                    picker_menu(io, anchor, **CLOSED, **IDLE)
                    restored, undone = edit(ctx, key, path, -1)
            except Exception as error:
                if failure is None:
                    raise
                failure.add_note(f"Placement undo handed back for terminal checkout: {error}")
        if restored != original or owned_bytes(ctx, f"macros/{key}.json") != macro:
            raise RuntimeError("Undo did not restore the complete original start save and keep its macro")
        final = replay(ctx, json.loads(restored), cue, "restored-play", key=key)
        check_replay(before, final, 0)
        _, before_cleanup = admitted_index(ctx)
    if prior_loop != before_cleanup["loop"]["player"] or initial_index["active"] != before_cleanup["active"]:
        confirm_index(ctx, before_cleanup, loop_count=prior_loop, restore=initial_index["active"])
    else:
        raw, _ = admitted_index(ctx)
        batch.index_receipt(ctx, ROW, expected=raw)
    return save(ctx, "placement-proof", {"macro": key, "start": start, "before": before, "after": after,
                "restored": final, "right": moved, "left": undone, "original_sha": hashlib.sha256(original).hexdigest(),
                "edited_sha": hashlib.sha256(changed).hexdigest(), "restored_sha": hashlib.sha256(restored).hexdigest()})
