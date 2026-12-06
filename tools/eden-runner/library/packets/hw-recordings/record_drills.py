
"""Mario/Ryu live combo, native name entry and physical grading with at most three film cues per claim."""
from contextlib import contextmanager
from copy import deepcopy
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
from recording_inputs import (contact_setup, controls, require_roster, restore_on_exit,
                              roster_kinds, temporary_option, training_epoch)
from recording_library import at, keyboard_cursor, section, type_name


def change(ctx, seat, name, before, observe=None):
    if observe is None:
        # The cross-fighter drill supplies the expected other seat and has its own visit anchor.
        with training_epoch(ctx) as observed:
            observed()
            current = roster_kinds(ctx)
            if current[1 - seat] != before:
                raise RuntimeError("The other fighter changed before opening the roster picker")
            return change(ctx, seat, name, current, observed)
    fighter = routes.fighter_entry(name)
    observe()
    if roster_kinds(ctx) != before:
        raise RuntimeError("Native roster changed before opening the fighter picker")
    roster.pick_grid(ctx, seat, fighter["tile"])
    observe()
    if roster_kinds(ctx) != before:
        raise RuntimeError("Native roster changed before confirming the fighter")
    roster.apply(ctx, fighter["tile"])
    return roster.settled(ctx, [fighter["kind"] if i == seat else before[i] for i in (0, 1)])


@contextmanager
def roster_checkout(ctx, *, choices, keep=False, observe):
    """Return this row's recognized intermediate fighters to the Training donor."""
    names = ("Pikachu", "Link")
    allowed = [{routes.fighter_entry(name)["kind"] for name in (baseline, *alternate)}
               for baseline, alternate in zip(names, choices, strict=True)]

    def restore():
        state = observe()
        current = roster_kinds(ctx)
        if any(current[i] not in allowed[i] for i in (0, 1)):
            raise RuntimeError(f"Unrecognized native roster during checkout: {current}")
        if state["open"] == "1":
            routes.tr_close(ctx)
            observe()
        for seat in (1, 0):
            if current[seat] != routes.fighter_entry(names[seat])["kind"]:
                change(ctx, seat, names[seat], current, observe)
                current = roster_kinds(ctx)
        require_roster(ctx, *names)

    done = False
    with restore_on_exit(lambda: None if keep and done else restore(), "Training roster"):
        yield
        done = True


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
    before = require_roster(ctx, "Pikachu", "Link")
    original_settings = routes._fetch_settings(ctx)
    key = new_name(ctx, "combos", "combo")
    path = f"combos/{key}.json"
    label = "recording-live-combo"
    originals = batch.originals(ctx)
    batch.reserve(ctx, label, (path,), originals)
    attack = controls(ctx)["attack"]

    def receipt():
        save(ctx, "combo-options-footprint", {"file":"settings.json","restore":"baseline",
             "before_sha":hashlib.sha256(original_settings).hexdigest(),
             "preclose_sha":hashlib.sha256(routes._fetch_settings(ctx)).hexdigest()})

    # The linked grade row uses the same selected drill and fighters on a successful handoff.
    with (training_epoch(ctx) as observe,
          roster_checkout(ctx, choices=(("Mario",), ("Ryu",)), keep=True, observe=observe),
          restore_on_exit(receipt, "Combo settings receipt"),
          temporary_option(ctx, "combo_helper", "ON"),
          temporary_option(ctx, "combo_after", "Keep playing")):
        change(ctx, 0, "Mario", before, observe)
        change(ctx, 1, "Ryu", require_roster(ctx, "Mario", "Link"), observe)
        with take(ctx, "live-jab-link", 75) as cue:
            contact = positive_contact(ctx, attack, "two-jabs")
            cue("first-link")
            section(ctx, 9, 1)
            at(ctx, "recording/page/9/1", 0)  # + Save last combo is the first action.
            # The stock keyboard takes over after A. While Training still owns
            # the bridge, recheck every write path and then the live action.
            batch.reserve(ctx, label, (path,), originals)
            state = observe()
            if (state["list"], state["list.index"]) != ("recording/page/9/1", "0"):
                raise RuntimeError("Lost the native Save last combo action before input")
            ctx.press("a", 88)
            cue("name-open")
        cursor = keyboard_cursor(ctx)
        with take(ctx, "save-live-combo", 80) as cue:
            type_name(ctx, cursor, key)
            cue("name-accepted")
            drill = {"kind": "combo", "id": key}

            def validate(payloads):
                stored = json.loads(payloads[path])
                state = batch.index_receipt(ctx, label)
                if stored["name"] != key or stored["recorded_on"] != "Mario" or state["drill"] != drill:
                    raise RuntimeError(f"Saved file and live active drill differ: {stored}, {state['drill']}")
                links = stored["links"]
                if (len(links) != 1 or (links[0]["from"], links[0]["to"]) != ("jab", "jab")
                        or (links[0]["from_shown"]["variant"], links[0]["to_shown"]["variant"]) != (1, 2)
                        or links[0]["verdict"]["kind"] != "true"):
                    raise RuntimeError(f"New combo did not capture one TRUE Jab 1 to Jab 2: {links}")

            stored = json.loads(batch.readback(ctx, (path,), validate=validate)[path])
            routes.tr_close(ctx)
            cue("drill-ready", still=True)
            batch.remember(ctx, "combo", key)
        return save(ctx, "saved-combo", {"id": key, "contact": contact, "drill": drill, "links": stored["links"]})


def confirm_grade_selection(ctx, before, observe):
    raw = file_bytes(ctx, batch.INDEX, missing=True)
    if raw is None:
        raise RuntimeError("No recording index after the native Drill selection")
    current = batch.index_doc(raw)
    expected = deepcopy(before)
    # Reselecting the existing Drill republishes the same active roles and binding.
    batch.apply_index_uses(expected, current, batch.selection_uses(expected, expected["bound_save"]))
    if json.dumps(current, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise RuntimeError("The recording index changed outside the qualified Drill selection")
    observe()
    batch.index_receipt(ctx, "recording-combo-grade", expected=raw)


def activate_grade_drill(ctx, key, focused, digest, observe):
    from record_other_fighter import press_once
    from record_placement import admitted_index

    io = routes.BridgePickerIO(ctx)
    row = {"open": "1", "page": "recording", "list": "recording/page/9/1", "list.index": "1", "list.count": "3"}
    action = {"open": "1", "page": "recording", "list": "recording/file", "list.index": "0",
              "list.value": "This becomes the drill"}
    path = f"combos/{key}.json"
    try:
        observe()
        origin = routes._tr_current(io, time.monotonic() + 8)
        if (any(origin.values.get(field) != value for field, value in row.items())
                or any(origin.values.get(field) != focused.get(field)
                       for field in ("depth", "recording.page.role", "ack"))):
            raise RuntimeError("The isolated combo row lost its native focus")
        opened = press_once(ctx, io, origin)
        menu(ctx, **action)
        _, before = admitted_index(ctx)
        if (before["drill"] != {"kind": "combo", "id": key} or before["hot"]["combo"][:1] != [key]
                or hashlib.sha256(file_bytes(ctx, path)).hexdigest() != digest):
            raise RuntimeError("The owned combo or native Drill changed before selection")
        observe()
        fresh = routes._tr_current(io, time.monotonic() + 8)
        routes.native_picker.same_epoch(opened, fresh, in_flight=True)
        if (fresh.values.get("ack") != opened.values.get("ack")
                or fresh.values.get("recording.page.role") != origin.values.get("recording.page.role")
                or any(fresh.values.get(field) != opened.values.get(field) for field in ("depth", "list.count"))
                or any(fresh.values.get(field) != value for field, value in action.items())):
            raise RuntimeError("The native Drill action lost its focus")
        armed = press_once(ctx, io, fresh)
        observe()
        routes.tr_close(ctx)
        closed = routes._tr_current(io, time.monotonic() + 8)
        routes.native_picker.same_epoch(armed, closed, in_flight=True)
        if closed.values.get("open") != "0" or hashlib.sha256(file_bytes(ctx, path)).hexdigest() != digest:
            raise RuntimeError("The owned combo changed during native Drill selection")
        confirm_grade_selection(ctx, before, observe)
    finally:
        io.cursor.close()


def grade(ctx):
    training(ctx)
    require_roster(ctx, "Mario", "Ryu")
    with (training_epoch(ctx) as observe,
          roster_checkout(ctx, choices=(("Mario",), ("Ryu",)), observe=observe)):
        key = batch.load(ctx)["roles"]["combo"]
        path = f"combos/{key}.json"
        batch.owned_bytes(ctx, path)
        if index(ctx)["drill"] != {"kind":"combo","id":key}:
            raise RuntimeError(f"Expected this session's active Mario drill {key}")
        attack = controls(ctx)["attack"]
        with (temporary_option(ctx, "combo_helper", "ON"),
              temporary_option(ctx, "combo_after", "Keep playing")):
            return grade_owned(ctx, key, path, attack, observe)


def grade_owned(ctx, key, path, attack, observe):
    page = section(ctx, 9, 1)
    # The released bridge shows a generic Drill action for every combo.
    # With other files on this page the open combo cannot be identified.
    # One eligible combo sits between Save last combo and Drills.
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
    activate_grade_drill(ctx, key, observe(), owners[path], observe)
    with take(ctx, "combo-grade", 80) as cue:
        cue("ready")
        clean = positive_contact(ctx, attack, "two-jabs")
        time.sleep(.65)
        cue("clean-grade", still=True)
        late = late_contact(ctx, attack)
        time.sleep(.65)
        cue("late-grade")
    with take(ctx, "combo-helper-toggle", 90) as cue:
        cue("with-grade")
        with temporary_option(ctx, "combo_helper", "OFF"):
            cue("grade-hidden-strip-remains")
        cue("same-grade-restored")
    return save(ctx, "combo-grade", {"id":key, "clean_contact":clean, "late_contact":late,
           "review":"Read ready then actual link count, fault/streak/best in the original. Contact alone does not attest a grade."})
