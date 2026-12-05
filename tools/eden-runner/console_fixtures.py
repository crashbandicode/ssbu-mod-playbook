"""DBI SD-only checkout for a physical console session. Baselines live on the host."""
import hashlib
import re
import json
from pathlib import Path, PurePosixPath

from physical_bridge import atomic_json

ROOT = "/ultimate/TrainingRooms"
OWNED_DIRS = {"layouts", "saves", "macros", "combos", "sequences", "setups", "replay_captures"}


ROOT_BOOKKEEPING = {"settings.json", "events.log", "recording-index.json", "save_states.json",
                    "cycle_preload.ini", "replay_capture.ini", "practice-diagnostics.log"}
APPEND_LOGS = {"events.log", "practice-diagnostics.log"}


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
    for name in sorted(ROOT_BOOKKEEPING - original.keys()):
        digest = observe(name, allow_absent=True)
        if digest:
            record_owned(out, "startup-" + boot, name, digest)


def preclose_log(out, name, path, digest):
    """Bind an appendable log to its entire pre-close byte prefix."""
    if name not in APPEND_LOGS:
        raise ValueError("not a native append log")
    with Path(path).open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
            raise RuntimeError("preclose log changed during measurement: " + name)
        size = stream.seek(0, 2)
    out = Path(out)
    record_owned(out, "preclose-native-log", name, digest)
    receipt = out / "log-prefixes.json"
    proofs = json.loads(receipt.read_bytes()) if receipt.exists() else {}
    proofs[name] = {"bytes": size, "sha256": digest}
    atomic_json(receipt, proofs)


def closed_log_digest(ftp, name, actual, prefix):
    left = prefix["bytes"]
    hashed = hashlib.sha256()
    class Prefix:
        def write(self, block):
            nonlocal left
            count = min(left, len(block))
            hashed.update(block[:count])
            left -= count
    digest = retrieve(ftp, name, actual["bytes"], Prefix())
    if left or hashed.hexdigest() != prefix["sha256"] or digest != actual["sha256"]:
        raise RuntimeError("native log changed before its append boundary: " + name)
    return digest


def restore(ftp, out, preclose):
    """Preflight all names and digests before any write. Resume only journaled mutations."""
    out = Path(out)
    baseline = json.loads((out / "baseline.json").read_text())
    owned = json.loads((out / "owned.json").read_text())
    journal_path = out / "restore.json"
    journal = json.loads(journal_path.read_text()) if journal_path.exists() else []

    def mark(operation, relative=None, **evidence):
        journal.append({"operation": operation, "path": relative, **evidence})
        atomic_json(journal_path, journal)

    live = inventory(ftp)
    prefix_path = out / "log-prefixes.json"
    prefixes = json.loads(prefix_path.read_bytes()) if prefix_path.exists() else {}
    original = baseline["files"]
    if set(preclose) - (set(original) | set(owned)):
        raise RuntimeError("unaccounted preclose path")
    if any(preclose.get(n) != entry["sha256"] for n, entry in owned.items()):
        raise RuntimeError("owned output changed after its row receipt")
    started = {(entry["operation"], entry["path"]) for entry in journal}
    expected_dirs = {folder: set(names) for folder, names in baseline["directories"].items()}
    extra_dirs = set()
    pending = {}
    for relative, receipt in owned.items():
        parts = components(relative)
        folder = "/".join(parts[:-1])
        if (relative not in ROOT_BOOKKEEPING and (len(parts) != 2 or folder not in OWNED_DIRS)
                or relative in original or relative in baseline["directories"]):
            raise RuntimeError("invalid owner claim: " + relative)
        if folder not in expected_dirs and folder in live["directories"]:
            if folder in original:
                raise RuntimeError("owned directory collides with original: " + folder)
            extra_dirs.add(folder)
            expected_dirs[""].add(folder)
            expected_dirs[folder] = set()
        if relative in live["files"]:
            expected_dirs[folder].add(parts[-1])
            if live["files"][relative]["sha256"] != receipt["sha256"]:
                prefix = prefixes.get(relative, {})
                if relative not in APPEND_LOGS or prefix.get("sha256") != receipt["sha256"]:
                    raise RuntimeError("owned output digest changed: " + relative)
                closed = closed_log_digest(ftp, relative, live["files"][relative], prefix)
                mark("close-appended", relative, prefix=prefix, closed_sha256=closed)
                receipt = {**receipt, "sha256": closed}
            pending[relative] = receipt
        elif ("removing", relative) not in started:
            raise RuntimeError("owned output absent before removal: " + relative)
    for name in original.keys() - live["files"].keys():
        folder, _, base = name.rpartition("/")
        expected_dirs[folder].discard(base)
    if {p: sorted(v) for p, v in expected_dirs.items()} != live["directories"]:
        raise RuntimeError("unaccounted directory or file in TrainingRooms")
    rewrite = []
    for relative, file in original.items():
        actual = live["files"].get(relative, {}).get("sha256")
        digest = file["sha256"]
        with (out / "contents" / relative).open("rb") as copy:
            if hashlib.file_digest(copy, "sha256").hexdigest() != digest:
                raise RuntimeError("local baseline changed: " + relative)
        if actual != digest:
            rewrite.append(relative)
    mark("qualified")
    for relative in rewrite:
        mark("restoring", relative, before=live["files"].get(relative, {}).get("sha256"), after=original[relative]["sha256"],
             preclose_sha=preclose.get(relative))
        with (out / "contents" / relative).open("rb") as copy:
            ftp.storbinary("STOR " + ROOT + "/" + relative, copy)
        if retrieve(ftp, relative, original[relative]["bytes"]) != original[relative]["sha256"]:
            raise RuntimeError("restored bytes differ: " + relative)
        mark("restored", relative, sha256=original[relative]["sha256"])
    for relative, receipt in pending.items():
        file = live["files"][relative]
        if retrieve(ftp, relative, file["bytes"]) != receipt["sha256"]:
            raise RuntimeError("owned output changed before removal: " + relative)
        mark("removing", relative)
        ftp.delete(ROOT + "/" + relative)
        mark("removed", relative)
    for folder in sorted(extra_dirs):
        if listing(ftp, folder):
            raise RuntimeError("run-created directory is not empty: " + folder)
        ftp.cwd(ROOT)
        mark("removing-directory", folder)
        ftp.rmd(ROOT + "/" + folder)
        mark("removed-directory", folder)
    if inventory(ftp) != baseline:
        raise RuntimeError("final directory or content differs from baseline")
    mark("verified")
