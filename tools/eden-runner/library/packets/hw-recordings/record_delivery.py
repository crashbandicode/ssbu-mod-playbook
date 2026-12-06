"""Compare recorded frames with the words delivered to consecutive game controller polls."""
from bisect import bisect_right
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))


def compare_consumers(ticks, delivered, expected):
    """Return one (opening poll, write, next poll) sequence triple per file frame.

    The caller supplies the file-sourced writes for one role and one play. A trace
    sequence orders instructions even when multiple polls share a display frame.
    Both endpoints must fall in complete, observed consumer intervals.
    """
    if not expected or len(expected) != len(delivered):
        raise ValueError(f"Expected {len(expected)} file frames, observed {len(delivered)} deliveries")
    writes = [seq for seq, value in delivered]
    if any(left >= right for data in (ticks, writes) for left, right in zip(data, data[1:])):
        raise ValueError("Trace sequence for consumer polls or writes is unordered")
    spans = []
    for frame, ((seq, value), wanted) in enumerate(zip(delivered, expected, strict=True)):
        end = bisect_right(ticks, seq)
        if not 0 < end < len(ticks) or ticks[end - 1] == seq:
            raise ValueError(f"File frame {frame} has no complete consumer boundary around write {seq}")
        start_tick, next_tick = ticks[end - 1:end + 1]
        if spans and spans[-1][2] != start_tick:
            raise ValueError(f"File frame {frame} was delivered outside the next consumer interval")
        if value != wanted:
            raise ValueError(f"File frame {frame} at write {seq}: expected {wanted!r}, observed {value!r}")
        spans.append((start_tick, seq, next_tick))
    return spans


def check_outcome(role, start, samples):
    """Qualify the linked start, the role's native effect, and the return to idle."""
    from record_playback import same_f32

    if role not in ("player", "cpu"):
        raise ValueError(f"Unexpected recording role {role!r}")
    warp = effect = ended = None
    previous = -1
    active = False
    for sample in samples:
        if "positions" not in sample:
            if sample["playback"] != "" or sample["frame"] <= previous or not active:
                raise ValueError("Missing ordered playback-to-idle provider read")
            ended = previous = sample["frame"]
            continue
        p1, cpu = (sample["positions"][i] for i in (0, 1))
        frame = int(p1["frame"])
        if frame != int(cpu["frame"]) or frame <= previous:
            raise ValueError("Positions did not advance as a fenced pair")
        previous = frame
        bodies = ((p1, start["player"]), (cpu, start["cpu"]))
        if any(int(body["kind"]) != record["fighter_kind"] for body, record in bodies):
            raise ValueError("Actor pair changed during native playback")
        indicator = sample["playback"]
        if indicator == "":
            if active and ended is None:
                ended = frame
            continue
        if indicator != role or ended is not None:
            raise ValueError(f"Unexpected playback owner {indicator!r} at frame {frame}")
        active = True
        if warp is None:
            if sample["linked_load"] and all(same_f32(body["x"], record["x"]) and same_f32(body["y"], record["y"])
                   and same_f32(body["dmg"], record["percent"]) for body, record in bodies):
                warp = frame
            continue
        if effect is None:
            if role == "player":
                observed = int(p1["status"]) == 39 and float(cpu["dmg"]) > start["cpu"]["percent"]
            else:
                observed = (int(p1["status"]) == 0 and int(cpu["status"]) == 471
                            and same_f32(p1["x"], start["player"]["x"])
                            and same_f32(p1["dmg"], start["player"]["percent"]))
            if observed:
                effect = frame
    if None in (warp, effect, ended):
        raise ValueError(f"{role} playback lacks an ordered linked start, native effect, or stop: "
                         f"warp={warp}, effect={effect}, ended={ended}")
    return {"warp": warp, "effect": effect, "ended": ended}


def owned_take(ctx, role):
    """Read the selected same-session macro and its linked Save through the bridge."""
    import hashlib
    import json
    import recording_batch as batch
    from hw_recordings import file_bytes, index

    journal = batch.load(ctx)
    key = journal["roles"][role]
    if index(ctx)["active"][role] != key:
        raise ValueError(f"{role} no longer has its pad-authored take selected")
    owners = batch.shared_owners(ctx)
    pins = {}

    def read_owned(path):
        raw = file_bytes(ctx, path)
        digest = hashlib.sha256(raw).hexdigest()
        receipt = journal["files"][path]
        if (receipt.get("state") != "created" or receipt["preclose_sha"] != digest
                or owners.get(path) != digest):
            raise ValueError(f"{role} playback fixture ownership changed: {path}")
        pins[path] = digest
        return json.loads(raw)

    recording = read_owned(f"macros/{key}.json")
    start = read_owned("saves/" + recording["start_save"] + ".json")
    if not recording["frames"] or recording["start"]["fighter_kind"] != start[role]["fighter_kind"]:
        raise ValueError(f"{role} take has the wrong recorded fighter or an empty body")
    return key, recording, start, pins


FED = "[State] tr.menu fed "
BODIES = ("[Bridge] fighter ", "[TrainingRooms] state pos ")
LOAD = "[TrainingRooms] save_state loaded "


def prior_runs(lines, boot, known=None):
    """The counters count library loads since boot; the initial bridge snapshot starts at zero."""
    from physical_bridge import fields

    from native_picker_io import REPLAY, RING_LOSS

    current = boot if known is not None else None
    for line in lines:
        if line.startswith("[Bridge] hello "):
            header = fields(line)
            known = (0, 0) if header.get("event_latest") == "0" else None
            current = header["boot"]
        elif REPLAY.search(line) or RING_LOSS.search(line):
            known = None
        elif current == boot and line.startswith(FED):
            values = fields(line)
            known = None if "lost" in values else (int(values["run.p1"]), int(values["run.cpu"]))
    if current != boot or known is None:
        raise ValueError("Missing same-boot library run baseline before Play")
    return known


def play_window(lines, boot, before, role, arm, ended):
    """Use the role's load counter at the time of a pose, then the actual idle provider frame."""
    from physical_bridge import fields
    from native_picker_io import REPLAY, RING_LOSS
    from state_gate import BOUNDARY

    seat = {"player": 0, "cpu": 1}[role]
    expected = tuple(count + (i == seat) for i, count in enumerate(before))
    started = False
    previous_fed = None
    loaded = first_delivery = last_delivery = None
    previous = arm
    pairs = {}
    if ended is None or ended <= arm:
        raise ValueError("Play has no fresh idle provider frame")
    for line in lines:
        if BOUNDARY.search(line) or REPLAY.search(line) or RING_LOSS.search(line):
            raise ValueError("Bridge continuity changed during Play")
        if line.startswith(("[Bridge] req providers ", "[Bridge] state begin ")):
            if fields(line).get("boot") != boot:
                raise ValueError("Bridge boot changed during Play")
        if not line.startswith((FED, LOAD, *BODIES)):
            continue
        values = fields(line)
        frame = int(values["frame"])
        if frame > ended:
            break
        if frame < previous:
            raise ValueError("Playback frame went backwards")
        previous = frame
        if line.startswith(FED):
            if ("lost" in values or values["preview"] != "0"
                    or (int(values["run.p1"]), int(values["run.cpu"])) != expected):
                raise ValueError("Playback run does not belong to the requested role")
            fed = (int(values["p1"]), int(values["cpu"]))
            delivered = fed[seat]
            if previous_fed and (fed[1-seat] != previous_fed[1-seat] or delivered < previous_fed[seat]):
                raise ValueError("Delivered counters changed outside the owned role or went backwards")
            previous_fed = fed
            if not started and delivered:
                raise ValueError("First frame of the role's new run was already delivered")
            started = True
            if delivered:
                if first_delivery is None:
                    first_delivery = frame
                last_delivery = frame
        elif line.startswith(LOAD):
            if not started or first_delivery is not None or loaded is not None:
                raise ValueError("Save Load outside the requested run's initial linked start")
            loaded = frame
        elif started:
            entry = int(values["entry"])
            if entry not in (0, 1):
                continue
            source = line.startswith(BODIES[0])
            if source and int(values["cpu"]) != entry:
                raise ValueError("Native fighter does not own the expected seat")
            bodies = pairs.setdefault((frame, source), {})
            if entry in bodies:
                raise ValueError("Duplicate seat in one native frame")
            bodies[entry] = values
    if loaded is None or first_delivery is None:
        raise ValueError("Missing accepted initial linked Save Load before delivery")
    samples = []
    for (frame, native), bodies in pairs.items():
        if len(bodies) != 2 or not (frame == loaded or first_delivery <= frame <= last_delivery):
            continue
        if samples and samples[-1]["frame"] == frame:
            # Two sources can report the same frame. Preserve one coherent pair and prefer native fighter events.
            if samples[-1]["source"] == "fighter":
                continue
            samples.pop()
        samples.append({"frame": frame, "positions": bodies, "playback": role, "linked_load": frame == loaded,
                        "source": "fighter" if native else "pos"})
    samples.append({"frame": ended, "playback": ""})
    return samples


def observe_play(ctx, role, boot, samples):
    """Keep one cursor across the owned Play; position requests also sample quiet fighters."""
    import time
    import routes

    io = routes.BridgePickerIO(ctx)
    cursor = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), from_start=True, hold=False)
    try:
        def indicator():
            reply = io.read("tr.menu", 5)
            if reply.block["boot"] != boot or reply.values.get("scene") != "training":
                raise ValueError("Training session changed during the playback observation")
            return reply.values["playback.indicator"], reply.block["frame"]

        if indicator()[0] != "":
            raise ValueError("Another playback was already active before Play")
        baseline = prior_runs(cursor.read(), boot)

        def press():
            nonlocal baseline
            baseline = prior_runs(cursor.read(), boot, baseline)
            ctx.play("play-" + role, among=("play-player", "play-cpu"))

        armed = routes.fenced_positions(ctx, entries=(0, 1), cap=8, after_arm=press)
        deadline = time.monotonic() + 12
        seen = False
        while True:
            active, frame = indicator()
            if active not in ("", role):
                raise ValueError(f"Play activated the wrong role: {active}")
            if seen and active == "":
                lines = cursor.read()
                if cursor.rotations:
                    raise ValueError("Bridge capture changed during Play")
                samples.extend(play_window(lines, boot, baseline, role, armed["frame"], frame))
                return
            seen |= active == role
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Missing {role} playback transition to idle")
            ctx.check_stop()
            routes.fenced_positions(ctx, entries=(0, 1), cap=min(8, deadline-time.monotonic()))
    finally:
        cursor.close()
        io.cursor.close()


def playback(ctx):
    """Play each owned take once and retain its native outcomes on either backend."""
    import routes
    from hw_recordings import index, save, take, training
    from record_playback import displaced, loop
    from record_delivery_trace import traced_play
    import recording_batch as batch

    training(ctx)
    observer = routes._control_observer(ctx)
    boot = observer.boot
    outcomes = {}
    for role in ("player", "cpu"):
        key, recording, start, pins = owned_take(ctx, role)
        prior = index(ctx)["loop"][role]
        result = {"boot": boot, "role": role, "id": key, "file_sha256": pins, "samples": []}
        try:
            loop(ctx, role, 1)
            result["displaced"] = displaced(ctx, start)
            with take(ctx, role + "-frame-delivery", 55) as cue:
                def run_pad():
                    if owned_take(ctx, role)[3] != pins:
                        raise ValueError("The selected recording changed before Play")
                    cue(role + "-before-play")
                    observe_play(ctx, role, boot, result["samples"])
                    cue(role + "-returned-idle")

                if routes.on_switch(ctx):
                    run_pad()
                    result["frame_evidence"] = "Per-frame delivery is verified on Eden only."
                else:
                    trace = result["release_trace"] = {}
                    traced_play(ctx, role, recording["frames"], run_pad, trace)
                result["outcome"] = check_outcome(role, start, result["samples"])
                outcomes[role] = {"id": key, "file_sha256": pins, **result["outcome"]}
                if "release_trace" in result:
                    outcomes[role]["matched_frames"] = len(result["release_trace"]["comparison"]["frames"])
        finally:
            save(ctx, role + "-delivery-evidence", result)
            try:
                loop(ctx, role, prior)
            finally:
                batch.index_receipt(ctx, "recording-frame-delivery")
    return save(ctx, "recording-frame-delivery", {"boot": boot, "roles": outcomes})
