"""Recording page controls and the active role persisted by the game."""
from contextlib import contextmanager
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import recording_batch as batch
import routes
from hw_recordings import file_bytes, index, menu, save, take, training
from recording_library import at, page_order, require_unique_name, section


def macros(ctx):
    hashes = {**batch.originals(ctx), **batch.shared_owners(ctx)}
    out = {}
    for p, sha in hashes.items():
        if p.startswith("macros/") and p.endswith(".json"):
            raw = file_bytes(ctx, p)
            if hashlib.sha256(raw).hexdigest() != sha:
                raise RuntimeError(f"Macro differs from session inventory: {p}")
            out[Path(p).stem] = json.loads(raw)
    return out


def active_row(count, is_chain):
    # Set active precedes a fixed suffix. Start-save momentum/offset add rows ahead of it.
    return count - (5 if is_chain else 7)


def point_macro(ctx, identifier, role, library, state):
    original_role = state["recording.page.role"]
    if original_role != role:
        ctx.press("zr", 100)
        state = menu(ctx, **{"recording.page.role": role, "list": "recording/page/8/1"})
    order = page_order({key: doc["name"] for key, doc in library.items()}, index(ctx)["hot"]["macro"],
                       {key for key, doc in library.items() if doc.get("kind") == "chain"})
    if int(state["list.count"]) != len(order) + 2:
        raise RuntimeError("Native macro count differs from the verified file inventory")
    return at(ctx, "recording/page/8/1", 1 + order.index(identifier))


@contextmanager
def focus_macro(ctx, identifier, role="player", library=None):
    if library is None:
        library = macros(ctx)
    state = section(ctx, 8, 1)
    try:
        yield point_macro(ctx, identifier, role, library, state)
    finally:
        close_file(ctx, state["recording.page.role"])


def enter_macro(ctx):
    ctx.press("a", 88)
    return menu(ctx, **{"list": "recording/file"})


def close_file(ctx, original_role):
    try:
        state = menu(ctx)
        if state["list"] == "recording/file":
            ctx.press("b", 88)
            state = menu(ctx, **{"list": "recording/page/8/1"})
        if state["recording.page.role"] != original_role:
            section(ctx, 8, 1)
            ctx.press("zr", 100)
            menu(ctx, **{"recording.page.role": original_role})
    finally:
        routes.tr_close(ctx)


def wait_active(ctx, expected):
    deadline = time.monotonic() + 8
    while True:
        current = index(ctx)["active"]
        if current == expected:
            return current
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Expected both active role IDs {expected}, observed {current}")
        ctx.check_stop()


def linked_label(ctx, library, doc, names):
    if not doc.get("start_save_on", True):
        return None
    chain = doc.get("kind") == "chain"
    if chain:
        members = doc["recordings"]
        doc = library.get(members[0], {}) if members else {}
        if doc.get("kind") == "chain":
            return None
    key = doc.get("start_save")
    if not key:
        return None
    if key not in names:
        raw = file_bytes(ctx, f"saves/{key}.json", missing=True)
        names[key] = json.loads(raw)["name"] if raw is not None else None
    # Macro files show the absent save's ID. Chain files omit the row in that case.
    return names[key] if names[key] is not None or chain else key


def open_active_control(ctx, identifier, role, library, *, must_reopen=False):
    """Tie the open macro to a bridge observation before touching Set active."""
    return verify_active_control(ctx, identifier, role, library, enter_macro(ctx), must_reopen=must_reopen)


def verify_active_control(ctx, identifier, role, library, opened, *, must_reopen=False):
    count = int(opened["list.count"])
    first = at(ctx, "recording/file", 0)
    is_chain = library[identifier].get("kind") == "chain"
    position = active_row(count, is_chain)
    control = at(ctx, "recording/file", position)
    if control["recording.page.role"] != role:
        raise RuntimeError("Recording page changed role before Set active")
    assigned = index(ctx)["active"][role]
    on = "On · " + {"player": "Player 1", "cpu": "CPU"}[role]
    if control["list.value"] == on and assigned == identifier:
        if not must_reopen:
            return control
    elif control["list.value"] != "Off" or assigned == identifier:
        raise RuntimeError("The open file disagrees with the native active macro ID")

    # An inactive file does not export its ID. On v0.5.2 a linked chain has 7
    # controls, a linked recording 10 or 11. Match the complete native start label
    # against every same-kind file read back from the admitted library.
    require_unique_name(library, identifier)
    linked_counts = (7,) if is_chain else (10, 11)
    if count not in linked_counts or not first["list.value"].endswith(" · On"):
        raise RuntimeError("The inactive recording has no identifiable enabled start")
    label = first["list.value"].removesuffix(" · On")
    names = {}
    matches = [key for key, doc in library.items()
               if (doc.get("kind") == "chain") == is_chain and linked_label(ctx, library, doc, names) == label]
    if matches != [identifier]:
        raise RuntimeError(f"The native linked start does not uniquely identify {identifier}: {matches}")
    return control


def restore_active(ctx, original):
    current = index(ctx)["active"]
    if current == original:
        return
    library = macros(ctx)
    for role in ("player", "cpu"):
        if current[role] == original[role]:
            continue
        target = original[role] or current[role]
        with focus_macro(ctx, target, role, library):
            open_active_control(ctx, target, role, library)
            ctx.press("right" if original[role] else "left", 88)
            current = wait_active(ctx, {**current, role: original[role]})


def file_active(ctx):
    training(ctx)
    identifier = batch.load(ctx)["roles"]["player"]
    original = index(ctx)["active"]
    if original["player"] != identifier:
        raise RuntimeError("Expected the pad-authored player take to be selected at admission")
    path = f"macros/{identifier}.json"
    macro = file_bytes(ctx, path)
    if hashlib.sha256(macro).hexdigest() != batch.shared_owners(ctx).get(path):
        raise RuntimeError(f"Player recording differs from the run-owned file: {path}")
    library = macros(ctx)
    off = {**original, "player": None}

    def change(button, control):
        assign = button == "right"
        before, selection = (off, original) if assign else (original, off)
        label = "On · Player 1" if assign else "Off"
        opened = menu(ctx, **{"open": "1", "list": "recording/file", "recording.page.role": "player",
                              "list.index": control["list.index"], "list.value": "Off" if assign else "On · Player 1"})
        # A film cue can separate the last observation from this press. Identify the still-open file again.
        verify_active_control(ctx, identifier, "player", library, opened)
        if index(ctx)["active"] != before:
            raise RuntimeError("Active IDs changed before the file action")
        ctx.press(button, 88)
        snapshot = menu(ctx, **{"list": "recording/file", "list.value": label})
        return {"value": snapshot["list.value"], "active": wait_active(ctx, selection)}

    results = {}
    try:
        with take(ctx, "recording-file-active", 120) as cue:
            with focus_macro(ctx, identifier, "player", library):
                # Check the inactive-file witness before clearing the only active-ID witness.
                control = open_active_control(ctx, identifier, "player", library, must_reopen=True)
                if control["list.value"] != "On · Player 1":
                    raise RuntimeError("The owned recording did not start active for Player 1")
                change("left", control)
            with focus_macro(ctx, identifier, "player", library):
                control = open_active_control(ctx, identifier, "player", library)
                if control["list.value"] != "Off":
                    raise RuntimeError("Reopening the inactive macro did not show Set active Off")
                results["reopened"] = wait_active(ctx, off)
                cue("inactive-file")
                results["right"] = change("right", control)
                cue("right-assigns-player")
                results["left"] = change("left", control)
                cue("left-clears-player")
                change("right", control)
    finally:
        # Reopen the relevant control even when a failed step closed the menu.
        restore_active(ctx, original)
    results["restored"] = batch.index_receipt(ctx, "recording-file-active")["active"]
    if results["restored"] != original:
        raise RuntimeError("Leaving the file did not preserve the admitted role assignments")
    return save(ctx, "active-selection", {"recording": identifier, "before": original, **results})
