"""Read TR files through the bridge and track only layouts authored by this run."""
import hashlib
import json
from pathlib import Path
import re
import time

import physical_bridge
from console_fixtures import session_root
import routes


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def session(ctx):
    return json.loads((routes.fixture_directory(ctx) / "parity-session.json").read_bytes())


def file_bytes(ctx, name, *, missing_ok=False):
    """Pair the new transfer's declared length and SHA with its completed host mirror."""
    if not (name in ("events.log", "save_states.json") or re.fullmatch(r"layouts/[A-Za-z0-9_-]+\.json", name)):
        raise ValueError(f"Unexpected TR relative filename: {name}")
    log = routes.instance_path(ctx, "bridge_log")
    cursor = routes.LogCursor(log, hold=False)
    end = re.compile(r"\[Bridge\] file_end name=" + re.escape(name) +
                     r" bytes=(\d+) sha256=([a-f0-9]{64}) result=ok.*\bmirrored=true(?: |$)")
    refused = "[Bridge] req file result=error reason=read name=" + name + " error="

    data_seen = False

    def match(line):
        nonlocal data_seen
        if line.startswith("[Bridge] file_data ") and physical_bridge.fields(line).get("name") == name:
            data_seen = True
        if line.startswith(refused):
            if missing_ok and not data_seen and physical_bridge.absent_file_reply(line, name):
                return False
            raise RuntimeError(line)
        if line.startswith("[Bridge] req file result=error") and f"name={name} " in line:
            raise RuntimeError(line)
        return end.search(line)

    try:
        routes._spool_file(ctx, "bridge-file.req", (name+"\n").encode())
        received = routes._wait_bridge_lines(ctx, cursor, time.monotonic()+12, match, name)
        if received is False:
            return None
        raw = (log.parent / "bridge/files" / name).read_bytes()
        if len(raw) != int(received[1]) or digest(raw) != received[2]:
            raise RuntimeError(f"Transfer and mirrored bytes disagree: {name}")
        return raw
    finally:
        cursor.close()


def ledger_path(ctx):
    return session_root(ctx.runner) / "parity-course-cleanup.json"


def ledger(ctx):
    path = ledger_path(ctx)
    return json.loads(path.read_bytes()) if path.exists() else {}


def mark(ctx, name, state):
    path = ledger_path(ctx)
    entries = ledger(ctx)
    entries[name] = state
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(entries, indent=2)+"\n", encoding="utf-8")
    tmp.replace(path)


def inventory(ctx):
    base = session(ctx)["layout_inventory"]
    owned = ledger(ctx)
    if not isinstance(base, dict) or set(base) & set(owned):
        raise RuntimeError("Invalid baseline or overlap with a run-owned layout")
    docs = {}
    for name, expected in {**base, **owned}.items():
        raw = file_bytes(ctx, name)
        if digest(raw) != expected:
            raise RuntimeError(f"Native layout differs from its checked inventory: {name}")
        docs[name] = json.loads(raw)
    return docs


def next_name(docs, stage=0):
    stage_name = {0: "Battlefield", 2: "Big Battlefield"}[stage]
    names = {doc["name"] for doc in docs.values() if doc["stage"] == stage}
    n = 1
    while f"Layout {n} · {stage_name}" in names:
        n += 1
    stem = f"layouts/layout-{n}-" + stage_name.lower().replace(" ", "-")
    path = stem+".json"
    suffix = 2
    while path in docs:
        path = f"{stem}-{suffix}.json"
        suffix += 1
    return path


def prepare_save(ctx, stage=0):
    docs = inventory(ctx)
    name = next_name(docs, stage)
    if file_bytes(ctx, name, missing_ok=True) is not None:
        raise RuntimeError(f"Uninventoried layout already exists: {name}")
    # A failed run still tells checkout which newly allocated ID to inspect.
    mark(ctx, name, "pending-native-save")
    return name


def collected(ctx, path, label, *, cap=8):
    until = time.monotonic()+cap
    while time.monotonic() < until:
        ctx.check_stop()
        raw = file_bytes(ctx, path, missing_ok=True)
        if raw is not None:
            doc = json.loads(raw)
            sha = digest(raw)
            mark(ctx, path, sha)
            (Path(ctx.row_dir)/(label+"-course.json")).write_bytes(raw)
            return {"path":path,"sha256":sha,"layout":doc}
        time.sleep(.08)
    raise RuntimeError(f"Native Save did not publish {path}")


def save_native(ctx, name):
    target = prepare_save(ctx)
    routes.play(ctx, "tr-save")
    return collected(ctx, target, name)


def accept_used(ctx, path, previous):
    if path not in ledger(ctx):
        raise RuntimeError(f"Load requires a run-owned course: {path}")
    until = time.monotonic()+8
    while time.monotonic() < until:
        raw = file_bytes(ctx, path)
        new = json.loads(raw)
        if new["used"] > previous["used"]:
            if {**previous, "used":new["used"]} != new:
                raise RuntimeError("Native Load changed course content")
            mark(ctx, path, digest(raw))
            return new
        time.sleep(.1)
    raise RuntimeError(f"Native Load did not update the selected course: {path}")


def events(ctx):
    return file_bytes(ctx, "events.log").decode("utf-8").splitlines()


def new_event(ctx, before, pattern):
    until = time.monotonic()+8
    while time.monotonic() < until:
        after = events(ctx)
        if after[:len(before)] != before:
            raise RuntimeError("Guest events changed generation")
        hits = [line for line in after[len(before):] if pattern.fullmatch(line)]
        if len(hits) == 1:
            return hits[0]
        if hits:
            raise RuntimeError(f"Ambiguous new release event: {hits}")
        time.sleep(.1)
    raise RuntimeError(f"No new release event matched {pattern.pattern}")
