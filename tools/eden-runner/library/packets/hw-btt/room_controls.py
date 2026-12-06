"""Solo-room game-speed controls and native item disappearance."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import editor_hooks as editor
import item_ram
import routes
import smoke_common as common
import smoke_one_frame as one
import smoke_room as room

# Native popup order. Four moves separate ×1 from One Frame.
RATES = (("1 Frame", 0), ("1/4", 15), ("1/2", 30), ("2/3", 40), ("x1", 60))
SPEED_LABELS = tuple(label for label, _ in RATES)

def identity(ctx, owner):
    return room.practice_ready(ctx, owner)


def idle(ctx, owner):
    owner = room.entered_identity(ctx) if owner is None else owner
    scene = identity(ctx, owner)
    practice = editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
    if practice["boot"] != owner["boot"]:
        raise RuntimeError("Idle practice and stock Waiting come from different boots")
    scene["practice"] = practice
    return scene


def callback_count(ctx, owner):
    row = editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
    if row["boot"] != owner["boot"]:
        raise RuntimeError("The room CPU counter was read on a different boot")
    return row


def measured_rate(ctx, owner, *, x1=False):
    before_room = identity(ctx, owner)
    before = callback_count(ctx, owner)
    time.sleep(2.4)
    after = callback_count(ctx, owner)
    after_room = identity(ctx, owner)
    key = "cpu.4.ai_thinks"
    delta = int(after["values"][key]) - int(before["values"][key])
    if before.get("wall") is None or after.get("wall") is None:
        raise RuntimeError("frame-rate anchor missing: native counter reply lacks its device clock")
    elapsed = (after["wall"] - before["wall"]) / 1000
    if elapsed <= 0:
        raise RuntimeError("frame-rate anchor missing: native CPU counter clock did not advance")
    sample = {"first": before, "second": after, "delta": delta, "elapsed_s": elapsed,
              "callbacks_per_second": delta / elapsed, "before_room": before_room, "after_room": after_room}
    if x1:
        if routes.on_switch(ctx):
            first_frame, last_frame = before.get("frame"), after.get("frame")
            if first_frame is None or last_frame is None or last_frame <= first_frame:
                raise RuntimeError("frame-rate anchor missing: native game frames did not advance")
            sample["game_fps"] = (last_frame - first_frame) / elapsed
            sample["game_fps_source"] = "device game frames and reply clocks"
        else:
            sample["game_fps"] = ctx.call("status", {}).get("game_fps")
            sample["game_fps_source"] = "Eden status"
    return sample


def verify_speed_series(series, restored):
    routes.verify_room_speed_series(series, restored)
    normal = series[0]["callbacks_per_second"]
    for sample in (series[0], restored):
        sighted = sample.get("game_fps")
        if not isinstance(sighted, (int, float)) or not sighted > 0:
            raise RuntimeError("frame-rate anchor missing: x1 needs a sighted game FPS")
        cadence = sample["callbacks_per_second"]
        if not abs(cadence / sighted - 1) < routes.SPEED_RATE_TOLERANCE:
            raise RuntimeError(f"Solo-room x1 cadence {cadence:.3f} does not agree with sighted game FPS {sighted}")
    ratios = {}
    for (label, nominal), sample in zip(reversed(RATES), series, strict=True):
        ratio = sample["callbacks_per_second"] / normal
        if not abs(ratio - nominal / 60) < routes.SPEED_RATE_TOLERANCE:
            raise RuntimeError(f"Solo-room {label} measured {ratio:.3f} of the same-boot x1 cadence")
        ratios[label] = ratio
    return ratios


def speed_notice(ctx, owner, labels, prior=None, *, cap=3):
    def accept(block):
        values = block["values"]
        header = values.get("notice.header")
        choice = routes.speed_choice(block)
        current = block["boot"] == owner["boot"] and (prior is None or block["rev"] > prior["rev"])
        matched = header != "Game speed" if labels is None else header == "Game speed" and choice in labels
        return (block["schema"] == "tr.menu/1" and not block["filtered"] and current and matched
                and values.get("scene") == "lobby" and values.get("open") == "0"), str(values)

    block, _ = ctx.runner._state_block(ctx.on, "tr.menu", cap, accept, ask_every=.12)
    return block


def select_speed(ctx, owner, target, data, *, initial=None, label):
    """Read the named lobby popup before choosing each direction, including a restore."""
    data["before_room"] = identity(ctx, owner)
    until = time.monotonic() + 9
    with routes.waiting_speed_chord(ctx):
        opened = speed_notice(ctx, owner, (initial,) if initial else SPEED_LABELS)
        data["opened"] = opened
        data["opening_still"] = common.still(ctx, label + "-opening-value")
        current = opened
        start = SPEED_LABELS.index(routes.speed_choice(opened))
        end = SPEED_LABELS.index(target)
        step = 1 if start <= end else -1
        data["confirmed"] = []
        for index in range(start + step, end + step, step):
            remaining = until - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("Game speed chord expired before the next verified choice")
            data["direction_attempted"] = True
            ctx.press("right" if step == 1 else "left", 108)
            current = speed_notice(ctx, owner, (SPEED_LABELS[index],), current, cap=min(3, remaining))
            data["confirmed"].append(current)
        data["selected_still"] = common.still(ctx, label + "-selected-value")
    data["closed"] = speed_notice(ctx, owner, None, current)
    data["after_room"] = identity(ctx, owner)


def speed(ctx):
    data = {"series": []}
    require_chord(ctx)
    owner = data["before"] = idle(ctx, None)
    owner = owner["identity"]
    recheck_x1 = False
    try:
        with common.take(ctx, "solo-room-five-game-speeds", data, cap=100) as cue:
            previous = "x1"
            for index in range(4, -1, -1):
                label, expected = RATES[index]
                cue(f"Solo Waiting remains open. Measure {label} without a new game.")
                sample = {"label": label, "nominal_callbacks_per_second": expected, "popup": {}}
                data["series"].append(sample)
                if label != "x1":
                    recheck_x1 = True
                select_speed(ctx, owner, label, sample["popup"], initial=previous, label=f"room-speed-{index}")
                sample["measurement"] = measured_rate(ctx, owner, x1=label == "x1")
                previous = label
            data["restore_popup"] = {}
            select_speed(ctx, owner, "x1", data["restore_popup"], initial=previous, label="room-restored-x1")
            recheck_x1 = False
            data["restored_measurement"] = measured_rate(ctx, owner, x1=True)
            data["ratios_to_measured_x1"] = verify_speed_series(
                [sample["measurement"] for sample in data["series"]],
                data["restored_measurement"])
            data["after"] = idle(ctx, owner)
            data["visual_to_verify"] = ["Native popup names before each measured CPU-rate window.",
                                         "Same one-host Waiting after restored ×1."]
    finally:
        try:
            if recheck_x1:
                data["abort_restore_popup"] = {}
                select_speed(ctx, owner, "x1", data["abort_restore_popup"], label="room-abort-restore-x1")
        finally:
            common.save(ctx, "solo-room-five-game-speeds", data)
    return data


def require_chord(ctx):
    settings = routes._current_settings(ctx, 8)["menu"]
    if settings.get("game_speed") != one.SPEED_CHORD:
        raise RuntimeError("Solo-room controls require the configured native R+Up binding")
    return settings


def room_setting(ctx, key, value, owner, *, before_toggle=None):
    from native_settings import describe

    page, path, choices, index = describe(key, value)
    before_room = identity(ctx, owner)
    routes.tr_menu_in_room(ctx, page=page, path=path)
    io = routes.BridgePickerIO(ctx)
    before = routes._tr_current(io, time.monotonic() + 8, "lobby")
    accepted = {name.casefold() for name in choices}
    current = before.values["list.value"].strip("<>[] \t").casefold()
    if (before.block["boot"] != owner["boot"] or current not in accepted
            or before.values.get("row_id") != key):
        raise RuntimeError(f"Native {key} row is unidentified: {before.values}")
    retained = before_toggle() if before_toggle is not None else None
    after = before
    if current != choices[index].casefold():
        after = routes._tr_input(io, before, "main-menu-right", time.monotonic() + 8, scene="lobby")
    if after.values["list.value"].strip("<>[] \t").casefold() != choices[index].casefold():
        raise RuntimeError(f"Native {key} did not change to the requested choice: {after.values}")
    routes.tr_menu_in_room(ctx, then="close")
    after_room = identity(ctx, owner)
    for _ in range(3):
        if routes._current_settings(ctx, 8)["menu"].get(key) == value:
            break
        time.sleep(.12)
    else:
        raise RuntimeError(f"Persisted {key} differs from the live named choice")
    return {"before": before.block, "after": after.block, "persisted": value, "before_toggle": retained,
            "before_room": before_room, "after_room": after_room}


def lobby_items(ctx, value, owner, *, before_toggle=None):
    return room_setting(ctx, "lobby_items", [int(value), int(not value)], owner, before_toggle=before_toggle)


def item_interval(ctx, seconds, *, due):
    until = time.monotonic() + seconds
    samples = []
    while time.monotonic() < until:
        ctx.check_stop()
        snapshot = item_ram.snapshot(ctx)
        samples.append(snapshot)
        if bool(snapshot["items"]) is due:
            return samples
        time.sleep(.65)
    return samples


def position_delta(a, b):
    from c_predicates import f32

    first, last = a["positions"], b["positions"]
    return {seat: {axis: f32(float(last[seat][axis])) - f32(float(first[seat][axis]))
                   for axis in ("x", "y")} for seat in (0, 4)}


def items(ctx, traced_reentry=False):
    initial = require_chord(ctx)["lobby_items"]
    if initial not in ([0, 1], [1, 0]):
        raise RuntimeError("Invalid admitted native Lobby Items setting")
    data = {"original_setting": initial}
    if traced_reentry:
        return traced_items(ctx, initial, data)
    owner = data["before"] = idle(ctx, None)
    owner = owner["identity"]
    data["main_module"] = item_ram.attest(ctx)
    data["factory_guard"] = item_ram.attest_factory(ctx)
    try:
        with common.take(ctx, "solo-room-natural-item-clear", data, cap=165) as cue:
            data["off_baseline"] = lobby_items(ctx, False, owner)
            data["empty_manager"] = item_interval(ctx, 6, due=False)[-1]
            if data["empty_manager"]["items"]:
                raise RuntimeError("The item manager never cleared before the natural item control")
            cue("Enable Lobby Items and wait for a natural item with no fighter input.")
            data["on"] = lobby_items(ctx, True, owner)
            data["on_samples"] = item_interval(ctx, 65, due=True)
            active = data["on_samples"][-1]["items"]
            if not active:
                raise RuntimeError("No natural room item appeared in the bounded live wait")
            clear_items(ctx, owner, data, active, cue)
    finally:
        try:
            restore_items(ctx, owner, initial, data)
        finally:
            common.save(ctx, "solo-room-natural-item-clear", data)
    return data


def restore_items(ctx, owner, initial, data):
    try:
        if data.get("quarter_popup", {}).get("direction_attempted"):
            data["restore_speed_popup"] = {}
            select_speed(ctx, owner, "x1", data["restore_speed_popup"], label="room-items-restore-x1")
    finally:
        data["restored_items"] = lobby_items(ctx, initial == [1, 0], owner)
        data["after"] = idle(ctx, owner)


def clear_items(ctx, owner, data, active, cue, trace=None):
    data["quarter_popup"] = {}
    select_speed(ctx, owner, "1/4", data["quarter_popup"], initial="x1",
                 label="room-quarter-before-item-clear")
    data["before_clear_pos"] = routes.fenced_positions(ctx, entries=(0, 4))
    data["before_clear_still"] = common.still(ctx, "natural-item-lobby-items-on")
    cue("Watch the same natural item clear when Lobby Items changes to Off.")

    def before_toggle():
        latest = item_ram.snapshot(ctx)
        witnessed = {item["id"] for item in active}
        if not witnessed.intersection(item["id"] for item in latest["items"]):
            raise RuntimeError("The sampled natural item disappeared before Off was applied")
        return latest

    data["off"] = lobby_items(ctx, False, owner, before_toggle=before_toggle)
    data["empty_after_off"] = item_interval(ctx, 6, due=False)[-1]
    if data["empty_after_off"]["items"]:
        raise RuntimeError("Lobby Items Off failed to clear the native item manager")
    if trace is not None:
        trace.checkpoint("cleared")
    data["after_clear_still"] = common.still(ctx, "same-view-item-off")
    data["after_clear_pos"] = routes.fenced_positions(ctx, entries=(0, 4))
    data["position_delta"] = position_delta(data["before_clear_pos"], data["after_clear_pos"])
    if any(delta for axes in data["position_delta"].values() for delta in axes.values()):
        raise RuntimeError("Original controlled room positions were not retained across item clear")
    until = time.monotonic() + 31.61
    data["off_samples"] = []
    while time.monotonic() < until:
        ctx.check_stop()
        snapshot = item_ram.snapshot(ctx)
        data["off_samples"].append(snapshot)
        if snapshot["items"]:
            raise RuntimeError("A native item reappeared in the matched Off interval")
        time.sleep(.65)
    data["visual_to_verify"] = ["Native natural item present at quarter speed immediately before Off.",
                                 "Same camera and fighters, item absent after Off and during control."]


ITEM_RECORDING_CAP = 165


def observe_natural_items(ctx, owner, data, cue, trace):
    """Observe qualified native updates until an item or the original native take cap."""
    data["empty_manager"] = item_interval(ctx, 6, due=False)[-1]
    if data["empty_manager"]["items"]:
        raise RuntimeError("The item manager never cleared before the natural item control")
    data["off_room"] = idle(ctx, owner)
    trace.checkpoint("off")
    trace.sample("off")
    cue("Original Lobby Items Off. Trace the native baseline in the new room.")
    data["off_baseline_samples"] = item_interval(ctx, 6, due=True)
    if data["off_baseline_samples"][-1]["items"]:
        raise RuntimeError("Lobby Items Off produced an unexpected active native item")
    cue("Enable Lobby Items and watch the native countdown, eligibility and lottery.")
    trace.checkpoint("off_end")
    data["on_attempted"] = True
    data["on"] = lobby_items(ctx, True, owner)
    trace.checkpoint("on")
    trace.sample("on")
    data["on_samples"] = []
    on_budget = cue.remaining()
    while (remaining := cue.remaining()) > 0:
        ctx.check_stop()
        if remaining <= on_budget / 4 and "terminal_room" not in data:
            data["terminal_room"] = idle(ctx, owner)
            menu = editor.state(ctx, "tr.menu", {"scene": "lobby", "open": 0})
            if menu["boot"] != owner["boot"] or routes._current_settings(ctx, 8)["menu"]["lobby_items"] != [1, 0]:
                raise RuntimeError("Terminal item sample requires closed native On in the same room")
            data["terminal_menu"] = menu
            trace.sample("terminal")
        trace.collect()
        snapshot = item_ram.snapshot(ctx)
        data["on_samples"].append(snapshot)
        if snapshot["items"]:
            data["spawn_room"] = idle(ctx, owner)
            cue("A new native item is in the active vector at ×1.")
            data["spawn_still"] = common.still(ctx, "natural-room-item")
            return snapshot["items"]
        time.sleep(min(.65, cue.remaining()))
    return []


def traced_items(ctx, initial, data):
    from room_item_trace import RoomItemTrace

    if initial != [0, 1] or routes.on_switch(ctx):
        raise RuntimeError("The traced follow-up needs the admitted Eden room with original Lobby Items Off")
    owner = room.entered_identity(ctx, "solo-room-items-entry")
    data["before"] = idle(ctx, owner)
    data["main_module"] = item_ram.attest(ctx)
    data["factory_guard"] = item_ram.attest_factory(ctx)
    data["off_baseline"] = lobby_items(ctx, False, owner)
    data["initial_speed"] = {}
    select_speed(ctx, owner, "x1", data["initial_speed"], initial="x1", label="room-items-initial-x1")
    paths = Path(ctx.runner.base)
    trace = RoomItemTrace(ctx, paths / "room-item-trace-contract.json", paths / "room-item-trace-samples.json")
    failure = None
    try:
        with trace:
            spawn = {}
            try:
                with common.take(ctx, "solo-room-natural-item-on", spawn,
                                 cap=ITEM_RECORDING_CAP, sample_game=True, end_at_cap=True) as cue:
                    active = observe_natural_items(ctx, owner, data, cue, trace)
                    trace.checkpoint("final")
                    if not active:
                        data["after_on_room"] = idle(ctx, owner)
                        outcome = trace.report()["assessment"]["outcome"]
                        raise RuntimeError(f"No active item before the native recording cap: {outcome}")
            finally:
                data["spawn_take"] = spawn.get("capture")
            with common.take(ctx, "solo-room-natural-item-clear", data, cap=ITEM_RECORDING_CAP) as cue:
                clear_items(ctx, owner, data, active, cue, trace=trace)
                witnessed = {item["id"] for item in data["off"]["before_toggle"]["items"]}
                original = {item["id"] for item in active} & witnessed
                if not original.intersection(trace.report()["removal_ids"]):
                    raise RuntimeError("The native removal trace did not witness an active item kept through the Off edge")
    except BaseException as error:
        failure = error
        raise
    finally:
        checkout = []
        try:
            data["trace"] = trace.report()
        except Exception as error:
            checkout.append(("trace report", error))
        if data.get("on_attempted"):
            try:
                restore_items(ctx, owner, initial, data)
            except Exception as error:
                checkout.append(("Items handback", error))
        try:
            common.save(ctx, "solo-room-natural-item-clear", data)
        except Exception as error:
            checkout.append(("receipt write", error))
        if checkout:
            if failure is None and len(checkout) == 1:
                raise checkout[0][1]
            detail = " ".join(f"{action} failed ({error})." for action, error in checkout)
            reason = detail if failure is None else f"{failure}. {detail}"
            raise RuntimeError(reason) from (failure if failure is not None else checkout[0][1])
    return data
