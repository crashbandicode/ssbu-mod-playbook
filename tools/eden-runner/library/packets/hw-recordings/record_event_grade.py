"""Author a native Mario jab link, then film its matched and altered controller inputs."""
from copy import deepcopy
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import file_bytes, menu, pair, save, take, training
from record_connections import PAGE, combo_fixture
from record_drills import change
from record_other_fighter import calibrate_jab, read_selection, restore_fighter
from record_placement import admitted_index, apply_index_uses, index_doc
from recording_inputs import contact_setup, controls, focus_option
from recording_library import at, keyboard_cursor, section, type_name


CASES = {"cdown": ("cdown", "cup", "drift"), "dash": ("dash", "no-dash"), "drop": ("drop",)}
ROWS = {"cdown": "recording-grade-cstick", "dash": "recording-grade-dash", "drop": "recording-grade-drop"}


def verify_reference(name, record):
    links = record.get("links", [])
    if name not in CASES or record.get("name") != name or record.get("recorded_on") != "Mario" or len(links) != 1:
        raise RuntimeError("The newly saved name, fighter or link count differs from the authored exchange")
    link = links[0]
    if (link.get("from"), link.get("to")) != ("jab", "jab"):
        raise RuntimeError("The new combo did not capture the authored pair of Mario jabs")
    fields_needed = [{"kind": "release", "button": "attack"}, {"kind": "press", "button": "attack"}]
    if name == "drop":
        verdict = link.get("verdict", {})
        if verdict.get("kind") != "drop" or type(verdict.get("link")) is not int:
            raise RuntimeError("The new long-gap pair did not produce a native DROP link")
    else:
        if (link.get("from_shown", {}).get("variant"), link.get("to_shown", {}).get("variant")) != (1, 2):
            raise RuntimeError("The new combo did not capture Jab 1 into Jab 2")
        fields_needed.append({"kind": "cstick", "dir": "down"} if name == "cdown" else
                             {"kind": "flick", "flick": "dash", "dir": "forward"})
    events = link.get("events", [])
    for fields in fields_needed:
        if not any(type(event.get("offset")) is int and all(event.get(k) == v for k, v in fields.items())
                   for event in events):
            raise RuntimeError(f"Missing timed native input in {name}: {fields}")
    return link


def new_drill_index(before, raw, name):
    current = index_doc(raw)
    expected = deepcopy(before)
    expected["drill"] = {"kind": "combo", "id": name}
    apply_index_uses(expected, current, {("combo", name): 0})
    if json.dumps(expected, sort_keys=True) != json.dumps(current, sort_keys=True):
        raise RuntimeError("Native index changed outside recording and selecting this combo")
    return current


def require_selection(ctx, previous, name):
    current = read_selection(ctx)
    if current.get("drill") != {"kind": "combo", "id": name} or current.get("active") != previous["active"]:
        raise RuntimeError("The current native drill or active recording roles differ from the authored file")
    return current


def admit_prior(ctx, name, previous):
    prior = previous.get("drill")
    if prior is None:
        return
    prior_name = prior.get("id")
    predecessors = list(CASES)[:list(CASES).index(name)]
    if prior.get("kind") != "combo" or prior_name not in predecessors:
        raise RuntimeError("The active drill is outside this session's preceding event rows")
    path = f"combos/{prior_name}.json"
    entry = batch.load(ctx)["files"].get(path, {})
    raw = file_bytes(ctx, path)
    digest = hashlib.sha256(raw).hexdigest()
    if (entry.get("row") != ROWS[prior_name] or entry.get("state") != "created"
            or entry.get("preclose_sha") != digest or batch.shared_owners(ctx).get(path) != digest):
        raise RuntimeError("The preceding drill differs from its session owner or digest")
    verify_reference(prior_name, json.loads(raw))


def play_exchange(ctx, pattern, attack, reach, qualify):
    start = contact_setup(ctx, ("Mario", "Link"), face_target=True, measured_reach=reach)
    if float(start["positions"][0]["lr"]) != 1:
        raise RuntimeError("The recorded forward-stick route requires Mario facing right")
    qualify()
    segment = f"grade-{pattern}-{attack}"
    ctx.play(segment, among=("grade-cdown-a", "grade-cdown-x", "grade-cdown-y",
                             "grade-cup-a", "grade-cup-x", "grade-cup-y",
                             "grade-drift-a", "grade-drift-x", "grade-drift-y",
                             "grade-dash-a", "grade-dash-x", "grade-dash-y",
                             "grade-no-dash-a", "grade-no-dash-x", "grade-no-dash-y",
                             "grade-drop-a", "grade-drop-x", "grade-drop-y"))
    end = pair(ctx)
    for seat in (0, 1):
        if end["positions"][seat]["kind"] != start["positions"][seat]["kind"]:
            raise RuntimeError("Fighter identity changed during the exchange")
    if float(end["positions"][1]["dmg"]) <= float(start["positions"][1]["dmg"]):
        raise RuntimeError("The controller exchange did not damage Link")
    return {"segment": segment, "before": start, "after": end}


def submit_reference(ctx, name, reserve, confirm):
    issued = False

    def before_submit():
        nonlocal issued
        reserve()
        issued = True

    try:
        type_name(ctx, keyboard_cursor(ctx), name, before_submit=before_submit)
    except Exception as error:
        if issued:
            try:
                if file_bytes(ctx, f"combos/{name}.json", missing=True) is not None:
                    confirm()
            except Exception as probe:
                error.add_note(f"Unconfirmed native write: {probe}")
        raise
    return confirm()


def event_grade(ctx, name):
    row = ROWS[name]
    path = f"combos/{name}.json"
    training(ctx)
    previous = read_selection(ctx)
    admit_prior(ctx, name, previous)
    player, cpu = (routes.fighter_entry(fighter) for fighter in ("Pikachu", "Link"))
    stock = pair(ctx)["positions"]
    if [int(stock[i]["kind"]) for i in (0, 1)] != [player["kind"], cpu["kind"]]:
        raise RuntimeError("The admitted stock pair must be Pikachu and Link")
    # Observe the two factory options without changing settings or the player's timing tolerance.
    for action, expected in (("combo_helper", "ON"), ("combo_after", "Keep playing")):
        value = focus_option(ctx, action)["list.value"].strip(" <>[]")
        routes.tr_close(ctx)
        if value != expected:
            raise RuntimeError(f"{action} is {value!r}, expected {expected!r}")
    attack = controls(ctx)["attack"]
    if attack not in ("a", "x", "y"):
        raise RuntimeError("There is no qualified controller segment for the measured Attack button")
    for filename, digest in {**batch.originals(ctx), **batch.shared_owners(ctx)}.items():
        item = Path(filename)
        if item.parent == Path("combos") and item.suffix == ".json":
            if combo_fixture(ctx, item.stem, digest)["name"].casefold() == name.casefold():
                raise RuntimeError("The proposed combo name is already present in the native library")
    originals = batch.originals(ctx)
    batch.reserve(ctx, row, [path], originals)
    _, before_index = admitted_index(ctx)

    def unchanged_prior():
        current = read_selection(ctx)
        if current.get("drill") != previous.get("drill") or current["active"] != previous["active"]:
            raise RuntimeError("The recording selection changed before authoring the reference")
        admit_prior(ctx, name, current)

    def restore():
        owner = menu(ctx)
        if owner.get("keyboard") != "0" or owner.get("recording.popup.open") != "0":
            raise RuntimeError("Input owner has not returned for roster checkout; close the owned title")
        routes.tr_close(ctx)
        restore_fighter(ctx, player, cpu, routes.fighter_entry("Mario"))

    try:
        change(ctx, 0, "Mario", cpu["kind"])
        with take(ctx, "grade-" + name, 240) as cue:
            reach = calibrate_jab(ctx, ("Mario", "Link"))
            authored = play_exchange(ctx, name, attack, reach, unchanged_prior)
            save(ctx, "authored-exchange", authored)
            section(ctx, 9, 1)
            save_row = at(ctx, PAGE, 0)
            unchanged_prior()
            batch.reserve(ctx, row, [path], originals)
            menu(ctx, open="1", page="recording", **{"list": PAGE, "list.index": "0",
                 "recording.page.role": save_row["recording.page.role"], "list.count": save_row["list.count"]})
            ctx.press("a", 88)

            def reserve_name():
                batch.reserve(ctx, row, [path], originals)

            def confirm_saved():
                index_raw = file_bytes(ctx, batch.INDEX)
                active = new_drill_index(before_index, index_raw, name)

                def validate(files):
                    verify_reference(name, json.loads(files[path]))
                raw = batch.readback(ctx, [path], validate=validate)[path]
                batch.index_receipt(ctx, row, expected=index_raw)
                digest = hashlib.sha256(raw).hexdigest()
                save(ctx, "event-reference", {"path": path, "sha256": digest, "file": json.loads(raw), "index": active})
                return digest

            digest = submit_reference(ctx, name, reserve_name, confirm_saved)
            routes.tr_close(ctx)

            def same_reference():
                admitted_index(ctx)
                require_selection(ctx, previous, name)
                if hashlib.sha256(file_bytes(ctx, path)).hexdigest() != digest:
                    raise RuntimeError("Native combo bytes changed before or during grading")

            def before_grade():
                same_reference()
                if name == "drop":
                    cue("streak-before-drop")

            attempts = []
            for pattern in CASES[name]:
                attempts.append(play_exchange(ctx, pattern, attack, reach, before_grade))
                cue(pattern)
                save(ctx, "event-attempts", attempts)
            same_reference()
    except Exception as error:
        try:
            restore()
        except Exception as checkout:
            error.add_note(f"Roster awaits closed-title checkout: {checkout}")
        raise
    else:
        restore()
    capture = json.loads((Path(ctx.row_dir) / f"grade-{name}-take.json").read_bytes())
    return {"capture": capture, "file": path, "sha256": digest, "attempts": [x["segment"] for x in attempts],
            "grade": "Read the helper at each cue in this row's original movie."}
