"""EF-SAV-04: save and restore both native fighters without changing the Load binding."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from contextlib import contextmanager
from functools import partial
import hashlib
import json
import math
from pathlib import PurePosixPath
import time


import native
import routes
from cloud import confirm_numbered_write, numbered_save, numbered_target, saves
from predicates import coherent, contact, require
from save_support import claim, ledger, near_pose, observed_file, reserve, reserve_numbered

NAME = "hw69"
FILE = f"setups/{NAME}.json"
ROLES = ("player", "cpu")
SAVE_ROW = "Save setup here..."
DAMAGE = ("Default", "Save State", "Random Value")
GLYPHS = json.loads(Path(__file__).with_name("setup-glyphs.json").read_text(encoding="utf-8"))
KEYBOARD = (
    (("right", 11), ("a", 5), ("left", 11)),
    (("down", 2), ("right", 5), ("a", 1)),  # h
    (("up", 1), ("left", 4), ("a", 1)),     # w
    (("up", 1), ("right", 4), ("a", 1)),    # 6
    (("right", 3), ("a", 1)),              # 9
)
SETUP_EDITOR = {"open": "1", "page": "saves", "editor": "SetupLibrary", "depth": "1",
                "keyboard": "0"}
NAMING = {"open": "1", "page": "saves", "editor": "SetupSaveHere", "keyboard": "1"}


# Stock text acceptance rule used by routes.preload_notice and the Fighter Mismatch row.
STOCK_TEXT_LIMIT = .30


def text_distance(image, reference):
    from PIL import Image

    left, top, right, bottom = reference["box"]
    width = right - left
    expected = [bit == "1" for row in reference["rows"]
                for bit in f"{int(row, 16):0{width}b}"]
    frame = image.convert("RGB").resize((1280, 720), Image.Resampling.BOX)
    return routes.ink_mismatch(expected, routes._ink(frame.crop((left, top, right, bottom))))


def screen(ctx, key, *, must_match=True, label=None, related=()):
    from PIL import Image

    path = ctx.shot(label or key.replace("_", "-"))
    with Image.open(path) as image:
        distances = {field: text_distance(image, GLYPHS[field]) for field in (key, *related)}
    match = all(distance <= STOCK_TEXT_LIMIT for distance in distances.values())
    if must_match:
        require(match, f"native text did not match {key}: {distances}")
    return {"still": Path(path).name, "distances": distances, "limit": STOCK_TEXT_LIMIT, "matched": match,
            "reference_sha256": {field: GLYPHS[field]["source_sha256"] for field in distances}}


def pad(ctx, button):
    ctx.press(button, 100)
    time.sleep(.08)


def keyboard_text(ctx, expected, window=None):
    cls = "QtSoftwareKeyboardDialog"
    widgets = ctx.call("ui.tree", {"target": cls, "visible_only": True})
    dialogs = [obj for obj in widgets if obj.get("class") == cls and obj.get("visible")
               and obj.get("enabled") and obj.get("id") == obj.get("window") and obj.get("modality")]
    require(len(dialogs) == 1, "expected exactly one visible Eden software keyboard")
    identity = dialogs[0]["id"]
    require(window is None or identity == window, "Eden software keyboard changed during naming")

    def value(name, kind, prop):
        matches = [obj for obj in widgets if obj.get("name") == name and obj.get("class") == kind
                   and obj.get("window") == identity and obj.get("visible")]
        require(len(matches) == 1, f"Eden software keyboard is missing {name}")
        return matches[0].get("properties", {}).get(prop, {}).get("value")

    text = value("text_edit_osk", "QTextEdit", "plainText")
    length = value("label_characters_box", "QLabel", "text")
    require(text == expected and length == f"{len(expected)}/48",
            f"Eden software keyboard expected {expected!r}, observed {text!r} ({length})")
    return {"window": identity, "text": text, "length": length}


def enter_eden_name(ctx):
    initial = keyboard_text(ctx, "Setup")
    window = initial["window"]
    before = Path(ctx.shot("keyboard-initial")).name
    # R moves the applet caret; it leaves the on-screen key selection at row 0, column 0.
    for _ in range(len(initial["text"])):
        pad(ctx, "r")
    keyboard_text(ctx, initial["text"], window)
    edits = []
    for count in range(len(initial["text"]) - 1, -1, -1):
        pad(ctx, "b")
        edits.append(keyboard_text(ctx, initial["text"][:count], window))
    for count, group in enumerate(KEYBOARD[1:], 1):
        for button, times in group:
            for _ in range(times):
                pad(ctx, button)
        native.state(ctx, "tr.menu", NAMING)
        edits.append(keyboard_text(ctx, NAME[:count], window))
    return {"backend": "eden-pad-qt-observation", "initial": initial, "initial_still": before,
            "edits": edits, "confirmation": edits[-1],
            "still": Path(ctx.shot("keyboard-hw69")).name}


def menu_row(ctx, title, *, navigate=True):
    if navigate:
        routes.tr_goto(ctx, page="saves", path=[{"row": title}])
    return native.state(ctx, "tr.menu", {"open": "1", "page": "saves", "row": title,
                                          "keyboard": "0", "editor": ""})


def setup_record(raw, saved):
    doc = json.loads(raw)
    require((doc["schema_version"], doc["game_version"], doc["stage_id"], doc["name"])
            == (1, "13.0.5", 0, NAME), "named Setup identity differs")
    return doc, compare_pair(saved, [doc[role] for role in ROLES])


def compare_pair(pair, saved):
    require(len(pair) == len(saved) == 2 and all(a["status"] == a["situation"] == 0 for a in pair),
            "both native fighters must be grounded and idle")
    result = []
    for actor, record in zip(pair, saved, strict=True):
        pose = near_pose(actor, record)
        damage_delta = actor["dmg"] - record["percent"]
        require(damage_delta == 0, f"native damage differs: {damage_delta}")
        result.append({"pose": pose, "damage_delta_percentage_points": damage_delta})
    return result


def displaced(before, after):
    coherent([before, after])
    deltas = [math.hypot(a["x"] - b["x"], a["y"] - b["y"]) for a, b in zip(after, before, strict=True)]
    require(all(delta > .5 for delta in deltas), f"both roles did not positively move: {deltas}")
    return deltas


def pose_record(pair):
    return [{"x": a["x"], "y": a["y"], "lr": a["lr"], "fighter_kind": a["kind"],
             "situation_kind": a["situation"], "percent": a["dmg"]} for a in pair]


def setup_files(ctx):
    baseline = ledger(ctx, "parity-session.json")["file_inventory"]
    inventory = {**baseline, **ledger(ctx, "parity-owned-files.json")}
    return {path: digest for path, digest in inventory.items()
            if PurePosixPath(path).parent == PurePosixPath("setups")}


def verify_files(ctx, inventory):
    for path, digest in inventory.items():
        require(hashlib.sha256(observed_file(ctx, path)).hexdigest() == digest,
                f"native file changed: {path}")


def binding(ctx):
    raw = observed_file(ctx, "recording-index.json", allow_absent=True)
    return json.loads(raw).get("bound_save") if raw else None


@contextmanager
def binding_control(ctx, original, proof, set_value):
    if original is not None:
        yield original, {}
        return
    records = saves(ctx)
    with numbered_save(ctx, records, original,
                       before_unbind=lambda: set_value("save_state_enable", (0,), "toggle", "saves")) as (scratch, digest):
        path = f"saves/{scratch}.json"
        proof["numbered_control"] = {"path": path, "sha256": digest}
        yield scratch, {path: digest}


def wait_pose(ctx, read, saved):
    deadline = time.monotonic() + 8
    while True:
        ctx.check_stop()
        actual = read()
        try:
            return actual, compare_pair(actual, saved)
        except (RuntimeError, ValueError):
            if time.monotonic() >= deadline:
                raise


def find_setup(ctx, count):
    """Walk the native library's four-column grid and inspect the selected-row footer."""
    for index in range(count):
        if index:
            if index % 4:
                pad(ctx, "right")
            else:
                for _ in range(3):
                    pad(ctx, "left")
                pad(ctx, "down")
        native.state(ctx, "tr.menu", SETUP_EDITOR)
        witness = screen(ctx, "library_selected", must_match=False,
                         label=f"library-selection-{index}")
        if witness["matched"]:
            return witness
    raise RuntimeError("the selected Setup name could not be verified")


def idle(ctx):
    native.state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})
    native.state(ctx, "tr.menu", {"open": "0", "keyboard": "0"})
    return native.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})


def clear_eden_stock_pause(ctx):
    # The named keyboard may accept Plus and hand the remaining hold back to stock Training.
    screen = native.state(ctx, "ssbu.ui", {"input.owner": "native"})
    if screen["screen"] == "training" and screen["pause.open"] == "no":
        return
    require(screen["screen"] == "pause" and screen["pause.open"] == "yes"
            and screen["pause.panel"] == "base", "unexpected owner after Eden naming")
    pad(ctx, "plus")
    native.state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no", "input.owner": "native"})


def setup_slot_records(doc):
    # The Setup writer converts each FighterSetup into the corresponding SavedState.
    return {role: {"state": "NoAction", "saved_stage": doc["stage_id"], "steve_state": None,
                   "held_item": None, "mii": None, **doc[role]} for role in ROLES}


def restore_saved(ctx, read, reset, saved, bound, raw, doc, inventory, set_value, proof, cue):
    moved = proof["samples"]["B"] = reset()
    proof["displacement"] = displaced(saved, moved)
    menu_row(ctx, "Setup library")
    pad(ctx, "a")
    native.state(ctx, "tr.menu", SETUP_EDITOR)
    count = 1 + sum(PurePosixPath(path).parent == PurePosixPath("setups") for path in inventory)
    proof["setup_selected"] = find_setup(ctx, count)
    pad(ctx, "a")
    native.state(ctx, "tr.menu", SETUP_EDITOR)
    proof["setup_name"] = screen(ctx, "actions_name")
    focused = native.menu(ctx)
    proof["restore_selected"] = screen(ctx, "restore_here", related=("restore_selected",))
    cue("hw69: Restore here")
    target = numbered_target(ctx)
    reserve_numbered(ctx, boot=target[0])
    require(binding(ctx) == bound and observed_file(ctx, FILE) == raw,
            "the Setup or Load binding changed before Restore here")
    current = native.menu(ctx)
    fields = (*SETUP_EDITOR, "ack", "row", "row_id", "list", "list.index", "editor.sel")
    require(current.block["boot"] == focused.block["boot"] == target[0]
            and all(current.values.get(key) == focused.values.get(key) for key in fields),
            "Setup restore focus changed before input")
    ctx.check_stop()
    pad(ctx, "a")
    routes.tr_close(ctx)
    proof["restore_notice"] = native.state(ctx, "tr.menu", {
        "open": "0", "notice.header": "Setup library",
        "notice.body": "Setup chosen: both fighters move there when you close the menu",
    })
    actual, comparison = wait_pose(ctx, read, [doc[role] for role in ROLES])
    coherent([moved, actual])
    proof["samples"]["restored"] = actual
    proof["restore_comparison"] = comparison
    proof["numbered_restore"] = confirm_numbered_write(ctx, target, setup_slot_records(doc))
    require(binding(ctx) == bound and observed_file(ctx, FILE) == raw,
            "restoring the setup changed its bytes or the Load binding")

    set_value("save_state_enable", (1,), "toggle", "saves")
    before = menu_row(ctx, SAVE_ROW)
    pad(ctx, "a")
    after = menu_row(ctx, SAVE_ROW, navigate=False)
    require(int(after["ack"]) == int(before["ack"]) + 1 and after["ack.result"] == "handled",
            "the Save States Off input was not acknowledged")
    off_glyph = "off_refusal" if routes.on_switch(ctx) else "off_refusal_eden"
    proof["off_refusal"] = screen(ctx, off_glyph, label="off-refusal")
    cue("Save States is Off (Saves page); no naming keyboard")
    routes.tr_close(ctx)
    require(binding(ctx) == bound and observed_file(ctx, FILE) == raw,
            "Save States Off changed its bytes or the Load binding")
    verify_files(ctx, inventory)


def run(ctx):
    read = partial(native.roles, ctx)
    idle(ctx)
    baseline = read()
    require(all(a["status"] == a["situation"] == 0 and a["dmg"] == 0 for a in baseline),
            "named Setup requires idle stock spawn with both fighters at zero damage")
    inventory = setup_files(ctx)
    old_binding = binding(ctx)
    reserve_numbered(ctx, boot=numbered_target(ctx)[0])
    if old_binding is not None:
        bound_file = f"saves/{old_binding}.json"
        admitted = ledger(ctx, "parity-session.json")["file_inventory"]
        owned = ledger(ctx, "parity-owned-files.json")
        inventory[bound_file] = owned[bound_file] if bound_file in owned else admitted[bound_file]
    verify_files(ctx, inventory)
    reserve(ctx, FILE, transaction_files=True)

    with native.taking(ctx, "named-setup", 420) as (proof, cue), native.restoring(ctx, proof) as set_value:
        proof["baseline"] = baseline
        proof["initial_binding"] = old_binding
        set_value("mash_state", ())
        set_value("follow_up", ())
        set_value("hide_cpu", (1,), "toggle")
        set_value("crouch", (1,), "toggle")
        set_value("save_state_enable", (0,), "toggle", "saves")
        for option in ("save_damage_player", "save_damage_cpu"):
            set_value(option, (1,), "list", "saves", DAMAGE)
        reset = lambda: native.reset(ctx, read)
        with binding_control(ctx, old_binding, proof, set_value) as (bound, owned):
            proof["tested_binding"] = bound
            try:
                compare_pair(reset(), pose_record(baseline))
                samples = [native.approach(ctx, read, distance=7)]
                native.tap_action(ctx, "attack", 60)
                native.observe(ctx, samples, read, 2.5)
                contact(samples, 39)
                saved = proof["samples"]["A"] = read()
                displaced(baseline, saved)

                menu_row(ctx, SAVE_ROW)
                pad(ctx, "a")
                native.state(ctx, "tr.menu", NAMING)
                if routes.on_switch(ctx):
                    screen(ctx, "keyboard_initial")
                    for group in KEYBOARD:
                        for button, times in group:
                            for _ in range(times):
                                pad(ctx, button)
                        native.state(ctx, "tr.menu", NAMING)
                    proof["typed"] = screen(ctx, "keyboard_hw69", related=("keyboard_hw69_length",))
                else:
                    proof["typed"] = enter_eden_name(ctx)
                cue("Native name keyboard: hw69")
                pad(ctx, "plus")
                notice = {"notice.header": "Setup library", "notice.body": f"Saved setup {NAME}"}
                if routes.on_switch(ctx):
                    proof["save_menu"] = native.state(ctx, "tr.menu", {
                        "open": "1", "page": "saves", "keyboard": "0", "editor": "",
                    })
                else:
                    proof["save_menu"] = native.state(ctx, "tr.menu", {
                        "keyboard": "0", "editor": "", **notice,
                    })
                    if proof["save_menu"]["open"] == "0":
                        clear_eden_stock_pause(ctx)
                raw = observed_file(ctx, FILE)
                doc, proof["file_pose_comparison"] = setup_record(raw, saved)
                proof["file"] = {"path": FILE, "bytes": len(raw), "sha256": claim(ctx, FILE, raw)}
                require(binding(ctx) == bound, "saving the setup changed the Load binding")
                if proof["save_menu"]["open"] == "1":
                    routes.tr_close(ctx)
                    proof["saved_notice"] = native.state(ctx, "tr.menu", {"open": "0", **notice})
                idle(ctx)

                restore_saved(ctx, read, reset, saved, bound, raw, doc, {**inventory, **owned},
                              set_value, proof, cue)
            finally:
                # X is the native name keyboard's Cancel. Never send it outside that specific editor.
                if native.state(ctx, "tr.menu", {"scene": "training"})["keyboard"] == "1":
                    native.state(ctx, "tr.menu", NAMING)
                    pad(ctx, "x")
                routes.tr_close(ctx)
                idle(ctx)
                reset()
                _, proof["baseline_restore"] = wait_pose(ctx, read, pose_record(baseline))
    return proof
