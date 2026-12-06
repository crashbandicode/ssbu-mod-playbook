"""Verify the native Layouts action pane before sending a persistent Load."""
import io
from pathlib import Path
import re

import course_io
from console_fixtures import read_layout
from harness import UnconfirmedBridgeState
import routes


def ordered_course_index(target, docs, *, stage=0):
    candidates = [{"used": doc["used"], "name": doc["name"], "path": path}
                  for path,doc in docs.items() if doc["stage"] == stage]
    by_use = sorted(candidates, key=lambda row: (-row["used"], row["path"]))
    ordered = by_use[:5] + sorted(by_use[5:], key=lambda row: (row["name"], row["path"]))
    return next(i for i,row in enumerate(ordered) if row["path"] == target), ordered


def layout_load_witness(ctx, path, state, name, scene):
    """Check the rendered file title and Load-only focus help on the same fresh frame."""
    from PIL import Image

    def refuse(reason):
        return UnconfirmedBridgeState("layouts.load-focus", reason)

    table = course_io.session(ctx).get("layout_load_refs", {})
    scene_refs = table.get(scene) if isinstance(table, dict) else None
    spec = scene_refs.get(name) if isinstance(scene_refs, dict) else None
    if not isinstance(spec, dict):
        raise refuse(f"No qualified Layouts title and Load-focus reference for {scene} {name!r}")
    try:
        frame = tuple(spec["frame"])
        regions = [tuple(spec[key]) for key in ("title_roi", "action_roi")]
        if len(frame) != 2 or any(type(v) is not int or v <= 0 for v in frame):
            raise ValueError("invalid frame size")
        for roi in regions:
            if (len(roi) != 4 or any(type(v) is not int for v in roi)
                    or not (0 <= roi[0] < roi[2] <= frame[0] and 0 <= roi[1] < roi[3] <= frame[1])):
                raise ValueError("invalid crop")
        if regions[0][3] > regions[1][1]:
            raise ValueError("the title and focused-action crops must be vertically separate")

        def crops(raw):
            with Image.open(io.BytesIO(raw)) as image:
                if image.size != frame:
                    raise ValueError("capture dimensions changed")
                rgb = image.convert("RGB")
                return [rgb.crop(roi).tobytes() for roi in regions]

        references = {}
        for key in ("load", "other_title", "other_action"):
            entry = spec[key]
            reference = Path(entry["reference"])
            if not reference.is_absolute():
                reference = routes.fixture_directory(ctx) / reference
            raw = reference.read_bytes()
            if course_io.digest(raw) != entry["sha256"]:
                raise ValueError(f"{key} reference digest changed")
            references[key] = crops(raw)
        want = references["load"]
        negative_title, negative_action = references["other_title"], references["other_action"]
        if not (negative_title[0] != want[0] and negative_title[1] == want[1]
                and negative_action[0] == want[0] and negative_action[1] != want[1]):
            raise ValueError("references do not independently distinguish wrong title and wrong action")

        raw = Path(path).read_bytes()
        record = ctx.runner._still_record(path) or {}
        if (record.get("status") != "fresh" or record.get("uniform") or record.get("warning")
                or record.get("sha256") != course_io.digest(raw) or record.get("boot") != state["boot"]
                or type(record.get("frame")) is not int or record["frame"] < int(state["frame"])):
            raise refuse("Layouts action screenshot is not fresh and byte-verified after the native menu read")
        if crops(raw) != want:
            raise refuse(f"Live Layouts title or Load focus differs from the qualified crop for {name!r}")
    except (OSError, TypeError, KeyError, ValueError) as error:
        raise refuse(f"Invalid Layouts reference or capture: {error}") from error
    return {"name": name, "focus": "Load", "boot": record["boot"], "frame": record["frame"],
            "sha256": record["sha256"]}


def select_owned_course(ctx, saved, data, cue, *, stage, scene, open_layouts, observe_layouts, tap,
                        capture_still=None):
    """Select a layout by navigation, then independently verify the menu before Load."""
    target = saved["path"]
    owned = course_io.ledger(ctx).get(target)
    if owned is None:
        raise RuntimeError("Expected a run-owned native course")
    raw = course_io.confirmed_layout(ctx, target, owned)
    current = read_layout(raw)
    original = saved["layout"]
    if (current["stage"] != stage or current["used"] < original["used"]
            or current != {**original, "used": current["used"]}
            or (current["used"] == original["used"] and owned != saved["sha256"])):
        raise RuntimeError("Native course changed beyond an accepted Load recency update")
    data["course_before_load"] = {"layout": current, "sha256": owned}
    index, candidates = ordered_course_index(target, course_io.inventory(ctx), stage=stage)
    data["layouts_before"] = candidates
    name = data["expected_native_layout_name"] = current["name"]
    normalized = " ".join(name.casefold().split())
    for row in candidates:
        if (not re.fullmatch(r"[ -~·]+", row["name"])
                or (row["path"] != target and " ".join(row["name"].casefold().split()).startswith(normalized))):
            raise UnconfirmedBridgeState("layouts.load-focus", f"Cannot distinguish the rendered Layouts title {name!r}")

    course_io.prepare_load(ctx, target)

    def capture(label):
        return capture_still(ctx, label) if capture_still is not None else str(ctx.shot(label))

    open_layouts()
    data["layout_list"] = observe_layouts()
    for _ in range(index):
        tap("down")
        observe_layouts()
    data["named_layout_still"] = capture("native-layout-list-focus")
    # This first A only opens the action pane. Its title comes from the selected file ID.
    tap("a")
    action = data["layout_action"] = observe_layouts()
    cue("Confirm the run-owned native layout and its focused Load action")
    data["load_action_still"] = capture("native-load-action")
    witness = layout_load_witness(ctx, data["load_action_still"], action, name, scene)
    # The second A can write recency. Record any newly observed companion before it.
    course_io.require_absent(ctx, course_io.companions(target))
    raw = course_io.confirmed_layout(ctx, target, owned)
    latest = observe_layouts()
    before, after = action["values"], latest["values"]
    if (latest["boot"] != witness["boot"] or int(latest["frame"]) < witness["frame"]
            or not before.get("ack", "").isdigit() or after.get("ack") != before["ack"]
            or any(before.get(key) != after.get(key) for key in
                   ("open", "editor", "page", "scene", "keyboard", "focus", "row_id", "cursor", "depth"))):
        raise UnconfirmedBridgeState("layouts.load-focus", "The native Layouts focus changed during its picture")
    data["load_focus"] = witness
    ctx.check_stop()
    course_io.arm_layout_load(ctx, target, raw)
    tap("a")
    data["loaded"] = course_io.accept_used(ctx, target, current)
