"""Prove what happens to a physically recorded take at a practice boundary."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
import release_load
from hw_recordings import REMINDER, file_bytes, save, take
from record_playback import same_f32
from record_take import output_ids, set_popup_role
from recording_library import empty_saves_heading, section

IDLE = {"recording.capture.role": "", "playback.indicator": ""}
RECORDING_MENU = {
    "scene": "training", "open": "1", "page": "recording", "depth": "0",
    "editor": "", "keyboard": "0", "recording.popup.open": "0", "ack.result": "handled", **IDLE,
}
# On an empty Save column the release exports the generic Recording page (22 menu
# entries). Neither the specialized Saves list ID nor its file count is available.
EMPTY_SAVES_PAGE = {
    **RECORDING_MENU, "group": "-1", "cursor": "0", "focus": "recording/-/0/row",
    "list": "page", "list.count": "22", "list.index": "0", "list.value": "",
    "rows.count": "0", "rows.complete": "0", "rows": "",
}


@dataclass
class MenuSample:
    values: dict
    clock: tuple
    frame: int | None = None


def observe(ctx, provider, expected, previous=None, cap=8, *, io=None):
    owned = io is None
    if owned:
        io = routes.BridgePickerIO(ctx)
    deadline = time.monotonic() + cap
    state = None
    try:
        with routes.native_picker_io.ProviderWait(io, provider, deadline, expected) as wait:
            while time.monotonic() < deadline:
                ctx.check_stop()
                reply = io.read(provider, deadline - time.monotonic())
                state = MenuSample(reply.values, (reply.block["boot"], reply.connection, reply.block["rev"]),
                                   reply.block.get("frame"))
                if previous:
                    if previous.clock[:2] != state.clock[:2] or state.clock[2] < previous.clock[2]:
                        raise RuntimeError(f"{provider} boot, connection or revision discontinuity")
                    if previous.clock == state.clock and previous.values != state.values:
                        raise RuntimeError(f"{provider} contents changed without a revision")
                if all(state.values.get(key) == value for key, value in expected.items()):
                    return state
                previous = state
            raise RuntimeError(wait.report())
    finally:
        if owned:
            io.cursor.close()


def index_state(ctx):
    raw = file_bytes(ctx, "recording-index.json", missing=True)
    return json.loads(raw) if raw is not None else {}


def snapshot_inventory(ctx, inventory):
    if callable(inventory):
        return dict(inventory(ctx))
    return batch.originals(ctx) if inventory is None else inventory


def live_recording_inventory(ctx):
    """Read the complete recording tree only from the run's claimed local Eden profile."""
    from console_fixtures import listing, retrieve
    from eden_checkout import ProfileFiles

    run = Path(ctx.runner.boot_directory or Path(ctx.runner.out).parent).resolve()
    profile = Path(ctx.instance["profile"])
    claim = json.loads((run / "state/lifecycle.json").read_bytes())
    if (profile.resolve() != profile or not profile.is_relative_to(run / "work")
            or not claim.get("claimed") or claim.get("released") or not claim.get("token")):
        raise RuntimeError("Empty Saves requires a claimed private Eden profile")
    disk = ProfileFiles(profile / "user/sdmc/ultimate/TrainingRooms")
    files = {}

    def collect(prefix, name, kind, size):
        path = f"{prefix}/{name}" if prefix else name
        if kind == "d":
            for child, (child_kind, child_size) in listing(disk, path).items():
                collect(path, child, child_kind, child_size)
        else:
            files[path] = retrieve(disk, path, size)

    for name, (kind, size) in listing(disk).items():
        if name in ("macros", "saves", "combos", "sequences", "recording-index.json", "save_states.json"):
            collect("", name, kind, size)
    return files


def same_inventory(first, last):
    if first != last:
        changed = sorted(path for path in first.keys() | last.keys() if first.get(path) != last.get(path))
        raise RuntimeError(f"Recording or save inventory changed: {changed}")


def publish_reset_landing(ctx, receipt):
    """Keep the native producer's original row file and pin it within the same output directory."""
    root, directory = Path(ctx.runner.out).resolve(), Path(ctx.row_dir).resolve()
    if directory.parent != root:
        raise RuntimeError("Reset producer is outside the current run output")
    save(ctx, "native-reset-landing", receipt)
    source = directory / "native-reset-landing.json"
    pin = root / "recording-reset-source.json"
    pending = pin.with_suffix(".new")
    pending.write_text(json.dumps({"row": directory.name, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}))
    pending.replace(pin)


def notice_reset_landing(ctx, boot):
    root = Path(ctx.runner.out).resolve()
    pin = root / "recording-reset-source.json"
    if not pin.is_file():
        # A completed, measured Reset from an earlier packet remains a genuine landing as well.
        prior = root / "recording-discard-reset" / "recording-discard-reset.json"
        if not prior.is_file() or prior.resolve() != prior:
            raise RuntimeError("First-use Record needs a witnessed reset landing on this boot")
        proof = json.loads(prior.read_bytes())
        event = proof.get("transition", {})
        if (proof.get("event") != "reset" or proof.get("active_clock", [None])[0] != boot
                or proof.get("idle_clock", [None])[0] != boot or event.get("chord") != "quick-reset"):
            raise RuntimeError("First-use Reset landing witness is incomplete or from another boot")
        return event["landing"]["positions"]
    record = json.loads(pin.read_bytes())
    source = root / record["row"] / "native-reset-landing.json"
    if source.resolve() != source or source.parent.parent != root:
        raise RuntimeError("Reset witness must refer to its original row in this run")
    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != record["sha256"]:
        raise RuntimeError("The original native Reset receipt changed")
    proof = json.loads(raw)
    if (proof.get("boot") != boot or proof.get("instance") != ctx.on or proof.get("chord") != "quick-reset"
            or proof.get("segment_sha256") != ctx.runner.plan["segments"]["quick-reset"]["sha256"]):
        raise RuntimeError("First-use reset witness is incomplete or belongs to another boot, instance or input")
    for seat in ("0", "1"):
        before, after = proof["before"][seat], proof["landing"][seat]
        if (int(after["frame"]) <= int(before["frame"]) or int(after["kind"]) != int(before["kind"])
                or int(after["situation"]) != 0):
            raise RuntimeError("The original Reset lacks two fresh grounded native fighters")
    return proof["landing"]


def starting_pair_owned(ctx, boot, bodies):
    """The public setup owns the pair it actually brought to Battlefield on this boot."""
    setup = Path(ctx.runner.out) / "session-training.json"
    if not setup.is_file():
        return False
    row = json.loads(setup.read_bytes())
    if row.get("id") != "session-training" or row.get("status") != "PASS":
        return False
    for step in row["results"]:
        if step.get("run") != "routes:parity_training" or step.get("on") != ctx.on:
            continue
        checked = step["value"]
        if checked["main"].get("boot") != boot or checked["route"].get("bridge_boot") != boot or checked["stage"] != 0:
            continue
        for seat in (0, 1):
            original, current = checked["fighters"][str(seat)], bodies[seat]
            if (int(original["kind"]) != int(current["kind"]) or int(current["frame"]) <= int(original["frame"])
                    or any(not same_f32(current[k], original[k]) for k in ("x", "y", "lr", "dmg"))):
                break
        else:
            return True
    return False


def preparatory_reset(ctx, ready, io):
    """The Reset trial's existing preparatory chord is also its independent native landing witness."""
    before = settled_pose(ctx)
    index = index_state(ctx)
    if not index.get("chord_notice_seen") and first_chord(ctx, ready, io, index) == "record-cpu":
        if not starting_pair_owned(ctx, ready.clock[0], before):
            confirm_notice_pose(ctx, notice_reset_landing(ctx, ready.clock[0]))
    native = {"screen": "training", "input.owner": "native", "pause.open": "no"}
    if observe(ctx, "ssbu.ui", native, io=io).clock[0] != ready.clock[0]:
        raise RuntimeError("Preliminary Reset is outside the original Training boot")
    ctx.play("quick-reset")
    landing = settled_pose(ctx)
    if (observe(ctx, "ssbu.ui", native, io=io).clock[0] != ready.clock[0] or any(
            int(landing[i]["frame"]) <= int(before[i]["frame"]) or int(landing[i]["kind"]) != int(before[i]["kind"])
            for i in (0, 1))):
        raise RuntimeError("Preliminary Reset did not return fresh native poses for the same two fighters")
    publish_reset_landing(ctx, {"boot": ready.clock[0], "instance": ctx.on, "chord": "quick-reset",
                                "segment_sha256": ctx.runner.plan["segments"]["quick-reset"]["sha256"],
                                "before": before, "landing": landing})
    return coordinates(landing)


def confirm_notice_pose(ctx, landing):
    actual = settled_pose(ctx)
    for seat in (0, 1):
        original, current = landing[str(seat)], actual[seat]
        if (int(original["situation"]) != 0 or int(current["kind"]) != int(original["kind"])
                or int(current["frame"]) <= int(original["frame"])
                or any(not same_f32(current[k], original[k]) for k in ("x", "y", "lr", "dmg"))):
            raise RuntimeError(f"Seat {seat} differs from the witnessed reset landing")
    return actual


def first_chord(ctx, ready, io, index):
    active = (index or {}).get("active") or {}
    chord = "play-player"
    if active.get("player") is not None:
        chord = "record-cpu"
        if active.get("cpu") is None:
            practice = observe(ctx, "tr.practice", {}, io=io)
            if practice.clock[0] != ready.clock[0] or not practice.values.get("game"):
                raise RuntimeError("First-use setup lacks the current boot's practice game")
            if practice.values["game"] != "parry":
                chord = "play-cpu"
    return chord


def prepare_notice(ctx, ready, io, census):
    """Witness the native first-use change before taking any discard baseline."""
    name = batch.INDEX
    raw = file_bytes(ctx, name, missing=True)
    index = batch.parse_index(raw) if raw is not None else None
    if index is not None and index.get("chord_notice_seen") is True:
        return ready

    def inventory():
        return census(ctx) if census is not None else notice_census(ctx, ready)

    prior = inventory()
    before_sha = hashlib.sha256(raw).hexdigest() if raw is not None else None
    if prior.get(name) != before_sha:
        raise RuntimeError("First-use inventory differs from the live recording index")

    originals = batch.originals(ctx)
    fresh = name not in originals
    idle = {"scene": "training", "open": "0", "recording.popup.open": "0", **IDLE}

    def verify_index(origin):
        if not fresh:
            return origin
        previous = batch.load(ctx)["files"].get(name, {})
        current, _, _, _, refusals = batch.admitted_index(ctx, originals, previous, read=file_bytes)
        if not refusals and current != raw:
            batch.protect_pre_dispatch(ctx, name, current)
            refusals.append("Recording index changed before the first-use chord")
        for path in sorted(batch.RECORDING_INDEX_COMPANIONS):
            contents = file_bytes(ctx, path, missing=True)
            if contents is not None:
                batch.protect_pre_dispatch(ctx, path, contents)
                refusals.append("Recording index transaction path occupied before first use: " + path)
        if refusals:
            raise RuntimeError("\n".join(refusals))
        return observe(ctx, "tr.menu", idle, origin, io=io)

    chord = first_chord(ctx, ready, io, index)
    with take(ctx, "discard-notice-setup", 75) as cue:
        cue("before-first-use")
        ready = verify_index(ready)
        if chord == "record-cpu":
            # The Record binding records the popup's current role. No role switch or stop-and-save.
            landing = notice_reset_landing(ctx, ready.clock[0])
            initial = confirm_notice_pose(ctx, landing)
            try:
                ctx.play("record-popup")
                opened = observe(ctx, "tr.menu", {"scene": "training", "recording.popup.open": "1", **IDLE},
                                 ready, io=io)
                role = opened.values["recording.popup.role"]
                if role not in ("player", "cpu"):
                    raise RuntimeError("The open Recording popup lacks its selected role")
            finally:
                current = observe(ctx, "tr.menu", {}, ready, io=io)
                if current.values.get("scene") == "training" and current.values.get("recording.popup.open") == "1":
                    ctx.press("b", 100)
            ready = observe(ctx, "tr.menu", idle, opened, io=io)
            confirm_notice_pose(ctx, landing)
            ready = verify_index(ready)
            capturing = {**idle, "recording.capture.role": role}
            try:
                ctx.play("record-cpu")
                shown = observe(ctx, "tr.menu", {**capturing, "notice.header": "Recording",
                                "notice.body": REMINDER}, ready, io=io)
                cue("native-reminder")
                observe(ctx, "tr.menu", {**capturing, "notice.body": ""}, shown, cap=30, io=io)
            except Exception as primary:
                # Delivery can succeed even if the pad receipt is lost.
                try:
                    current = observe(ctx, "tr.menu", {}, ready, io=io)
                    if all(current.values.get(key) == value for key, value in capturing.items()):
                        ctx.play("quick-reset")
                        observe(ctx, "tr.menu", idle, current, io=io)
                        confirm_notice_pose(ctx, landing)
                except Exception as cleanup:
                    primary.add_note(f"First-use take cleanup could not be verified: {cleanup}")
                raise
            ctx.play("quick-reset")
        else:
            ctx.play(chord, among=("play-player", "play-cpu"))
            shown = observe(ctx, "tr.menu", {**idle, "notice.header": "Recording", "notice.body": REMINDER},
                            ready, io=io)
            cue("native-reminder")
        quiet = observe(ctx, "tr.menu", {**idle, "notice.body": ""}, shown, cap=30, io=io)
        if chord == "record-cpu":
            final = confirm_notice_pose(ctx, landing)
            save(ctx, "first-use-reset-poses", {"boot": ready.clock[0], "landing": landing,
                                              "before": initial, "after": final})
        cue("idle")
    after = file_bytes(ctx, name)
    after_sha = hashlib.sha256(after).hexdigest()
    latest = inventory()
    save(ctx, "discard-first-use", {"before_sha256": before_sha, "after_sha256": after_sha,
         "chord": chord, "notice": vars(shown), "expired": vars(quiet), "inventory_before": prior, "inventory_after": latest})
    if index is None:
        # RecordingIndex::fresh(), serialized by the native first chord in an empty profile.
        kinds = ("macro", "save", "sequence", "combo")
        index = {"schema_version": 1, "migrated": False, "last_used": {k: {} for k in kinds},
                 "hot": {k: [] for k in kinds}, "loop": {"player": 1, "cpu": 1},
                 "active": {"player": None, "cpu": None}}
    if json.dumps(batch.parse_index(after), sort_keys=True, allow_nan=False) != json.dumps(
            {**index, "chord_notice_seen": True}, sort_keys=True, allow_nan=False):
        raise RuntimeError("First-use setup changed another native recording-index field")
    same_inventory({**prior, name: after_sha}, latest)
    if fresh:
        batch.index_receipt(ctx, "discard-first-use", expected=after, confirm_owner=lambda: observe(
            ctx, "tr.menu", {**idle, "notice.body": ""}, quiet, io=io))
    return quiet


def verify_bindings(ctx):
    role_bindings = json.loads((Path(ctx.runner.base) / "recording-bindings.json").read_bytes())["menu"]
    settings = json.loads(routes._fetch_settings(ctx))["menu"]
    if any(settings.get(key) != role_bindings[key] for key in ("input_record", "recording_popup", "play_player", "input_playback")):
        raise RuntimeError("The active recording chord bindings differ from the packet")


def notice_census(ctx, ready, *, take_files=None):
    """Hash the physical session's declared library and the planned native take outputs."""
    from console_observe import Observations

    originals = batch.originals(ctx)
    paths = set(originals) | set(batch.shared_owners(ctx))
    if take_files is None:
        macro, start = output_ids(ctx, originals)
        take_files = (f"macros/{macro}.json", f"macros/{macro}.pos", f"saves/{start}.json")
    paths.update((*take_files, "save_states.json", "recording-index.json"))
    bridge = routes.instance_path(ctx, "bridge_log")
    observed = Observations(bridge.parent, ready.clock[0])
    observed.log = bridge
    result = {}
    for path in sorted(paths):
        if path in ("recording-index.json", "save_states.json") or path.startswith(("macros/", "saves/", "combos/", "sequences/")):
            digest = observed.file_digest(path, allow_absent=True)
            if digest is not None:
                result[path] = digest
    return result


def prepare_before_save(ctx):
    """Do first-use setup before a standalone Load fixture takes its two grounded poses."""
    verify_bindings(ctx)
    io = routes.BridgePickerIO(ctx)
    try:
        ready = observe(ctx, "tr.menu", {"scene": "training", "open": "0", "recording.popup.open": "0", **IDLE}, io=io)
        census = live_recording_inventory if not routes.on_switch(ctx) and ctx.instance.get("profile") else None
        return prepare_notice(ctx, ready, io, census)
    finally:
        io.cursor.close()


def take_paths(ctx, index, inventory=None):
    original = snapshot_inventory(ctx, inventory)
    if not isinstance(original, dict) or any(not isinstance(name, str) or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                                             for name, digest in original.items()):
        raise ValueError("Inventory must map admitted relative paths to complete SHA-256 digests")
    macro, start = output_ids(ctx, original)
    paths = {path for path in (original.keys() | batch.shared_owners(ctx).keys())
             if re.fullmatch(r"(?:macros|saves)/[a-z0-9_-]+\.(?:json|pos)", path)}
    paths.update((f"macros/{macro}.json", f"macros/{macro}.pos", f"saves/{start}.json"))
    for key in (index.get("active") or {}).values():
        if key:
            paths.update((f"macros/{key}.json", f"macros/{key}.pos"))
    if index.get("bound_save"):
        paths.add(f"saves/{index['bound_save']}.json")
    return sorted(paths)


def empty_saves_count(ctx, label, index, census):
    """Witness the native empty column without inventing a specialized list."""
    section(ctx, 8, 1)
    io = routes.BridgePickerIO(ctx)
    try:
        macros = observe(ctx, "tr.menu", {**RECORDING_MENU, "list": "recording/page/8/1"}, io=io)
        role = macros.values["recording.page.role"]
        if role not in ("player", "cpu"):
            raise RuntimeError(f"Unknown native Recording page role: {role}")
        expected = {**EMPTY_SAVES_PAGE, "recording.page.role": role,
                    "ack": str(int(macros.values["ack"]) + 1)}
        ctx.press("left", 88)
        saves = observe(ctx, "tr.menu", expected, macros, io=io)
        if saves.clock[2] <= macros.clock[2]:
            raise RuntimeError("Empty Saves needs a newer native Recording page")
        shot = Path(ctx.shot(label))
        still = ctx.runner._still_record(shot)
        digest = hashlib.sha256(shot.read_bytes()).hexdigest()
        if (not still or still["status"] not in ("fresh", "same") or still["boot"] != saves.clock[0]
                or still["sha256"] != digest or saves.frame is None or still["frame"] < saves.frame):
            raise RuntimeError("Empty Saves needs a fresh still from the observed boot and page")
        picture = empty_saves_heading(shot)
        retained = observe(ctx, "tr.menu", expected, saves, io=io)
        if retained.clock != saves.clock:
            raise RuntimeError("Native Recording page changed during the Empty Saves still")
        save(ctx, label, {"macros": vars(macros), "saves": vars(saves), "after_still": vars(retained),
                          "still": {**still, **picture}, "index": index, "inventory": census})
        routes.tr_close(ctx)
        return int(macros.values["list.count"])
    finally:
        io.cursor.close()


def library_snapshot(ctx, paths, *, inventory, label=None):
    raw_index = file_bytes(ctx, "recording-index.json", missing=True)
    index = json.loads(raw_index) if raw_index is not None else {}
    index_sha = hashlib.sha256(raw_index).hexdigest() if raw_index is not None else None
    files = {}
    for path in paths:
        raw = file_bytes(ctx, path, missing=True)
        files[path] = hashlib.sha256(raw).hexdigest() if raw is not None else None
    census = dict(inventory(ctx))
    if (index_sha is None or census.get("recording-index.json") != index_sha
            or any(census.get(path) != digest for path, digest in files.items())
            or any(not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                   for digest in census.values())):
        raise RuntimeError("Recording census requires the same full file inventory and native index readback")
    empty = not index.get("bound_save") and not any(path.startswith("saves/") for path in census)
    if empty:
        counts = [0, empty_saves_count(ctx, label, index, census)]
    else:
        saves = section(ctx, 8, 0)
        try:
            macros = section(ctx, 8, 1)
        finally:
            routes.tr_close(ctx)
        counts = [int(saves["list.count"]), int(macros["list.count"])]
    result = {"index_sha256": index_sha,
              "active": {role: (index.get("active") or {}).get(role) for role in ("player", "cpu")},
              "bound_save": index.get("bound_save"), "files": files, "counts": counts, "inventory": census}
    if empty:
        result["empty_inventory"] = census
    return result


def prove_discard(active, after, role, before, final):
    if active.values.get("recording.capture.role") != role:
        raise RuntimeError("The recorded role was not active before the boundary")
    if active.clock[:2] != after.clock[:2] or active.clock[2] >= after.clock[2]:
        raise RuntimeError("Discard needs a later tr.menu sample in the same boot")
    if any(after.values.get(key) != value for key, value in IDLE.items()):
        raise RuntimeError(f"Capture or playback survived: {after.values}")
    same_inventory(before["inventory"], final["inventory"])
    if before != final:
        changed = sorted(key for key in before.keys() | final.keys() if before.get(key) != final.get(key))
        raise RuntimeError(f"Take retirement changed library data: {changed}")


def coordinates(bodies):
    return [(float(bodies[seat]["x"]), float(bodies[seat]["y"])) for seat in (0, 1)]


def battle_state(ctx, cap=6):
    """Read this request's full fighter response and native scene on Eden or the physical bridge."""
    root = routes.instance_path(ctx, "bridge_log").parent
    return routes._switch_hw().bridge_state(root, ("scene", "fighters"), cap, complete_fighters=True)


def wait_battle(ctx, predicate, cap, every=.08):
    deadline = time.monotonic() + cap
    while time.monotonic() < deadline:
        ctx.check_stop()
        state = battle_state(ctx, min(6, deadline - time.monotonic()))
        if predicate(state):
            return state
        time.sleep(min(every, max(0, deadline - time.monotonic())))
    raise RuntimeError("Timed out waiting for the native scene and complete fighters response")


def pair(ctx):
    state = battle_state(ctx)
    bodies = state["fighters"]
    if state["scene"]["class"] != "training" or set(bodies) != {0, 1}:
        raise RuntimeError("Expected two native fighters in Training")
    return {"frame": min(body["frame"] for body in bodies.values()), "positions": bodies}


def fresh_pair(sample, previous):
    return (sample["frame"] > previous["frame"] and all(
        int(sample["positions"][i]["frame"]) > int(previous["positions"][i]["frame"]) for i in (0, 1)))


def settled_pose(ctx):
    deadline = time.monotonic() + 8
    previous = None
    while time.monotonic() < deadline:
        bodies = pair(ctx)["positions"]
        ctx.check_stop()
        current = {i:{**body, "status":int(body["status"]), "situation":int(body["situation"])}
                   for i,body in bodies.items()}
        if routes.settled(previous, current) and all(int(current[i]["frame"]) > int(previous[i]["frame"])
                                                     for i in (0, 1)):
            return current
        previous = current
    raise RuntimeError("No two consecutive grounded, stationary samples for both seats")


def pose_matches(actual, expected):
    return all(same_f32(a, b) for pair_a, pair_b in zip(actual, expected, strict=True)
               for a, b in zip(pair_a, pair_b, strict=True))


def await_pose(ctx, expected, previous):
    end = time.monotonic() + 8
    while time.monotonic() < end:
        ctx.check_stop()
        actual = pair(ctx)
        if fresh_pair(actual, previous) and pose_matches(coordinates(actual["positions"]), expected):
            return actual
    raise RuntimeError(f"Both grounded fighters did not reach {expected}; last observed {actual}")


def bound_pair(ctx, boot, key, inventory, proof):
    if not key or not proof:
        raise RuntimeError("Accepted Load needs the current boot's grounded, native two-role save receipt")
    path = f"saves/{key}.json"
    raw = file_bytes(ctx, path)
    digest = hashlib.sha256(raw).hexdigest()
    data = json.loads(raw)
    bound = proof["bound"]
    if (proof["boot"] != boot or bound["id"] != key or bound["path"] != path or
            inventory.get(path) != digest or bound["sha256"] != digest):
        raise RuntimeError("The bound save differs from this boot's native Save receipt")
    actors = {name:data[name] for name in ("player", "cpu")}
    if any(actor != bound[name] or actor["situation_kind"] != 0 for name, actor in actors.items()):
        raise RuntimeError("The native Save receipt lacks its two original grounded actors")
    return actors


def accepted_placement(ctx, saved, *, boot, trace_witness=None, load_counter=None, before_chord=None):
    """Observe a manually dispatched Load from two displaced bodies to the saved native poses."""
    screen = {"screen": "training", "input.owner": "native"}
    if observe(ctx, "ssbu.ui", screen).clock[0] != boot:
        raise RuntimeError("Load input belongs to another boot")
    before = pair(ctx)
    actors = [saved[name] for name in ("player", "cpu")]
    for seat, actor in enumerate(actors):
        body = before["positions"][seat]
        if int(body["kind"]) != actor["fighter_kind"] or all(
                same_f32(body[key], actor[key]) for key in ("x", "y")):
            raise RuntimeError(f"Seat {seat} must be its displaced saved fighter before manual Load: {body}")

    count = release_load.sample(load_counter(ctx)) if load_counter is not None else None
    anchor = before_chord(ctx, boot, before) if before_chord is not None else None
    chord = routes.play(ctx, "tr-load")
    samples = [before]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        ctx.check_stop()
        sample = pair(ctx)
        samples.append(sample)
        if fresh_pair(sample, before) and all(
               int(sample["positions"][i]["kind"]) == actor["fighter_kind"]
               and int(sample["positions"][i]["situation"]) == 0
               and all(same_f32(sample["positions"][i][key], actor[key]) for key in ("x", "y", "lr"))
               for i, actor in enumerate(actors)):
            if observe(ctx, "ssbu.ui", screen).clock[0] != boot:
                raise RuntimeError("Load landing belongs to another boot")
            result = {"chord": "tr-load", "sha256": chord, "boot": boot, "before_load": before,
                      "landing": sample, "pose_sequence": samples,
                      "restored_poses": coordinates(sample["positions"])}
            if before_chord is not None:
                result["before_chord"] = anchor
            if count is not None:
                end = release_load.sample(load_counter(ctx))
                if release_load.delta(count, end) == 0:
                    raise RuntimeError("The release Load point did not fire during the observed manual Load")
                result["release_load"] = {"before": count, "after": end}
            if trace_witness is not None:
                result["trace"] = trace_witness(ctx, boot, before, sample)
            return result
    raise RuntimeError(f"No strictly fresh two-seat bound Save landing on boot {boot}: {samples}")


def restore_role(ctx, original, boot):
    current = observe(ctx, "tr.menu", {})
    if current.clock[0] != boot:
        raise RuntimeError("Cannot restore the Recording role on a different boot")
    if current.values.get("scene") == "training" and current.values.get("recording.capture.role") == "":
        set_popup_role(ctx, original)
        return True
    return False


@contextmanager
def role_cleanup(ctx, original, boot):
    try:
        yield
    except BaseException as primary:
        try:
            if not restore_role(ctx, original, boot):
                primary.add_note("Original popup role could not be restored in idle Training")
        except Exception as cleanup:
            primary.add_note(f"Recording role cleanup also failed: {cleanup}")
        raise
    else:
        if not restore_role(ctx, original, boot):
            raise RuntimeError("Could not restore the original popup role in idle Training")


def discard(ctx, event, *, reentry_fighters=None, inventory=None, load_proof=None, trace_witness=None, load_counter=None, before_chord=None):
    if event not in ("reset", "quit", "load"):
        raise ValueError(f"Unknown retirement event {event}")
    role = "cpu"
    ready_fields = {"scene":"training", "open":"0", "recording.popup.open":"0", **IDLE}
    verify_bindings(ctx)
    io = routes.BridgePickerIO(ctx)
    before = None
    try:
        first = observe(ctx, "tr.menu", ready_fields, io=io)
        census = inventory if callable(inventory) else (
            None if routes.on_switch(ctx) else live_recording_inventory)
        expected = preparatory_reset(ctx, first, io) if event == "reset" else None
        first = prepare_notice(ctx, first, io, census)
        original = dict(snapshot_inventory(ctx, inventory))
        index = index_state(ctx)
        paths = take_paths(ctx, index, original)
        if census is None:
            def census(current):
                return notice_census(current, first, take_files=paths)
        saved = None
        if event == "load":
            if load_proof is None:
                load_proof = json.loads((Path(ctx.row_dir) / "ko-native-save.json").read_bytes())
            admitted = {**original, **batch.shared_owners(ctx)}
            saved = bound_pair(ctx, first.clock[0], index.get("bound_save"), admitted, load_proof)
            bodies = settled_pose(ctx)
            for i, name in enumerate(("player", "cpu")):
                actor = saved[name]
                if (int(bodies[i]["kind"]) != actor["fighter_kind"] or
                        any(not same_f32(bodies[i][k], actor[k]) for k in ("x","y","lr"))):
                    raise RuntimeError("The freshly saved grounded actors must still be at the native save poses")
            expected = coordinates(bodies)
        before = library_snapshot(ctx, paths, inventory=census, label="recording-empty-saves-before")
        original_role = set_popup_role(ctx, role)
        label = "recording-discard-" + event
        with role_cleanup(ctx, original_role, first.clock[0]), take(ctx, label, 240 if event == "quit" else 70) as cue:
            ready = observe(ctx, "tr.menu", {**ready_fields,"recording.popup.role":role}, first, io=io)
            if event == "load":
                # P1 owns this first movement. During the recording the same pad drives the CPU.
                ctx.stick(-.75, 0, ms=270)
                p1_away = pair(ctx)
                if float(p1_away["positions"][0]["x"]) >= float(saved["player"]["x"]):
                    raise RuntimeError("The idle P1 did not walk left of the saved position")
            ctx.play("record-cpu")
            active = observe(ctx, "tr.menu", {"scene":"training","recording.capture.role":role}, ready, io=io)
            capture_start = pair(ctx)
            ctx.stick(.75, 0, ms=270)
            capture_moved = pair(ctx)
            start, moved = (coordinates(sample["positions"]) for sample in (capture_start, capture_moved))
            if not fresh_pair(capture_moved, capture_start) or moved[1][0] <= start[1][0]:
                raise RuntimeError("The recorded CPU did not move right under its rightward input")
            cue("take-active")
            active = observe(ctx, "tr.menu", {"scene":"training","recording.capture.role":role}, active, io=io)
            witness = {"event":event, "role":role, "before":before, "active_clock":active.clock,
                       "active_values":active.values, "start":start, "moved":moved, "inventory_before":before["inventory"],
                       "cpu_input_samples":[capture_start, capture_moved]}
            save(ctx, label, witness)
            if event == "quit":
                transition = routes.quit_training(ctx)
                if transition["boot"] != active.clock[0] or transition["screen"] != "css.training":
                    raise RuntimeError(f"Quit did not reach native Training CSS on this boot: {transition}")
                cue("left-training")
                p1, cpu = reentry_fighters
                routes.reach_training(ctx, p1=p1, cpu=cpu, stage="Battlefield", cap=150)
                actual = settled_pose(ctx)
                if any(int(actual[i]["kind"]) != routes.fighter_entry(name)["kind"]
                       for i,name in enumerate((p1,cpu))):
                    raise RuntimeError("Native Training re-entry has different fighters")
                transition["reentry_poses"] = actual
            else:
                if pose_matches(moved, expected):
                    raise RuntimeError("No displacement from the destination before the event")
                if event == "load":
                    saved = bound_pair(ctx, active.clock[0], index_state(ctx).get("bound_save"), admitted, load_proof)
                    transition = accepted_placement(ctx, saved, boot=active.clock[0], trace_witness=trace_witness,
                                                    load_counter=load_counter, before_chord=before_chord)
                    transition["saved_positions"] = bodies
                    transition["p1_displaced"] = p1_away
                else:
                    ctx.play("quick-reset")
                    transition = {"chord":"quick-reset"}
                    transition["landing"] = await_pose(ctx, expected, capture_moved)
                    transition["restored_poses"] = coordinates(transition["landing"]["positions"])
            save(ctx, label, {**witness, "transition":transition})
            after = observe(ctx, "tr.menu", ready_fields, active, io=io)
            cue("capture-ended")
            final = library_snapshot(ctx, paths, inventory=census, label="recording-empty-saves-after")
            prove_discard(active, after, role, before, final)
            cue("library-unchanged")
        final_inventory = snapshot_inventory(ctx, census)
        same_inventory(before["inventory"], final_inventory)
        return save(ctx, label, {"event":event, "role":role, "restored_popup_role":original_role,
                    "before":before, "after":final, "active_clock":active.clock, "idle_clock":after.clock,
                    "start":start, "moved":moved, "cpu_input_samples":[capture_start, capture_moved],
                    "transition":transition, "load_proof":load_proof,
                    "inventory_before":before["inventory"], "inventory_after":final_inventory})
    except Exception as primary:
        if before is not None:
            try:
                latest = snapshot_inventory(ctx, census)
                save(ctx, "discard-failure-inventory", {"before": before["inventory"], "after": latest})
                same_inventory(before["inventory"], latest)
            except Exception as comparison:
                primary.add_note(f"Inventory readback: {comparison}")
        raise
    finally:
        io.cursor.close()


def reset(ctx, inventory=None):
    return discard(ctx, "reset", inventory=inventory)


def quit(ctx, reentry_fighters=("Mario", "Kazuya"), inventory=None):
    return discard(ctx, "quit", reentry_fighters=reentry_fighters, inventory=inventory)


def accepted_load(ctx, inventory=None, load_proof=None, trace_witness=None, load_counter=None, before_chord=None):
    if load_counter is None and not routes.on_switch(ctx):
        load_counter = release_load.read
    return discard(ctx, "load", inventory=inventory, load_proof=load_proof, trace_witness=trace_witness,
                   load_counter=load_counter, before_chord=before_chord)
