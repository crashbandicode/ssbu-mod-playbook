
"""Physically authored Pikachu/Link fixtures used by the same session's playback rows."""
import hashlib
import json
import time
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))

import routes
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, read, save, set_role, take, training
from recording_inputs import contact_setup, controls, option


def output_ids(ctx, originals):
    owners = batch.shared_owners(ctx)
    known = set(originals) | set(owners) | set(batch.load(ctx)["files"])
    names = set()
    for name in sorted(known):
        if name.startswith("macros/") and name.endswith(".json"):
            raw = file_bytes(ctx, name)
            wanted = originals.get(name) or owners[name]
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


def set_popup_role(ctx, role):
    ctx.play("record-popup")
    opened = menu(ctx, **{"recording.popup.open": "1"})
    original = opened["recording.popup.role"]
    try:
        set_role(ctx, role)
        ctx.press("b", 100)
        menu(ctx, **{"recording.popup.open": "0", "recording.popup.role": role})
    except Exception:
        if menu(ctx)["recording.popup.open"] == "0":
            ctx.play("record-popup")
        try:
            set_role(ctx, original)
        finally:
            ctx.press("b", 100)
            menu(ctx, **{"recording.popup.open": "0", "recording.popup.role": original})
        raise
    return original


def record(ctx, role):
    originals = batch.originals(ctx)
    training(ctx)
    original_role = None
    initial_index = file_bytes(ctx, "recording-index.json", missing=True)
    before = json.loads(initial_index) if initial_index is not None else {"active":{}}
    key, start = output_ids(ctx, originals)
    paths = [f"macros/{key}.json", f"macros/{key}.pos", f"saves/{start}.json"]
    if initial_index is None:
        paths.append("recording-index.json")
    label = f"record-{role}"
    batch.reserve(ctx, label, paths, originals)
    settings_before = routes._fetch_settings(ctx)
    original_trim = None
    try:
        if role == "cpu":
            original_trim = option(ctx, "recording_crop", "Off")
        start_pair = contact_setup(ctx, ("Pikachu", "Link"))
        attack = controls(ctx)["attack"] if role == "player" else None
        original_role = set_popup_role(ctx, role)
        with take(ctx, label, 65) as cue:
            cue("start-position")
            batch.reserve(ctx, label, paths, originals)
            try:
                ctx.play("record-" + role, among=("record-player","record-cpu"))
                capture = read(ctx, "tr.menu", {"recording.capture.role": role}, cap=2)
                if role == "player":
                    ctx.stick(.6, 0, ms=135)
                    ctx.play("four-jabs-" + attack, among=("four-jabs-a","four-jabs-x","four-jabs-y"))
                else:
                    first = time.monotonic()
                    for i in range(3):
                        time.sleep(max(0, first + 1.8*i - time.monotonic()))
                        ctx.press("up", 100)
            finally:
                if menu(ctx)["recording.capture.role"] == role:
                    ctx.play("record-" + role, among=("record-player","record-cpu"))
            menu(ctx, **{"recording.capture.role": ""})
            cue("capture-ended")
            terminal = pair(ctx)
            payloads = batch.readback(ctx, paths)
            recording = json.loads(payloads[paths[0]])
            start_save = json.loads(payloads[paths[2]])
            other = "player" if role == "cpu" else "cpu"
            after = batch.index_receipt(ctx, label)
            if after["active"][role] != key or after["active"].get(other) != before["active"].get(other):
                raise RuntimeError(f"Wrong active role delta: {before['active']} to {after['active']}")
            if (recording["start_save"] != start or not recording["frames"] or not payloads[paths[1]]
                    or recording["start"]["fighter_kind"] != int(start_pair["positions"][int(role == "cpu")]["kind"])):
                raise RuntimeError("Wrong recorded fighter, frames, position track or start association")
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
            batch.remember(ctx, role, key)
            ctx.play("record-popup")
            reopened = menu(ctx, **{"recording.popup.open": "1", "recording.popup.role": role})
            cue("reopened", still=True)
            ctx.press("b", 88)
            menu(ctx, **{"recording.popup.open": "0"})
        return save(ctx, label + "-proof", {"id": key, "start_id": start, "role": capture, "before": before["active"],
                    "after": after["active"], "grounded": start_pair, "terminal": terminal, "reopened": reopened,
                    "start_save_name": start_save["name"], "actions": recording["actions"], "frames": len(recording["frames"])})
    finally:
        if original_role is not None:
            now = menu(ctx)
            if now.get("recording.popup.open") == "1":
                set_role(ctx, original_role)
                ctx.press("b", 88)
            elif now["recording.popup.role"] != original_role:
                set_popup_role(ctx, original_role)
        if original_trim is not None:
            option(ctx, "recording_crop", original_trim)
        settings_after = routes._fetch_settings(ctx)
        save(ctx, "record-settings-footprint", {"file": "settings.json", "restore": "baseline",
                "before_sha": hashlib.sha256(settings_before).hexdigest(), "preclose_sha": hashlib.sha256(settings_after).hexdigest()})
