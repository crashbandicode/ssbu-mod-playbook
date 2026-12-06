"""Promote a cold native recording in the popup; verify Y on the same plain list."""
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hot_fixture as fixture
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, popup_tab, save, set_popup_tab, take, training
from record_file import macros, restore_active
from recording_library import at, page_order

MACRO_LIST = "recording/popup/8/1"


def check_promotion(before, after, identifier, role):
    expected = [identifier] + [key for key in before["hot"]["macro"] if key != identifier][:4]
    if after["active"] != {**before["active"], role: identifier} or after["hot"]["macro"] != expected:
        raise RuntimeError(f"Expected {role} active {identifier} and newest five {expected}; got {after}")
    if (any(before.get(k) != after.get(k) for k in ("drill", "bound_save", "loop"))
            or any(before["hot"].get(k) != after["hot"].get(k) for k in ("save", "combo", "sequence"))):
        raise RuntimeError("Macro promotion changed a separate binding")


def stable_y(before, after, first_bytes, last_bytes):
    fields = ("recording.popup.open", "recording.popup.role", "list", "list.count", "list.index", "list.value")
    if (before["list"] != MACRO_LIST or any(before[k] != after[k] for k in fields)
            or first_bytes != last_bytes):
        raise RuntimeError("Plain-popup Y changed the native focus, role or recording index")


def hot_five(ctx):
    training(ctx)
    fixture.verify_inventory(batch.originals(ctx))
    admitted = fixture.read_originals(lambda rel: file_bytes(ctx, rel))
    library = admitted["macros"]
    names = {key: macro["name"] for key, macro in library.items()}
    original = admitted["index"]
    save(ctx, "six-recording-admission", {"index": original, "originals": fixture.PINS,
         "lengths": {key: len(macro["frames"]) for key, macro in library.items()}})
    history = []

    def focus(identifier, state):
        order = page_order(names, state["hot"]["macro"])
        page = at(ctx, MACRO_LIST, order.index(identifier))
        if int(page["list.count"]) != len(order) + 1:
            raise RuntimeError("Native popup macro count differs from the admitted files and New chain")
        return page

    def promote(identifier, state, role):
        page = focus(identifier, state)
        ctx.press("a", 88)
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            after = index(ctx)
            if after["hot"]["macro"][:1] == [identifier] and after["active"][role] == identifier:
                break
        else:
            raise RuntimeError(f"No native hot-list promotion of {identifier} at row {page['list.index']}")
        check_promotion(state, after, identifier, role)
        history.append({"id":identifier, "name":names[identifier], "before":state["hot"]["macro"],
                        "after":after["hot"]["macro"], "focus":page})
        return after

    def restore_popup(initial):
        state = set_popup_tab(ctx, popup_tab(initial), initial["recording.popup.role"])
        if state["list"] != initial["list"]:
            ctx.press("right" if initial["list"].endswith("/1") else "left", 88)
            menu(ctx, **{"list":initial["list"]})
        if int(initial["list.index"]) >= 0:
            at(ctx, initial["list"], int(initial["list.index"]))
        ctx.press("b", 88)
        menu(ctx, **{"recording.popup.open":"0"})

    with take(ctx, "recording-hot-five", 240) as cue, ExitStack() as restore:
        restore.callback(restore_active, ctx, original["active"])
        ctx.play("record-popup")
        initial = menu(ctx, **{"recording.popup.open":"1"})
        role = initial["recording.popup.role"]
        restore.callback(restore_popup, initial)
        page = set_popup_tab(ctx, 8, role)
        if page["list"] != MACRO_LIST:
            ctx.press("right", 88)
            menu(ctx, **{"list":MACRO_LIST})
        state = original
        target = "macro-1"
        cold = focus(target, state)
        cue("cold-recording-before-use")
        after = promote(target, state, role)
        first = at(ctx, MACRO_LIST, 0)
        raw = file_bytes(ctx, "recording-index.json")
        if json.loads(raw) != after:
            raise RuntimeError("Recording selections changed before Y")
        cue("new-first-row-before-y")
        before_body = pair(ctx)
        ctx.press("y", 88)
        after_body = pair(ctx)
        if int(after_body["positions"][0]["frame"]) <= int(before_body["positions"][0]["frame"]):
            raise RuntimeError("No advancing native frame after Y")
        last = menu(ctx, **{"recording.popup.open":"1", "list":MACRO_LIST})
        now = file_bytes(ctx, "recording-index.json")
        stable_y(first, last, raw, now)
        cue("same-first-row-after-y")
    if (macros(ctx) != library or index(ctx)["active"] != original["active"]
            or any(hashlib.sha256(file_bytes(ctx, name)).hexdigest() != pin["sha256"]
                   for name, pin in fixture.PINS.items() if name.startswith("saves/"))):
        raise RuntimeError("Original macro files or active roles differ after checkout")
    batch.index_receipt(ctx, "recording-hot-five")
    capture = json.loads((Path(ctx.row_dir) / "recording-hot-five-take.json").read_bytes())
    return save(ctx, "recording-hot-proof", {"history": history, "promoted_id":target, "promoted_name":names[target],
                "cold":cold, "first":first, "after_y":last, "before_y_frame":before_body["frame"],
                "after_y_frame":after_body["frame"], "y_index_sha256":hashlib.sha256(now).hexdigest(),
                "hot_after_promotion":after["hot"]["macro"], "capture":capture,
                "checkout":"Closed-title checkout restores the original hot order and index."})
