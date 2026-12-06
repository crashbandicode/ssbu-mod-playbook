
"""Budget and hash receipts for controller-created recording fixtures in this session."""
from copy import deepcopy
import hashlib
import json
import time
from pathlib import Path

import routes
from console_fixtures import (RECORDING_INDEX as INDEX, RECORDING_INDEX_COMPANIONS,
                              RECORDING_STARTUP, protect_collision, qualified_recording_index,
                              qualify_recording_index, recording_startup)
from hw_recordings import file_bytes


def journal(ctx):
    return routes.fixture_directory(ctx) / "recording-footprint.json"


def load(ctx):
    p = journal(ctx)
    return json.loads(p.read_bytes()) if p.exists() else {"files": {}, "roles": {}}


def write(ctx, data):
    p = journal(ctx)
    pending = p.with_suffix(".new")
    pending.write_text(json.dumps(data, indent=2) + "\n")
    pending.replace(p)


def shared_owners(ctx):
    p = routes.fixture_directory(ctx) / "parity-owned-files.json"
    return json.loads(p.read_bytes()) if p.exists() else {}


def mark_shared(ctx, paths):
    p = routes.fixture_directory(ctx) / "parity-owned-files.json"
    entries = shared_owners(ctx)
    entries.update(paths)
    pending = p.with_suffix(".tmp")
    pending.write_text(json.dumps(entries, indent=2) + "\n")
    pending.replace(p)


def removed(ctx, row, path, digest):
    # The reservation remains part of the terminal footprint even after a native deletion.
    data = load(ctx)
    entry = data["files"][path]
    if entry["state"] != "created" or entry["preclose_sha"] != digest:
        raise RuntimeError(f"Removal differs from the reserved creation: {path}")
    entry.update(state="removed", removed_by=row)
    write(ctx, data)
    owners = shared_owners(ctx)
    if owners.pop(path) != digest:
        raise RuntimeError(f"Removal differs from the shared owner: {path}")
    from physical_bridge import atomic_json
    atomic_json(routes.fixture_directory(ctx) / "parity-owned-files.json", owners)


def parse_index(raw):
    """Parse the native index without silently replacing repeated keys."""
    def unique(items):
        doc = dict(items)
        if len(doc) != len(items):
            raise RuntimeError("Recording index contains duplicate fields")
        return doc

    doc = json.loads(raw, object_pairs_hook=unique) if raw is not None else {}
    if not isinstance(doc, dict) or type(doc.get("schema_version", 1)) is not int or doc.get("schema_version", 1) != 1:
        raise RuntimeError("Expected a native recording index")
    return doc


def index_doc(raw):
    """Apply the pinned native index's defaults before comparing a transition."""
    doc = parse_index(raw)
    kinds = ("macro", "save", "sequence", "combo")
    normalized = {
        "schema_version": 1, "migrated": False, "bound_save": None, "drill": None, "migration": None,
        "chord_notice_seen": False, "slots": [None] * 5, **doc,
    }
    for field, defaults in (
            ("active", {"player": None, "cpu": None}), ("loop", {"player": 1, "cpu": 1}),
            ("hot", {kind: [] for kind in kinds}), ("last_used", {kind: {} for kind in kinds})):
        if not isinstance(doc.get(field, {}), dict):
            raise RuntimeError(f"Invalid recording index {field}")
        normalized[field] = {**defaults, **doc.get(field, {})}
    return normalized


def apply_index_uses(expected, actual, updates):
    """Verify the exact native uses and the resulting hot lists on one clock."""
    stamp = None
    for (kind, identifier), offset in updates.items():
        observed = actual["last_used"].get(kind, {}).get(identifier)
        if (type(observed) is not int or not offset <= observed < 2**64
                or (stamp is not None and observed != min(stamp + offset, 2**64 - 1))):
            raise RuntimeError("Recording index has unexpected native use timestamps")
        stamp = observed - offset if stamp is None else stamp
        expected["last_used"][kind][identifier] = observed
    for kind in {kind for kind, _ in updates}:
        uses = expected["last_used"][kind]
        expected["hot"][kind] = sorted(uses, key=lambda item: (-uses[item], item))[:5]


def verify_index_transition(ctx, raw, expected, reason, *, uses=None):
    """Preserve a rejected native index so stopped checkout cannot overwrite it."""
    try:
        current = index_doc(raw)
        if uses:
            apply_index_uses(expected, current, uses)
        if json.dumps(current, sort_keys=True) != json.dumps(expected, sort_keys=True):
            raise RuntimeError(reason)
    except Exception:
        protect_pre_dispatch(ctx, INDEX, raw)
        raise
    return current


def recorded_index(ctx, before, raw, role, key, start):
    """Require the native Record transition, including the other role and all untouched fields."""
    expected = deepcopy(before)
    expected["chord_notice_seen"] = True
    expected["active"][role] = key
    return verify_index_transition(ctx, raw, expected, "Recording index changed outside the qualified native Record action",
                                   uses={("save", start): 0, ("macro", key): 2})


def selection_uses(state, bound_save):
    """One native selection publication touches every selected ID on one clock."""
    active, drill = state["active"], state["drill"]
    selection = (("macro", active["player"], 0), ("macro", active["cpu"], 1), ("save", bound_save, 2))
    updates = {(kind, identifier): offset for kind, identifier, offset in selection if identifier is not None}
    if drill is not None:
        updates[drill["kind"], drill["id"]] = 3
    return updates


def recording_content(path):
    return path.startswith(("macros/", "combos/", "sequences/")) and path.endswith((".json", ".pos"))


def asset_sizes(files):
    totals = {}
    for path, item in files.items():
        if recording_content(path):
            key = path.rsplit(".", 1)[0]
            totals[key] = totals.get(key, 0) + item.get("bytes", 0)
    return totals


def protect_pre_dispatch(ctx, path, raw):
    digest = hashlib.sha256(raw).hexdigest() if raw is not None else None
    protect_collision(journal(ctx).parent, path, digest)


def startup_index(ctx):
    from console_rows import RowChecks
    from eden_checkout import EdenRowChecks

    checks = getattr(ctx.runner, "session_checks", None)
    if isinstance(checks, RowChecks):
        baseline = checks.baseline
    elif isinstance(checks, EdenRowChecks) and checks.tool is ctx.runner and checks.instance == ctx.on:
        baseline = checks.session / "data"
    else:
        return None
    if (baseline / RECORDING_STARTUP).is_file():
        return recording_startup(baseline, routes.fixture_directory(ctx), routes.instance_path(ctx, "bridge_log"))


def admitted_index(ctx, originals, prior_index, *, read=None):
    """Return the live bytes and any pre-dispatch refusal, leaving the collision protected."""
    read = read or file_bytes
    refusals = []
    fresh = INDEX not in originals
    if fresh:
        expected = qualified_recording_index(routes.fixture_directory(ctx))
    else:
        expected = prior_index.get("preclose_sha", prior_index.get("before_sha", originals[INDEX]))
    startup_boot = prior_index.get("startup_boot")
    # A reservation that witnessed absence cannot acquire startup authority later.
    startup = startup_index(ctx) if fresh and expected is None and (not prior_index or startup_boot) else None
    if startup:
        from native_picker import same_epoch
        io = routes.BridgePickerIO(ctx)
        try:
            first = io.read("ssbu.ui", 6)
            raw = read(ctx, INDEX, missing=True)
            try:
                same_epoch(first, io.read("ssbu.ui", 6), in_flight=True)
            except RuntimeError:
                protect_pre_dispatch(ctx, INDEX, raw)
                raise
        finally:
            io.cursor.close()
        if first.block["boot"] == startup["boot"] and (startup_boot is None or startup_boot == startup["boot"]):
            expected = startup["sha256"]
            startup_boot = startup["boot"]
        else:
            protect_pre_dispatch(ctx, INDEX, raw)
            refusals.append("Recording index startup belongs to a different native boot")
    else:
        raw = read(ctx, INDEX, missing=True)
        if fresh and startup_boot and expected is None:
            protect_pre_dispatch(ctx, INDEX, raw)
            refusals.append("Recording index startup custody no longer matches the admitted boot")
    digest = hashlib.sha256(raw).hexdigest() if raw is not None else None
    if digest != expected:
        protect_pre_dispatch(ctx, INDEX, raw)
        if not prior_index:
            refusals.append("Recording index differs from the baseline before its first reservation")
        elif digest is None and INDEX in originals:
            refusals.append("The inherited recording index disappeared during the recording session")
        else:
            refusals.append("Recording index changed before dispatch")
    return raw, digest, expected, startup_boot, refusals


def reserve(ctx, label, paths, originals, *, confirm_owner=None):
    """Check each native write target before recording any part of its terminal footprint."""
    paths = tuple(paths)
    if not paths or len(paths) != len(set(paths)):
        raise ValueError("Expected distinct recording output paths")
    batch = load(ctx)
    files = batch["files"]
    if sum(map(recording_content, set(files) | set(paths))) > 8:
        raise RuntimeError("Eight paths containing recording data are already reserved")
    if any(v.get("bytes", 0) > 256 * 1024 for v in files.values()) or sum(asset_sizes(files).values()) > 2 * 1024**2:
        raise RuntimeError("An earlier recording exceeded the batch limit")

    owners = shared_owners(ctx)
    intent_path = routes.fixture_directory(ctx) / "parity-file-intents.json"
    other_intents = json.loads(intent_path.read_bytes()) if intent_path.exists() else {}
    primary = {p for p in paths if not p.endswith((".tmp", ".bak"))} | {INDEX}
    footprint = set(paths) | primary | {p + ext for p in primary for ext in (".tmp", ".bak")}
    occupied = {name.casefold() for name in (*originals, *owners, *other_intents)}
    updates = {p[:-4] for p in footprint if p.endswith((".tmp", ".bak")) and p[:-4] not in primary}
    for parent in sorted(updates):
        if (parent in originals or parent not in owners
                or not {parent + ".tmp", parent + ".bak"} <= footprint):
            raise RuntimeError("Updating transaction files requires both companions of a run-owned recording: " + parent)

    reserved_names = {name.casefold(): name for name in files}
    for path in sorted(footprint):
        if path.casefold() in reserved_names and reserved_names[path.casefold()] != path:
            raise RuntimeError("Recording would overlap a differently cased reservation: " + path)
        if path == INDEX:
            continue
        prior = files.get(path)
        reusable = path in RECORDING_INDEX_COMPANIONS or path[:-4] in updates or (prior and prior.get("row") == label)
        if (path.casefold() in occupied
                or prior is not None and not (reusable and prior.get("state") == "reserved"
                                              and prior.get("restore") == "remove-owned")):
            raise RuntimeError("Recording would overlap an inherited or previously reserved path: " + path)

    prior_index = files.get(INDEX, {})
    if (any(name.casefold() == INDEX for name in (*owners, *other_intents))
            or any(name != INDEX and name.casefold() == INDEX for name in originals)):
        raise RuntimeError("Recording index has a conflicting baseline name or external reservation")
    if prior_index and prior_index.get("restore") != "baseline":
        raise RuntimeError("Recording index has a conflicting custody receipt")

    if confirm_owner is not None:
        confirm_owner()

    def observed(path):
        raw = file_bytes(ctx, path, missing=True)
        if confirm_owner is not None:
            confirm_owner()
        return raw

    refusals = []
    for parent in sorted(updates):
        existing = observed(parent)
        if existing is None or hashlib.sha256(existing).hexdigest() != owners[parent]:
            protect_pre_dispatch(ctx, parent, existing)
            refusals.append("The run-owned recording changed before transaction reservation: " + parent)
    for path in sorted(footprint - {INDEX}):
        existing = observed(path)
        if existing is not None:
            protect_pre_dispatch(ctx, path, existing)
            refusals.append("Planned output exists before pad action: " + path)

    # All writers share one index. An unissued reservation, even for another
    # output, cannot vouch for a change. Advance only from native readback.
    _, digest, expected, startup_boot, index_refusals = admitted_index(ctx, originals, prior_index)
    refusals.extend(index_refusals)
    if confirm_owner is not None:
        confirm_owner()
    outputs = primary - {INDEX}
    if not index_refusals and any(path in files and files[path].get("index_before_sha", expected) != digest for path in outputs):
        # A separate confirmed write may have advanced the global receipt while
        # this specific output still had an earlier unissued reservation.
        refusals.append("Recording index changed since the output was reserved")

    if refusals:
        raise RuntimeError("\n".join(refusals))
    for path in sorted(footprint):
        files.setdefault(path, {"row": label, "state": "reserved",
                                "restore": "baseline" if path == INDEX else "remove-owned"})
    for path in outputs:
        files[path].setdefault("index_before_sha", digest)
    files[INDEX]["before_sha"] = digest
    if startup_boot:
        files[INDEX]["startup_boot"] = startup_boot
    write(ctx, batch)


def readback(ctx, paths, *, expected=None, validate=None):
    batch = load(ctx)
    paths = tuple(paths)
    if expected is not None and expected.keys() != set(paths):
        raise ValueError("Expected bytes must cover every recording output")
    defer_claim = expected is not None or validate is not None

    def claim(path, raw):
        batch["files"][path].update(state="created", bytes=len(raw), preclose_sha=hashlib.sha256(raw).hexdigest())
        if path != "recording-index.json":
            mark_shared(ctx, {path: batch["files"][path]["preclose_sha"]})
        write(ctx, batch)

    data = {}
    for path in paths:
        if path not in batch["files"]:
            raise RuntimeError(f"Unreserved recording output {path}")
        until = time.monotonic() + 8
        raw = file_bytes(ctx, path, missing=True)
        while raw is None and time.monotonic() < until:
            time.sleep(.08)
            raw = file_bytes(ctx, path, missing=True)
        if raw is None:
            raise RuntimeError(f"Native action did not create reserved {path}")
        data[path] = raw
        if not defer_claim:
            claim(path, raw)
    if expected is not None:
        for path, raw in data.items():
            if raw != expected[path]:
                raise RuntimeError(f"Recording output changed before custody readback: {path}")
    if validate is not None:
        validate(data)
        # Validation may have published a qualified index receipt for the same action.
        batch = load(ctx)
    if defer_claim:
        for path, raw in data.items():
            claim(path, raw)
    files = batch["files"]
    if any(v.get("bytes", 0) > 256 * 1024 for v in files.values()) or sum(asset_sizes(files).values()) > 2 * 1024**2:
        raise RuntimeError("Recording size exceeded the batch limit; output hashes retained for cleanup")
    # settings/index may be born at game boot before Record. The session owns their root-file restore.
    footprint = sorted(set(files) | {"settings.json", "recording-index.json"})
    original_paths = originals(ctx)
    summary = {"logical_assets":len(asset_sizes(files)),
               "asset_bearing_paths":sum(map(recording_content, files)),
               "row_created_paths":sorted(p for p,r in files.items() if r["state"] == "created"),
               "all_footprint_paths":footprint, "total_footprint_paths":len(footprint),
               "baseline_original_paths":[p for p in footprint if p in original_paths],
               "recording_bytes":sum(asset_sizes(files).values()),
               "row_created_bytes":sum(r.get("bytes",0) for r in files.values())}
    (Path(ctx.row_dir)/"recording-counts.json").write_text(json.dumps(summary, indent=2)+"\n")
    return data


def remember(ctx, role, identifier):
    batch = load(ctx)
    batch["roles"][role] = identifier
    write(ctx, batch)


def index_receipt(ctx, label, *, expected=None, confirm_owner=None):
    if confirm_owner is not None:
        confirm_owner()
    raw = file_bytes(ctx, INDEX)
    if confirm_owner is not None:
        confirm_owner()
    if expected is not None and raw != expected:
        protect_pre_dispatch(ctx, INDEX, raw)
        raise RuntimeError("Recording index changed after the native write witness")
    state = json.loads(raw)
    if not isinstance(state, dict):
        raise ValueError("Native recording index readback is not an object")
    value = hashlib.sha256(raw).hexdigest()
    if expected is not None:
        qualify_recording_index(routes.fixture_directory(ctx), label, value)
    if INDEX in load(ctx)["files"]:
        data = load(ctx)
        data["files"][INDEX].update(bytes=len(raw), preclose_sha=value)
        write(ctx, data)
    receipt = {"row": label, "path": "recording-index.json", "restore": "baseline",
               "bytes": len(raw), "preclose_sha": value}
    (Path(ctx.row_dir) / "recording-index-footprint.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return state

def originals(ctx):
    session = routes.fixture_directory(ctx) / "parity-session.json"
    return json.loads(session.read_bytes())["file_inventory"]


def owned_bytes(ctx, name):
    expected = shared_owners(ctx).get(name)
    if not expected or name in originals(ctx):
        raise RuntimeError(f"Expected a run-owned file: {name}")
    data = file_bytes(ctx, name)
    if hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError(f"Owned file hash changed before the pad action: {name}")
    return data
