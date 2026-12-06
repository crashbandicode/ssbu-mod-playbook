"""Read the native combo file, then focus its Connections footer using the pad."""
import hashlib
from io import BytesIO
import json
from pathlib import Path, PurePosixPath
import sys
import time

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
import routes
from hw_recordings import file_bytes, menu, save, take, training
from recording_library import at, page_order, section


PAGE = "recording/page/9/1"
COMBO_1_ID = "combo-1"
COMBO_1_SHA = "d2b70ac7687d2ba6d9d33302cefbb984a43bc23e89e78fe83d56e1a55daf6f0b"
KIRBY_ID = "kirby-tilt-up-2"
KIRBY_SHA = "e01404ee61bdb215e82bc5d823168622d0bf3c9b152d604e7086095fac032a39"
LABELS = {COMBO_1_ID: (COMBO_1_SHA, "combo-1"), KIRBY_ID: (KIRBY_SHA, "Kirby tilt up 2")}
FOCUS_KEYS = ("open", "page", "depth", "list", "list.index", "list.count", "list.value",
              "recording.page.role", "ack", "notice.header", "place.phase",
              "recording.popup.open", "recording.capture.role", "playback.indicator")
DRILL_ROW = {"open": "1", "page": "recording", "depth": "1", "list": "recording/file",
             "list.index": "0", "list.value": "This becomes the drill", "recording.page.role": "player"}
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
    if identifier not in records:
        raise RuntimeError("The requested combo is absent from the admitted ordinary combos")
    # Hot order supplies a cursor location but does not make a duplicated native label identifiable.
    label = " ".join(records[identifier].casefold().split())
    if not label or any(key != identifier and " ".join(name.casefold().split()) == label
                        for key, name in records.items()):
        raise RuntimeError("The requested combo's native label is ambiguous")
    index_bytes = file_bytes(ctx, "recording-index.json", missing=True)
    hot_ids = [] if index_bytes is None else json.loads(index_bytes)["hot"]["combo"]
    order = page_order(records, hot_ids)
    page = section(ctx, 9, 1)
    # + Save last combo… and DRILLS > surround the actual combo files.
    if page["list"] != PAGE or int(page["list.count"]) != len(records) + 2:
        raise RuntimeError("Native combo list differs from the admitted catalog")
    cursor = str(1 + order.index(identifier))
    focused = at(ctx, PAGE, int(cursor))
    if any(focused.get(key) != page[key] for key in ("list", "list.count", "recording.page.role")) or (
            focused.get("list.index") != cursor):
        raise RuntimeError("The native Combo list changed while moving to the requested row")
    return focused


def calibrated_combo(ctx, identifier, sha256=None):
    """Require an admitted file with an independently observed native label."""
    if identifier not in LABELS or (sha256 is not None and sha256 != LABELS[identifier][0]):
        raise RuntimeError(f"No qualified native combo label for {identifier!r}")
    digest, label = LABELS[identifier]
    combo = combo_fixture(ctx, identifier, digest)
    if combo["name"] != label or combo.get("kind") == "input_drill":
        raise RuntimeError("The admitted file differs from its calibrated native combo label")
    return combo


def check_focus(before, after):
    routes.native_picker.same_epoch(before, after, in_flight=True)
    if any(before.values.get(key) != after.values.get(key) for key in FOCUS_KEYS):
        raise RuntimeError("Recording focus changed while checking the native combo label")


def focused_label_top(frame):
    """The selected combo card has a white left bar and full-width top and bottom borders."""
    def border(x, y, limit):
        return min(frame.getpixel((x, y))) >= limit

    tops = [y for y in range(350, 537)
            if all(border(x, y, 155) for x in (500, 750, 1000))
            and all(border(348, yy, 200) for yy in (y + 8, y + 18, y + 28))
            and any(all(border(x, y + offset, 140) for x in (500, 750, 1000))
                    for offset in (32, 33, 34))]
    if not tops or tops[-1] - tops[0] > 1:
        raise RuntimeError("Native combo list has no uniquely outlined focused row")
    return tops[0] + 2


def verify_combo_label(ctx, io, before, identifier, phase):
    name = f"{identifier}-{phase}"
    refs = Path(ctx.runner.base) / "refs"
    meta = json.loads((refs / "combo-label-references.json").read_bytes())[name]
    still = ctx.shot("qualified-" + name)
    raw = Path(still).read_bytes()
    receipt = ctx.runner._still_record(still)
    if (not receipt or receipt.get("status") not in ("fresh", "same")
            or receipt.get("boot") != before.block["boot"]
            or type(receipt.get("frame")) is not int or receipt["frame"] < before.block["frame"]
            or receipt.get("sha256") != hashlib.sha256(raw).hexdigest()):
        raise RuntimeError("Native combo label lacks a fresh same-boot still receipt")
    with Image.open(BytesIO(raw)) as source:
        if source.width * 9 != source.height * 16:
            raise RuntimeError("Native combo label requires a 16:9 game still")
        viewport = f"{source.width}x{source.height}"
        if "viewports" in meta:
            if viewport not in meta["viewports"]:
                raise RuntimeError(f"Native combo label has an unregistered {viewport} viewport for {name}")
            meta = meta["viewports"][viewport]
        frame = source.convert("RGB").resize((1280, 720), Image.Resampling.BOX)
    path = refs / meta.get("file", f"{name}.png")
    if hashlib.sha256(path.read_bytes()).hexdigest() != meta["crop_sha256"]:
        raise RuntimeError(f"Incorrect native combo label reference for {name}")
    with Image.open(path) as ref:
        reference = routes._ink(ref)
    left, top, right, bottom = meta["roi_1280x720"]
    if phase == "page":
        observed_top = focused_label_top(frame)
        top, bottom = observed_top, observed_top + bottom - top
    # Every pixel must match across the full title area. A missing, substituted,
    # or appended glyph must fail even when most of the label is unchanged.
    distance = min(routes.ink_mismatch(reference, routes._ink(
        frame.crop((left, top + offset, right, bottom + offset)))) for offset in (0, -1, 1))
    save(ctx, "qualified-" + name, {"still": str(still), "distance": distance, "limit": 0.0,
                                   "reference": meta, "viewport": viewport, "receipt": receipt, "focus": before.values})
    if distance != 0:
        raise RuntimeError(f"Native focused label did not identify {identifier!r} on {phase} ({distance:.3f})")
    after = routes._tr_current(io, time.monotonic() + 8)
    check_focus(before, after)
    return after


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


def review_links(combo, *, require_direction=True):
    """Identify all expected event labels and optionally require a directional input."""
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
    if require_direction and not directional:
        raise RuntimeError("No recorded input direction with a native arrow")
    return result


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
                             "fighter":reference_record["recorded_on"], "page":focus_combo(ctx, key),
                             "links":review_links(reference_record, require_direction=False)}
                if reference["page"]["recording.page.role"] != opening["recording.page.role"]:
                    raise RuntimeError("Browsing the comparison combo changed the Recording role")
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
                "comparison":reference, "focused":focused, "closed":closed, "capture":capture,
                "review":"Read the selected file name, recorded fighter, and each expected move and input "
                         "in the signed game stills."})


def connections(ctx):
    return _focus_take(ctx, "combo-connections")


def drill_footer(ctx):
    return _focus_take(ctx, "combo-drill-footer", other=(COMBO_1_ID, COMBO_1_SHA))
