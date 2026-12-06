
"""Physically authored Pikachu/Link fixtures used by the same session's playback rows."""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import struct
import time
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes
import recording_batch as batch
from hw_recordings import (file_bytes, menu, pair, read, recording_popup, save, set_popup_role,
                           take, temporary_record_role, training)
from recording_inputs import (contact_setup, controls, require_roster, restore_on_exit,
                              temporary_option, training_epoch)

AXES = ("lstick_x", "lstick_y", "rstick_x", "rstick_y")


def fnv64(data):
    digest = 0xcbf29ce484222325
    for byte in data:
        digest = ((digest ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return digest


def verify_track(key, frames, track):
    # The v0.5.2 TRPS v2 header binds this ID and the native u32/i8 input frames.
    inputs = b"".join(struct.pack("<Ibbbb", frame["buttons"], *(frame[axis] for axis in AXES)) for frame in frames)
    if len(track) >= 40:
        magic, version, fighters, stride, count, input_count, identifier, digest, source, moves = (
            struct.unpack_from("<4sHBBIIQQBB", track))
        if ((magic, version, fighters, stride, source) == (b"TRPS", 2, 2, 44, 1)
                and moves in (0, 1) and 0 < count <= input_count == len(frames)
                and len(track) == 40 + count * 2 * 44
                and (identifier, digest) == (fnv64(key.encode()), fnv64(inputs))):
            return
    raise RuntimeError(f"Recorded position track does not bind native inputs for {key}")


def output_ids(ctx, originals):
    owners = batch.shared_owners(ctx)
    known = set(originals) | set(owners) | set(batch.load(ctx)["files"])
    names = set()
    for name in sorted(known):
        if name.startswith("macros/") and name.endswith(".json"):
            raw = file_bytes(ctx, name)
            wanted = originals.get(name) or owners.get(name)
            if hashlib.sha256(raw).hexdigest() != wanted:
                raise RuntimeError(f"Recording differs from admitted inventory: {name}")
            names.add(json.loads(raw)["name"])
    number = 1
    while f"Macro {number}" in names:
        number += 1

    def next_id(folder, stem):
        suffix = 1
        candidate = stem
        while any(f"{folder}/{candidate}{ext}" in known for ext in (".json", ".json.bak")):
            suffix += 1
            candidate = f"{stem}-{suffix}"
        return candidate
    return next_id("macros", f"macro-{number}"), next_id("saves", f"macro-{number}-start")


@contextmanager
def capture_role(ctx, role, observe, *, among=None, cap=8, **expected):
    require_roster(ctx, "Pikachu", "Link")
    state = observe()
    if state["open"] != "0" or state["recording.popup.role"] != role:
        raise RuntimeError("Native recording role is missing or changed before Record")
    chord = ("record-" + role,)
    kwargs = {"among": among} if among else {}

    def stop():
        state = observe(capture=True)
        current = state["recording.capture.role"]
        if state["open"] != "0" or current not in ("", role):
            raise RuntimeError("Native recording changed ownership before checkout")
        if current:
            ctx.play(*chord, **kwargs)
            menu(ctx, **{"recording.capture.role": ""})
        observe()

    with restore_on_exit(stop, "Native recording"):
        ctx.play(*chord, **kwargs)
        shown = read(ctx, "tr.menu", {"scene": "training", "recording.capture.role": role, **expected}, cap=cap)
        if observe(capture=True)["recording.capture.role"] != role:
            raise RuntimeError("The admitted capture ended before recording input")
        yield shown


def record(ctx, role):
    originals = batch.originals(ctx)
    training(ctx)
    require_roster(ctx, "Pikachu", "Link")
    initial_index = file_bytes(ctx, "recording-index.json", missing=True)
    before = json.loads(initial_index) if initial_index is not None else {"active":{}}
    key, start = output_ids(ctx, originals)
    paths = [f"macros/{key}.json", f"macros/{key}.pos", f"saves/{start}.json"]
    if initial_index is None:
        paths.append("recording-index.json")
    label = f"record-{role}"
    batch.reserve(ctx, label, paths, originals)
    settings_before = routes._fetch_settings(ctx)

    def settings_receipt():
        save(ctx, "record-settings-footprint", {"file": "settings.json", "restore": "baseline",
                "before_sha": hashlib.sha256(settings_before).hexdigest(),
                "preclose_sha": hashlib.sha256(routes._fetch_settings(ctx)).hexdigest()})

    with (training_epoch(ctx) as observe,
          restore_on_exit(settings_receipt, "Recording settings receipt"),
          ExitStack() as options):
        if role == "cpu":
            options.enter_context(temporary_option(ctx, "recording_crop", "Off"))
        start_pair = contact_setup(ctx, ("Pikachu", "Link"))
        attack = controls(ctx)["attack"] if role == "player" else None
        options.enter_context(temporary_record_role(ctx, role, observe))
        with take(ctx, label, 65) as cue:
            cue("start-position")
            batch.reserve(ctx, label, paths, originals)
            with capture_role(ctx, role, observe, among=("record-player", "record-cpu"), cap=2) as capture:
                if role == "player":
                    ctx.stick(.6, 0, ms=135)
                    ctx.play("four-jabs-" + attack, among=("four-jabs-a","four-jabs-x","four-jabs-y"))
                else:
                    first = time.monotonic()
                    for i in range(3):
                        time.sleep(max(0, first + 1.8*i - time.monotonic()))
                        ctx.press("up", 100)
            cue("capture-ended")
            terminal = pair(ctx)
            other = "player" if role == "cpu" else "cpu"
            after = None

            def validate(payloads):
                nonlocal after
                recording = json.loads(payloads[paths[0]])
                start_save = json.loads(payloads[paths[2]])
                if (recording["start_save"] != start or not start_save["name"]
                        or recording["start"]["fighter_kind"] != int(start_pair["positions"][int(role == "cpu")]["kind"])):
                    raise RuntimeError("Wrong recorded fighter or linked start association")
                verify_track(key, recording["frames"], payloads[paths[1]])
                if role == "player":
                    if (sum(a["move"] == "jab" for a in recording["actions"]) != 4
                            or not any(f["lstick_x"] for f in recording["frames"])
                            or float(terminal["positions"][1]["dmg"]) <= float(start_pair["positions"][1]["dmg"])):
                        raise RuntimeError("Measured walk, four jab spans and positive Link damage were not all observed")
                else:
                    words = [f["buttons"] for f in recording["frames"]]
                    taunts = sum(word == 1024 and before_word != 1024 for word, before_word in zip(words, [0] + words))
                    if set(words) != {0, 1024} or taunts != 3:
                        raise RuntimeError("CPU take did not contain three separate mapped Up taunts")
                after = batch.index_receipt(ctx, label)
                if after["active"][role] != key or after["active"].get(other) != before["active"].get(other):
                    raise RuntimeError(f"Wrong active role delta: {before['active']} to {after['active']}")

            payloads = batch.readback(ctx, paths, validate=validate)
            recording = json.loads(payloads[paths[0]])
            start_save = json.loads(payloads[paths[2]])
            batch.remember(ctx, role, key)
            with recording_popup(ctx, observe) as reopened:
                if reopened["recording.popup.role"] != role:
                    raise RuntimeError("Recording popup did not retain the recorded role")
                cue("reopened", still=True)
        return save(ctx, label + "-proof", {"id": key, "start_id": start, "role": capture, "before": before["active"],
                    "after": after["active"], "grounded": start_pair, "terminal": terminal, "reopened": reopened,
                    "start_save_name": start_save["name"], "actions": recording["actions"], "frames": len(recording["frames"])})
