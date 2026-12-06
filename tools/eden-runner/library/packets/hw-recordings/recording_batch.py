
"""Budget and hash receipts for controller-created recording fixtures in this session."""
import hashlib
import json
import time
from pathlib import Path

import routes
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


def asset_sizes(files):
    totals = {}
    for path, item in files.items():
        if path.startswith(("macros/", "combos/", "sequences/")):
            key = path.rsplit(".", 1)[0]
            totals[key] = totals.get(key, 0) + item.get("bytes", 0)
    return totals


def reserve(ctx, label, paths, originals):
    batch = load(ctx)
    files = batch["files"]
    all_paths = set(files) | set(paths)
    if sum(p.startswith(("macros/", "combos/", "sequences/")) for p in all_paths) > 8:
        raise RuntimeError("Eight paths containing recording data are already reserved")
    if any(v.get("bytes", 0) > 256 * 1024 for v in files.values()) or sum(asset_sizes(files).values()) > 2 * 1024**2:
        raise RuntimeError("An earlier recording exceeded the batch limit")
    if len(set(paths)) != len(paths) or any(p in originals or p in files or p in shared_owners(ctx) for p in paths):
        raise RuntimeError(f"Recording would overlap an inherited or previously reserved path: {paths}")
    for path in paths:
        if file_bytes(ctx, path, missing=True) is not None:
            raise RuntimeError(f"Planned output exists before pad action: {path}")
    for path in paths:
        files[path] = {"row": label, "state": "reserved", "restore": "baseline" if path == "recording-index.json" else "remove-owned"}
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
               "asset_bearing_paths":sum(p.startswith(("macros/","combos/","sequences/")) for p in files),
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


def index_receipt(ctx, label):
    raw = file_bytes(ctx, "recording-index.json")
    if "recording-index.json" in load(ctx)["files"]:
        value = hashlib.sha256(raw).hexdigest()
        data = load(ctx)
        data["files"]["recording-index.json"].update(bytes=len(raw), preclose_sha=value)
        write(ctx, data)
    receipt = {"row": label, "path": "recording-index.json", "restore": "baseline",
               "bytes": len(raw), "preclose_sha": hashlib.sha256(raw).hexdigest()}
    (Path(ctx.row_dir) / "recording-index-footprint.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return json.loads(raw)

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
