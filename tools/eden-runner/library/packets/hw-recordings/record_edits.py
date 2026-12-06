"""Native Recordings file edits on a pad-authored Player take."""
import hashlib
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
import routes
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from record_drills import new_name
from record_file import close_file, macros, open_active_control, point_macro
from recording_library import at, keyboard_cursor, observe_name, section, type_name


def digest(data):
    return hashlib.sha256(data).hexdigest()


def clear_sidecars(ctx, path):
    for ext in (".tmp", ".bak"):
        if file_bytes(ctx, path + ext, missing=True, transaction_parent=path) is not None:
            raise RuntimeError(f"Native transaction file exists: {path}{ext}")


def owned_bytes(ctx, path):
    wanted = batch.shared_owners(ctx).get(path)
    if path in batch.originals(ctx) or not wanted:
        raise RuntimeError(f"Expected a recording file created in this session: {path}")
    raw = file_bytes(ctx, path)
    if digest(raw) != wanted:
        raise RuntimeError(f"Run-owned recording changed since readback: {path}")
    clear_sidecars(ctx, path)
    return raw


def unchanged_owned(ctx, path, before):
    if owned_bytes(ctx, path) != before:
        raise RuntimeError(f"The run-owned file changed before the write: {path}")


def absent_output(ctx, path):
    if file_bytes(ctx, path, missing=True) is not None:
        raise RuntimeError(f"The new output path became occupied: {path}")
    clear_sidecars(ctx, path)


def proof(ctx, name, value):
    capture = json.loads((Path(ctx.row_dir) / f"{name}-take.json").read_bytes())
    return save(ctx, name + "-proof", {**value, "capture":capture})


def wait_doc(ctx, path, expected):
    end = time.monotonic() + 8
    while True:
        raw = file_bytes(ctx, path, missing=True)
        if raw is not None and expected(json.loads(raw)):
            return raw
        if time.monotonic() >= end:
            raise RuntimeError(f"Native file {path} did not acquire the expected change")
        ctx.check_stop()
        time.sleep(.08)


def check_rename(original, changed, name):
    if name == original["name"] or changed != {**original, "name": name}:
        raise RuntimeError("The rename must change just the name on the original file")


def check_crop(original, cropped, name, start, end):
    frames = original["frames"]
    if not 0 < start < end <= len(frames) or cropped["name"] != name or cropped["frames"] != frames[start:end]:
        raise RuntimeError("The new recording differs from the strict input window shown in Crop")


def check_made(doc, name, source):
    if (doc.get("kind") == "input_drill" or doc.get("name") != name or doc.get("made_from") != source
            or doc.get("recorded_on") != "Pikachu"
            or not any(link.get("from") == link.get("to") == "jab" for link in doc.get("links", []))):
        raise RuntimeError("Make combo did not save the named Pikachu jab link from the played recording")


def check_sequence_edit(before, after, order):
    if before["combos"] == order or after != {**before, "combos": order}:
        raise RuntimeError("Edit combos must change only the member order on the original sequence")


def player_source(ctx):
    training(ctx)
    key = batch.load(ctx)["roles"]["player"]
    path = f"macros/{key}.json"
    raw = owned_bytes(ctx, path)
    if index(ctx)["active"]["player"] != key or not json.loads(raw).get("frames"):
        raise RuntimeError("Expected this session’s ordinary Player take, active on Player 1")
    return key, path, raw


def same_control(ctx, expected):
    """Re-read the native focus after transfers or filming; a new ack also retires an identical-looking row."""
    fields = ("scene", "open", "ack", "ack.result", "page", "keyboard", "editor", "list",
              "list.count", "list.index", "list.value", "recording.page.role")
    current = menu(ctx)
    if not expected.get("ack") or any(key not in expected or current.get(key) != expected[key] for key in fields):
        raise RuntimeError("The witnessed native Recording control changed before input")


def confirm_control(ctx, expected, button):
    same_control(ctx, expected)
    ctx.press(button, 88)


def macro_action(ctx, key, expected, offset):
    """Identify the still-open ordinary Player file before traversing its fixed action suffix."""
    lib = macros(ctx)
    page = section(ctx, 8, 1)
    point_macro(ctx, key, "player", lib, page)
    active = open_active_control(ctx, key, "player", lib)
    if active["list.value"] != "On · Player 1" or lib[key].get("kind") == "chain":
        raise RuntimeError("Open file must be the active ordinary Player take")
    count = int(active["list.count"])
    if index(ctx)["active"]["player"] != key or owned_bytes(ctx, f"macros/{key}.json") != expected:
        raise RuntimeError("Recording or native role changed before its file action")
    same_control(ctx, active)
    control = at(ctx, "recording/file", count - offset)
    if control["recording.page.role"] != "player" or int(control["list.count"]) != count:
        raise RuntimeError("Recording or native role changed before its file action")
    return page["recording.page.role"], control


def replace_draft(ctx, original, requested, before_submit):
    menu(ctx, keyboard="1")
    eden = not routes.on_switch(ctx)
    if eden:
        observe_name(ctx, original)
    else:
        keyboard_cursor(ctx)
    # Move the text caret to the end, then remove precisely the known draft.
    for _ in original:
        ctx.press("r", 100)
        time.sleep(.08)
    for remaining in range(len(original) - 1, -1, -1):
        ctx.press("b", 100)
        time.sleep(.08)
        if eden:
            observe_name(ctx, original[:remaining])
    type_name(ctx, keyboard_cursor(ctx), requested, before_submit=before_submit)
    menu(ctx, keyboard="0")


def publish_readback(ctx, path, raw):
    if batch.readback(ctx, (path,))[path] != raw:
        raise RuntimeError(f"File changed before ownership readback: {path}")


def rename(ctx):
    key, path, raw = player_source(ctx)
    doc = json.loads(raw)
    lib = macros(ctx)
    name = new_name(ctx, "macros", "ren", library=lib)
    track_path = f"macros/{key}.pos"
    track = file_bytes(ctx, track_path)
    if digest(track) != batch.shared_owners(ctx).get(track_path):
        raise RuntimeError("Source position track is not the owned track")
    (Path(ctx.row_dir) / "original-macro.json").write_bytes(raw)
    with take(ctx, "recording-rename", 120) as cue:
        role, control = macro_action(ctx, key, raw, 5)
        cue("rename-action")
        confirm_control(ctx, control, "a")
        replace_draft(ctx, doc["name"], name, lambda: unchanged_owned(ctx, path, raw))
        renamed = wait_doc(ctx, path, lambda value: value.get("name") == name)
        check_rename(doc, json.loads(renamed), name)
        if file_bytes(ctx, track_path) != track or index(ctx)["active"]["player"] != key:
            raise RuntimeError("Rename changed the position track or the active Player ID")
        publish_readback(ctx, path, renamed)
        menu(ctx, **{"list": "recording/file"})
        cue("renamed-breadcrumb")
        ctx.press("b", 88)
        menu(ctx, **{"list": "recording/page/8/1"})
        point_macro(ctx, key, "player", macros(ctx), menu(ctx))
        cue("renamed-list")
        close_file(ctx, role)
    return proof(ctx, "recording-rename", {"id": key, "before": digest(raw), "after": digest(renamed),
                "track": digest(track), "old_name": doc["name"], "new_name": name})


CLIP = re.compile(r"\[State\] tr\.menu clip ctx=macro\.p1 total=(\d+) in=(\d+) out=(\d+) cursor=\d+ "
                  r"playing=0 handle=(\S+) running=0\b")


def clip_state(ctx, cursor, handle, total):
    def match(line):
        hit = CLIP.search(line)
        if hit and hit[4] == handle and int(hit[1]) == total:
            return tuple(map(int, hit.groups()[:3]))
        return None
    return routes._wait_bridge_lines(ctx, cursor, time.monotonic()+8, match, "Player crop " + handle)


def crop(ctx):
    key, path, raw = player_source(ctx)
    original = json.loads(raw)
    frames = len(original["frames"])
    track = f"macros/{key}.pos"
    track_sha = batch.shared_owners(ctx)[track]
    if digest(file_bytes(ctx, track)) != track_sha:
        raise RuntimeError("Original position track changed")
    name = new_name(ctx, "macros", "cut")
    new_path, new_track = f"macros/{name}.json", f"macros/{name}.pos"
    original_active = index(ctx)["active"]
    batch.reserve(ctx, "recording-crop-copy", [new_path, new_track], batch.originals(ctx))
    clear_sidecars(ctx, new_path)
    def confirm_output():
        unchanged_owned(ctx, path, raw)
        absent_output(ctx, new_path)
        if file_bytes(ctx, new_track, missing=True) is not None:
            raise RuntimeError("A position track appeared at the reserved crop destination")

    with take(ctx, "recording-crop-copy", 150) as cue:
        role, control = macro_action(ctx, key, raw, 3)
        cursor = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), hold=False)
        try:
            confirm_control(ctx, control, "a")
            _, start, end = clip_state(ctx, cursor, "playhead", frames)
            if (start, end) != (0, frames):
                raise RuntimeError("The Player editor did not open the full recording")
            ctx.press("l", 88)
            clip_state(ctx, cursor, "in", frames)
            ctx.press("right", 40)
            _, start, end = clip_state(ctx, cursor, "in", frames)
            if not 0 < start < end == frames:
                raise RuntimeError("The In handle did not shorten the original window")
            cue("shorter-window")
            ctx.press("a", 88)
            replace_draft(ctx, original["name"], name, confirm_output)
            data = batch.readback(ctx, (new_path, new_track))
            check_crop(original, json.loads(data[new_path]), name, start, end)
            if owned_bytes(ctx, path) != raw or digest(file_bytes(ctx, track)) != track_sha:
                raise RuntimeError("The crop overwrote its original recording or track")
            if index(ctx)["active"] != {**original_active, "player": name}:
                raise RuntimeError("The new crop did not replace just the active Player take")
            ctx.press("b", 88)
            menu(ctx, keyboard="0")
            page = section(ctx, 8, 1)
            point_macro(ctx, name, "player", macros(ctx), page)
            cue("original-and-copy")
            close_file(ctx, role)
            ctx.play("play-player")
            menu(ctx, **{"playback.indicator": "player"})
            cue("copy-playing")
            menu(ctx, **{"playback.indicator": ""})
        finally:
            cursor.close()
    return proof(ctx, "recording-crop-copy", {"source_id":key,"copy_id":name,"source_sha":digest(raw),
                "copy_sha":digest(data[new_path]),"copy_track_sha":digest(data[new_track]),"window":[start,end]})


def collection(ctx, folder):
    docs = {}
    for path, expected in {**batch.originals(ctx), **batch.shared_owners(ctx)}.items():
        if Path(path).parent.as_posix() == folder and path.endswith(".json"):
            raw = file_bytes(ctx, path)
            if digest(raw) != expected:
                raise RuntimeError(f"Admitted library bytes changed: {path}")
            docs[Path(path).stem] = json.loads(raw)
    return docs


def numbered_combo(docs, occupied):
    names = {doc["name"] for doc in docs.values()}
    number = 1
    while f"Combo {number}" in names:
        number += 1
    name = f"Combo {number}"
    base = f"combo-{number}"
    key, suffix = base, 1
    while any(f"combos/{key}{ext}" in occupied for ext in (".json", ".json.bak")):
        suffix += 1
        key = f"{base}-{suffix}"
    return name, key


def make_combo(ctx):
    key, path, raw = player_source(ctx)
    original = json.loads(raw)
    if (sum(a["move"] == "jab" for a in original.get("actions", [])) != 4
            or original["start"]["fighter_kind"] != routes.fighter_entry("Pikachu")["kind"]):
        raise RuntimeError("Make combo needs the pad-authored Pikachu four-jab recording")
    inventory = {**batch.originals(ctx), **batch.shared_owners(ctx)}
    name, new_key = numbered_combo(collection(ctx, "combos"), inventory)
    new_path = f"combos/{new_key}.json"
    batch.reserve(ctx, "recording-make-combo", (new_path,), batch.originals(ctx))
    clear_sidecars(ctx, new_path)
    before = index(ctx)
    with take(ctx, "recording-make-combo", 120) as cue:
        role, control = macro_action(ctx, key, raw, 2)
        cue("make-combo-action")
        absent_output(ctx, new_path)
        if index(ctx)["active"]["player"] != key:
            raise RuntimeError("The active Player changed before Make combo")
        confirm_control(ctx, control, "a")
        playing = menu(ctx, **{"playback.indicator":"player"})
        cue("player-pass")
        during = pair(ctx)
        menu(ctx, **{"playback.indicator":""})
        made = batch.readback(ctx, (new_path,))[new_path]
        check_made(json.loads(made), name, key)
        after = batch.index_receipt(ctx, "recording-make-combo")
        if (owned_bytes(ctx, path) != raw or after["active"] != before["active"]
                or after.get("drill") != before.get("drill") or after["hot"]["combo"][0] != new_key):
            raise RuntimeError("Make combo changed the source, roles or drill, or failed to publish the new hot combo")
        # Return from the selected macro before opening the combo column.
        if menu(ctx)["open"] == "1":
            close_file(ctx, role)
        from record_connections import focus_combo
        focus_combo(ctx, new_key)
        ctx.press("a", 88)
        menu(ctx, **{"list":"recording/file"})
        source = at(ctx, "recording/file", 1)
        if source["list.value"] != "from " + original["name"]:
            raise RuntimeError("The opened combo does not identify the source recording")
        cue("made-from-recording")
        routes.tr_close(ctx)
    return proof(ctx, "recording-make-combo", {"source_id":key,"source_sha":digest(raw),"id":new_key,
                "name":name,"sha256":digest(made),"during":during,"playback":playing,"source_control":source})


def show_picker(ctx, order, combos):
    items = sorted((k for k,v in combos.items() if v.get("kind") != "input_drill"),
                   key=lambda key: (combos[key]["name"].lower(), key))
    state = menu(ctx, **{"list":"recording/picker"})
    if int(state["list.count"]) != len(items):
        raise RuntimeError("The combo picker differs from the admitted combo inventory")
    for key in order:
        if sum(combos[k]["name"] == combos[key]["name"] for k in items) != 1:
            raise RuntimeError(f"Picker cannot uniquely identify the required combo: {key}")
    return items


def sequence(ctx):
    from recording_fixtures import ORIGINALS, MARIO, KIRBY
    from record_connections import combo_fixture
    from recording_library import page_order
    training(ctx)
    order = [Path(MARIO).stem, Path(KIRBY).stem]
    for key, path in zip(order, (MARIO, KIRBY)):
        combo_fixture(ctx, key, ORIGINALS[path])
    combos = collection(ctx, "combos")
    sequences = collection(ctx, "sequences")
    name = new_name(ctx, "sequences", "seq", library=sequences)
    path = f"sequences/{name}.json"
    batch.reserve(ctx, "recording-drill-order", (path,), batch.originals(ctx))
    clear_sidecars(ctx, path)
    with take(ctx, "recording-drill-order", 150) as cue:
        page = section(ctx, 9, 0)
        if int(page["list.count"]) != len(sequences) + 1:
            raise RuntimeError("Sequence page differs from the admitted inventory")
        at(ctx, "recording/page/9/0", len(sequences))
        ctx.press("a", 88)
        items = show_picker(ctx, order, combos)
        for key in order:
            at(ctx, "recording/picker", items.index(key))
            ctx.press("a", 88)
        cue("two-ranked-combos")
        ctx.press("x", 88)
        replace_draft(ctx, "", name, lambda: absent_output(ctx, path))
        raw = batch.readback(ctx, (path,))[path]
        created = json.loads(raw)
        if created["name"] != name or created["combos"] != order:
            raise RuntimeError("New sequence does not contain the two selected combo IDs in order")
        sequences[name] = created
        page = section(ctx, 9, 0)
        if int(page["list.count"]) != len(sequences) + 1:
            raise RuntimeError("Opening the saved sequence requires both the pre-existing entries and the new one")
        ids = page_order({key:doc["name"] for key,doc in sequences.items()}, index(ctx)["hot"]["sequence"])
        at(ctx, "recording/page/9/0", ids.index(name))
        ctx.press("a", 88)
        first = at(ctx, "recording/file", 0)
        if first["list.value"] != "This becomes the drill" or int(first["list.count"]) != len(order) + 4:
            raise RuntimeError("Expected the new two-member sequence's file controls")
        ctx.press("a", 88)
        wait_doc(ctx, "recording-index.json", lambda doc: doc.get("drill") == {"kind":"sequence","id":name})
        cue("saved-sequence-order")
        edit_action = at(ctx, "recording/file", 1 + len(order))
        if owned_bytes(ctx, path) != raw or index(ctx)["drill"] != {"kind":"sequence","id":name}:
            raise RuntimeError("Open sequence identity or bytes changed before Edit combos")
        confirm_control(ctx, edit_action, "a")
        (Path(ctx.row_dir) / "sequence-before-edit.json").write_bytes(raw)
        items = show_picker(ctx, order, combos)
        at(ctx, "recording/picker", items.index(order[0]))
        ctx.press("r", 88)
        ctx.press("a", 88)
        selection = menu(ctx, **{"list":"recording/picker", "list.index":str(items.index(order[0])), "list.count":str(len(items))})
        if owned_bytes(ctx, path) != raw or index(ctx)["drill"] != {"kind":"sequence","id":name}:
            raise RuntimeError("Owned sequence changed while editing the picker")
        confirm_control(ctx, selection, "x")
        changed = wait_doc(ctx, path, lambda d: d.get("combos") != order)
        check_sequence_edit(created, json.loads(changed), order[::-1])
        publish_readback(ctx, path, changed)
        for key, donor in zip(order, (MARIO, KIRBY)):
            combo_fixture(ctx, key, ORIGINALS[donor])
        menu(ctx, **{"list":"recording/file"})
        cue("reversed-sequence-order")
        routes.tr_close(ctx)
    return proof(ctx, "recording-drill-order", {"id":name,"created_sha":digest(raw),
                "edited_sha":digest(changed),"before":order,"after":order[::-1],"inputs":ORIGINALS})
