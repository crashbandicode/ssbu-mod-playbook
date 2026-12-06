"""Grade Recording notices with one stationary, pad-created Pikachu take on either backend."""
import hashlib
import json
import time
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from record_playback import displaced, loop, same_f32
from record_take import output_ids, set_popup_role
from recording_inputs import contact_setup, focus_option, option
from recording_library import at, page_order, section

# TrainingRooms 2bbc02fa, model/rr_runtime.rs and runtime/features/recording_host.rs.
REMINDER = ("Record, Play on Player 1, Play on CPU, and the recording pop-up "
            "replace Input Record and Input Playback.")
MISSING = "No start save. This macro plays from where the fighters are."


def require_unseen(raw):
    if raw is not None and json.loads(raw).get("chord_notice_seen", False) is not False:
        raise RuntimeError("Recording reminder was already acknowledged in the admitted index")


def no_reminder(state):
    if state["notice.body"] == REMINDER:
        raise RuntimeError("The first-chord reminder appeared again on an eligible Play")


def same_place(before, after):
    for seat in (0, 1):
        a, b = before["positions"][seat], after["positions"][seat]
        if any(not same_f32(a[axis], b[axis]) for axis in ("x", "y")):
            raise RuntimeError(f"Stationary playback changed seat {seat} position: {a} to {b}")


def first_reminder(ctx):
    training(ctx)
    original_role = None
    require_unseen(file_bytes(ctx, "recording-index.json", missing=True))
    originals = batch.originals(ctx)
    key, start = output_ids(ctx, originals)
    macro, track, start_path = f"macros/{key}.json", f"macros/{key}.pos", f"saves/{start}.json"
    # A wholly neutral recording must retain its frames. Restore the operator's crop afterwards.
    crop_state = focus_option(ctx, "recording_crop")
    crop = crop_state["list.value"].strip(" <>[]")
    try:
        option(ctx, "recording_crop", "Off", state=crop_state)
        grounded = contact_setup(ctx, ("Pikachu", "Link"))
        original_role = set_popup_role(ctx, "player")
        previous = file_bytes(ctx, "recording-index.json", missing=True)
        require_unseen(previous)
        paths = [macro, track, start_path]
        if previous is None:
            paths.append("recording-index.json")
        batch.reserve(ctx, "first-reminder", paths, originals)
        with take(ctx, "recording-first-reminder", 65) as cue:
            cue("first-record")
            try:
                ctx.play("record-player")
                shown = menu(ctx, **{"recording.capture.role": "player", "notice.header": "Recording",
                                     "notice.body": REMINDER})
                cue("reminder-visible", still=True)
                # The native notice expires after 240 game frames. Leave the actor stationary.
                menu(ctx, **{"recording.capture.role": "player", "notice.body": ""})
            finally:
                if menu(ctx)["recording.capture.role"] == "player":
                    ctx.play("record-player")
            menu(ctx, **{"recording.capture.role": ""})
            created = batch.readback(ctx, paths)
            recording = json.loads(created[macro])
            saved = json.loads(created[start_path])
            recorded_position = pair(ctx)
            same_place(grounded, recorded_position)
            frames = recording["frames"]
            if (not frames or not created[track] or recording["start_save"] != start
                    or recording["start"]["fighter_kind"] != int(grounded["positions"][0]["kind"])
                    or any(frame["buttons"] not in (0, 0x8000) or any(frame[axis] for axis in
                           ("lstick_x", "lstick_y", "rstick_x", "rstick_y")) for frame in frames)):
                raise RuntimeError("Saved take does not contain the linked, stationary player recording")
            after = batch.index_receipt(ctx, "first-reminder")
            if (after["chord_notice_seen"] is not True or after["active"]["player"] != key
                    or after["active"].get("cpu") != (json.loads(previous) if previous else {}).get("active", {}).get("cpu")):
                raise RuntimeError("Recording index does not confirm first-use and the isolated player take")
            batch.remember(ctx, "player", key)
            previous_loop = after["loop"]["player"]
            try:
                loop(ctx, "player", 1)
                cue("repeat-eligible-play")
                ctx.play("play-player")
                samples = 0
                saw_player = False
                end = time.monotonic() + 12  # Existing single-pass observation in record_playback.sample_play.
                while True:
                    state = menu(ctx)
                    no_reminder(state)
                    samples += 1
                    saw_player |= state["playback.indicator"] == "player"
                    if saw_player and state["playback.indicator"] == "":
                        break
                    if time.monotonic() >= end:
                        raise RuntimeError("The stationary single playback did not end")
                if batch.index_receipt(ctx, "repeat-play")["chord_notice_seen"] is not True:
                    raise RuntimeError("Repeat playback lost the persisted first-use marker")
                cue("repeat-complete")
            finally:
                loop(ctx, "player", previous_loop)
        return save(ctx, "first-reminder-proof", {"role": "player", "id": key, "start_save": start,
                    "start_name": saved["name"], "frames": len(frames), "first_notice": shown,
                    "original_popup_role": original_role,
                    "index_before_sha": hashlib.sha256(previous).hexdigest() if previous is not None else None,
                    "chord_notice_seen": True, "repeat_samples": samples, "repeat_end": state,
                    "output_sha": {p: hashlib.sha256(created[p]).hexdigest() for p in (macro, track, start_path)}})
    finally:
        try:
            if original_role is not None and original_role != "player":
                set_popup_role(ctx, original_role)
        finally:
            option(ctx, "recording_crop", crop)


def save_order(files, hot):
    return page_order(files, hot)


def save_names(ctx, *, removed=None):
    names = {}
    for path, digest in {**batch.originals(ctx), **batch.shared_owners(ctx)}.items():
        if path != removed and path.startswith("saves/") and path.endswith(".json"):
            data = file_bytes(ctx, path)
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError(f"Save differs from its admitted hash: {path}")
            names[Path(path).stem] = json.loads(data)["name"]
    return names


def open_save(ctx, names, identifier):
    state = section(ctx, 8, 0)
    ordered = save_order(names, index(ctx)["hot"]["save"])
    if int(state["list.count"]) != len(ordered):
        raise RuntimeError("Native Save States count differs from the verified file inventory")
    at(ctx, "recording/page/8/0", ordered.index(identifier))
    ctx.press("a", 88)
    return menu(ctx, **{"list": "recording/file", "list.count": "5", "list.index": "0"})


def bind_open_id(ctx):
    # On this release the open file exposes its binding, but no filename.
    # Right is idempotent and leaves this same file open. Its persisted ID identifies the target.
    ctx.press("right", 88)
    menu(ctx, **{"list": "recording/file", "list.index": "0", "list.value": "On"})
    return index(ctx).get("bound_save")


def bind_open_save(ctx, identifier):
    if bind_open_id(ctx) != identifier:
        raise RuntimeError("The open file does not bind the intended save: " + identifier)


def restore_binding(ctx, names, original):
    current = index(ctx).get("bound_save")
    if current == original:
        return
    routes.tr_close(ctx)
    try:
        if original is not None:
            open_save(ctx, names, original)
            if bind_open_id(ctx) == original:
                return
            routes.tr_close(ctx)
        # The projection can disagree with the native order on this failure path.
        # Probe Bind only, within the declared index footprint. Never enter Delete.
        state = section(ctx, 8, 0)
        for position in range(int(state["list.count"])):
            at(ctx, "recording/page/8/0", position)
            ctx.press("a", 88)
            state = menu(ctx, **{"list": "recording/file", "list.count": "5", "list.index": "0"})
            if original is not None:
                if bind_open_id(ctx) == original:
                    return
            elif state["list.value"] == "On" and index(ctx).get("bound_save") == current:
                ctx.press("left", 88)
                menu(ctx, **{"list": "recording/file", "list.index": "0", "list.value": "Off"})
                if index(ctx).get("bound_save") is not None:
                    raise RuntimeError("Original unbound save selection did not return")
                return
            ctx.press("b", 88)
            menu(ctx, **{"list": "recording/page/8/0"})
        raise RuntimeError("Could not restore the native binding; session checkout must restore the captured index")
    finally:
        routes.tr_close(ctx)


def missing_start(ctx):
    training(ctx)
    key = batch.load(ctx)["roles"]["player"]
    if index(ctx)["active"]["player"] != key:
        raise RuntimeError(f"The owned stationary take {key} is not active on Player")
    path = f"macros/{key}.json"
    recording = batch.owned_bytes(ctx, path)
    start = json.loads(recording)["start_save"]
    start_path = f"saves/{start}.json"
    original = batch.owned_bytes(ctx, start_path)
    saved = json.loads(original)
    # Retain the native bytes before intentional Delete even if this row subsequently fails.
    archive = Path(ctx.row_dir) / "deleted-start-save.json"
    archive.write_bytes(original)
    if archive.read_bytes() != original:
        raise RuntimeError("The retained start save differs before native deletion")
    names = save_names(ctx)
    receipts = batch.load(ctx)["files"]
    for name in (path, start_path):
        entry = receipts.get(name, {})
        if (entry.get("row"), entry.get("state"), entry.get("preclose_sha")) != (
                "first-reminder", "created", batch.shared_owners(ctx).get(name)):
            raise RuntimeError("Expected the first-reminder recording and linked start: " + name)
    prior = index(ctx)
    binding = prior.get("bound_save")
    if binding == start:
        raise RuntimeError("The start save is actively bound and cannot be restored after deletion")
    # recording_menu::delete_file clears matching IDs from all selections.
    if (start in prior["active"].values() or start in prior.get("slots", [])
            or start == (prior.get("drill") or {}).get("id")):
        raise RuntimeError("The save ID is also selected as a macro, playback slot or drill")
    previous_loop = prior["loop"]["player"]
    delete_dispatched = False
    try:
        loop(ctx, "player", 1)
        with take(ctx, "recording-missing-start", 65) as cue:
            open_save(ctx, names, start)
            bind_open_save(ctx, start)
            cue("delete-owned-start")
            if batch.owned_bytes(ctx, start_path) != original:
                raise RuntimeError("Owned start changed after archival")
            # Store::delete also removes this sidecar. It must be absent before Delete.
            if start_path + ".bak" in batch.originals(ctx) or file_bytes(ctx, start_path + ".bak", missing=True) is not None:
                raise RuntimeError("Start save has a backup outside the planned deletion")
            if index(ctx).get("bound_save") != start:
                raise RuntimeError("The witnessed binding changed before Delete")
            # Re-read Bind on the actual open file after the bridge transfers. The
            # persisted binding alone can still name the donor while another file is open.
            menu(ctx, **{"open": "1", "list": "recording/file", "list.count": "5", "list.index": "0", "list.value": "On"})
            delete = at(ctx, "recording/file", 4)
            save(ctx, "delete-target", {"macro": key, "bound_save": start, "file": start_path,
                                       "sha256": hashlib.sha256(original).hexdigest(), "menu": delete})
            menu(ctx, **{"open": "1", "list": "recording/file", "list.index": "4", "list.count": "5"})
            delete_dispatched = True
            ctx.press("a", 88)
            routes.tr_close(ctx)
            if file_bytes(ctx, start_path, missing=True) is not None:
                raise RuntimeError("Native Delete left the linked start save present")
            del names[start]
            if batch.owned_bytes(ctx, path) != recording:
                raise RuntimeError("Native Delete changed the recording macro")
            batch.removed(ctx, "recording-missing-start", start_path, hashlib.sha256(original).hexdigest())
            remaining = save_names(ctx, removed=start_path)
            if remaining != names:
                raise RuntimeError("A different save changed during native deletion")
            # The pre-existing owned-file hash remains in custody history. At Down, the full
            # inventory must match its original absence; the retained bytes attest the live removal.
            save(ctx, "native-start-removal", {"path": start_path, "sha256": hashlib.sha256(original).hexdigest(),
                 "bytes": len(original), "native_result": "absent", "macro": path})
            before = displaced(ctx, saved)
            cue("displaced-play")
            ctx.play("play-player")
            shown = menu(ctx, **{"playback.indicator": "player", "notice.header": "Recording", "notice.body": MISSING})
            active = pair(ctx)
            same_place(before, active)
            cue("missing-start-notice", still=True)
            menu(ctx, **{"playback.indicator": ""})
            ended = pair(ctx)
            same_place(before, ended)
            cue("complete-without-warp")
        return save(ctx, "missing-start-proof", {"id": key, "saved_start": saved["player"],
                    "before": before, "active": active, "ended": ended, "notice": shown})
    finally:
        try:
            routes.tr_close(ctx)
            if delete_dispatched and start in names and file_bytes(ctx, start_path, missing=True) is None:
                # A lost acknowledgement can leave Delete applied. Use the stopped
                # menu's current inventory to restore the binding without repeating A.
                del names[start]
            restore_binding(ctx, names, binding)
        finally:
            loop(ctx, "player", previous_loop)
