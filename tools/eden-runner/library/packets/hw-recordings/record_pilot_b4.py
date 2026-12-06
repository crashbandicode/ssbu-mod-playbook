"""Released CPU Pilot recording and Player playback refusal, on an owned Eden seat."""
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import deluxe_picture
import film
import physical_bridge
import pilot_picture_b4
import routes

import recording_batch as batch
from record_placement import index_doc, validate_index
from hw_recordings import file_bytes, menu, pair, read, save, set_role, take, training
from record_take import output_ids, set_popup_role
from recording_inputs import temporary_option


CAPTURE = "record-pilot-capture"
REFUSAL = "record-pilot-play-refusal"
NOTICE = "P1 is controlled by an AI: Play on Player 1 is off"
QUICK_RESET = ("Not proven: the only known route is an online match, which automated runs never enter; "
               "needs the operator’s hand test or a native operation-CPU witness in a local mode.")
PILOT_INI = "ultimate/ssbu-cpu-pilot/config.ini"
RECORDING_ROOT = "ultimate/TrainingRooms"
RECORDING_INDEX = "recording-index.json"
PLUGINS = "atmosphere/contents/01006A800016E000/romfs/skyline/plugins"
PINS = {
    "libssbu_cpu_pilot.nro": "abd305e61d54179f030ec8813bcb95295e7c18a1c4beb79962a4bee4e12085c0",
    "libssbu_online_deluxe_rewrite.nro": "39dc8b8c6934231b06a1e05716584571e74a5a332b3c289afb7028ec3bd3b1f5",
}
INPUT_AXES = ("lstick_x", "lstick_y", "rstick_x", "rstick_y")
PAGE_LIMIT = 16
HIDDEN = "hidden"
PILOT_PAGE = "cpu-pilot"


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


def _navigate(ctx, observe, target, *, restoring=False):
    view = observe()
    visited = set()
    while view.page != target:
        if view.page in visited or len(visited) >= PAGE_LIMIT:
            raise RuntimeError(f"Deluxe navigation never reached {target}: {sorted(visited)}")
        visited.add(view.page)
        try:
            ctx.play("pilot-page-step")
        except Exception:
            # A lost acknowledgement can follow accepted input. Wait before
            # any cleanup observes the page. Never guess or repeat a step.
            time.sleep(.45)
            if not restoring:
                raise
        next_view = observe()
        if next_view.page == view.page:
            raise RuntimeError(f"No fresh native Deluxe page transition from {view.page}")
        view = next_view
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
    observe = deluxe_picture.observer(ctx, boot)
    if observe().page != HIDDEN:
        raise RuntimeError("Deluxe window must start hidden")
    before = _regular_bytes(config)
    receipt = {"path": PILOT_INI, "original": _bytes_receipt(before), "boot": boot,
               "method": "owned profile readback", "pins": PINS}
    navigation = mutation = False
    try:
        _closed_play(ctx)
        receipt["before"] = pair(ctx)
        navigation = True
        _navigate(ctx, observe, PILOT_PAGE)
        cue("focused P1 Player before takeover", still=True)
        pilot_picture_b4.require_page(ctx, "Player", observe())
        mutation = True
        ctx.play("record-popup")
        receipt["armed_setting"] = _await_p1(ctx, config, "cpu")
        pilot_picture_b4.require_page(ctx, "CPU", observe())
        cue("focused P1 CPU", still=True)
        _navigate(ctx, observe, HIDDEN)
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
                view = _navigate(ctx, observe, PILOT_PAGE, restoring=True)
                if _persisted_p1(_regular_bytes(config)) == "cpu":
                    pilot_picture_b4.require_page(ctx, "CPU", view)
                    ctx.play("play-player")
                    receipt["disarmed_setting"] = _await_p1(ctx, config, "player")
                pilot_picture_b4.require_page(ctx, "Player", observe())
                cue("focused P1 returned to Player", still=True)
                _navigate(ctx, observe, HIDDEN, restoring=True)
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
                _navigate(ctx, observe, HIDDEN, restoring=True)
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
        if errors:
            reason = "CPU PILOT RESTORATION FAILED; require canonical Down verification: " + " | ".join(errors)
            ctx.runner.stop_input(label, reason)
            try:
                save(ctx, label + "-pilot-custody", receipt)
            except OSError as error:
                raise RuntimeError(reason) from error
            raise RuntimeError(reason)
        save(ctx, label + "-pilot-custody", receipt)


def _admit(ctx):
    profile, token = _owned_profile(ctx)
    for name, want in PINS.items():
        raw = _regular_bytes(_sd_file(profile, f"{PLUGINS}/{name}"))
        if raw is None or _digest(raw) != want:
            raise RuntimeError(f"Wrong released lineup for CPU Pilot: {name}")
    training(ctx)
    boot = _training_boot(ctx)
    film.fullscreen(ctx)
    if deluxe_picture.observer(ctx, boot)().page != HIDDEN:
        raise RuntimeError("Deluxe window must start hidden")
    return profile, token, boot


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


def _capture_dependency(ctx):
    return batch.journal(ctx).with_name(CAPTURE + "-dependency.json")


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

    _verify_capture_catalog(profile, originals.keys() | batch.shared_owners(ctx).keys())
    if _regular_bytes(_sd_file(profile, f"{RECORDING_ROOT}/{RECORDING_INDEX}")) != first_index:
        raise RuntimeError("Recording index changed before Record")

    outputs = paths if first_index is not None else [*paths, RECORDING_INDEX]
    batch.reserve(ctx, CAPTURE, outputs, originals)
    return outputs


def _restore_role(ctx, original):
    state = menu(ctx)
    if state["recording.popup.open"] == "1":
        set_role(ctx, original)
        ctx.press("b", 88)
    elif state["recording.popup.role"] != original:
        set_popup_role(ctx, original)
    menu(ctx, **{"recording.popup.open": "0", "recording.popup.role": original})


def _fnv64(raw):
    value = 0xcbf29ce484222325
    for byte in raw:
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return value


def _recorded_track(key, frames, raw):
    # TrainingRooms 0.5.3 positions.rs writes TRPS v2, 44 bytes per fighter.
    header = struct.Struct("<4sHBBIIQQBB6x")
    if len(raw) < header.size:
        return False
    fields = header.unpack_from(raw)
    magic, version, fighters, row, count, inputs, recording, digest, source, moves = fields
    if ((magic, version, fighters, row, source, moves) != (b"TRPS", 2, 2, 44, 1, 1)
            or not 0 < count <= inputs == len(frames) or (header.size + count * 2 * row) != len(raw)
            or recording != _fnv64(key.encode("ascii"))):
        return False
    mapped = bytearray()
    for sample in frames:
        words = [sample[k] for k in ("buttons", *INPUT_AXES)]
        if (any(type(value) is not int for value in words) or not 0 <= words[0] <= 0xffffffff
                or any(not -128 <= value <= 127 for value in words[1:])):
            return False
        mapped.extend(struct.pack("<I4b", *words))
    return digest == _fnv64(mapped) and all(
        math.isfinite(value)
        for at in range(header.size, len(raw), row)
        for value in struct.unpack_from("<f8x4f", raw, at + 8)
    )


def _capture_assets(ctx, boot, before, key, start, paths, chord_frames, fighters, active):
    checked = {}

    def validate(payloads):
        macro_path, track_path, save_path = paths
        macro = json.loads(payloads[macro_path])
        linked = json.loads(payloads[save_path])
        if (not active or fighters is None or _training_boot(ctx) != boot):
            raise RuntimeError("Pilot payloads lack capture ownership on the original Training boot")
        start_state, player, cpu = macro["start"], linked["player"], linked["cpu"]
        if (macro.get("schema_version") != 1 or macro.get("game_version") != "13.0.5"
                or macro.get("start_save") != start
                or start_state["fighter_kind"] != int(fighters[0]["kind"])
                or not _recorded_track(key, macro["frames"], payloads[track_path])
                or linked.get("schema_version") != 1 or not isinstance(macro.get("name"), str)
                or linked.get("name") != macro["name"] + " · start"
                or player["fighter_kind"] != start_state["fighter_kind"]
                or cpu["fighter_kind"] != int(fighters[1]["kind"])
                or player["lr"] != start_state["facing"] or player["situation_kind"] != start_state["situation"]
                or not all(math.isfinite(body[coord]) for body in (player, cpu) for coord in ("x", "y"))):
            raise RuntimeError("Pilot recording, position track and linked Save do not agree")
        checked["activity"] = _mapped_activity(macro["frames"], chord_frames)
        checked["index"] = validate_index(payloads[RECORDING_INDEX], before, recording=(key, start))

    if _training_boot(ctx) != boot:
        raise RuntimeError("Run changed boot during CPU Pilot recording")
    payloads = batch.readback(ctx, [*paths, RECORDING_INDEX], validate=validate)
    return payloads, checked


def _protect_unproved_capture(ctx, profile, token, paths, first_index):
    # Reservations name the possible write footprint. A failed readback must
    # keep any actually present unresolved bytes out of terminal removal.
    if _owned_profile(ctx) != (profile, token):
        raise RuntimeError("Lost the owned profile before protecting unresolved Pilot output")
    primaries = [*paths, RECORDING_INDEX]
    companions = [path + ext for path in primaries for ext in (".tmp", ".bak")]
    for path in (*primaries, *companions):
        raw = _regular_bytes(_sd_file(profile, f"{RECORDING_ROOT}/{path}"))
        baseline = first_index if path == RECORDING_INDEX else None
        if raw != baseline:
            batch.protect_pre_dispatch(ctx, path, raw)


def capture(ctx):
    profile, token, boot = _admit(ctx)
    originals = batch.originals(ctx)
    first_index = file_bytes(ctx, "recording-index.json", missing=True)
    before = index_doc(first_index)
    key, start = output_ids(ctx, originals)
    paths = _asset_paths(key, start)
    chord = Path(ctx.runner.base) / "segments/record-player.edenmacro.json"
    chord_frames = json.loads(chord.read_bytes())["duration_frames"]
    outputs = _reserve_capture(ctx, profile, token, paths, originals, first_index)
    with temporary_option(ctx, "recording_place", "Off"), temporary_option(ctx, "recording_crop", "Off"):
        original_role = set_popup_role(ctx, "player")
        try:
            with take(ctx, CAPTURE, 100) as cue, _pilot_control(ctx, cue, profile, token, CAPTURE, boot) as pilot:
                cue("Record P1 with the game pad otherwise released")
                if _training_boot(ctx) != boot:
                    raise RuntimeError("Run changed boot before Pilot Record Start")
                menu(ctx, **{"recording.capture.role": "", "recording.indicator": ""})
                batch.reserve(ctx, CAPTURE, outputs, originals)
                first = active = ended = None

                def reconcile():
                    try:
                        # A lost Stop acknowledgement still requires a fresh
                        # inactive capture read; never send Stop a second time.
                        if ended is None:
                            menu(ctx, **{"recording.capture.role": "", "recording.indicator": ""})
                        fighters = (first or pilot["no_pad_pair"][-1])["positions"]
                        return _capture_assets(ctx, boot, before, key, start, paths, chord_frames, fighters, active)
                    except Exception as failure:
                        try:
                            _protect_unproved_capture(ctx, profile, token, paths, first_index)
                        except Exception as protection_error:
                            raise RuntimeError(f"{failure}; unresolved Pilot files could not be protected: "
                                               f"{protection_error}") from failure
                        raise

                try:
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
                        if _training_boot(ctx) != boot:
                            raise RuntimeError("Run changed boot before Pilot Record Stop")
                        current = menu(ctx)
                        if current["recording.capture.role"] == "player":
                            active = active or current
                            ctx.play("record-player")
                        ended = menu(ctx, **{"recording.capture.role": "", "recording.indicator": ""})
                except BaseException as failure:
                    try:
                        reconcile()
                    except Exception as recovery_error:
                        reason = f"Pilot Record output reconciliation failed: {recovery_error}"
                        if isinstance(failure, Exception):
                            raise RuntimeError(f"{failure}; {reason}") from failure
                        failure.add_note(reason)
                    raise
                else:
                    inputs, checked = reconcile()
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
    witness = {"row": CAPTURE, "boot": boot, "id": key, "start_id": start, "paths": _fingerprints(inputs),
               "active_before": before["active"], "active_after": checked["index"]["active"],
               "capture_role": active, "capture_ended": ended,
               "first": first, "during": during, "activity": checked["activity"]}
    save(ctx, CAPTURE + "-proof", witness)
    physical_bridge.atomic_json(_capture_dependency(ctx), witness)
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
    witness = json.loads(_capture_dependency(ctx).read_bytes())
    before = _verify_asset(ctx, witness, boot)
    with take(ctx, REFUSAL, 85) as cue, _pilot_control(ctx, cue, profile, token, REFUSAL, boot):
        menu(ctx, **{"playback.indicator": ""})
        if menu(ctx).get("notice.body") == NOTICE:
            raise RuntimeError("Existing refusal notice cannot prove a new Play press")
        _verify_asset(ctx, witness, boot)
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

