"""Read the native combo file, then focus its Connections footer using the pad."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
import routes
from hw_recordings import file_bytes, menu, save, take, training
from recording_library import at, section


PAGE = "recording/page/9/1"
ARROWS = {"neutral": "", "forward": "→", "back": "←", "up": "↑", "down": "↓",
          "forward_up": "↑→", "back_up": "↑←", "forward_down": "↓→", "back_down": "↓←"}


def combo_fixture(ctx, identifier, sha256=None):
    """Read the owned file, or a specifically admitted original that matches its baseline."""
    if not identifier or Path(identifier).name != identifier or "\\" in identifier:
        raise ValueError("Expected a native combo identifier")
    path = f"combos/{identifier}.json"
    owned = batch.shared_owners(ctx).get(path)
    expected = owned if sha256 is None else sha256
    if not expected or expected != (owned or batch.originals(ctx).get(path)):
        raise RuntimeError(f"Combo lacks its run-owned or declared original digest: {path}")
    raw = file_bytes(ctx, path)
    if hashlib.sha256(raw).hexdigest() != expected:
        raise RuntimeError(f"Combo bytes differ from the admitted digest: {path}")
    return json.loads(raw)


def focus_combo(ctx, identifier):
    """The native page orders hot files then remaining names and filters out input drills."""
    records = {}
    for path, digest in {**batch.originals(ctx), **batch.shared_owners(ctx)}.items():
        filename = PurePosixPath(path)
        if filename.parent == PurePosixPath("combos") and filename.suffix == ".json":
            combo = combo_fixture(ctx, filename.stem, digest)
            if combo.get("kind") != "input_drill":
                records[filename.stem] = combo["name"]
    index_bytes = file_bytes(ctx, "recording-index.json", missing=True)
    hot_ids = [] if index_bytes is None else json.loads(index_bytes)["hot"]["combo"]
    hot = list(dict.fromkeys(key for key in hot_ids if key in records))
    rest = sorted((key for key in records if key not in hot), key=records.__getitem__)
    # Native sort preserves catalog order within tied cold names. The bridge exports no file ID on this page.
    if identifier in rest and sum(records[k] == records[identifier] for k in rest) != 1:
        raise RuntimeError("The native order of this combo's duplicate cold name is ambiguous")
    page = section(ctx, 9, 1)
    # + Save last combo… and DRILLS > surround the actual combo files.
    if int(page["list.count"]) != len(records) + 2:
        raise RuntimeError("Native combo list differs from the admitted catalog")
    return at(ctx, PAGE, 1 + (hot + rest).index(identifier))


def event_token(event):
    kind = event["kind"]
    if kind == "release":
        return "release", False
    arrow = ARROWS[event["dir"]]
    if kind == "press":
        token = {"attack":"A", "special":"B", "jump":"jump", "shield":"shield", "grab":"grab"}[event["button"]]
        if event["button"] not in ("attack", "special"):
            return token, False
    elif kind == "flick":
        token = {"fast_fall":"flick", "dash":"dash", "tap_jump":"tap"}[event["flick"]]
    elif kind == "cstick":
        token = "c-stick"
    elif kind == "aim":
        return ("1st" if event["part"] == 1 else "2nd") + " " + (arrow or "none"), bool(arrow)
    else:
        raise ValueError(f"Unknown recorded event: {event}")
    return " ".join(x for x in (arrow, token) if x), bool(arrow)


def review_links(combo):
    """Identify all expected event labels and require an arrow on a real input event."""
    result = []
    directional = False
    for i, link in enumerate(combo["links"], 1):
        events = []
        for event in link.get("events", []):
            text, shows_direction = event_token(event)
            events.append(text)
            directional |= shows_direction
        if not events:
            raise RuntimeError(f"Link {i} has no recorded events for this direction check")
        result.append({"link":i, "from":link["from"], "to":link["to"],
                       "verdict":"TRUE" if link["verdict"]["kind"] == "true" else "FALSE",
                       "events":events, "drift":ARROWS.get(link.get("drift"), "")})
    if not directional:
        raise RuntimeError("No recorded input direction with a native arrow")
    return result


KIRBY_ID = "kirby-tilt-up-2"
KIRBY_SHA = "e01404ee61bdb215e82bc5d823168622d0bf3c9b152d604e7086095fac032a39"


def _focus_take(ctx, label, *, other=None):
    training(ctx)
    record = combo_fixture(ctx, KIRBY_ID, KIRBY_SHA)
    links = review_links(record)
    expected = {"id":KIRBY_ID, "name":record["name"], "fighter":record["recorded_on"], "sha256":KIRBY_SHA}
    reference = None
    with take(ctx, label, 90) as cue:
        opening = section(ctx, 9, 1)
        try:
            action = at(ctx, PAGE, 0)
            cue("save-last-action", still=True)
            if other:
                key, digest = other
                reference_record = combo_fixture(ctx, key, digest)
                reference = {"id":key, "sha256":digest, "name":reference_record["name"],
                             "fighter":reference_record["recorded_on"], "page":focus_combo(ctx, key)}
                cue("comparison-footer", still=True)
            focused = focus_combo(ctx, KIRBY_ID)
            cue("focused-combo", still=True)
            if focused["recording.page.role"] != opening["recording.page.role"]:
                raise RuntimeError("Browsing the combo changed the Recording role")
        finally:
            routes.tr_close(ctx)
    closed = menu(ctx, open="0")
    combo_fixture(ctx, KIRBY_ID, KIRBY_SHA)
    capture = json.loads((Path(ctx.row_dir) / f"{label}-take.json").read_bytes())
    return save(ctx, label + "-witness", {"expected":expected, "links":links, "action":action,
                "comparison":reference, "focused":focused, "closed":closed, "capture":capture})


def connections(ctx):
    return _focus_take(ctx, "combo-connections")


def drill_footer(ctx):
    return _focus_take(ctx, "combo-drill-footer",
                       other=("combo-1", "d2b70ac7687d2ba6d9d33302cefbb984a43bc23e89e78fe83d56e1a55daf6f0b"))
