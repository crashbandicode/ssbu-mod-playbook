"""Native Save / Load checks for a custody-qualified numbered slot and named Save."""
from copy import deepcopy
import hashlib
import json
import re
from pathlib import Path, PurePosixPath
import time
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from record_notices import bind_open_save, open_save, owned_bytes, restore_binding, save_names, save_order
from record_playback import same_f32
from recording_inputs import contact_setup, controls
from recording_library import at

ROLES = ("player", "cpu")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def verify_writer(identifier, digest_before, owners, originals, current):
    path = f"saves/{identifier}.json"
    if path in originals or owners.get(path) != digest_before or current.get("bound_save") != identifier:
        raise RuntimeError(f"The native Save does not own and bind {path} at its creation digest")


def actor_matches(actor, record):
    return (int(actor["kind"]) == record["fighter_kind"] and
            int(actor["situation"]) == record["situation_kind"] and
            all(same_f32(actor[field], record[field]) for field in ("x", "y", "lr")))


def verify_write(before, after, positions):
    meta = {k: v for k, v in before.items() if k not in ROLES}
    if meta != {k: v for k, v in after.items() if k not in ROLES}:
        raise RuntimeError("Native Save changed file identity or metadata")
    for seat, role in enumerate(ROLES):
        if (not actor_matches(positions[seat], after[role]) or
                all(same_f32(before[role][v], after[role][v]) for v in ("x", "y"))):
            raise RuntimeError(f"Native Save did not write the new observed {role} position")


def verify_numbered_write(before, after, slot, named):
    expected = deepcopy(before)
    for role in ROLES:
        expected[role][slot] = named[role]
    if expected != after:
        raise RuntimeError("Numbered Save table disagrees with the named pair or changed another slot")


def idle_observation(state):
    # Examine the very next sample. Waiting for an idle match could conceal playback.
    if state.get("recording.capture.role") != "" or state.get("playback.indicator") != "":
        raise RuntimeError(f"Record or Play did not remain idle: {state}")
    return state


def numbered_bytes(ctx):
    from course_io import file_bytes as read_file
    return read_file(ctx, "save_states.json")


def pose(ctx, *, expected=None, idle_trace=None, displaced=None):
    until = time.monotonic() + 8
    while True:
        ctx.check_stop()
        if idle_trace is not None:
            idle_trace.append(idle_observation(menu(ctx)))
        sampled = pair(ctx)
        actors = sampled["positions"]
        if (actors[0]["frame"] == actors[1]["frame"] and
                all(int(a["status"]) == int(a["situation"]) == 0 for a in actors.values()) and
                (expected is None or all(actor_matches(actors[i], expected[r]) for i, r in enumerate(ROLES))) and
                (displaced is None or all(any(not same_f32(actors[i][k], displaced[r][k]) for k in ("x", "y"))
                                         for i, r in enumerate(ROLES)))):
            return sampled
        if time.monotonic() >= until:
            raise RuntimeError(f"Both grounded native positions did not match their control: {sampled}")


def chord(ctx, direction):
    # EF-SAV-01's physical hold with a release even if the tap is interrupted.
    ctx.call("input.button", {"button": "zl", "state": "press", "lease_ms": 650})
    try:
        ctx.press(direction, 120)
    finally:
        ctx.call("input.button", {"button": "zl", "state": "release", "lease_ms": 100})


def qualified_controls(ctx):
    import routes
    settings = json.loads(routes._fetch_settings(ctx))["menu"]
    for name, chord_bits in (("save_state_save", (6, 9)), ("save_state_load", (6, 8))):
        if settings[name] != [int(i in chord_bits) for i in range(16)]:
            raise RuntimeError(f"The physical binding differs for {name}")
    if settings["save_state_enable"] != [1, 0] or settings["save_state_mirroring"] != [1, 0, 0]:
        raise RuntimeError("The admitted pose requires Save States On and Mirroring None")
    slots = settings["save_state_slot"]
    if len(slots) != 5 or sum(slots) != 1 or any(type(v) is not int or v not in (0, 1) for v in slots):
        raise RuntimeError("The active numbered slot could not be identified")
    return slots.index(1)


def active_take(ctx):
    key = batch.load(ctx)["roles"]["player"]
    raw = owned_bytes(ctx, f"macros/{key}.json")
    macro = json.loads(raw)
    proof = json.loads((Path(ctx.runner.out) / "recording-player-replay/player-replay-samples.json").read_bytes())
    if (index(ctx)["active"]["player"] != key or proof["id"] != key or
            not macro["frames"] or not macro["start_save"] or
            not any(float(p["positions"]["1"]["dmg"]) > float(proof["once"]["displaced"]["positions"]["1"]["dmg"])
                    for p in proof["once"]["samples"])):
        raise RuntimeError("The active Player macro lacks its successful same-run playback control")
    linked = owned_bytes(ctx, f"saves/{macro['start_save']}.json")
    return {"id": key, "sha256": digest(raw), "start": macro["start_save"],
            "start_sha256": digest(linked), "frames": len(macro["frames"])}


def neighbors(ctx, except_name):
    known = {**batch.originals(ctx), **batch.shared_owners(ctx)}
    checked = {}
    for path, expected in sorted(known.items()):
        if path == except_name or not path.startswith(("saves/", "macros/")):
            continue
        value = digest(file_bytes(ctx, path))
        if value != expected:
            raise RuntimeError(f"Unrelated recording fixture changed: {path}")
        checked[path] = value
    return checked


def check_load_interval(before, after, loaded):
    first = max(int(a["frame"]) for a in before["positions"].values())
    last = min(int(a["frame"]) for a in after["positions"].values())
    if last <= first or (loaded is not None and not first < loaded <= last):
        raise RuntimeError(f"Load completion {loaded} outside native input/landing frames {first}..{last}")


def load_pair(ctx, key, saved, cue, label):
    if index(ctx).get("bound_save") != key:
        raise RuntimeError("Load binding differs from the observed Save")
    idle = [idle_observation(menu(ctx))]
    before = pose(ctx)
    if all(actor_matches(before["positions"][i], saved[r]) for i, r in enumerate(ROLES)):
        raise RuntimeError("Already at the intended destination before Load")
    import routes
    # The console supplies fenced fighter positions. The Eden bridge additionally forwards
    # release Load completions. Bind any such evidence to the original two-role landing.
    diagnostic = not routes.on_switch(ctx)
    cursor = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), hold=False) if diagnostic else None
    loaded_frame = None
    try:
        chord(ctx, "up")
        result = pose(ctx, expected=saved, idle_trace=idle)
        if cursor is not None:
            pattern = re.compile(r"^\[TrainingRooms\] save_state loaded .*?\bframe=(\d+)\b")
            loaded_frame = int(cursor.wait(pattern, 8, ctx)[1])
        check_load_interval(before, result, loaded_frame)
    finally:
        if cursor is not None:
            cursor.close()
    idle.append(idle_observation(menu(ctx)))
    cue(label)
    return {"loaded_frame": loaded_frame, "binding": key, "before": before, "after": result, "record_play_observations": idle}

def read_fixture(ctx):
    """Use the same session’s qualified fixture_warp receipt; the legacy receipt lacks the named file."""
    path = Path(ctx.row_dir) / "bound-save-fixture.json"
    warp = json.loads(path.read_bytes())["warp"]
    target = warp["named_save"]["path"]
    identifier = warp["named_save"]["id"]
    if identifier != PurePosixPath(target).stem or target != f"saves/{identifier}.json":
        raise RuntimeError("Malformed disposable Save receipt")
    import routes
    intent_path = routes.fixture_directory(ctx) / "parity-file-intents.json"
    intent = json.loads(intent_path.read_bytes())[target]
    if intent != {"row": path.parent.name, "was_absent": True}:
        raise RuntimeError("The named Save creation intent does not identify this session's setup row")
    return warp


def require_clear_siblings(ctx, *paths):
    # TR model/store.rs::replace_with_rename and replace_file use both spellings.
    # Numbered state/persist.rs::save and library/hot.rs use the same writer.
    from save_support import observed_file
    original, owned = batch.originals(ctx), batch.shared_owners(ctx)
    for path in paths:
        for suffix in (".tmp", ".bak"):
            sibling = path + suffix
            if sibling in original or sibling in owned or observed_file(ctx, sibling, allow_absent=True) is not None:
                raise RuntimeError("Native writer sidecar is occupied: " + sibling)


def verify_current_fixture(ctx, warp, key, raw, numbered):
    ident = PurePosixPath(warp["named_save"]["path"]).stem
    if ident != key or qualified_controls(ctx) != warp["slot"] - 1:
        raise RuntimeError("Selected numbered or named Save identity changed")
    if digest(raw) != warp["named_save"]["sha256"] or digest(numbered) != warp["file_sha256"]:
        raise RuntimeError("The Save file or numbered table changed since the qualified setup")
    verify_writer(key, digest(raw), batch.shared_owners(ctx), batch.originals(ctx), index(ctx))
    named, numbered_doc = json.loads(raw), json.loads(numbered)
    for i, role in enumerate(ROLES):
        if named[role] != numbered_doc[role][warp["slot"] - 1] or named[role] != warp["slot_pose"][i]:
            raise RuntimeError("The original named and numbered Save do not hold the witnessed bodies")
    require_clear_siblings(ctx, warp["named_save"]["path"], "save_states.json", "recording-index.json")


def reconcile_write(ctx, target, old_raw, old_table, slot, positions, *, wait):
    """Claim only the exact new pair written to both originally qualified targets."""
    deadline = time.monotonic() + 8
    while True:
        new_raw = file_bytes(ctx, target)
        new_table = numbered_bytes(ctx)
        if new_raw != old_raw and new_table != old_table:
            break
        if time.monotonic() >= deadline:
            if not wait and new_raw == old_raw and new_table == old_table:
                return None
            raise RuntimeError("Only one or neither of the two qualified Save writers completed")
        ctx.check_stop()
    new = json.loads(new_raw)
    verify_write(json.loads(old_raw), new, positions)
    verify_numbered_write(json.loads(old_table), json.loads(new_table), slot, new)
    if index(ctx).get("bound_save") != PurePosixPath(target).stem:
        raise RuntimeError("The live binding no longer identifies the written Save")
    existing = batch.shared_owners(ctx).get(target)
    if target in batch.originals(ctx) or existing not in (digest(old_raw), digest(new_raw)):
        raise RuntimeError("Interrupted Save has no matching run owner")
    batch.mark_shared(ctx, {target: digest(new_raw)})
    return new_raw, new_table


def write_bound_pair(ctx, target, raw, table, slot, positions):
    try:
        chord(ctx, "down")
    except Exception:
        # A lost controller acknowledgement can follow an accepted Save.
        # Reconcile the native files before propagating the original input failure.
        reconcile_write(ctx, target, raw, table, slot, positions, wait=False)
        raise
    return reconcile_write(ctx, target, raw, table, slot, positions, wait=True)


def save_update(ctx):
    training(ctx)
    macro = active_take(ctx)
    warp = read_fixture(ctx)
    target = warp["named_save"]["path"]
    key = PurePosixPath(target).stem
    if macro["start"] == key:
        raise RuntimeError("The disposable Save is also the active recording's linked start")
    raw = owned_bytes(ctx, target)
    before = json.loads(raw)
    numbered = numbered_bytes(ctx)
    verify_current_fixture(ctx, warp, key, raw, numbered)
    original_index = index(ctx)
    folder = Path(ctx.row_dir)
    (folder / "bound-save-before.json").write_bytes(raw)
    (folder / "numbered-before.json").write_bytes(numbered)
    old_neighbors = neighbors(ctx, target)
    label = "recording-bound-save-update"
    proof = {"target": target, "before_sha256": digest(raw), "numbered_before": digest(numbered),
             "slot": warp["slot"], "active_control": macro, "neighbors_before": old_neighbors}
    save(ctx, "save-update-preflight", proof)
    with take(ctx, label, 150) as cue:
        try:
            contact_setup(ctx, ("Pikachu", "Link"), face_target=True)
            attack = controls(ctx)["attack"]
            ctx.play("four-jabs-" + attack, among=("four-jabs-a", "four-jabs-x", "four-jabs-y"))
            settled = pose(ctx, displaced=before)
            proof["saved_pose"] = settled
            cue("grounded new pose")
            # Re-read both live files, selected slot and actual bound ID immediately before Save.
            verify_current_fixture(ctx, warp, key, owned_bytes(ctx, target), numbered_bytes(ctx))
            idle_observation(menu(ctx, open="0"))
            updated_raw, table = write_bound_pair(ctx, target, raw, numbered, warp["slot"] - 1, settled["positions"])
            updated = json.loads(updated_raw)
            if active_take(ctx) != macro:
                raise RuntimeError("Save changed the active Player recording")
            (folder / "bound-save-after.json").write_bytes(updated_raw)
            (folder / "numbered-after.json").write_bytes(table)
            proof.update(after_sha256=digest(updated_raw), numbered_after=digest(table), saved=updated)
            save(ctx, "owned-save-update", proof)
            if neighbors(ctx, target) != old_neighbors:
                raise RuntimeError("A neighboring fixture changed during Save")
            cue("same bound file written")
            ctx.play("quick-reset")
            proof["displaced"] = pose(ctx, displaced=updated)
            proof["load"] = load_pair(ctx, key, updated, cue, "loaded new pair; Record and Play idle")
            if owned_bytes(ctx, target) != updated_raw or active_take(ctx) != macro:
                raise RuntimeError("Load changed the Save or its active playback control")
            proof["neighbors_after"] = neighbors(ctx, target)
            if old_neighbors != proof["neighbors_after"]:
                raise RuntimeError("A neighboring fixture changed during Load")
        finally:
            training(ctx)
            ctx.play("quick-reset")
            proof["terminal_positions"] = pose(ctx)
            proof["terminal_index"] = batch.index_receipt(ctx, label)
            save(ctx, label + "-proof", proof)
        if proof["terminal_index"]["active"] != original_index["active"] or proof["terminal_index"].get("bound_save") != key:
            raise RuntimeError("Native Save selection or recording roles changed by checkout")
    return proof


def popup_bind(ctx, names, key, cue):
    if index(ctx).get("bound_save") == key:
        raise RuntimeError("The popup target is already bound")
    ctx.play("record-popup")
    state = menu(ctx, **{"recording.popup.open": "1"})
    try:
        if state["list"].startswith("recording/popup/9/"):
            ctx.press("r", 88)
            state = menu(ctx, **{"recording.popup.open": "1"})
        if state["list"] == "recording/popup/8/1":
            ctx.press("left", 88)
        list_id = "recording/popup/8/0"
        state = menu(ctx, **{"recording.popup.open": "1", "list": list_id})
        order = save_order(names, index(ctx)["hot"]["save"])
        if len(order) != int(state["list.count"]) or list(names.values()).count(names[key]) != 1:
            raise RuntimeError("Popup Save catalogue cannot identify this row uniquely")
        at(ctx, list_id, order.index(key))
        cue("popup before binding", still=True)
        require_clear_siblings(ctx, "recording-index.json")
        ctx.press("a", 88)
        deadline = time.monotonic() + 8
        while index(ctx).get("bound_save") != key:
            ctx.check_stop()
            if time.monotonic() >= deadline:
                raise RuntimeError("Popup did not bind the intended Save")
        state = menu(ctx, **{"recording.popup.open": "1", "list": list_id})
        cue("popup green bound Save", still=True)
        return {"id": key, "name": names[key], "list": state, "order": save_order(names, index(ctx)["hot"]["save"])}
    finally:
        if menu(ctx)["recording.popup.open"] == "1":
            ctx.press("b", 88)
            menu(ctx, **{"recording.popup.open": "0"})


def bind_and_load(ctx):
    import routes
    training(ctx)
    macro = active_take(ctx)
    update = json.loads((Path(ctx.runner.out) / "recording-bound-save-update/owned-save-update.json").read_bytes())
    path = update["target"]
    second, first = PurePosixPath(path).stem, macro["start"]
    a, b = (json.loads(owned_bytes(ctx, f"saves/{key}.json")) for key in (first, second))
    if (digest(owned_bytes(ctx, path)) != update["after_sha256"] or first == second or
            all(same_f32(a[r][k], b[r][k]) for r in ROLES for k in ("x", "y"))):
        raise RuntimeError("The two admitted Save destinations are not distinct")
    names = save_names(ctx)
    if any(list(names.values()).count(names[key]) != 1 for key in (first, second)):
        raise RuntimeError("An ambiguous displayed Save name prevents identity review")
    old = index(ctx).get("bound_save")
    all_files = neighbors(ctx, None)
    label = "recording-popup-page-save"
    proof = {"original": old, "active_control": macro, "first": first, "second": second}
    with take(ctx, label, 150) as cue:
        try:
            require_clear_siblings(ctx, "recording-index.json")
            restore_binding(ctx, names, first)
            if index(ctx).get("bound_save") != first:
                raise RuntimeError("Could not bind the first control Save")
            ctx.play("quick-reset")
            proof["initial_load"] = load_pair(ctx, first, a, cue, "initial bound Save A")
            proof["popup"] = popup_bind(ctx, names, second, cue)
            proof["popup_load"] = load_pair(ctx, second, b, cue, "popup Save B landing")
            opened = open_save(ctx, names, first)
            if opened["list.value"] != "Off":
                raise RuntimeError("Recording page target was not initially unbound")
            require_clear_siblings(ctx, "recording-index.json")
            bind_open_save(ctx, first)
            ctx.press("b", 88)
            section_state = menu(ctx, open="1", page="recording", **{"list":"recording/page/8/0"})
            cue("Recording page green bound Save", still=True)
            proof["page"] = {"id": first, "name": names[first], "list": section_state,
                             "order": save_order(names, index(ctx)["hot"]["save"])}
            routes.tr_close(ctx)
            proof["page_load"] = load_pair(ctx, first, a, cue, "Recording page Save A landing")
            if neighbors(ctx, None) != all_files or active_take(ctx) != macro:
                raise RuntimeError("Popup/page binding changed an admitted asset or active macro")
        finally:
            restore_binding(ctx, names, old)
            routes.tr_close(ctx)
            ctx.play("quick-reset")
            proof["restored_positions"] = pose(ctx)
            proof["restored_index"] = batch.index_receipt(ctx, label)
            save(ctx, label + "-proof", proof)
    return proof

def run_update(ctx):
    """Prepare the audited pair, then restore the pre-row native binding even on lost ACK."""
    from smoke_common import empty_numbered_slot, fixture_warp, named_fixture_save
    from save_support import observed_file, ledger
    import course_io
    import routes
    training(ctx)
    active_take(ctx)
    slot = empty_numbered_slot(json.loads(routes._fetch_settings(ctx))["menu"],
                               course_io.file_bytes(ctx, "save_states.json", missing_ok=True))
    target = named_fixture_save(ctx, observed_file, ledger)
    require_clear_siblings(ctx, target, "save_states.json", "recording-index.json")
    prior = index(ctx).get("bound_save")
    initial = save_names(ctx)
    save(ctx, "binding-before-preparation", {"binding": prior, "names": initial, "slot": slot + 1})
    try:
        restore_binding(ctx, initial, None)
        ctx.play("quick-reset")
        pose(ctx)
        with take(ctx, "recording-disposable-save", 90) as cue:
            cue("before disposable Save")
            if named_fixture_save(ctx, observed_file, ledger) != target:
                raise RuntimeError("Expected scratch Save changed before preparation")
            require_clear_siblings(ctx, target, "save_states.json", "recording-index.json")
            warp = fixture_warp(ctx)
            cue("qualified numbered and named Save")
        if warp["named_save"]["path"] != target:
            raise RuntimeError("The custodian created a different named Save")
        save(ctx, "bound-save-fixture", {"warp": warp})
        return save_update(ctx)
    finally:
        # On a lost acknowledgement the game may have bound the target. The
        # custodian's fresh named files and actual index determine restoration.
        restore_binding(ctx, save_names(ctx), prior)
        if index(ctx).get("bound_save") != prior:
            raise RuntimeError("Native binder did not restore the original Save selection")
        save(ctx, "original-binding-restored", {"binding": prior})
