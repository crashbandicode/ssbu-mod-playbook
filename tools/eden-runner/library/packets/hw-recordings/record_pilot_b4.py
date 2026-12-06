"""Released CPU Pilot recording and Player playback refusal, on an owned Eden seat."""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

from console_fixtures import declared_path
import physical_bridge
import pilot_picture_b4
import routes

import recording_batch as batch
from hw_recordings import file_bytes, menu, pair, read, save, set_role, take, training
from record_take import output_ids, set_popup_role
from recording_inputs import temporary_option


CAPTURE = "record-pilot-capture"
REFUSAL = "record-pilot-play-refusal"
NOTICE = "P1 is controlled by an AI: Play on Player 1 is off"
QUICK_RESET = ("Not proven: the known route uses Online Quickplay Waiting practice, which this run never enters. "
               "Needs an operator hand test or a native operation-CPU witness in a local mode.")
PILOT_INI = "ultimate/ssbu-cpu-pilot/config.ini"
RECORDING_ROOT = "ultimate/TrainingRooms"
RECORDING_INDEX = "recording-index.json"
DELUXE_EVENTS = "ultimate/ssbu_online_deluxe_rewrite/events.log"
PLUGINS = "atmosphere/contents/01006A800016E000/romfs/skyline/plugins"
PINS = {
    "libssbu_cpu_pilot.nro": "abd305e61d54179f030ec8813bcb95295e7c18a1c4beb79962a4bee4e12085c0",
    "libssbu_online_deluxe_rewrite.nro": "39dc8b8c6934231b06a1e05716584571e74a5a332b3c289afb7028ec3bd3b1f5",
}
VIEW_EVENT = re.compile(rb"^\d+ \d+ 98 0x([0-9a-f]+) 0x([0-9a-f]+)\s*$", re.M)
INPUT_AXES = ("lstick_x", "lstick_y", "rstick_x", "rstick_y")
PAGE_LIMIT = 16
PILOT_PAGE = 5


def _owned_profile(ctx):
    if routes.on_switch(ctx) or ctx.instance.get("hardware"):
        raise RuntimeError("Switch is unavailable for Pilot takeover and profile-file restoration")
    run = Path(ctx.runner.out).parent.resolve()
    state = run / "state"
    life = json.loads((state / "lifecycle.json").read_bytes())
    seat = json.loads((state / "instances.json").read_bytes())[ctx.on]
    owners = [item for item in life["instances"] if item["key"] == ctx.on]
    profile = Path(seat["profile"])
    if (life["phase"] != "up" or not life.get("claimed") or life.get("released") or not life.get("token")
            or len(owners) != 1 or owners[0]["profile"] != str(profile)
            or seat["socket"] != ctx.instance["socket"] or seat["socket"] != owners[0]["socket"]
            or ctx.instance["profile"] != str(profile)
            or not profile.is_relative_to(run / "work")
            or profile.resolve() != profile or not profile.is_dir()):
        raise RuntimeError("CPU Pilot requires the current owned private Eden profile")
    return profile, life["token"]


def _sd_file(profile, relative):
    root = profile / "user/sdmc"
    path = root / relative
    if (not root.is_dir() or not path.is_relative_to(root) or path.resolve() != path
            or any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(profile))):
        raise RuntimeError(f"Indirect or out-of-profile SD path: {relative}")
    return path


def _regular_bytes(path):
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise RuntimeError(f"Expected a regular owned profile file: {path}")
    return path.read_bytes()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _bytes_receipt(raw):
    return {"present": raw is not None, "bytes": len(raw) if raw is not None else 0,
            "sha256": _digest(raw) if raw is not None else None}


def _persisted_p1(raw):
    if raw is None:
        return None
    values = re.findall(rb"^\s*p1\s*=\s*([a-z0-9]+)[ \t\r]*$", raw, re.M | re.I)
    if len(values) != 1:
        return None
    return {b"on": "cpu", b"cpu": "cpu", b"1": "cpu", b"off": "player",
            b"player": "player", b"0": "player"}.get(values[0].lower())


def _restore_bytes(path, before):
    current = _regular_bytes(path)
    if current != before:
        if before is None:
            path.unlink()
        else:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                pending = Path(stream.name)
                try:
                    stream.write(before)
                    stream.close()
                    if current is not None:
                        pending.chmod(stat.S_IMODE(path.stat().st_mode))
                    pending.replace(path)
                finally:
                    pending.unlink(missing_ok=True)
    after = _regular_bytes(path)
    if after != before:
        raise RuntimeError("CPU Pilot config did not return to its original bytes")
    return _bytes_receipt(after)


def _view_events(path, offset=0):
    with path.open("rb") as source:
        if source.seek(0, 2) < offset:
            raise RuntimeError("Deluxe events were truncated during the page chord")
        source.seek(offset)
        data = source.read()
    for match in VIEW_EVENT.finditer(data):
        buttons, value = (int(x, 16) for x in match.groups())
        if value >> 56 & 1 and buttons & 0x80C0 == 0x80C0:
            yield value & 255, value >> 8 & 255


def _current_view(path):
    # Code 98 is the observed page-cycle edge. The release starts with its window hidden.
    events = list(_view_events(path))
    return events[-1][1] if events else 0


def _step_page(ctx, events, previous):
    offset = events.stat().st_size
    ctx.play("pilot-page-step")
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        ctx.check_stop()
        edges = list(_view_events(events, offset))
        if edges:
            if len(edges) != 1 or edges[0][0] != previous or edges[0][1] == previous:
                raise RuntimeError(f"Ambiguous native Deluxe page transition: {edges}")
            return edges[0][1]
        time.sleep(.1)
    raise RuntimeError("No fresh native Deluxe page transition")


def _navigate(ctx, events, target):
    view = _current_view(events)
    visited = set()
    while view != target:
        if view in visited or len(visited) >= PAGE_LIMIT:
            raise RuntimeError(f"Deluxe navigation never reached the qualified view {target}: {visited}")
        visited.add(view)
        view = _step_page(ctx, events, view)
    return view


def _await_p1(ctx, path, wanted):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        ctx.check_stop()
        raw = _regular_bytes(path)
        if _persisted_p1(raw) == wanted:
            return _bytes_receipt(raw)
        time.sleep(.2)
    raise RuntimeError(f"CPU Pilot did not persist P1 {wanted}")


def _training_boot(ctx):
    io = routes.BridgePickerIO(ctx)
    try:
        observation = io.read("ssbu.ui", 8)
        if observation.values.get("screen") != "training":
            raise RuntimeError("CPU Pilot row only admits native offline Training")
        return observation.block["boot"]
    finally:
        io.cursor.close()


def _closed_play(ctx):
    read(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})
    menu(ctx, open="0", **{"recording.popup.open": "0"})


def _same_pair(first, second):
    for sample in (first, second):
        bodies = sample["positions"]
        if (set(bodies) != {0, 1} or bodies[0]["frame"] != bodies[1]["frame"]
                or int(bodies[0]["frame"]) < sample["frame"]):
            raise RuntimeError("CPU Pilot proof requires same-frame fighter callbacks")
    a, b = (s["positions"] for s in (first, second))
    if (int(b[0]["frame"]) <= int(a[0]["frame"])
            or any(a[i]["kind"] != b[i]["kind"] for i in (0, 1))):
        raise RuntimeError("CPU Pilot proof lost the fenced fighter pair")


def _fighter_pose(body):
    return tuple(body[key] for key in ("x", "y", "status"))


@contextmanager
def _pilot_control(ctx, cue, profile, token, label, boot):
    config = _sd_file(profile, PILOT_INI)
    events = _sd_file(profile, DELUXE_EVENTS)
    if not events.is_file():
        raise RuntimeError("Deluxe release view log is absent")
    if _current_view(events) != 0:
        raise RuntimeError("Deluxe window must start hidden")
    before = _regular_bytes(config)
    receipt = {"path": PILOT_INI, "original": _bytes_receipt(before), "boot": boot,
               "method": "owned profile readback", "pins": PINS}
    navigation = mutation = False
    try:
        _closed_play(ctx)
        receipt["before"] = pair(ctx)
        navigation = True
        _navigate(ctx, events, PILOT_PAGE)
        pilot_picture_b4.require_page(ctx, "Player")
        cue("focused P1 Player before takeover", still=True)
        mutation = True
        ctx.play("record-popup")
        receipt["armed_setting"] = _await_p1(ctx, config, "cpu")
        pilot_picture_b4.require_page(ctx, "CPU")
        cue("focused P1 CPU", still=True)
        _navigate(ctx, events, 0)
        _closed_play(ctx)
        first = pair(ctx)
        time.sleep(1)
        second = pair(ctx)
        _same_pair(first, second)
        if _fighter_pose(first["positions"][0]) == _fighter_pose(second["positions"][0]):
            raise RuntimeError("P1 never changed pose after the pad was released")
        receipt["no_pad_pair"] = [first, second]
        cue("autonomous P1 with the game pad released", still=True)
        yield receipt
    finally:
        errors = []
        if mutation:
            try:
                if (_owned_profile(ctx) != (profile, token) or _training_boot(ctx) != boot):
                    raise RuntimeError("Lost original Eden guest before Pilot handback")
                now = _navigate(ctx, events, PILOT_PAGE)
                if now != PILOT_PAGE:
                    raise RuntimeError("CPU Pilot page unavailable for handback")
                if _persisted_p1(_regular_bytes(config)) == "cpu":
                    pilot_picture_b4.require_page(ctx, "CPU")
                    ctx.play("play-player")
                    receipt["disarmed_setting"] = _await_p1(ctx, config, "player")
                pilot_picture_b4.require_page(ctx, "Player")
                cue("focused P1 returned to Player", still=True)
                _navigate(ctx, events, 0)
                _closed_play(ctx)
                menu(ctx, **{"recording.capture.role": "", "recording.indicator": ""})
                back = pair(ctx)
                # Steer toward centre, away from either edge of the stage.
                x = float(back["positions"][0]["x"])
                ctx.stick(.6 if x <= 0 else -.6, 0, ms=135)
                returned = pair(ctx)
                _same_pair(back, returned)
                if _fighter_pose(back["positions"][0]) == _fighter_pose(returned["positions"][0]):
                    raise RuntimeError("Physical P1 handback produced no fighter response")
                receipt["handback"] = {"before": back, "after": returned}
                cue("physical input after handback", still=True)
            except Exception as error:
                errors.append(f"live P1 Player proof failed: {error}")
        elif navigation:
            try:
                if (_owned_profile(ctx) != (profile, token) or _training_boot(ctx) != boot):
                    raise RuntimeError("Lost original Eden guest while closing Deluxe")
                _navigate(ctx, events, 0)
                _closed_play(ctx)
            except Exception as error:
                errors.append(f"Deluxe closure failed before mutation: {error}")
        try:
            if _owned_profile(ctx) != (profile, token):
                raise RuntimeError("Lost owned Eden profile before config restoration")
            receipt["restored"] = _restore_bytes(_sd_file(profile, PILOT_INI), before)
        except Exception as error:
            errors.append(f"original config restore failed: {error}")
        receipt["restoration_errors"] = errors
        save(ctx, label + "-pilot-custody", receipt)
        if errors:
            reason = "CPU PILOT RESTORATION FAILED; require canonical Down verification: " + " | ".join(errors)
            ctx.runner.stop_input(label, reason)
            raise RuntimeError(reason)


def _admit(ctx):
    profile, token = _owned_profile(ctx)
    for name, want in PINS.items():
        raw = _regular_bytes(_sd_file(profile, f"{PLUGINS}/{name}"))
        if raw is None or _digest(raw) != want:
            raise RuntimeError(f"Wrong released lineup for CPU Pilot: {name}")
    training(ctx)
    return profile, token, _training_boot(ctx)


def _mapped_activity(frames, chord_frames):
    # Discard both complete chord segments, including their neutral release.
    # A nonzero sequence inside is required, independently of pilot screen evidence.
    samples = [tuple(frame[k] for k in ("buttons", *INPUT_AXES))
               for frame in frames[chord_frames:len(frames) - chord_frames]]
    indexes = [n for n, sample in enumerate(samples, chord_frames) if any(sample)]
    if not indexes:
        raise RuntimeError("P1 take contains no nonneutral mapped input outside the Record chords")
    peaks = {axis: max(abs(sample[i]) for sample in samples) for i, axis in enumerate(INPUT_AXES, 1)}
    return {"total_samples": len(frames), "excluded_each_edge": chord_frames,
            "eligible_samples": len(samples), "active_samples": len(indexes),
            "first_active": indexes[0], "last_active": indexes[-1],
            "distinct_active_samples": len({sample for sample in samples if any(sample)}),
            "active_stick_samples": sum(any(sample[1:]) for sample in samples),
            "peak_abs_stick": peaks}


def _fingerprints(payloads):
    return {name: _bytes_receipt(raw) for name, raw in payloads.items()}


def _asset_paths(key, start):
    return [f"macros/{key}.json", f"macros/{key}.pos", f"saves/{start}.json"]


def _verify_capture_catalog(profile, known):
    for folder in ("macros", "saves"):
        prefix = folder + "/"
        expected = {name for name in known if name.startswith(prefix) and name.endswith((".json", ".json.bak"))}
        directory = _sd_file(profile, f"{RECORDING_ROOT}/{folder}")
        live = {prefix + path.name for path in directory.iterdir()
                if path.name.endswith((".json", ".json.bak"))} if directory.exists() else set()
        if live != expected:
            raise RuntimeError(f"Native recording names differ from the owned inventory in {folder}")
        if folder == "macros" and any(
            path.endswith(".json.bak") and path.removesuffix(".bak") not in expected for path in expected
        ):
            # The released Record stop lists macros, which can recover old backups.
            raise RuntimeError("Cannot Record with an inherited orphaned macro backup")


def _reserve_capture(ctx, profile, token, paths, originals, first_index):
    checkout = getattr(ctx.runner, "session_checks", None)
    session = getattr(checkout, "session", None)
    run = Path(ctx.runner.out).parent.resolve()
    marker = run / "state/fixture-checkout.json"
    if session is None or not marker.is_file() or json.loads(marker.read_bytes()) != {
        "session": str(session), "instance": ctx.on, "token": token,
    }:
        raise RuntimeError("Pilot recording requires this Eden seat's pre-title fixture checkout")
    data = session / "data"
    identity = json.loads((data / "eden.json").read_bytes())
    initial = json.loads((data / "baseline.json").read_bytes())
    if (identity["instance"] != ctx.on or identity["profile"] != str(profile)
            or originals != {name: stamp["sha256"] for name, stamp in initial["files"].items()}):
        raise RuntimeError("Pilot recording inventory disagrees with the owned fixture checkout")

    # The released writer appends these suffixes to the complete primary filename,
    # including the binary position track. A successful transaction can unlink an
    # existing .bak and opening .tmp truncates it, so both must be absent.
    auxiliaries = [declared_path(path + suffix) for path in (*paths, RECORDING_INDEX)
                   for suffix in (".tmp", ".bak")]
    reserved = batch.load(ctx)["files"]
    owned = batch.shared_owners(ctx)
    known = originals.keys() | reserved.keys() | owned.keys() | initial.get("directories", {}).keys()
    for path in (*paths, *auxiliaries):
        if path in known:
            raise RuntimeError(f"Recording would overlap an inherited or previously reserved path: {path}")
        if _sd_file(profile, f"{RECORDING_ROOT}/{path}").exists(follow_symlinks=False):
            raise RuntimeError(f"Planned recording path exists before Record: {path}")
    _verify_capture_catalog(profile, originals.keys() | owned.keys())
    if _regular_bytes(_sd_file(profile, f"{RECORDING_ROOT}/{RECORDING_INDEX}")) != first_index:
        raise RuntimeError("Recording index changed before Record")

    outputs = paths if first_index is not None else [*paths, RECORDING_INDEX]
    batch.reserve(ctx, CAPTURE, outputs, originals)
    journal = batch.load(ctx)
    files = journal["files"]
    files.setdefault(RECORDING_INDEX, {"row": CAPTURE, "state": "reserved", "restore": "baseline"})
    files.update({path: {"row": CAPTURE, "state": "reserved", "restore": "remove-owned"} for path in auxiliaries})
    batch.write(ctx, journal)
    return outputs


def _restore_role(ctx, original):
    state = menu(ctx)
    if state["recording.popup.open"] == "1":
        set_role(ctx, original)
        ctx.press("b", 88)
    elif state["recording.popup.role"] != original:
        set_popup_role(ctx, original)
    menu(ctx, **{"recording.popup.open": "0", "recording.popup.role": original})


def capture(ctx):
    profile, token, boot = _admit(ctx)
    originals = batch.originals(ctx)
    first_index = file_bytes(ctx, "recording-index.json", missing=True)
    before = json.loads(first_index)["active"] if first_index is not None else {}
    key, start = output_ids(ctx, originals)
    paths = _asset_paths(key, start)
    chord = Path(ctx.runner.base) / "segments/record-player.edenmacro.json"
    chord_frames = json.loads(chord.read_bytes())["duration_frames"]
    outputs = _reserve_capture(ctx, profile, token, paths, originals, first_index)
    with temporary_option(ctx, "recording_place", "Off"), temporary_option(ctx, "recording_crop", "Off"):
        original_role = set_popup_role(ctx, "player")
        try:
            with take(ctx, CAPTURE, 100) as cue, _pilot_control(ctx, cue, profile, token, CAPTURE, boot):
                cue("Record P1 with the game pad otherwise released")
                try:
                    ctx.play("record-player")
                    active = menu(ctx, **{"recording.capture.role": "player", "recording.indicator": "player"})
                    cue("REC P1 during autonomous movement", still=True)
                    first = pair(ctx)
                    time.sleep(3)
                    during = pair(ctx)
                    _same_pair(first, during)
                    if _fighter_pose(first["positions"][0]) == _fighter_pose(during["positions"][0]):
                        raise RuntimeError("P1 did not change pose inside the input-free recording")
                finally:
                    if menu(ctx)["recording.capture.role"] == "player":
                        ctx.play("record-player")
                    ended = menu(ctx, **{"recording.capture.role": "", "recording.indicator": ""})
                cue("REC P1 ended", still=True)
        except BaseException as failure:
            try:
                _restore_role(ctx, original_role)
            except Exception as cleanup_error:
                failure.add_note(f"Recording popup role awaits terminal checkout: {cleanup_error}")
            raise
        else:
            _restore_role(ctx, original_role)

    if _training_boot(ctx) != boot:
        raise RuntimeError("Run changed boot during CPU Pilot recording")
    payloads = batch.readback(ctx, outputs)
    macro = json.loads(payloads[paths[0]])
    start_save = json.loads(payloads[paths[2]])
    observed = batch.index_receipt(ctx, CAPTURE)
    after = observed["active"]
    if (after.get("player") != key or after.get("cpu") != before.get("cpu")
            or macro["start_save"] != start or not payloads[paths[1]]
            or macro["start"]["fighter_kind"] != int(first["positions"][0]["kind"])):
        raise RuntimeError("Pilot recording's exact ID, role, start association, track or fighter does not match")
    activity = _mapped_activity(macro["frames"], chord_frames)
    inputs = {p: payloads[p] for p in paths}
    inputs["recording-index.json"] = file_bytes(ctx, "recording-index.json")
    if json.loads(inputs["recording-index.json"]) != observed or not start_save.get("name"):
        raise RuntimeError("Pilot recording's final index/start file could not be bound")
    witness = {"row": CAPTURE, "boot": boot, "id": key, "start_id": start, "paths": _fingerprints(inputs),
               "active_before": before, "active_after": after, "capture_role": active, "capture_ended": ended,
               "first": first, "during": during, "activity": activity}
    save(ctx, CAPTURE + "-proof", witness)
    physical_bridge.atomic_json(batch.directory(ctx) / (CAPTURE + "-dependency.json"), witness)
    return witness


def _verify_asset(ctx, witness, boot):
    key, start = witness["id"], witness["start_id"]
    paths = _asset_paths(key, start)
    index_path = "recording-index.json"
    if (witness["row"] != CAPTURE or witness["boot"] != boot
            or set(witness["paths"]) != {*paths, index_path}):
        raise RuntimeError("Active Player macro dependency does not belong to this row and boot")
    reserved = batch.load(ctx)["files"]
    for name in paths:
        entry = reserved.get(name, {})
        if (entry.get("row") != CAPTURE or entry.get("state") != "created"
                or entry.get("preclose_sha") != witness["paths"][name]["sha256"]):
            raise RuntimeError(f"Active Player macro lacks the original row custody: {name}")
    actual = {name: file_bytes(ctx, name) for name in (*paths, index_path)}
    if _fingerprints(actual) != witness["paths"] or json.loads(actual[index_path])["active"]["player"] != key:
        raise RuntimeError("Active Player macro or index changed from the exact row-owned dependency")
    return _fingerprints(actual)


def play_refusal(ctx):
    profile, token, boot = _admit(ctx)
    witness = json.loads((batch.directory(ctx) / (CAPTURE + "-dependency.json")).read_bytes())
    before = _verify_asset(ctx, witness, boot)
    with take(ctx, REFUSAL, 85) as cue, _pilot_control(ctx, cue, profile, token, REFUSAL, boot):
        menu(ctx, **{"playback.indicator": ""})
        if menu(ctx).get("notice.body") == NOTICE:
            raise RuntimeError("Existing refusal notice cannot prove a new Play press")
        index_path = "recording-index.json"
        if _bytes_receipt(file_bytes(ctx, index_path)) != before[index_path]:
            raise RuntimeError("Active Player index changed before the refusal input")
        ctx.play("play-player")
        notice = menu(ctx, **{"notice.header": "Input Recording", "notice.body": NOTICE,
                              "playback.indicator": "", "recording.capture.role": ""})
        cue("Play on Player 1 refused while Pilot drives", still=True)
        observed = pair(ctx)
        idle = menu(ctx, **{"playback.indicator": "", "recording.capture.role": ""})
    if _training_boot(ctx) != boot:
        raise RuntimeError("Run changed boot during the Play refusal")
    after = _verify_asset(ctx, witness, boot)
    return save(ctx, REFUSAL + "-proof", {"play_player": "refused in Training", "quick_reset": QUICK_RESET,
                "notice": notice, "idle": idle, "pair": observed, "macro_id": witness["id"],
                "active_macro_before": before, "active_macro_after": after, "boot": boot})

