"""Read TR files through the bridge and track only layouts authored by this run."""
import hashlib
import json
from pathlib import Path
import re
import string
import time

import console_fixtures
import physical_bridge
import routes


LAYOUT_PATH = re.compile(r"layouts/[A-Za-z0-9_-]+\.json")
NATIVE_LAYOUT_ID = re.compile(r"layouts/[a-z0-9_-]{1,48}\.json")
STAGE_NAMES = {0: "Battlefield", 2: "Big Battlefield"}
ASCII_LOWER = str.maketrans(string.ascii_uppercase, string.ascii_lowercase)
LEGACY_LAYOUT_LIMIT = 4 * 1024
MAX_LAYOUT_SUFFIX = 9999


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def session(ctx):
    return json.loads((routes.fixture_directory(ctx) / "parity-session.json").read_bytes())


def file_bytes(ctx, name, *, missing_ok=False):
    """Pair the new transfer's declared length and SHA with its completed host mirror."""
    if not (name in ("events.log", "save_states.json") or LAYOUT_PATH.fullmatch(name)
            or name.endswith((".tmp", ".bak")) and LAYOUT_PATH.fullmatch(name[:-4])):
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
    return routes.fixture_directory(ctx) / "parity-course-cleanup.json"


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


def layout_baseline(ctx):
    checks = getattr(ctx.runner, "session_checks", None)
    baseline = getattr(checks, "baseline", None)
    if baseline is None and isinstance(getattr(checks, "session", None), (str, Path)):
        baseline = Path(checks.session) / "data"
    if not isinstance(baseline, (str, Path)):
        raise RuntimeError("Native layout writes require an admitted fixture checkout")
    manifest = json.loads((Path(baseline) / "baseline.json").read_bytes())
    original = {path: entry["sha256"] for path, entry in manifest["files"].items()}
    directories = set(manifest["directories"])
    spec = session(ctx)
    if spec.get("file_inventory") != original or spec.get("layout_inventory") != {
            path: value for path, value in original.items() if re.fullmatch(r"layouts/[^/]+\.json", path)}:
        raise RuntimeError("Native layout writes require the complete admitted file inventory")
    if (any(path.casefold() == "layouts" for path in original)
            or any(path != "layouts" and path.casefold() == "layouts" for path in directories)):
        raise RuntimeError("The admitted layouts directory spelling or type is ambiguous")
    for path in original:
        if path.endswith(".bak") and NATIVE_LAYOUT_ID.fullmatch(path[:-4]) and path[:-4] not in original:
            # Store::listing_names can restore this backup even before Save or Load.
            raise RuntimeError(f"Unresolved original layout recovery file: {path}")
    return original, set(original) | directories


def companions(path):
    if not LAYOUT_PATH.fullmatch(path):
        raise ValueError(f"Unexpected native layout path: {path}")
    return path + ".tmp", path + ".bak"


def require_absent(ctx, paths, original=(), *, after_dispatch=False):
    inherited = {path.casefold() for path in original}
    blocked = []
    for path in paths:
        ctx.check_stop()
        raw = None
        if path.casefold() not in inherited:
            raw = file_bytes(ctx, path, missing_ok=True)
            if raw is None:
                continue
        blocked.append(path)
        # A post-dispatch companion may contain the interrupted writer's bytes.
        if after_dispatch:
            break
        if raw is not None:
            console_fixtures.protect_collision(routes.fixture_directory(ctx), path, digest(raw))
    if blocked:
        raise RuntimeError(f"Native layout transaction path already exists: {', '.join(blocked)}")


def reserve_companions(ctx, paths):
    """Keep terminal intent for transient paths separate from mutable layout digests."""
    path = routes.fixture_directory(ctx) / "parity-file-intents.json"
    intents = json.loads(path.read_bytes()) if path.exists() else {}
    for name in paths:
        item = intents.get(name)
        if item is not None and (item.get("was_absent") is not True or not item.get("row")):
            raise RuntimeError(f"Incomplete prior layout companion intent: {name}")
    if any(name not in intents for name in paths):
        intent = {"row": Path(ctx.row_dir).name, "was_absent": True}
        physical_bridge.atomic_json(path, {**{name: intent for name in paths}, **intents})


def next_layout_slot(docs, stage, occupied, qualify=None):
    stage_name = STAGE_NAMES[stage]
    labels = {}
    for path, doc in docs.items():
        if (NATIVE_LAYOUT_ID.fullmatch(path) and isinstance(doc, dict)
                and doc.get("stage") == stage and isinstance(doc.get("name"), str)):
            labels.setdefault(doc["name"].translate(ASCII_LOWER), []).append(path)
    n = 1
    while donors := labels.get(f"layout {n} · {stage_name.lower()}"):
        if qualify is not None:
            qualify(donors)
        n += 1
    stem = f"layouts/layout-{n}-" + stage_name.lower().replace(" ", "-")
    for suffix in range(1, MAX_LAYOUT_SUFFIX + 1):
        path = (stem if suffix == 1 else f"{stem}-{suffix}") + ".json"
        if path not in occupied and path + ".bak" not in occupied:
            return path
    raise RuntimeError(f"No native layout ID remains for Layout {n} · {stage_name}")


def next_name(docs, stage=0):
    return next_layout_slot(docs, stage, docs)


def legacy_layout_visible(raw):
    """Prove a plain inherited layout is counted by the pinned Store decoder."""
    if len(raw) > LEGACY_LAYOUT_LIMIT:
        return False

    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("duplicate layout field")
        return fields

    def invalid_constant(value):
        raise ValueError(f"non-JSON numeric value: {value}")

    try:
        doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields, parse_constant=invalid_constant)
        json.dumps(doc, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if (type(doc["schema_version"]) is not int or doc["schema_version"] not in (1, 2)
                or type(doc["stage"]) is not int or not 0 <= doc["stage"] < (1 << 31)
                or type(doc.get("used", 0)) is not int or not 0 <= doc.get("used", 0) < (1 << 64)
                or "precision" in doc or "paths" in doc):
            return False
        targets = doc["targets"]
        if not isinstance(targets, list) or not 1 <= len(targets) <= 30:
            return False
        for point in targets:
            if (not isinstance(point, list) or len(point) != 2
                    or any(type(value) not in (int, float) or not abs(value) <= 3.4028234663852886e38
                           for value in point)):
                return False
        purple = doc.get("purple", [])
        if not isinstance(purple, list) or any(type(i) is not int or not 0 <= i < len(targets) for i in purple):
            return False
        start = doc.get("start_save")
        if start is not None and not isinstance(start, str):
            return False
        # Include a conservative encoded-size bound under the native limit. Each finite f32's
        # shortest JSON spelling uses fewer than 32 characters; the name is a generated label.
        metadata = {key: doc[key] for key in ("schema_version", "name", "stage", "used", "purple", "start_save")
                    if key in doc}
        size = len(json.dumps(metadata, ensure_ascii=True, separators=(",", ":")))
        return size + 70 * len(targets) + 32 <= LEGACY_LAYOUT_LIMIT
    except (KeyError, TypeError, ValueError):
        return False


def predict_save(ctx, stage=0):
    original, inherited = layout_baseline(ctx)
    docs = inventory(ctx)
    owned = ledger(ctx)

    def qualify(paths):
        if any(path in owned for path in paths):
            return
        for path in paths:
            raw = file_bytes(ctx, path)
            if digest(raw) == original[path] and legacy_layout_visible(raw):
                return
        raise RuntimeError(f"Cannot prove native default-layout numbering from {', '.join(paths)}")

    # Store skips an occupied primary or .bak. The selected spelling must also be absent
    # under case-folding so that the same checkout works on card and host filesystems.
    path = next_layout_slot(docs, stage, set(original) | set(owned), qualify)
    require_absent(ctx, (path, *companions(path)), inherited)
    return path


def prepare_save(ctx, stage=0, *, expected=None):
    name = predict_save(ctx, stage)
    if expected is not None and name != expected:
        raise RuntimeError("The declared course pathname is not the next absent native fixture slot")
    reserve_companions(ctx, companions(name))
    # A primary can change recency after a Load. Its independent ledger is mutable.
    mark(ctx, name, "pending-native-save")
    return name


def confirmed_layout(ctx, path, expected):
    raw = file_bytes(ctx, path, missing_ok=True)
    actual = digest(raw) if raw is not None else None
    if actual != expected:
        console_fixtures.protect_collision(routes.fixture_directory(ctx), path, actual)
        raise RuntimeError("Run-owned course differs from its last accepted checksum: " + path)
    return raw


def arm_layout_load(ctx, path, raw):
    journal = routes.fixture_directory(ctx) / "pending-layout-loads.json"
    loads = json.loads(journal.read_bytes()) if journal.exists() else {}
    loads[path] = {"before": digest(raw), **console_fixtures.layout_recency(console_fixtures.read_layout(raw))}
    physical_bridge.atomic_json(journal, loads)


def prepare_load(ctx, path):
    _, inherited = layout_baseline(ctx)
    if (not re.fullmatch(r"[0-9a-f]{64}", ledger(ctx).get(path, ""))
            or path.casefold() in {name.casefold() for name in inherited}):
        raise RuntimeError(f"Load requires a run-owned course: {path}")
    paths = companions(path)
    require_absent(ctx, paths, inherited)
    reserve_companions(ctx, paths)


def collected(ctx, path, label, *, cap=8):
    until = time.monotonic()+cap
    while time.monotonic() < until:
        ctx.check_stop()
        raw = file_bytes(ctx, path, missing_ok=True)
        if raw is not None:
            doc = json.loads(raw)
            expected = re.fullmatch(r"layouts/layout-(\d+)-(battlefield|big-battlefield)(?:-\d+)?\.json", path)
            if expected is None or ledger(ctx).get(path) != "pending-native-save":
                raise RuntimeError(f"No native layout Save reservation: {path}")
            stage = 0 if expected[2] == "battlefield" else 2
            if doc.get("name") != f"Layout {expected[1]} · {STAGE_NAMES[stage]}" or doc.get("stage") != stage:
                raise RuntimeError(f"Native Save did not publish the reserved layout identity: {path}")
            require_absent(ctx, companions(path), after_dispatch=True)
            sha = digest(raw)
            mark(ctx, path, sha)
            (Path(ctx.row_dir)/(label+"-course.json")).write_bytes(raw)
            return {"path":path,"sha256":sha,"layout":doc}
        time.sleep(.08)
    raise RuntimeError(f"Native Save did not publish {path}")


def save_native(ctx, name, *, expected=None):
    target = prepare_save(ctx, expected=expected)
    routes.play(ctx, "tr-save")
    return collected(ctx, target, name)


def accept_used(ctx, path, previous):
    if path not in ledger(ctx):
        raise RuntimeError(f"Load requires a run-owned course: {path}")
    until = time.monotonic()+8
    while time.monotonic() < until:
        raw = file_bytes(ctx, path)
        new = console_fixtures.read_layout(raw)
        current = console_fixtures.layout_recency(new)
        before = console_fixtures.layout_recency(previous)
        if current["used"] > before["used"]:
            if before["content_sha256"] != current["content_sha256"]:
                raise RuntimeError("Native Load changed course content")
            require_absent(ctx, companions(path), after_dispatch=True)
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
