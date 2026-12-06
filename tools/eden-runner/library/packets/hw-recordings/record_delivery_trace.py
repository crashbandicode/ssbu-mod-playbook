"""Read the two v0.5.3 controller consumers in an owned persistent Eden instruction trace."""
import struct

from record_delivery import compare_consumers


def number(value):
    return int(value, 0) if isinstance(value, str) else int(value)


def reg(event, name):
    return number(event["registers"][name])


def capture(event, length):
    item, = event["captures"]
    data = bytes.fromhex(item["hex"])
    if item.get("error") or len(data) != length:
        raise ValueError(f"Incomplete native controller read at trace sequence {event['sequence']}")
    return number(item["address"]), data


def word(frame):
    return int.from_bytes(struct.pack("<I4b", *(frame[k] for k in
        ("buttons", "lstick_x", "lstick_y", "rstick_x", "rstick_y"))), "little")


def cpu_lanes(frame):
    # The release uses signed-byte FDIV S by 120 and FCMP S against 0.2f.
    def axis(name):
        rounded, = struct.unpack("<f", struct.pack("<f", frame[name] / 120))
        return min(1., max(-1., rounded))
    x, y = axis("lstick_x"), axis("lstick_y")
    threshold, = struct.unpack("<f", struct.pack("<f", .2))
    return (struct.pack("<Iff", frame["buttons"], x, y),
            struct.pack("<ff", x if abs(x) >= threshold else 0., y if abs(y) >= threshold else 0.))


def grade(role, records, names, frames):
    """Tie each file pop to one engine consumer, its write, and the observed controller bytes."""
    player = role == "player"
    pre, pop, write, post = names
    events = {name: [] for name in names}
    previous = -1
    for name, event in records:
        seq = int(event["sequence"])
        if seq <= previous:
            raise ValueError("Native trace sequence reversed or repeated")
        previous = seq
        events[name].append(event)
    tokens = events[pop]
    if not tokens:
        raise ValueError(f"No {role} file frame reached a controller")
    processes = {e["process_id"] for e in tokens}
    if len(processes) != 1:
        raise ValueError("Recording frames span multiple guest processes")
    process, = processes
    events = {name: [e for e in items if e["process_id"] == process] for name, items in events.items()}
    controllers = {reg(e, "x19") for e in tokens}
    if len(controllers) != 1 or 0 in controllers:
        raise ValueError("File frames changed native controller during playback")
    ptr, = controllers
    ticks = {}
    for e in events[pre]:
        address = reg(e, "x2") if player else capture(e, 72)[0]
        if address == ptr and (not player or reg(e, "x1") == 0):
            ticks[int(e["sequence"])] = e
    packed = [word(frame) for frame in frames]
    actual = [(int(e["sequence"]), reg(e, "x26" if player else "x20")) for e in tokens]
    intervals = compare_consumers(list(ticks), actual, packed)
    serials = [reg(e, "x20" if player else "x21") for e in tokens]
    if any(b != (a + 1) % (1 << 64) for a, b in zip(serials, serials[1:])):
        raise ValueError("Native recording queue did not consume consecutive frame indices")

    # Bucket by the actual consumer, including the first and last selected polls.
    # Other native AI bodies can execute the same engine epilogue in this window.
    from bisect import bisect_right
    starts = list(ticks)
    observed = {opened: {write: [], post: []} for opened, _, _ in intervals}
    for name in (write, post):
        for e in events[name]:
            seq = int(e["sequence"])
            slot = bisect_right(starts, seq) - 1
            if slot < 0 or starts[slot] not in observed:
                continue
            address = reg(e, "x19") if name == write else capture(e, 8 if player else 72)[0]
            if address == ptr:
                observed[starts[slot]][name].append(e)
    evidence = []
    for i, (opened, selected, following) in enumerate(intervals):
        body = observed[opened]
        if len(body[write]) != 1 or len(body[post]) != 1:
            raise ValueError(f"Frame {i} lacks one write and one native controller readback")
        w, r = body[write][0], body[post][0]
        if not selected < int(w["sequence"]) < int(r["sequence"]) < following:
            raise ValueError(f"Frame {i} did not reach the engine in file/store/read order")
        threads = {e["thread_id"] for e in (ticks[opened], tokens[i], w, r)}
        if len(threads) != 1:
            raise ValueError(f"Frame {i} spans multiple guest thread invocations")
        address, raw = capture(r, 8 if player else 72)
        if player:
            correct = (reg(w, "x20") == 1 and reg(w, "x26") == packed[i] and reg(r, "x19") == address
                       and raw == packed[i].to_bytes(8, "little"))
        else:
            correct = (reg(w, "x2") == 1 and reg(w, "x1") == packed[i]
                       and reg(ticks[opened], "x8") == reg(r, "x19")
                       and (raw[12:24], raw[64:72]) == cpu_lanes(frames[i]))
        if not correct:
            raise ValueError(f"{role} file frame {i} differs at the native controller")
        evidence.append({"frame_index": i, "ring_index": serials[i], "packed": f"{packed[i]:016x}",
                         "consumer": opened, "pop": selected, "write": int(w["sequence"]),
                         "readback": int(r["sequence"]), "next_consumer": following, "thread_id": tokens[i]["thread_id"]})
    return {"role": role, "controller": hex(ptr), "process_id": process, "frames": evidence}


def binding(ctx, pins):
    """Bind row offsets to the loaded game and plugin and the ELF this lifecycle staged."""
    import hashlib
    import json
    from pathlib import Path
    from console_fixtures import session_root

    if ctx.runner.plan["target"]["plugin"]["nro_sha256"] != pins["nro"]["sha256"]:
        raise ValueError("Delivery points belong to a different TrainingRooms release")
    config = json.loads((session_root(ctx.runner) / "config.json").read_bytes())
    key = ctx.on
    instance, = [inst for inst in config["instances"] if inst["key"] == key]
    plugin, = [p for p in instance["plugins"] if p["name"] == "libtraining_rooms.nro"]
    symbols, = [s for s in instance["trace"]["symbols"] if s["module"] == "libtraining_rooms.nro"]
    for path, expected in ((plugin["path"], pins["nro"]["sha256"]), (symbols["elf"], pins["elf"]["sha256"])):
        with Path(path).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Staged file differs from paired release: {path}")
    modules = ctx.call("modules.list")["modules"]
    result = {}
    for key in ("main", "nro"):
        matches = [m for m in modules if m.get("build_id", "").lower() == pins[key]["build_id"]]
        if len(matches) != 1 or (key == "main" and matches[0]["name"] != "main"):
            raise ValueError(f"Loaded {key} build ID differs from delivery recipe")
        result[key] = matches[0]
    return result


def read_window(ctx, path, offset, ids, counts, target):
    """Preserve complete JSONL lines and wait for all disarmed point records to drain."""
    import json
    import time
    records = []
    seen = dict.fromkeys(ids, 0)
    deadline = time.monotonic() + 8
    with path.open("rb") as source, target.open("xb") as out:
        source.seek(offset)
        while seen != counts:
            here = source.tell()
            raw = source.readline()
            if not raw.endswith(b"\n"):
                if time.monotonic() >= deadline:
                    raise ValueError(f"Released trace did not flush its counters: {seen} / {counts}")
                source.seek(here)
                ctx.check_stop()
                time.sleep(.025)
                continue
            event = json.loads(raw)
            if event.get("event") == "loss":
                out.write(raw)
                raise ValueError("Persistent trace reported lost records")
            ident = str(event.get("point_id"))
            if ident in ids:
                out.write(raw)
                if event["event"] != "entry":
                    raise ValueError("Unexpected return at a delivery instruction")
                seen[ident] += 1
                if seen[ident] > counts[ident]:
                    raise ValueError("Trace contains more records than its final counters")
                records.append((ids[ident], event))
    return records


def traced_play(ctx, role, frames, play, data):
    """Arm only the current role around its physical pad chord in the owned release process."""
    import json
    from pathlib import Path
    from contextlib import ExitStack
    import routes

    pins = json.loads(Path(__file__).with_name("delivery-v053.json").read_bytes())
    data["modules"] = mods = binding(ctx, pins)
    path = routes.instance_path(ctx, "trace_jsonl")
    before = ctx.call("trace.counters")
    if Path(before["output"]).resolve() != path.resolve() or before["output_error"] or before["boot_error"]:
        raise ValueError("Persistent trace does not belong to this running instance")
    # Start at a complete-line boundary before registering these fresh point IDs.
    with path.open("rb") as f:
        f.seek(0, 2)
        offset = f.tell()
        if offset:
            f.seek(-1, 2)
            while offset and f.read(1) != b"\n":
                offset -= 1
                f.seek(max(0, offset - 1))
    ids = {}
    names = pins["role_order"][role]
    data.update(offset=offset, points=ids, file_lost_before=before["file_lost"])
    play_error = None
    with ExitStack() as armed:
        for name in names:
            spec = pins["points"][name]
            ident = str(ctx.call("trace.arm", spec)["id"])
            ids[ident] = name
            armed.callback(ctx.call, "trace.disarm", {"id": ident})
        status = ctx.call("trace.list")
        for ident, name in ids.items():
            point, = [p for p in status["points"] if str(p["id"]) == ident]
            target = pins["points"][name]["target"]
            mod, delta = target.split("+")
            base = number(mods["main" if mod == "main" else "nro"]["base"])
            if (point["target"] != target or point["state"] != "armed" or point["mode"] != "records"
                    or number(point["address"]) != base + int(delta, 16)):
                raise ValueError(f"Trace point {name} did not resolve on the admitted build: {point}")
        try:
            play()
        except Exception as exc:
            play_error = exc
            data["play_error"] = repr(exc)
    counters = ctx.call("trace.counters")
    points = [p for p in counters["points"] if str(p["id"]) in ids]
    data.update(file_lost_after=counters["file_lost"], counters=points)
    if (len(points) != len(names) or number(counters["file_lost"]) != number(before["file_lost"])
            or counters["output_error"] or any(number(p["dropped"]) or number(p["return_overflow"]) for p in points)):
        raise ValueError("Release trace lost controller records")
    counts = {str(p["id"]): number(p["recorded"]) for p in points}
    raw = Path(ctx.row_dir) / (role + "-delivery.trace.jsonl")
    events = read_window(ctx, path, offset, ids, counts, raw)
    data["trace_file"] = raw.name
    if play_error is not None:
        raise play_error
    data["comparison"] = grade(role, events, names, frames)
