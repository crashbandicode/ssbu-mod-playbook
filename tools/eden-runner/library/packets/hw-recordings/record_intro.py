"""Fresh-profile Training tutorial and its ordinary same-boot CSS re-entry."""
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import save, take

INTRO = (
    ("TrainingRooms", "Welcome!"),
    ("Open Menu", "B + D-pad Up or Minus"),
    ("Save State", "ZL + D-pad Down"),
    ("Load State", "ZL + D-pad Up"),
    ("Input Record", "ZR + D-pad Down"),
    ("Input Playback", "ZR + D-pad Up"),
)


def require_absent(inventory):
    for path in ("settings.json", "settings.json.bak", "settings.json.tmp"):
        if path in inventory:
            raise RuntimeError(f"First Training needs a genuinely fresh pre-title checkout; found {path}")


def marker(raw):
    if json.loads(raw).get("intro_seen") is not True:
        raise RuntimeError("Native settings did not persist intro_seen=true")
    return hashlib.sha256(raw).hexdigest()


def accept(seen, pair):
    if pair[0] not in {header for header, _ in INTRO} or seen and pair == seen[-1]:
        return False
    if len(seen) >= len(INTRO) or pair != INTRO[len(seen)]:
        raise RuntimeError(f"Unexpected first-visit notice {pair!r} after {seen!r}")
    seen.append(pair)
    return True


def check_quiet(pair):
    if pair in INTRO:
        raise RuntimeError(f"First-visit tutorial recurred on the same boot: {pair!r}")


def visit(ctx, cue, boot, *, first):
    """Start recording observations at the actual CSS Start, before the ordinary scene wait."""
    label = "first" if first else "return"
    seen, samples = [], []
    entered = None

    def observe(io):
        nonlocal entered
        reply = io.read("tr.menu", 5)
        if reply.block["boot"] != boot:
            raise RuntimeError("Boot changed during the first-visit procedure")
        state = reply.values
        pair = (state["notice.header"], state["notice.body"])
        now = time.monotonic()
        samples.append({"boot": boot, "frame": reply.block["frame"], "rev": reply.block["rev"],
                        "utc_ns": time.time_ns(), "scene": state["scene"], "notice": pair})
        if state["scene"] == "training":
            if entered is None:
                entered = now
                cue(label + "-training")
            if first and accept(seen, pair):
                cue("notice-" + str(len(seen)))
            if not first:
                check_quiet(pair)
        elif entered is not None:
            raise RuntimeError("Training ended during the observation")
        return pair

    def admission(io, native_boot, deadline):
        if native_boot != boot:
            raise RuntimeError("The native CSS belongs to another boot")
        while time.monotonic() < deadline:
            observe(io)
            if (seen if first else entered is not None):
                return
        raise RuntimeError(f"No live {label} Training notice window after CSS Start")

    try:
        cue(label + "-css-start")
        entry = routes.enter_training(ctx, stage_ids={0}, fighters={"p1": "Pikachu", "cpu": None},
                                      observe_entry=admission)
        io = routes.BridgePickerIO(ctx)
        try:
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                pair = observe(io)
                if first and len(seen) == len(INTRO) and pair != INTRO[-1]:
                    break
                if not first and time.monotonic() - entered >= 30:
                    break
            else:
                raise RuntimeError("Training tutorial observation did not finish in the native window")
        finally:
            io.cursor.close()
        live = [s["frame"] for s in samples if s["scene"] == "training"]
        if live[-1] <= live[0] or any(b < a for a, b in zip(live, live[1:])):
            raise RuntimeError("Native Training frames did not advance through this visit")
        if not first and live[-1] - live[0] < 660:
            raise RuntimeError("Re-entry observation did not span the six tutorial notice durations")
        cue(label + "-complete")
        return {"entry": entry, "observed": seen, "first_frame": live[0], "last_frame": live[-1],
                "max_sample_gap_frames": max(b - a for a, b in zip(live, live[1:]))}
    finally:
        save(ctx, label + "-training-notices", samples)


def welcome(ctx):
    require_absent(batch.originals(ctx))
    routes.parity_main(ctx)
    main = routes.record_parity_main(ctx)
    boot = main["boot"]
    routes.main_to_stage(ctx)
    routes.pick_stage(ctx, "Battlefield", topology=routes.library_topology("sss-training"), form="normal")
    css = routes.library_topology("css-training")
    routes.pick_fighters(ctx, "Pikachu", topology=css, take_back=True)
    with take(ctx, "first-training-welcome", 285) as cue:
        first = visit(ctx, cue, boot, first=True)
        seen_sha = marker(routes._fetch_settings(ctx))
        departed = routes.quit_training(ctx)
        if departed["boot"] != boot:
            raise RuntimeError("Quit Training changed the admitted boot")
        routes.pick_fighters(ctx, "Pikachu", topology=css, take_back=True)
        second = visit(ctx, cue, boot, first=False)
        return_sha = marker(routes._fetch_settings(ctx))
    capture = json.loads((Path(ctx.row_dir) / "first-training-welcome-take.json").read_bytes())
    return save(ctx, "first-training-proof", {"boot": boot, "first": first, "reentry": second,
                "settings_seen_sha256": seen_sha, "settings_return_sha256": return_sha,
                "capture": capture, "independent_cold_read": "not exercised"})


def recording_admission(ctx):
    if not any(row["id"] == "first-training-welcome" for row in ctx.runner.plan["rows"]):
        return routes.parity_training(ctx)
    proof_file = Path(ctx.runner.out) / "first-training-welcome" / "first-training-proof.json"
    proof = json.loads(proof_file.read_bytes())
    io = routes.BridgePickerIO(ctx)
    try:
        ui = io.read("ssbu.ui", 6)
        if ui.block["boot"] != proof["boot"] or ui.values["screen"] != "training":
            raise RuntimeError("Recording setup needs the same live Training as its optional first-visit proof")
    finally:
        io.cursor.close()
    return routes.reach_training(ctx, p1="Pikachu", cpu="Link", stage="Battlefield", cap=245)
