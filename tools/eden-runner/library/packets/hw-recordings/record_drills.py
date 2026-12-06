
"""Mario/Ryu live combo, native name entry and physical grading with at most three film cues per claim."""
import hashlib
import json
import sys
import time
from pathlib import Path

import routes
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
import roster
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from recording_inputs import contact_setup, controls, option
from recording_library import at, keyboard_cursor, section, type_name


def change(ctx, seat, name, other_kind):
    fighter = routes.fighter_entry(name)
    roster.pick_grid(ctx, seat, fighter["tile"])
    roster.apply(ctx, fighter["tile"])
    return roster.settled(ctx, [fighter["kind"], other_kind] if seat == 0 else [other_kind, fighter["kind"]])


def new_name(ctx, folder, prefix, *, library=None):
    occupied = {**batch.originals(ctx), **batch.shared_owners(ctx)}
    if library is None:
        library = {}
        for path, digest in occupied.items():
            if path.startswith(folder + "/") and path.endswith(".json"):
                raw = file_bytes(ctx, path)
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise RuntimeError("Recording library file changed since admission: " + path)
                library[Path(path).stem] = json.loads(raw)
    names = {file["name"] for file in library.values()}
    number = 1
    while True:
        name = f"{prefix}-{number}"
        if name not in names and all(f"{folder}/{name}{ext}" not in occupied for ext in (".json", ".json.bak")):
            return name
        number += 1


def positive_contact(ctx, attack, segment):
    before = contact_setup(ctx, ("Mario", "Ryu"), face_target=True)
    ctx.play(f"{segment}-{attack}", among=("two-jabs-a","two-jabs-x","two-jabs-y"))
    until = time.monotonic() + 4
    while time.monotonic() < until:
        observed = pair(ctx)
        if float(observed["positions"][1]["dmg"]) > float(before["positions"][1]["dmg"]):
            return {"before": before, "contact": observed}
    raise RuntimeError("Mapped jab input did not damage Ryu")


def late_contact(ctx, attack):
    start = contact_setup(ctx, ("Mario", "Ryu"), face_target=True)
    samples = []
    ctx.call("input.button", {"button":attack, "state":"tap", "duration_ms":50, "lease_ms":550})
    until = time.monotonic() + 5
    first_damage = None
    while time.monotonic() < until:
        snap = pair(ctx)
        samples.append(snap)
        mario,ryu = (snap["positions"][i] for i in (0,1))
        damage = float(ryu["dmg"])
        if first_damage is None and damage > 0:
            first_damage = damage
        elif first_damage is not None and int(mario["status"]) == int(mario["situation"]) == 0:
            break
    else:
        raise RuntimeError("Missing first hit and native return to idle before the intentionally late second attack")
    ctx.press(attack, 50)
    until = time.monotonic() + 4
    while time.monotonic() < until:
        snap = pair(ctx)
        samples.append(snap)
        if float(snap["positions"][1]["dmg"]) > first_damage:
            return {"start":start, "first_damage":first_damage, "samples":samples}
    raise RuntimeError("The late second input did not make a second contact")


def saved(ctx):
    training(ctx)
    key = new_name(ctx, "combos", "combo")
    path = f"combos/{key}.json"
    batch.reserve(ctx, "recording-live-combo", (path,), batch.originals(ctx))
    change(ctx, 0, "Mario", routes.fighter_entry("Link")["kind"])
    change(ctx, 1, "Ryu", routes.fighter_entry("Mario")["kind"])
    original_settings = routes._fetch_settings(ctx)
    helper = option(ctx, "combo_helper", "ON")
    after_attempt = option(ctx, "combo_after", "Keep playing")
    attack = controls(ctx)["attack"]
    try:
        with take(ctx, "live-jab-link", 75) as cue:
            contact = positive_contact(ctx, attack, "two-jabs")
            cue("first-link")
            batch.reserve(ctx, "recording-live-combo", (path,), batch.originals(ctx))
            section(ctx, 9, 1)
            at(ctx, "recording/page/9/1", 0)  # + Save last combo is the first action.
            ctx.press("a", 88)
            cue("name-open")
        cursor = keyboard_cursor(ctx)
        with take(ctx, "save-live-combo", 80) as cue:
            type_name(ctx, cursor, key)
            cue("name-accepted")
            stored = json.loads(batch.readback(ctx, (path,))[path])
            state = batch.index_receipt(ctx, "recording-live-combo")
            if stored["name"] != key or stored["recorded_on"] != "Mario" or state["drill"] != {"kind":"combo","id":key}:
                raise RuntimeError(f"Saved file and live active drill differ: {stored}, {state['drill']}")
            links = stored["links"]
            if (len(links) != 1 or (links[0]["from"], links[0]["to"]) != ("jab", "jab")
                    or (links[0]["from_shown"]["variant"], links[0]["to_shown"]["variant"]) != (1, 2)
                    or links[0]["verdict"]["kind"] != "true"):
                raise RuntimeError(f"New combo did not capture one TRUE Jab 1 to Jab 2: {links}")
            routes.tr_close(ctx)
            cue("drill-ready", still=True)
            batch.remember(ctx, "combo", key)
        return save(ctx, "saved-combo", {"id":key, "contact":contact, "drill":state["drill"], "links":links})
    finally:
        # The linked grade row uses the same selected drill; the file baseline belongs to terminal cleanup.
        option(ctx, "combo_after", after_attempt)
        option(ctx, "combo_helper", helper)
        save(ctx, "combo-options-footprint", {"file":"settings.json","restore":"baseline",
             "before_sha":hashlib.sha256(original_settings).hexdigest(),
             "preclose_sha":hashlib.sha256(routes._fetch_settings(ctx)).hexdigest()})


def grade(ctx):
    training(ctx)
    key = batch.load(ctx)["roles"]["combo"]
    if index(ctx)["drill"] != {"kind":"combo","id":key}:
        raise RuntimeError(f"Expected this session's active Mario drill {key}")
    helper = option(ctx, "combo_helper", "ON")
    after_attempt = option(ctx, "combo_after", "Keep playing")
    try:
        page = section(ctx, 9, 1)
        # The released bridge shows a generic Drill action for every combo.
        # With other files on this page the open combo cannot be identified.
        # One eligible combo sits between Save last combo and Drills.
        path = f"combos/{key}.json"
        owners = batch.shared_owners(ctx)
        baseline = batch.originals(ctx)
        if path in baseline or path not in owners or int(page["list.count"]) != 3:
            raise RuntimeError("The native drill page does not isolate the run-owned combo")
        eligible = []
        for filename, digest in {**baseline, **owners}.items():
            if filename.startswith("combos/") and filename.endswith(".json"):
                raw = file_bytes(ctx, filename)
                if hashlib.sha256(raw).hexdigest() != digest:
                    raise RuntimeError("Combo changed since admission: " + filename)
                if json.loads(raw).get("kind") != "input_drill":
                    eligible.append(filename)
        if eligible != [path]:
            raise RuntimeError("The admitted combo files do not identify the open drill")
        hot = index(ctx)["hot"]["combo"]
        if not hot or hot[0] != key:
            raise RuntimeError(f"Run-owned combo is not the first hot combo: {hot}")
        at(ctx, "recording/page/9/1", 1)
        ctx.press("a", 88)
        menu(ctx, **{"list":"recording/file","list.index":"0","list.value":"This becomes the drill"})
        if index(ctx)["drill"] != {"kind": "combo", "id": key}:
            raise RuntimeError("The native active drill changed before the file action")
        ctx.press("a", 88)
        routes.tr_close(ctx)
        if index(ctx)["drill"] != {"kind":"combo","id":key}:
            raise RuntimeError("Drill action lost the selected combo")
        with take(ctx, "combo-grade", 80) as cue:
            cue("ready")
            clean = positive_contact(ctx, controls(ctx)["attack"], "two-jabs")
            time.sleep(.65)
            cue("clean-grade", still=True)
            late = late_contact(ctx, controls(ctx)["attack"])
            time.sleep(.65)
            cue("late-grade")
        with take(ctx, "combo-helper-toggle", 90) as cue:
            cue("with-grade")
            option(ctx, "combo_helper", "OFF")
            cue("grade-hidden-strip-remains")
            option(ctx, "combo_helper", "ON")
            cue("same-grade-restored")
        return save(ctx, "combo-grade", {"id":key, "clean_contact":clean, "late_contact":late,
               "review":"Read ready then actual link count, fault/streak/best in the original. Contact alone does not attest a grade."})
    finally:
        option(ctx, "combo_after", after_attempt)
        option(ctx, "combo_helper", helper)
        change(ctx, 1, "Link", routes.fighter_entry("Mario")["kind"])
        change(ctx, 0, "Pikachu", routes.fighter_entry("Link")["kind"])
