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
from recording_library import at, section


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


@contextmanager
def focus_macro(ctx, identifier, role="player", library=None):
    if library is None:
        library = macros(ctx)
    hot = [key for key in index(ctx)["hot"]["macro"] if key in library]
    rest = sorted((key for key in library if key not in hot),
                  key=lambda key: (library[key]["name"], key))
    state = section(ctx, 8, 1)
    original_role = state["recording.page.role"]
    try:
        if original_role != role:
            ctx.press("zr", 100)
            menu(ctx, **{"recording.page.role": role})
        yield at(ctx, "recording/page/8/1", 1 + (hot + rest).index(identifier))
    finally:
        close_file(ctx, original_role)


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
            file_menu = enter_macro(ctx)
            is_chain = library[target].get("kind") == "chain"
            control = at(ctx, "recording/file", active_row(int(file_menu["list.count"]), is_chain))
            if control["list.value"] not in ("Off", "On · Player 1", "On · CPU"):
                raise RuntimeError(f"Expected the Set active control for {role}")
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
    linked = json.loads(macro)["start_save"]
    start_name = json.loads(file_bytes(ctx, f"saves/{linked}.json"))["name"]
    off = {**original, "player": None}

    def open_control():
        file_menu = enter_macro(ctx)
        start = at(ctx, "recording/file", 0)
        if start["list.value"] != start_name + " · On":
            raise RuntimeError(f"Opened a different recording or its start save is off: {start}")
        return at(ctx, "recording/file", active_row(int(file_menu["list.count"]), False))

    def change(button, label, selection):
        ctx.press(button, 88)
        snapshot = menu(ctx, **{"list": "recording/file", "list.value": label})
        return {"value": snapshot["list.value"], "active": wait_active(ctx, selection)}

    results = {}
    try:
        with take(ctx, "recording-file-active", 120) as cue:
            with focus_macro(ctx, identifier):
                if open_control()["list.value"] != "On · Player 1":
                    raise RuntimeError("The owned recording did not start active for Player 1")
                change("left", "Off", off)
            with focus_macro(ctx, identifier):
                if open_control()["list.value"] != "Off":
                    raise RuntimeError("Reopening the inactive macro did not show Set active Off")
                results["reopened"] = wait_active(ctx, off)
                cue("inactive-file")
                results["right"] = change("right", "On · Player 1", original)
                cue("right-assigns-player")
                results["left"] = change("left", "Off", off)
                cue("left-clears-player")
                change("right", "On · Player 1", original)
    finally:
        # Reopen the relevant control even when a failed step closed the menu.
        restore_active(ctx, original)
    results["restored"] = batch.index_receipt(ctx, "recording-file-active")["active"]
    if results["restored"] != original:
        raise RuntimeError("Leaving the file did not preserve the admitted role assignments")
    return save(ctx, "active-selection", {"recording": identifier, "before": original, **results})
