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
RATES = (("One Frame", 0), ("¼", 15), ("½", 30), ("⅔", 40), ("×1", 60))
WAITING = {"screen": "ldn.waiting", "ldn.role": "host", "ldn.net.nodes": "1/8",
           "observation.active": "yes", "room.go": "no"}


def identity(ctx, owner):
    sample = editor.state(ctx, "ssbu.ui", WAITING, cap=8)
    if room.identity(sample) != owner:
        raise RuntimeError("Speed/items observation no longer belongs to the same solo room")
    return sample


def idle(ctx, owner):
    scene = room.waiting(ctx, owner, stock=True)
    practice = editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
    if practice["boot"] != owner["boot"]:
        raise RuntimeError("Idle practice and stock Waiting come from different boots")
    return scene


def callback_count(ctx, owner):
    row = editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
    if row["boot"] != owner["boot"]:
        raise RuntimeError("The room CPU counter was read on a different boot")
    return time.monotonic(), row


def measured_rate(ctx, owner):
    identity(ctx, owner)
    start, before = callback_count(ctx, owner)
    time.sleep(2.4)
    end, after = callback_count(ctx, owner)
    identity(ctx, owner)
    key = "cpu.4.ai_thinks"
    delta = int(after["values"][key]) - int(before["values"][key])
    rate = delta / (end - start)
    return {"first": before, "second": after, "delta": delta,
            "elapsed_s": end - start, "callbacks_per_second": rate}


def verify_speed_series(series, restored):
    rates = [sample["callbacks_per_second"] for sample in series]
    if (series[-1]["delta"] != 0 or rates[-2] <= 0 or restored["delta"] <= 0
            or any(a <= b for a, b in zip(rates, rates[1:]))):
        raise RuntimeError(f"Expected ordered live CPU rates, zero at One Frame and movement after restore: {rates}")


def restore_x1(ctx, choices_left, data):
    if choices_left:
        one.speed(ctx, "right", "room-restored-x1", data, steps=choices_left)


def speed(ctx):
    data = {"series": []}
    require_chord(ctx)
    owner = data["before"] = idle(ctx, None)
    owner = owner["identity"]
    choices_left = 0
    try:
        with common.take(ctx, "solo-room-five-game-speeds", data, cap=100) as cue:
            for index in range(4, -1, -1):
                label, expected = RATES[index]
                cue(f"Solo Waiting remains open. Measure {label} without a new game.")
                sample = {"label": label, "nominal_callbacks_per_second": expected}
                data["series"].append(sample)
                if index != 4:
                    choices_left += 1
                    sample["popup"] = {}
                    one.speed(ctx, "left", f"room-speed-{index}", sample["popup"], steps=1)
                sample["measurement"] = measured_rate(ctx, owner)
            data["restore_popup"] = {}
            restore_x1(ctx, choices_left, data["restore_popup"])
            choices_left = 0
            data["restored_measurement"] = measured_rate(ctx, owner)
            verify_speed_series([sample["measurement"] for sample in data["series"]],
                                data["restored_measurement"])
            data["after"] = idle(ctx, owner)
            data["visual_to_verify"] = ["Native popup names before each measured CPU-rate window.",
                                         "Same one-host Waiting after restored ×1."]
    finally:
        try:
            if choices_left:
                data["abort_restore_popup"] = {}
                restore_x1(ctx, choices_left, data["abort_restore_popup"])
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
    identity(ctx, owner)
    for _ in range(3):
        if routes._current_settings(ctx, 8)["menu"].get(key) == value:
            break
        time.sleep(.12)
    else:
        raise RuntimeError(f"Persisted {key} differs from the live named choice")
    return {"before": before.block, "after": after.block, "persisted": value, "before_toggle": retained}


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


def items(ctx):
    initial = require_chord(ctx)["lobby_items"]
    if initial not in ([0, 1], [1, 0]):
        raise RuntimeError("Invalid admitted native Lobby Items setting")
    data = {"original_setting": initial}
    owner = data["before"] = idle(ctx, None)
    owner = owner["identity"]
    data["main_module"] = item_ram.attest(ctx)
    data["factory_guard"] = item_ram.attest_factory(ctx)
    frozen = False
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
            frozen = True
            data["quarter_popup"] = {}
            one.speed(ctx, "left", "room-quarter-before-item-clear", data["quarter_popup"], steps=3)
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
    finally:
        try:
            if frozen:
                data["restore_speed_popup"] = {}
                restore_x1(ctx, 3, data["restore_speed_popup"])
            data["restored_items"] = lobby_items(ctx, initial == [1, 0], owner)
            data["after"] = idle(ctx, owner)
        finally:
            common.save(ctx, "solo-room-natural-item-clear", data)
    return data
