"""Fresh file receipts and restore comparisons shared by native Save and Setup rows."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import hashlib
import json
import time

import console_fixtures
from console_observe import Observations
from physical_bridge import atomic_json
from c_predicates import f32, residual
import routes


NUMBERED_PATH = "save_states.json"
NUMBERED_COMPANIONS = (NUMBERED_PATH + ".tmp", NUMBERED_PATH + ".bak")


def native_boot(ctx, cap=6):
    io = routes.BridgePickerIO(ctx)
    try:
        return io.read("ssbu.ui", cap).block["boot"]
    finally:
        io.cursor.close()


def observed_file(ctx, name, allow_absent=False, *, expected_boot=None, until=None):
    def cap():
        remaining = 6 if until is None else until - time.monotonic()
        if remaining <= 0:
            raise RuntimeError(f"Native file observation deadline expired: {name}")
        return min(6, remaining)

    log = routes.instance_path(ctx, "bridge_log")
    boot = native_boot(ctx, cap())
    if expected_boot is not None and boot != expected_boot:
        raise RuntimeError(f"Training boot changed before reading {name}")
    obs = Observations(log.parent, boot, cap=cap())
    obs.log = log
    digest = obs.file_digest(name, allow_absent=allow_absent)
    if digest is None:
        return None
    raw = (log.parent/"bridge"/"files"/name).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise RuntimeError("native file changed after read: "+name)
    return raw


def session_path(ctx, name):
    return routes.fixture_directory(ctx) / name


def ledger(ctx, name):
    path = session_path(ctx, name)
    return json.loads(path.read_bytes()) if path.exists() else {}


def admitted_paths(ctx):
    original = ledger(ctx, "parity-session.json")["file_inventory"]
    checks = getattr(ctx.runner, "session_checks", None)
    closed = getattr(checks, "baseline", None)
    if closed is None and isinstance(getattr(checks, "session", None), (str, Path)):
        closed = Path(checks.session) / "data"
    if not isinstance(closed, (str, Path)):
        return set(original), set()
    manifest = json.loads((Path(closed) / "baseline.json").read_bytes())
    if {path: item["sha256"] for path, item in manifest["files"].items()} != original:
        raise RuntimeError("Save inventory differs from the admitted checkout")
    return set(original), set(manifest["directories"])


def reserve(ctx, name, *, transaction_files=False):
    parts = console_fixtures.components(name)
    if len(parts) != 2 or parts[0] not in ("saves","setups") or not parts[1].endswith(".json"):
        raise ValueError("expected a named save or setup")
    original, dirs = admitted_paths(ctx)
    reserved = ledger(ctx,"parity-file-intents.json")
    intent = {"row": Path(ctx.row_dir).name, "was_absent": True}
    paths = (name, name + ".tmp", name + ".bak") if transaction_files else (name,)
    owners = ledger(ctx, "parity-owned-files.json")
    recordings = ledger(ctx, "recording-footprint.json").get("files", {})
    occupied = {path.casefold() for path in (*original, *owners, *recordings)}
    if parts[0] in occupied or any(path != parts[0] and path.casefold() == parts[0] for path in dirs):
        raise RuntimeError("Save directory is occupied or has an ambiguous spelling")
    occupied.update(path.casefold() for path in dirs)
    blocked = []
    for path in paths:
        conflicts = any(prior.casefold() == path.casefold() and (prior != path or value != intent)
                        for prior, value in reserved.items())
        if path.casefold() in occupied or conflicts:
            blocked.append(path)
            continue
        raw = observed_file(ctx, path, allow_absent=True)
        if raw is not None:
            console_fixtures.protect_collision(routes.fixture_directory(ctx), path, hashlib.sha256(raw).hexdigest())
            blocked.append(path)
    if blocked:
        raise RuntimeError("name is already occupied: " + ", ".join(blocked))
    if any(path not in reserved for path in paths):
        reserved.update({path: intent for path in paths})
        atomic_json(session_path(ctx, "parity-file-intents.json"), reserved)


def reserve_numbered(ctx, *, boot=None):
    """Prove both root transaction paths empty before each numbered Save write."""
    original, directories = admitted_paths(ctx)
    occupied = {path.casefold() for path in original | directories}
    reserved = ledger(ctx, "parity-file-intents.json")
    if boot is None:
        boot = native_boot(ctx)
    for path in NUMBERED_COMPANIONS:
        if path in occupied:
            raise RuntimeError("Numbered Save transaction path is inherited: " + path)
        for prior, intent in reserved.items():
            if prior.casefold() == path and (prior != path or intent.get("was_absent") is not True
                                           or not intent.get("row") or intent.get("boot") != boot):
                raise RuntimeError("Numbered Save transaction path has a conflicting intent: " + path)

    until = time.monotonic() + 12
    directory = routes.fixture_directory(ctx)
    collisions = []
    for path in NUMBERED_COMPANIONS:
        raw = observed_file(ctx, path, allow_absent=True, expected_boot=boot, until=until)
        if raw is not None:
            console_fixtures.protect_collision(directory, path, hashlib.sha256(raw).hexdigest())
            collisions.append(path)
    if collisions:
        raise RuntimeError("Numbered Save transaction path is occupied: " + ", ".join(collisions))
    if any(path not in reserved for path in NUMBERED_COMPANIONS):
        intent = {"row": Path(ctx.row_dir).name, "was_absent": True, "boot": boot}
        for path in NUMBERED_COMPANIONS:
            reserved.setdefault(path, intent)
        atomic_json(directory / "parity-file-intents.json", reserved)


def claim(ctx, name, raw):
    if not raw:
        raise ValueError("expected a complete native save")
    if ledger(ctx,"parity-file-intents.json").get(name,{}).get("row") != Path(ctx.row_dir).name:
        raise RuntimeError("no absence receipt for this row and name")
    if observed_file(ctx,name) != raw:
        raise RuntimeError("native file differs from its creation receipt")
    digest = hashlib.sha256(raw).hexdigest()
    owned = ledger(ctx,"parity-owned-files.json")
    owned[name] = digest
    atomic_json(session_path(ctx,"parity-owned-files.json"), owned)
    return digest


def near_pose(actual, saved):
    """Compare one role's restored native pose and retain measured f32 residuals."""
    if (int(actual["kind"]) != saved["fighter_kind"] or int(actual["situation"]) != saved["situation_kind"]
            or float(actual["lr"]) != saved["lr"]):
        raise RuntimeError("restored fighter, grounded state or facing differs")
    result = {}
    for key in ("x","y"):
        expected = f32(saved[key])
        observed = f32(float(actual[key]))
        value = residual(observed,expected,direction=1 if key == "y" or observed >= expected else -1)
        if not value["accepted"]:
            raise RuntimeError(f"restored {key} differs: {value}")
        result[key] = value
    return result
