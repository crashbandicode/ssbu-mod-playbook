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
from recording_inputs import contact_setup, option
from recording_library import at, section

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


def owned_bytes(ctx, name):
    expected = batch.shared_owners(ctx).get(name)
    if not expected or name in batch.originals(ctx):
        raise RuntimeError(f"Expected a run-owned file: {name}")
    data = file_bytes(ctx, name)
    if hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError(f"Owned file hash changed before the pad action: {name}")
    return data


def first_reminder(ctx):
    training(ctx)
    original_role = None
    require_unseen(file_bytes(ctx, "recording-index.json", missing=True))
    originals = batch.originals(ctx)
    key, start = output_ids(ctx, originals)
    macro, track, start_path = f"macros/{key}.json", f"macros/{key}.pos", f"saves/{start}.json"
    # A wholly neutral recording must retain its frames. Restore the operator's crop afterwards.
    crop = option(ctx, "recording_crop", "Off")
    try:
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
            ctx.play("record-player")
            try:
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
            previous_loop = loop(ctx, "player", 1)
            try:
                cue("repeat-eligible-play")
                ctx.play("play-player")
                state = menu(ctx, **{"playback.indicator": "player"})
                samples = 0
                end = time.monotonic() + 12  # Existing single-pass observation in record_playback.sample_play.
                while True:
                    no_reminder(state)
                    samples += 1
                    if state["playback.indicator"] == "":
                        break
                    if time.monotonic() >= end:
                        raise RuntimeError("The stationary single playback did not end")
                    state = menu(ctx)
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
        if original_role is not None and original_role != "player":
            set_popup_role(ctx, original_role)
        if crop != "Off":
            option(ctx, "recording_crop", crop)


def save_order(files, hot):
    first = [key for key in hot if key in files]
    return first + sorted((key for key in files if key not in first), key=lambda key: (files[key], key))


def save_names(ctx, *, removed=None):
    names = {}
    for path, digest in {**batch.originals(ctx), **batch.shared_owners(ctx)}.items():
        if path != removed and path.startswith("saves/") and path.endswith(".json"):
            data = file_bytes(ctx, path)
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError(f"Save differs from its admitted hash: {path}")
            names[Path(path).stem] = json.loads(data)["name"]
    return names


def missing_start(ctx):
    training(ctx)
    key = batch.load(ctx)["roles"]["player"]
    if index(ctx)["active"]["player"] != key:
        raise RuntimeError(f"The owned stationary take {key} is not active on Player")
    path = f"macros/{key}.json"
    recording = owned_bytes(ctx, path)
    start = json.loads(recording)["start_save"]
    start_path = f"saves/{start}.json"
    original = owned_bytes(ctx, start_path)
    saved = json.loads(original)
    # Retain the native bytes before intentional Delete even if this row subsequently fails.
    (Path(ctx.row_dir) / "deleted-start-save.json").write_bytes(original)
    names = save_names(ctx)
    previous_loop = loop(ctx, "player", 1)
    try:
        with take(ctx, "recording-missing-start", 65) as cue:
            state = section(ctx, 8, 0)
            ordered = save_order(names, index(ctx)["hot"]["save"])
            if int(state["list.count"]) != len(ordered):
                raise RuntimeError("Native Save States count differs from the verified file inventory")
            at(ctx, "recording/page/8/0", ordered.index(start))
            ctx.press("a", 88)
            menu(ctx, **{"list": "recording/file", "list.count": "5"})
            at(ctx, "recording/file", 4)
            owned_bytes(ctx, start_path)
            cue("delete-owned-start")
            ctx.press("a", 88)
            routes.tr_close(ctx)
            if file_bytes(ctx, start_path, missing=True) is not None or owned_bytes(ctx, path) != recording:
                raise RuntimeError("Native Delete did not remove the linked start save while preserving the macro")
            remaining = save_names(ctx, removed=start_path)
            if remaining != {k: v for k, v in names.items() if k != start}:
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
        if menu(ctx)["open"] == "1":
            routes.tr_close(ctx)
        loop(ctx, "player", previous_loop)
