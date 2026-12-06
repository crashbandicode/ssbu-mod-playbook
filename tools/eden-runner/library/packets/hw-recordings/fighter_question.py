"""Observe the native fighter question before sending its single physical answer."""
import hashlib
from io import BytesIO
import json
from pathlib import Path
import time

from PIL import Image
import routes
from hw_recordings import save
from record_connections import check_focus


def reference_masks(refs):
    meta = json.loads((refs / "fighter-question.json").read_bytes())
    masks = {}
    for name, part in meta["references"].items():
        raw = (refs / part["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != part["sha256"]:
            raise RuntimeError(f"Wrong fighter question reference for {name}")
        with Image.open(BytesIO(raw)) as tile:
            masks[name] = (tuple(part["roi"]), routes._ink(tile))
    return tuple(meta["viewport"]), masks


def picture_choice(image, reference):
    viewport, masks = reference
    if image.size != viewport:
        raise RuntimeError(f"Unregistered fighter question viewport {image.size}")
    distances = {name: routes.ink_mismatch(mask, routes._ink(image.crop(roi)))
                 for name, (roi, mask) in masks.items()}
    outlines = [choice for choice in ("keep", "switch") if distances[choice + "-outline"] <= .30]
    if len(outlines) == 1 and all(distances[label + "-label"] <= .30 for label in ("keep", "switch")):
        return outlines[0], distances
    return None, distances


def bridge_choice(fields):
    keys = ("question", "question.answer")
    if all(key not in fields for key in keys):
        return NotImplemented
    if any(key not in fields for key in keys):
        raise RuntimeError("Incomplete fighter question provider")
    identity, selected = (fields[key] for key in keys)
    if (identity, selected) == ("", ""):
        return None
    if identity != "fighter.recording" or selected not in ("keep", "switch"):
        raise RuntimeError(f"Unexpected question or answer on the Recording file: {identity!r}, {selected!r}")
    return selected


def observed(ctx, io, anchor, until, label):
    before = routes._tr_current(io, until)
    routes.native_picker.same_epoch(anchor, before, in_flight=True)
    published = bridge_choice(before.values)
    if published is not NotImplemented:
        if published is not None:
            routes._wait_training_owner(io, before, until, "tr.menu")
            after = routes._tr_current(io, until)
            check_focus(before, after)
            if bridge_choice(after.values) != published:
                raise RuntimeError("Native Recording question changed while checking its input owner")
            before = after
        return published, before, {key: before.values[key] for key in ("question", "question.answer")}
    # On releases without a question provider, Panel clears the underlying recording list.
    # This read can rule out a panel; only its two real answer tiles identify the question.
    panel_list = {"list": "", "list.count": "0", "list.index": "-1", "list.value": ""}
    if any(before.values.get(key) != value for key, value in panel_list.items()):
        return None, before, {"underlying_list": before.values.get("list")}
    routes._wait_training_owner(io, before, until, "tr.menu")
    path = ctx.shot(label)
    raw = Path(path).read_bytes()
    rec = ctx.runner._still_record(path)
    if (not rec or rec.get("status") not in ("same", "fresh") or rec.get("boot") != before.block["boot"]
            or type(rec.get("frame")) is not int or rec["frame"] < before.block["frame"]
            or hashlib.sha256(raw).hexdigest() != rec.get("sha256")):
        raise RuntimeError("Fighter answer lacks a same-boot still after its menu read")
    reference = reference_masks(Path(ctx.runner.base) / "refs")
    with Image.open(BytesIO(raw)) as image:
        choice, distances = picture_choice(image, reference)
    after = routes._tr_current(io, until)
    check_focus(before, after)
    if after.block["frame"] < rec["frame"]:
        raise RuntimeError("Fighter answer menu read predates its picture")
    return choice, after, {"panel": True, "still": str(path), "distances": distances, "receipt": rec}


def wait_choice(ctx, io, anchor, wanted, until, label):
    attempt = 0
    while time.monotonic() < until:
        attempt += 1
        choice, state, proof = observed(ctx, io, anchor, until, f"{label}-{attempt}")
        if choice == wanted and time.monotonic() < until:
            save(ctx, label, {"choice": wanted, **proof})
            return state
    raise RuntimeError(f"The actionable native {wanted} answer was not observed within the transition budget")


def answer(ctx, io, anchor, wanted, cue, label, *, before_press=None):
    if wanted not in ("keep", "switch"):
        raise ValueError(f"Unknown fighter answer {wanted}")
    until = time.monotonic() + 8
    selected = wait_choice(ctx, io, anchor, "keep", until, label + "-initial")
    if wanted == "switch":
        ctx.press("down", 88)
        selected = wait_choice(ctx, io, selected, "switch", until, label + "-moved")
    cue(label, still=True)
    current, state, _ = observed(ctx, io, selected, until, label + "-before-a")
    check_focus(selected, state)
    if current != wanted or time.monotonic() >= until:
        raise RuntimeError("The selected fighter answer changed or expired before A")
    if before_press is not None:
        before_press()
    ctx.press("a", 88)
