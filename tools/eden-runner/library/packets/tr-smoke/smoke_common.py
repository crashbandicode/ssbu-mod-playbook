"""Shared native Training Rooms smoke actions and assertions."""
from contextlib import contextmanager
import json
import re
import struct
from pathlib import Path
import sys
import time
import film
import routes

sys.path.insert(0,str(Path(__file__).resolve().parent))
import editor_hooks as editor
import menu_steps as menu
import smoke_trace as tape
import course_io
import item_ram



def observe(ctx, *, fields=(), cap=5, **expected):
    return editor.state(ctx, "tr.practice", expected, cap=cap, fields=fields)["values"]


def menu_state(ctx, *, fields=(), cap=5, **expected):
    return editor.state(ctx, "tr.menu", expected, cap=cap, fields=fields)["values"]


def still(ctx, label):
    return str(ctx.shot(label))


def read_prior(ctx, row, name):
    return json.loads((Path(ctx.runner.out) / row / (name + ".json")).read_bytes())


def save(ctx, name, data):
    return routes._save(ctx, name, data)


def configure_settings(ctx, values):
    if routes.on_switch(ctx) or ctx.runner.plan.get("native_settings_only"):
        import native_settings
        return native_settings.apply(ctx, values)
    return routes.tr_settings(ctx, values=values)


def mapped_button(ctx, action):
    from console_mapping import qualified_button

    from console_fixtures import session_root
    run = session_root(ctx.runner)
    journal = json.loads((run / "journal.json").read_bytes())
    measurement = json.loads((run / "control-mapping.json").read_bytes())
    boot = journal["physical_identity"]["boot"]
    if editor.state(ctx, "ssbu.ui", cap=4)["boot"] != boot:
        raise RuntimeError("live input owner is from a different physical boot")
    return qualified_button(measurement, boot, action)


def attack_jab(ctx):
    if routes.on_switch(ctx):
        return ctx.press(mapped_button(ctx, "attack"), 133)
    return ctx.play("attack-jab")


def attack_thunder(ctx):
    if routes.on_switch(ctx):
        button = mapped_button(ctx, "special")
        ctx.call("input.stick", {"stick": "left", "x": 0, "y": -1, "lease_ms": 700})
        try:
            return ctx.press(button, 133)
        finally:
            ctx.call("input.stick", {"stick": "left", "x": 0, "y": 0, "lease_ms": 100})
    return ctx.play("attack-thunder")


def verify_menu(ctx):
    if any(row["id"] == "c-gamecube" for row in ctx.runner.plan["rows"]):
        from smoke_c_battlefield import snap_button
        if snap_button(ctx) != "l":
            raise RuntimeError("Restore the admitted Pro controller after the GameCube supplement")
    data = {"stage": 0, "expected_footer": "0.5.0 · release " + ctx.runner.plan["target"]["plugin"]["commit"][:8]}
    stop(ctx)
    data["grounded_trace_fixture"] = p1 = editor.player(ctx)
    if p1.get("situation") != 0:
        raise RuntimeError(f"Grounded Pikachu required for the Jab trace: {p1}")
    with take(ctx, "menu-and-native-trace", data, cap=150) as cue:
        cpu = routes.tr_open(ctx, page="cpu")
        data["cpu_menu"] = cpu["verified"]
        cue("visible exact release footer on the native CPU page")
        data["footer_still"] = still(ctx, "exact-release-cpu-footer")
        menu.action(ctx, "start.2")
        cue("inspect the six-row native BTT group")
        data["group_still"] = still(ctx, "six-row-break-the-targets")
        data["top_rows"], _ = menu.walk_menu(ctx, menu.go_menu(ctx),
            ("start.2", "btt_place", "btt_paths", "btt_hitboxes", "btt_layouts", "btt_run_settings"))
        menu.action(ctx, "btt_hitboxes", "btt_record_trace")
        cue("Hitboxes has two rows before first recording")
        data["hitboxes_fresh_still"] = still(ctx, "hitboxes-two")
        data["hitboxes_fresh"], _ = menu.walk_menu(ctx, menu.go_menu(ctx), menu.FRESH)
        menu.action(ctx, "btt_hitboxes", "btt_record_trace")
        cue("begin native Record Trace, capture grounded neutral Jab")
        routes.play(ctx, "tap-a1")
        io = routes.BridgePickerIO(ctx)
        deadline = time.monotonic() + 8
        native = routes._wait_tr_menu(io, deadline, opened=False)
        routes._wait_training_owner(io, native, deadline, "native")
        ctx.play("record-start")
        attack_jab(ctx)
        ctx.play("record-stop")
        data["native_frame_one"] = tape.trace_still(ctx, "first-native-recorded-frame")
        if data["native_frame_one"]["current"] != 0:
            raise RuntimeError("Record Trace did not open at native Frame 1")
        routes.play(ctx, "tap-b1")
        menu_state(ctx, open=1)
        menu.action(ctx, "btt_hitboxes", "btt_record_trace")
        cue("Hitboxes now displays all six rows")
        data["hitboxes_recorded_still"] = still(ctx, "hitboxes-six")
        data["hitboxes_recorded"], _ = menu.walk_menu(ctx, menu.go_menu(ctx), menu.RECORDED)
        routes.tr_close(ctx)
    return data


def choose(ctx, *keys):
    active = menu.action(ctx, *keys)
    routes.play(ctx, "tap-a1")
    return active


def stop(ctx):
    state = observe(ctx, fields=("game",))
    if state["game"] == "btt":
        menu.action(ctx, "start.2")
        menu_state(ctx, open=1, action="start.2", **{"game.running": 1})
        routes.play(ctx, "tap-a1")
        observe(ctx, game="none", phase="idle")
    routes.tr_close(ctx)


def place_editor(ctx):
    result = observe(ctx, fields=("game", "phase"))
    if (result["game"], result["phase"]) != ("btt", "placing"):
        choose(ctx, "btt_place")
    return editor.placement(ctx)["values"]


def empty_course(ctx):
    data = place_editor(ctx)
    for remaining in range(int(data["target.count"]) - 1, -1, -1):
        routes.play(ctx, "tap-b1")
        editor.placement(ctx, remaining)
    return editor.placement(ctx, 0)["values"]


def ready_zero(ctx, count):
    return observe(ctx, game="btt", phase="ready", score=0,
                   **{"attempt.frames": 0, "target.count": count})


def fresh_ready(ctx, count):
    routes.play(ctx, "tap-plus1")
    return ready_zero(ctx, count)


def retry(ctx, count):
    routes.play(ctx, "reset-lra")
    return ready_zero(ctx, count)


def playing(ctx, count):
    until = time.monotonic()+5
    while (remaining := until-time.monotonic()) > 0:
        v = editor.state(ctx,"tr.practice",cap=remaining)["values"]
        if (v.get("game") == "btt" and v.get("phase") in ("live","done")
                and int(v.get("attempt.frames",0)) > 0 and v.get("target.count") == str(count)):
            return v
    raise RuntimeError("Fresh input did not advance the native practice timer")


def hold_stick(ctx, side, value, lease=9000):
    return ctx.call("input.stick", {"stick": side, "x": value, "y": 0.0, "lease_ms": lease})


def native_owner(ctx, expected):
    io = routes.BridgePickerIO(ctx)
    try:
        deadline = time.monotonic() + 8
        view = routes._tr_current(io, deadline)
        ui = routes._wait_training_owner(io, view, deadline, expected)
        return {"menu": view.values, "ui": ui.values, "boot": ui.block["boot"]}
    finally:
        io.cursor.close()


def stick_across_menu(ctx, side, count):
    data = {"setup_ready": ready_zero(ctx, count)}
    routes.tr_open(ctx)
    data["tr_owned_initial"] = native_owner(ctx, "tr.menu")
    if data["tr_owned_initial"]["menu"]["depth"] != "0":
        raise RuntimeError("The held-stick leg requires the top-level Training Rooms page")
    data["wait_ready_inside"] = ready_zero(ctx, count)
    data["inside_still"] = still(ctx, side + "-stick-menu-owned")
    # Related Eden leases are separate. A macro would overwrite the held
    # axes; a direct B button tap leaves the existing stick lease live.
    data["hold_started_ns"] = time.time_ns()
    data["held"] = hold_stick(ctx, side, 1.0)
    try:
        # This places the tilt inside the confirmed menu-owned interval.
        time.sleep(.150)
        data["menu_while_held"] = menu_state(ctx, open=1, depth=0)
        data["ready_while_menu_owned"] = ready_zero(ctx, count)
        data["tilt_inside_still"] = still(ctx, side + "-stick-held-inside-menu")
        ctx.press("b", 80)
        data["native_while_held"] = native_owner(ctx, "native")
        if data["native_while_held"]["menu"]["open"] != "0":
            raise RuntimeError("Physical B did not close the Training Rooms menu")
        data["held_ready_after_close"] = ready_zero(ctx, count)
        # Require stability after native ownership, beyond the input-owner
        # debounce, while the same lease is still present.
        time.sleep(.300)
        data["held_ready_after_native_interval"] = ready_zero(ctx, count)
        data["held_after_close_still"] = still(ctx, side + "-stick-held-after-menu-close")
    finally:
        data["held_release_ns"] = time.time_ns()
        data["release"] = hold_stick(ctx, side, 0.0, 150)
        save(ctx, side + "-stick-transition-partial", data)
    if data["held_release_ns"] - data["hold_started_ns"] >= 8_500_000_000:
        raise RuntimeError("Stick lease could have expired before the native-owned sample")
    time.sleep(.150)
    data["neutral_ready"] = ready_zero(ctx, count)
    data["retilt"] = hold_stick(ctx, side, 1.0, 310)
    try:
        data["clock_started"] = playing(ctx, count)
    finally:
        hold_stick(ctx, side, 0.0, 120)
    data["clock_started_still"] = still(ctx, side + "-fresh-retilt-started")
    data["retry"] = retry(ctx, count)
    return data


def controls(ctx, held_menu=False):
    data = {"left_platform": editor.player(ctx), "pause_actions": {}}
    with take(ctx, "placement-ready-controls", data, cap=135) as cue:
        empty_course(ctx)
        anchor = (-20.0, 38.0)
        data["placed"] = editor.place(ctx, anchor, 1)
        cue("Minus in Placement, then highlighted status in the BTT group")
        ctx.press("minus", 66)
        data["minus_placement"] = menu_state(ctx, open=1)
        menu.action(ctx, "start.2")
        data["placement_status"] = menu_state(ctx, open=1, action="start.2", fields=("list.value",))
        if not data["placement_status"]["list.value"].startswith("Placing targets"):
            raise RuntimeError(f"Wrong native placement status: {data['placement_status']}")
        data["placing_still"] = still(ctx, "placing-targets-status")
        routes.tr_close(ctx)
        data["ready"] = fresh_ready(ctx, 1)
        if held_menu:
            data["ready_menu_ownership"] = {}
            for side in ("right", "left"):
                cue(f"Tilt {side} stick under Training Rooms, close B while held, then release and retilt")
                data["ready_menu_ownership"][side] = stick_across_menu(ctx, side, 1)
        # This native menu check starts from an independently settled Ready,
        # before opening any stock Pause in this leg.
        cue("Training Rooms open and close on independently settled Ready/0")
        data["independent_ready_owner"] = native_owner(ctx, "native")
        data["ready_menu_open"] = routes.tr_open(ctx)
        data["ready_menu_clock"] = ready_zero(ctx, 1)
        routes.tr_close(ctx)
        data["ready_menu_closed"] = ready_zero(ctx, 1)
        for label in ("Plus", "Plus and A", "Plus and fresh tilt"):
            cue(label)
            data["pause_actions"][label] = event = {"before": ready_zero(ctx, 1)}
            if label == "Plus":
                routes.play(ctx, "tap-plus1")
            elif label == "Plus and A":
                ctx.play("ready-plus-a")
            else:
                ctx.play("ready-plus-tilt")
            event["opened"] = editor.state(ctx, "ssbu.ui", {"screen":"pause","screen.context":"training"})["values"]
            event["paused_ready"] = ready_zero(ctx, 1)
            event["native_still"] = still(ctx, label.lower().replace(" ", "-") + "-native-pause")
            routes.play(ctx, "tap-plus1")
            editor.state(ctx, "ssbu.ui", {"screen":"training","screen.context":"training"})
            event["closed"] = ready_zero(ctx, 1)
        data["native_after_last_pause"] = native_owner(ctx, "native")
        if held_menu:
            data["post_pause_admission"] = native_owner(ctx, "native")
            if ctx.runner.plan.get("eden_diagnostics") and not routes.on_switch(ctx):
                data["eden_post_pause_input_owners"] = item_ram.wait_stock_admission(ctx)
        # The first neutral sample after closing Pause re-arms the input.
        ctx.call("input.reset", {})
        time.sleep(.250)
        data["neutral_after_last_pause"] = ready_zero(ctx, 1)
        cue("fresh neutral Jab starts the clock")
        ctx.call("input.reset", {})
        attack_jab(ctx)
        data["jab"] = playing(ctx, 1)
        data["jab_still"] = still(ctx, "jab-started")
        data["jab_retry"] = retry(ctx, 1)
        cue("right-stick-only attack starts from neutral left stick")
        ctx.call("input.reset", {})
        data["right_stick"] = ctx.call("input.stick",
            {"stick": "right", "x": 1.0, "y": 0.0, "lease_ms": 320})
        try:
            data["right_started"] = playing(ctx, 1)
        finally:
            ctx.call("input.stick", {"stick": "right", "x": 0.0, "y": 0.0, "lease_ms": 100})
        data["right_still"] = still(ctx, "right-stick-started")
        data["right_retry"] = retry(ctx, 1)
        stop(ctx)
        empty_course(ctx)
        stop(ctx)
    return data

@contextmanager
def take(ctx, name, data, *, cap=180, sample_game=False, end_at_cap=False):
    data["fullscreen"] = film.fullscreen(ctx)
    try:
        with film.take(ctx, name, cap=cap, stop_after_body=True, fps=60,
                       sample_game=sample_game, end_at_cap=end_at_cap) as cue:
            cue("start")
            yield cue
            cue("end")
    finally:
        sidecar = Path(ctx.row_dir)/(name+"-take.json")
        if sidecar.exists():
            data["capture"] = json.loads(sidecar.read_bytes())
        save(ctx,name+"-witness",data)
    receipt = data.get("capture", {})
    complete = (receipt.get("backend") == "obs" and receipt.get("film_complete") is True if film.physical_instance(ctx)
                else receipt.get("capture_status") == 0)
    if not film.session_row_receipt(ctx, receipt) and (not complete or not receipt.get("film_probe")):
        raise RuntimeError(f"Missing verified row media: {name}")


def start(ctx, resume=False, fixture_save=True):
    """Use admitted physical Title/Main or an owned muted Eden frontend."""
    pins = json.loads(Path(__file__).with_name("card-pins.json").read_bytes())["plugins"]

    def reserve_fixture_save(ctx):
        from save_support import reserve_numbered
        reserve_numbered(ctx)

    def preflight_main(ctx):
        reserve_fixture_save(ctx)
        routes.record_parity_main(ctx)

    if resume:
        if routes.on_switch(ctx) or not ctx.runner.plan.get("native_settings_only"):
            raise RuntimeError("Only the owned, already-admitted Eden packet can resume Training")
        pins_root = Path(ctx.instance["profile"]) / "user/sdmc/atmosphere/contents/01006A800016E000/romfs/skyline/plugins"
        actual = {p.relative_to(pins_root).as_posix():course_io.digest(p.read_bytes()) for p in pins_root.rglob("*.nro")}
        if actual != pins or len(actual) != 21:
            raise RuntimeError("Installed pins changed before Training recovery")
        ready = routes.bridge_alive(ctx)
        main = None
        if str(ctx.call("settings.get", {"key": "core.volume"})["value"]) != "0":
            raise RuntimeError("Admitted Training is no longer muted")
        native = routes.native_state(ctx,fresh=("scene","fighters"),cap=8)
        fighters = native["fighters"]
        if (native.get("stage") != 0 or native["scene"].get("class") != "training"
                or any(fighters[i].get("kind") != routes.fighter_entry(name)["kind"]
                       for i,name in enumerate(("Pikachu","Link")))):
            raise RuntimeError(f"Unexpected native Training stage or fighters: {native}")
        entry = {"bridge":ready,"main":main,"route":{"same_boot_training_recovery":True},
                 "fighters":fighters,"stage":native["stage"]}
        if fixture_save:
            reserve_fixture_save(ctx)
    else:
        room_setup = None
        if any(row["id"] == "solo-room-motion" for row in ctx.runner.plan.get("rows", [])):
            from smoke_room import boot_network
            room_setup = boot_network
        entry = routes.parity_training(ctx, room_setup=room_setup, packet_dir=Path(__file__).parent,
                                       after_main=preflight_main if fixture_save else None)
    opts = {**editor.QUIET, "practice_cpu":[1,0], "btt_start_save":[1,0],
            "input_record":[int(i in (7,9)) for i in range(16)],
            "recording_popup":[int(i in (7,11)) for i in range(16)]}
    if ctx.runner.plan.get("native_settings_only"):
        # The BTT subset never records or opens the recording popup.
        opts.pop("input_record")
        opts.pop("recording_popup")
    configure_settings(ctx, values=opts)
    stored = routes._current_settings(ctx,8)["menu"]
    if any(stored.get(key) != value for key,value in opts.items()):
        raise RuntimeError("Native settings readback differs from the requested bindings")
    routes.tr_close(ctx)
    warp = fixture_warp(ctx) if fixture_save else None
    from smoke_c_battlefield import SETTINGS, witness_settings
    configure_settings(ctx, values=SETTINGS)
    labelled = witness_settings(ctx)
    warm = []
    for _ in range(3):
        state = routes.native_state(ctx, fresh=("scene","fighters"), cap=8)
        if (state.get("stage") != 0 or state["scene"].get("class") != "training"
                or any(state["fighters"].get(i, {}).get("kind") != routes.fighter_entry(name)["kind"]
                       for i,name in enumerate(("Pikachu","Link")))):
            raise RuntimeError(f"Training changed before the first scored row: {state}")
        sample = {"native": state, "menu": menu_state(ctx, open=0)}
        if not routes.on_switch(ctx):
            status = ctx.call("status")
            if (not status.get("loading_complete") or not status.get("running")
                    or status.get("modal") or (status.get("game_fps") or 0) <= 1):
                raise RuntimeError(f"Eden Training did not finish loading: {status}")
            sample["eden_game_fps"] = status["game_fps"]
        warm.append(sample)
        time.sleep(.24)
    if len({row["native"]["frame"] for row in warm}) < 2:
        raise RuntimeError("Native Training frames did not advance during warm admission")
    return save(ctx,"parity-training",{**entry,"settings":opts,"warp":warp,"placement_settings":labelled,"warm":warm})


def empty_numbered_slot(settings, original):
    bits = settings.get("save_state_slot")
    if (not isinstance(bits, list) or len(bits) != 5
            or any(type(bit) is not int or bit not in (0, 1) for bit in bits) or sum(bits) != 1):
        raise RuntimeError("The native numbered Save slot is not identified")
    for key, buttons in (("save_state_save", {6, 9}), ("save_state_load", {6, 8})):
        if settings.get(key) != [int(i in buttons) for i in range(16)]:
            raise RuntimeError(f"Unexpected native chord binding for {key}")
    slot = bits.index(1)
    if original is not None:
        document = json.loads(original)
        for role in ("player", "cpu"):
            slots = document.get(role)
            if (not isinstance(slots, list) or len(slots) != 5
                    or not isinstance(slots[slot], dict) or slots[slot].get("fighter_kind") != -1):
                raise RuntimeError(f"Numbered Save slot {slot + 1} is occupied or unconfirmed for {role}")
    return slot


def named_fixture_save(ctx, observed_file, ledger):
    session = course_io.session(ctx)
    original = session["save_inventory"]
    if any(path.startswith("saves/") and path.endswith(".json.bak") and path[:-4] not in original
           for path in session["file_inventory"]):
        raise RuntimeError("An inherited named Save has an unresolved backup")
    retained = {path: digest for path, digest in ledger(ctx, "parity-owned-files.json").items()
                if path.startswith("saves/")}
    if not isinstance(original, dict) or original.keys() & retained.keys():
        raise RuntimeError("The original and owned named Save inventories overlap")
    paths = original | retained
    names = set()
    for path, expected in paths.items():
        raw = observed_file(ctx, path)
        if course_io.digest(raw) != expected:
            raise RuntimeError(f"Named Save differs from its inventory: {path}")
        names.add(json.loads(raw)["name"])
    number = 1
    while f"Save {number}" in names:
        number += 1
    stem = f"saves/save-{number}"
    target = stem + ".json"
    suffix = 2
    while target in paths:
        target = f"{stem}-{suffix}.json"
        suffix += 1
    return target


def fixture_warp(ctx):
    """Save both observed bodies with the bound TR chord, move P1 and load that slot."""
    from save_support import claim, ledger, observed_file, reserve, reserve_numbered

    def bodies():
        state = routes.native_state(ctx, fresh=("scene",), cap=6)
        if state.get("stage") != 0 or state.get("scene", {}).get("class") != "training":
            raise RuntimeError("Expected native Battlefield Training during fixture operation")
        pair = routes._switch_hw().fighters_now(routes.instance_path(ctx, "bridge_log").parent)
        return [pair[i] for i in (0, 1)]

    def bound_save():
        index = observed_file(ctx, "recording-index.json", allow_absent=True, expected_boot=boot)
        return json.loads(index).get("bound_save") if index is not None else None

    boot = native_owner(ctx, "native")["boot"]
    before = bodies()
    original = observed_file(ctx, "save_states.json", allow_absent=True, expected_boot=boot)
    settings = routes._current_settings(ctx, 8)["menu"]
    slot = empty_numbered_slot(settings, original)
    if bound_save() is not None:
        raise RuntimeError("The native Save chord would overwrite an existing named binding")
    target = named_fixture_save(ctx, observed_file, ledger)
    reserve(ctx, target, transaction_files=True)
    if (observed_file(ctx, "save_states.json", allow_absent=True, expected_boot=boot) != original
            or empty_numbered_slot(routes._current_settings(ctx, 8)["menu"], original) != slot):
        raise RuntimeError("The verified Save targets changed before dispatch")
    reserve_numbered(ctx, boot=boot)
    if native_owner(ctx, "native")["boot"] != boot or bound_save() is not None:
        raise RuntimeError("The verified Save targets changed before dispatch")
    log = routes.instance_path(ctx,"bridge_log")
    cursor = routes.LogCursor(log,hold=False)
    try:
        ctx.check_stop()
        routes.play(ctx,"tr-save")
        saved = routes._wait_bridge_lines(ctx,cursor,time.monotonic()+8,
            lambda line: re.search(r"\[TrainingRooms\] state saved slot=([1-5]) entry=[01] \(file queued\)", line),
            "TR Save completion")
        if int(saved[1]) != slot + 1:
            raise RuntimeError("Save acknowledgement named a different numbered slot")
        until = time.monotonic()+8
        target_id = Path(target).stem
        while time.monotonic() < until:
            ctx.check_stop()
            raw = observed_file(ctx, "save_states.json", allow_absent=True, expected_boot=boot)
            binding = bound_save()
            if binding not in (None, target_id):
                raise RuntimeError("Save bound an unexpected named file")
            if raw is not None and binding == target_id:
                slots = json.loads(raw)
                pair = [slots[role][slot] for role in ("player","cpu")]
                if all(record["fighter_kind"] == body["kind"]
                       and same_pose(record,body) for record,body in zip(pair,before,strict=True)):
                    named = observed_file(ctx, target, expected_boot=boot)
                    named_pair = [json.loads(named)[role] for role in ("player", "cpu")]
                    if named_pair != pair:
                        raise RuntimeError("Named and numbered Save payloads disagree")
                    named_sha = claim(ctx, target, named)
                    break
            time.sleep(.1)
        else:
            raise RuntimeError("Saved slot payload did not match both observed bodies")
        ctx.stick(.65,0,240)
        moved = bodies()
        if same_pose(moved[0],before[0]):
            raise RuntimeError("P1 stayed at the pre-load position")
        if (native_owner(ctx, "native")["boot"] != boot
                or observed_file(ctx, "save_states.json", expected_boot=boot) != raw
                or observed_file(ctx, target, expected_boot=boot) != named
                or bound_save() != target_id):
            raise RuntimeError("The scratch Save binding or its paired file bytes changed before Load")
        cursor.mark()
        routes.play(ctx,"tr-load")
        placed = {}
        def both(line):
            hit = re.search(r"\[TrainingRooms\] state placed entry=([01]) x=(\S+) y=(\S+) lr=(-?[0-9.]+)", line)
            if hit:
                placed[int(hit[1])] = dict(zip(("x","y","lr"),map(float,hit.groups()[1:])))
            return placed if len(placed)==2 else None
        routes._wait_bridge_lines(ctx,cursor,time.monotonic()+12,both,"TR Load placement for both fighters")
        if any(not same_pose(placed[i],pair[i]) for i in (0,1)):
            raise RuntimeError("Placed coordinates or facing differ from the saved slot payload")
        until = time.monotonic()+8
        while time.monotonic() < until:
            actual = bodies()
            if all(a["kind"] == b["kind"] and same_pose(a,b)
                   for a,b in zip(actual,before,strict=True)):
                return {"saved":before,"slot":slot+1,"file_sha256":course_io.digest(raw),
                        "named_save":{"id":target_id,"path":target,"sha256":named_sha},
                        "slot_pose":pair,"moved":moved,"placed":placed,"loaded":actual}
            time.sleep(.1)
        raise RuntimeError(f"TR Load did not restore the observed body positions: {before}, {actual}")
    finally:
        cursor.close()


def same_pose(a,b):
    """Both the bridge's fighter line and the stored native position carry f32 coordinates."""
    return all(struct.pack("<f",a[k]) == struct.pack("<f",b[k]) for k in ("x","y","lr"))
