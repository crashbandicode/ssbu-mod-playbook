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

from PIL import Image

import native
import routes
from cloud import binding as set_binding, chord as save_chord, next_save, saves
from predicates import coherent, contact, require
from save_support import claim, ledger, near_pose, observed_file, reserve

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
    left, top, right, bottom = reference["box"]
    width = right - left
    expected = [bit == "1" for row in reference["rows"]
                for bit in f"{int(row, 16):0{width}b}"]
    frame = image.convert("RGB").resize((1280, 720), Image.Resampling.BOX)
    return routes.ink_mismatch(expected, routes._ink(frame.crop((left, top, right, bottom))))


def screen(ctx, key, *, must_match=True, label=None, related=()):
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
    scratch = next_save(records)
    path = f"saves/{scratch}.json"
    reserve(ctx, path)
    try:
        save_chord(ctx, "down")
        deadline = time.monotonic() + 8
        while (actual := binding(ctx)) is None and time.monotonic() < deadline:
            ctx.check_stop()
            time.sleep(.08)
        require(actual == scratch, "the native Save selected an unexpected binding")
        raw = observed_file(ctx, path)
        records[scratch] = json.loads(raw)
        digest = claim(ctx, path, raw)
        proof["numbered_control"] = {"path": path, "sha256": digest}
        yield scratch, {path: digest}
    finally:
        if scratch in records and binding(ctx) == scratch:
            set_value("save_state_enable", (0,), "toggle", "saves")
            set_binding(ctx, records, scratch, False)
        require(binding(ctx) == original, "the initial unbound state could not be restored")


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


def run(ctx):
    read = partial(native.roles, ctx)
    idle(ctx)
    baseline = read()
    require(all(a["status"] == a["situation"] == 0 and a["dmg"] == 0 for a in baseline),
            "named Setup requires idle stock spawn with both fighters at zero damage")
    inventory = setup_files(ctx)
    old_binding = binding(ctx)
    if old_binding is not None:
        bound_file = f"saves/{old_binding}.json"
        admitted = ledger(ctx, "parity-session.json")["file_inventory"]
        owned = ledger(ctx, "parity-owned-files.json")
        inventory[bound_file] = owned[bound_file] if bound_file in owned else admitted[bound_file]
    verify_files(ctx, inventory)
    reserve(ctx, FILE)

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
                screen(ctx, "keyboard_initial")
                for group in KEYBOARD:
                    for button, times in group:
                        for _ in range(times):
                            pad(ctx, button)
                    native.state(ctx, "tr.menu", NAMING)
                proof["typed"] = screen(ctx, "keyboard_hw69", related=("keyboard_hw69_length",))
                cue("Native name keyboard: hw69")
                pad(ctx, "plus")
                proof["save_menu"] = native.state(ctx, "tr.menu", {
                    "open": "1", "page": "saves", "keyboard": "0", "editor": "",
                })
                raw = observed_file(ctx, FILE)
                doc, proof["file_pose_comparison"] = setup_record(raw, saved)
                proof["file"] = {"path": FILE, "bytes": len(raw), "sha256": claim(ctx, FILE, raw)}
                require(binding(ctx) == bound, "saving the setup changed the Load binding")
                routes.tr_close(ctx)
                proof["saved_notice"] = native.state(ctx, "tr.menu", {
                    "open": "0", "notice.header": "Setup library", "notice.body": f"Saved setup {NAME}",
                })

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
                proof["restore_selected"] = screen(ctx, "restore_here", related=("restore_selected",))
                cue("hw69: Restore here")
                pad(ctx, "a")
                proof["restore_notice"] = native.state(ctx, "tr.menu", {
                    "notice.header": "Setup library",
                    "notice.body": "Setup chosen: both fighters move there when you close the menu",
                })
                routes.tr_close(ctx)
                actual, comparison = wait_pose(ctx, read, [doc[role] for role in ROLES])
                coherent([moved, actual])
                proof["samples"]["restored"] = actual
                proof["restore_comparison"] = comparison
                require(binding(ctx) == bound and observed_file(ctx, FILE) == raw,
                        "restoring the setup changed its bytes or the Load binding")

                set_value("save_state_enable", (1,), "toggle", "saves")
                before = menu_row(ctx, SAVE_ROW)
                pad(ctx, "a")
                after = menu_row(ctx, SAVE_ROW, navigate=False)
                require(int(after["ack"]) == int(before["ack"]) + 1 and after["ack.result"] == "handled",
                        "the Save States Off input was not acknowledged")
                proof["off_refusal"] = screen(ctx, "off_refusal")
                cue("Save States is Off (Saves page); no naming keyboard")
                routes.tr_close(ctx)
                require(binding(ctx) == bound and observed_file(ctx, FILE) == raw,
                        "Save States Off changed its bytes or the Load binding")
                verify_files(ctx, {**inventory, **owned})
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
