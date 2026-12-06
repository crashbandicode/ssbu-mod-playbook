"""DBI SD-only checkout for a physical console session. Baselines live on the host."""
import hashlib
import re
import json
from pathlib import Path, PurePosixPath

from physical_bridge import atomic_json

def session_root(runner):
    """The current boot's ledger directory, independent of packet output and cold-chain storage."""
    checks = getattr(runner, "session_checks", None)
    claimed = getattr(checks, "directory", None)
    if claimed is None:
        claimed = getattr(runner, "boot_directory", None)
    return Path(claimed) if claimed is not None else Path(runner.out).parent


ROOT = "/ultimate/TrainingRooms"
OWNED_DIRS = {"layouts", "saves", "macros", "combos", "sequences", "setups", "replay_captures"}


ROOT_BOOKKEEPING = {"settings.json", "events.log", "recording-index.json", "save_states.json",
                    "cycle_preload.ini", "replay_capture.ini", "practice-diagnostics.log"}
DIAGNOSTIC = "practice-diagnostics.log"
PREVIOUS = "practice-diagnostics.previous.log"
GATES = "practice-gates.log"
MIGRATION = "migration.json"
NATIVE_OUTPUTS = {DIAGNOSTIC, PREVIOUS, GATES, MIGRATION}
ROOT_BOOKKEEPING |= NATIVE_OUTPUTS
APPEND_LOGS = {"events.log", DIAGNOSTIC, GATES}
RECORDING_INDEX_COMPANIONS = {"recording-index.json.tmp", "recording-index.json.bak"}


def components(relative):
    parts = relative.split("/")
    if any(not part or part in (".", "..") or any(ord(c) < 32 or c == "\\" for c in part) for part in parts):
        raise ValueError(f"invalid relative SD path: {relative!r}")
    return parts


def listing(ftp, relative=""):
    folder = ROOT if not relative else ROOT + "/" + "/".join(components(relative))
    ftp.cwd(folder)
    lines = []
    ftp.retrlines("LIST", lines.append)
    entries = {}
    for line in lines:
        if not line.strip() or line.startswith("total ") and line[6:].isdigit():
            continue
        fields = line.split(None, 8)
        if len(fields) != 9 or fields[0][0] not in ("d", "-") or not fields[4].isdigit():
            raise RuntimeError(f"unrecognized DBI listing in {folder}")
        raw = fields[8]
        if raw in (".", "..", folder + "/.", folder + "/.."):
            continue
        name = PurePosixPath(raw).name
        if len(components(name)) != 1 or raw not in (name, folder + "/" + name) or name in entries:
            raise RuntimeError(f"unexpected DBI listing entry: {raw!r}")
        entries[name] = (fields[0][0], int(fields[4]))
    return entries


def retrieve(ftp, relative, size, output=None):
    path = ROOT + "/" + "/".join(components(relative))
    digest = hashlib.sha256()
    count = 0

    def chunk(block):
        nonlocal count
        count += len(block)
        if count > size:
            raise RuntimeError(f"file grew during RETR: {relative}")
        digest.update(block)
        if output is not None:
            output.write(block)

    ftp.retrbinary("RETR " + path, chunk)
    if count != size:
        raise RuntimeError(f"short RETR: {relative}")
    return digest.hexdigest()


def inventory(ftp, contents=None):
    """CWD before LIST, as DBI may return an empty absolute-path LIST."""
    dirs, files = {}, {}

    def walk(relative):
        entries = listing(ftp, relative)
        if (not relative and "settings.json" not in entries and not getattr(ftp, "private_profile", False)
                and ftp.pwd().rstrip("/") != ROOT):
            raise RuntimeError("TrainingRooms root not identified by CWD/PWD")
        dirs[relative] = sorted(entries)
        for name, (kind, size) in sorted(entries.items()):
            child = relative + "/" + name if relative else name
            if kind == "d":
                walk(child)
            else:
                if contents is None:
                    digest = retrieve(ftp, child, size)
                else:
                    dest = contents / child
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with dest.open("xb") as output:
                        digest = retrieve(ftp, child, size, output)
                    with dest.open("rb") as local:
                        if hashlib.file_digest(local, "sha256").hexdigest() != digest:
                            raise RuntimeError("local baseline copy differs: " + child)
                files[child] = {"bytes": size, "sha256": digest}

    walk("")
    return {"directories": dirs, "files": files}


def checkout(ftp, out):
    out = Path(out)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    manifest = inventory(ftp, out / "contents")
    atomic_json(out / "baseline.json", manifest)
    atomic_json(out / "owned.json", {})
    return manifest


def record_owned(out, row, relative, digest):
    """Called on a row-declared path after a fresh, fenced file read."""
    out = Path(out)
    baseline = json.loads((out / "baseline.json").read_text())
    parts = components(relative)
    if ((relative not in ROOT_BOOKKEEPING and (len(parts) != 2 or parts[0] not in OWNED_DIRS)) or not row
            or not re.fullmatch("[0-9a-f]{64}", digest)):
        raise ValueError("invalid run-owned file receipt")
    parent = "/".join(parts[:-1])
    if parent in baseline["files"] or parts[-1] in baseline["directories"].get(parent, []):
        raise ValueError("output collides with baseline or has no proven parent: " + relative)
    ledger = json.loads((out / "owned.json").read_text())
    previous = ledger.get(relative)
    if previous and previous["row"] == row and previous["sha256"] == digest:
        return
    ledger[relative] = {"row": row, "sha256": digest,
                        "history": (previous["history"] if previous else []) + [[row, digest]]}
    atomic_json(out / "owned.json", ledger)


def startup_files(out, boot, observe):
    """Claim a known game-created root file only after baseline absence and a fresh read."""
    out = Path(out)
    original = json.loads((out / "baseline.json").read_bytes())["files"]
    for name in sorted(ROOT_BOOKKEEPING - NATIVE_OUTPUTS - original.keys()):
        digest = observe(name, allow_absent=True)
        if digest:
            record_owned(out, "startup-" + boot, name, digest)


def preclose_log(out, name, path, digest):
    """Bind an appendable log to its entire pre-close byte prefix."""
    if name not in APPEND_LOGS:
        raise ValueError("not a native append log")
    out = Path(out)
    receipt = out / "log-prefixes.json"
    proofs = json.loads(receipt.read_bytes()) if receipt.exists() else {}
    previous = proofs.get(name)
    with Path(path).open("rb") as stream:
        current = hashlib.sha256()
        prefix = hashlib.sha256()
        remaining = previous["bytes"] if previous else 0
        size = 0
        while block := stream.read(65536):
            current.update(block)
            size += len(block)
            if remaining:
                count = min(remaining, len(block))
                prefix.update(block[:count])
                remaining -= count
        if previous and (remaining or prefix.hexdigest() != previous["sha256"]):
            raise RuntimeError("native log changed before its append boundary: " + name)
        if current.hexdigest() != digest:
            raise RuntimeError("preclose log changed during measurement: " + name)
    record_owned(out, "preclose-native-log", name, digest)
    proofs[name] = {"bytes": size, "sha256": digest}
    atomic_json(receipt, proofs)


def observe_native_outputs(out, boot, read_bytes):
    """Follow the game's native diagnostic rotation and single-write migration marker."""
    out = Path(out)
    baseline = json.loads((out / "baseline.json").read_bytes())["files"]
    if NATIVE_OUTPUTS <= baseline.keys():
        return
    journal = out / "native-diagnostics.json"
    state = json.loads(journal.read_bytes()) if journal.exists() else {}
    prefix_file = out / "log-prefixes.json"
    prefixes = json.loads(prefix_file.read_bytes()) if prefix_file.exists() else {}
    old = prefixes.get(DIAGNOSTIC) or baseline.get(DIAGNOSTIC)
    new_boot = bool(state) and state["boot"] != boot
    native = {name: read_bytes(name) for name in (GATES, MIGRATION, DIAGNOSTIC, PREVIOUS)}
    current, previous = native[DIAGNOSTIC], native[PREVIOUS]

    def begins(data, stamp):
        return data is not None and len(data) >= stamp["bytes"] and (
            hashlib.sha256(data[:stamp["bytes"]]).hexdigest() == stamp["sha256"])

    def stamp(data):
        return {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    rotated = old and not begins(current, old)
    if rotated and not begins(previous, old):
        raise RuntimeError("neither diagnostic file carries the witnessed current prefix")
    if previous is not None and PREVIOUS not in baseline:
        formerly = state.get("files", {}).get(PREVIOUS)
        if not (old and begins(previous, old) or formerly == stamp(previous)):
            raise RuntimeError("previous diagnostic file has no witnessed rotation")
    if current is not None and len(current) > 128 * 1024:
        raise RuntimeError("diagnostic exceeded its native rotation limit")
    gate = native[GATES]
    if gate is not None and (len(gate) > 256 * 1024 or (
            not new_boot and GATES in prefixes and not begins(gate, prefixes[GATES]))):
        raise RuntimeError("gate log lost its boot-local prefix or exceeded the native limit")
    marker = native[MIGRATION]
    if marker is not None and MIGRATION not in baseline:
        doc = json.loads(marker)
        if not (doc.get("source") == "sd:/ultimate/TrainingModpack"
                and isinstance(doc.get("files"), list) and isinstance(doc.get("skipped"), list)
                and {"at","plugin","result","skipped_staging","converted_item_snapshots"} <= doc.keys()):
            raise RuntimeError("unexpected native migration marker")
        prior = state.get("files", {}).get(MIGRATION)
        if prior and prior != stamp(marker):
            raise RuntimeError("single-write native migration marker changed")
    observed = {name: stamp(data) for name, data in native.items() if data is not None}
    for name, value in observed.items():
        if name not in baseline:
            record_owned(out, "native-diagnostics-" + boot, name, value["sha256"])
        if name in (DIAGNOSTIC, GATES):
            prefixes[name] = value
    atomic_json(prefix_file, prefixes)
    atomic_json(journal, {"boot": boot, "files": observed, "rotated": bool(rotated)})


def declared_path(name):
    parts = components(name)
    if name not in ROOT_BOOKKEEPING | RECORDING_INDEX_COMPANIONS and (len(parts) != 2 or parts[0] not in OWNED_DIRS):
        raise ValueError("fixture path is outside declared TrainingRooms data: " + name)
    return name


COLLISION_JOURNAL = "pre-dispatch-collisions.json"


def _collision_digest(digest):
    if digest is not None and (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise ValueError("invalid pre-dispatch collision SHA-256")


def terminal_collisions(*boot_directories):
    """Read exact collision witnesses from the supplied admitted boots."""
    collisions = {}
    for directory in boot_directories:
        journal = Path(directory) / COLLISION_JOURNAL
        try:
            data = json.loads(journal.read_bytes())
        except FileNotFoundError:
            continue
        for name, digests in data.items():
            if not isinstance(digests, list) or not digests:
                raise ValueError("invalid pre-dispatch collision receipt: " + name)
            history = collisions.setdefault(declared_path(name), [])
            for digest in digests:
                _collision_digest(digest)
                if digest not in history:
                    history.append(digest)
    return collisions


def protect_collision(boot_directory, relative, observed_sha):
    """Record a positively observed pre-write conflict. None denotes verified absence."""
    relative = declared_path(relative)
    _collision_digest(observed_sha)
    collisions = terminal_collisions(boot_directory)
    history = collisions.setdefault(relative, [])
    if observed_sha not in history:
        history.append(observed_sha)
        atomic_json(Path(boot_directory) / COLLISION_JOURNAL, collisions)


def restore(ftp, out, declared=(), *, claimed_saves=None, collisions=None):
    """Return a stopped, exclusively claimed fixture to its pre-title baseline."""
    from tempfile import TemporaryDirectory

    out = Path(out)
    baseline = json.loads((out / "baseline.json").read_bytes())
    journal_path = out / "restore.json"
    journal = json.loads(journal_path.read_bytes()) if journal_path.exists() else []

    def mark(operation, relative=None, **evidence):
        journal.append({"operation": operation, "path": relative, **evidence})
        atomic_json(journal_path, journal)

    live = inventory(ftp)
    allowed = ROOT_BOOKKEEPING | {declared_path(name) for name in declared}
    parents = {name.partition("/")[0] for name in allowed if "/" in name}
    original, current = baseline["files"], live["files"]
    original_dirs, current_dirs = set(baseline["directories"]), set(live["directories"])
    changed = {p for p in original.keys() | current.keys() if original.get(p) != current.get(p)}
    changed_dirs = original_dirs ^ current_dirs
    protected = sorted(set(collisions or {}) & (changed | changed_dirs))
    if protected:
        entries = [{"path": p, "observed_sha256": collisions[p],
                    "baseline": original.get(p, "directory" if p in original_dirs else None),
                    "closed": current.get(p, "directory" if p in current_dirs else None)} for p in protected]
        mark("pre-dispatch-collision", entries=entries)
        raise RuntimeError("closed TrainingRooms pre-dispatch collision: " + ", ".join(protected))
    foreign = (changed - allowed) | (changed_dirs - parents) | (current.keys() & original_dirs) | (original.keys() & current_dirs)
    if foreign:
        entries = [{"path": p, "baseline": original.get(p, "directory" if p in original_dirs else None),
                    "closed": current.get(p, "directory" if p in current_dirs else None)} for p in sorted(foreign)]
        mark("out-of-footprint", entries=entries)
        raise RuntimeError("closed TrainingRooms changes outside the declared footprint: " + ", ".join(sorted(foreign)))

    claims = dict(claimed_saves or {})
    owned_path, preclose_path = out / "owned.json", out / "preclose.json"
    owned = json.loads(owned_path.read_bytes()) if owned_path.exists() else {}
    preclose = json.loads(preclose_path.read_bytes()) if preclose_path.exists() else {}
    for name, entry in owned.items():
        if name in original or not re.fullmatch(r"saves/[^/]+\.json", name):
            continue
        digest = entry["sha256"]
        if claims.get(name, digest) != digest or preclose.get(name, digest) != digest:
            raise RuntimeError("inconsistent claimed Save digest: " + name)
        claims[name] = digest

    for relative, digest in claims.items():
        if relative not in original and relative in current and current[relative]["sha256"] != digest:
            raise RuntimeError("closed file differs from claimed Save digest: " + relative)

    for relative, file in original.items():
        with (out / "contents" / relative).open("rb") as copy:
            if hashlib.file_digest(copy, "sha256").hexdigest() != file["sha256"]:
                raise RuntimeError("local baseline changed: " + relative)

    # Validate retained copies even if an interrupted delete already completed.
    archives = {op["path"]: (op["bytes"], op["sha256"]) for op in journal if op["operation"] == "archived"}
    removed = out / "terminal-removed"
    omitted = {op["path"] for op in journal if op["operation"] == "removing"} - archives.keys() - current.keys()
    if omitted:
        raise RuntimeError("terminal removal has no retained archive: " + ", ".join(sorted(omitted)))
    for relative, (size, digest) in archives.items():
        claimed = claims.get(relative)
        if claimed is not None and claimed != digest:
            raise RuntimeError("archived file differs from claimed Save digest: " + relative)
        path = removed / relative
        with path.open("rb") as copy:
            if path.stat().st_size != size or hashlib.file_digest(copy, "sha256").hexdigest() != digest:
                raise RuntimeError("terminal archive changed: " + relative)
        if relative in current and current[relative] != {"bytes": size, "sha256": digest}:
            raise RuntimeError("closed output changed after archival: " + relative)

    new_files = sorted(current.keys() - original.keys())
    for relative in new_files:
        if relative in archives:
            continue
        file = current[relative]
        path = removed / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as staging:
            candidate = Path(staging) / "archive"
            with candidate.open("xb") as copy:
                digest = retrieve(ftp, relative, file["bytes"], copy)
            with candidate.open("rb") as copy:
                if digest != file["sha256"] or hashlib.file_digest(copy, "sha256").hexdigest() != digest:
                    raise RuntimeError("closed output archive differs: " + relative)
            candidate.replace(path)
        mark("archived", relative, **file)

    mark("qualified")
    for folder in sorted(original_dirs - current_dirs):
        mark("creating-directory", folder)
        ftp.mkd(ROOT + "/" + folder)
    for relative in sorted(changed & original.keys()):
        mark("restoring", relative, before=current.get(relative, {}).get("sha256"), after=original[relative]["sha256"])
        with (out / "contents" / relative).open("rb") as copy:
            ftp.storbinary("STOR " + ROOT + "/" + relative, copy)
        if retrieve(ftp, relative, original[relative]["bytes"]) != original[relative]["sha256"]:
            raise RuntimeError("restored bytes differ: " + relative)
        mark("restored", relative, sha256=original[relative]["sha256"])
    for relative in new_files:
        file = current[relative]
        if retrieve(ftp, relative, file["bytes"]) != file["sha256"]:
            raise RuntimeError("closed output changed before removal: " + relative)
        mark("removing", relative)
        ftp.delete(ROOT + "/" + relative)
        mark("removed", relative)
    for folder in sorted(current_dirs - original_dirs, reverse=True):
        if listing(ftp, folder):
            raise RuntimeError("run-created directory is not empty: " + folder)
        ftp.cwd(ROOT)
        mark("removing-directory", folder)
        ftp.rmd(ROOT + "/" + folder)
        mark("removed-directory", folder)
    if inventory(ftp) != baseline:
        raise RuntimeError("final TrainingRooms tree differs from baseline")
    mark("verified")
