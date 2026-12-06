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
            if all(same_f32(body["x"], record["x"]) and same_f32(body["y"], record["y"])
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


def observe_play(ctx, role, boot, samples):
    """Fence both seats before issuing Play once and collect through the native stop."""
    import time
    import routes

    io = routes.BridgePickerIO(ctx)
    try:
        def indicator():
            reply = io.read("tr.menu", 5)
            if reply.block["boot"] != boot or reply.values.get("scene") != "training":
                raise ValueError("Training session changed during the playback observation")
            return reply.values["playback.indicator"]

        if indicator() != "":
            raise ValueError("Another playback was already active before Play")
        def press():
            ctx.play("play-" + role, among=("play-player", "play-cpu"))

        sample = routes.fenced_positions(ctx, entries=(0, 1), cap=8, after_arm=press)
        deadline = time.monotonic() + 12
        seen = False
        while True:
            sample["playback"] = indicator()
            samples.append(sample)
            if sample["playback"] not in ("", role):
                raise ValueError(f"Play activated the wrong role: {sample['playback']}")
            if seen and sample["playback"] == "":
                return
            seen |= sample["playback"] == role
            if time.monotonic() >= deadline:
                raise RuntimeError(f"Missing {role} playback transition to idle")
            ctx.check_stop()
            sample = routes.fenced_positions(ctx, entries=(0, 1), cap=min(8, deadline-time.monotonic()))
    finally:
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
