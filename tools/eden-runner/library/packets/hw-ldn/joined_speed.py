"""Measure a real guest's practice rates before and after a stock local-wireless match."""
import time

import joined_panel
import routes

LABELS = ("x1", "two-thirds", "half", "quarter", "one-frame")
POPUP_ORDER = ("1 Frame", "1/4", "1/2", "2/3", "x1", "x1.5")


def change(ctx, direction, steps, label, *, capture=False):
    receipt = {"direction": direction, "steps": steps}
    def selected():
        if capture:
            receipt["selected"] = str(ctx.shot(f"joined-speed-{label}"))
    routes.waiting_speed_popup(ctx, direction, steps, lambda: None, selected)
    return receipt


def measurement(seats, visit):
    joined_panel.admit(seats, visit)
    guest = seats["guest"]
    io = routes.BridgePickerIO(guest)
    def read():
        block = io.read("tr.practice", 5).block
        if (block["boot"] != visit["boots"]["guest"] or block["filtered"] is not False
                or (block["values"].get("game"), block["values"].get("phase")) != ("none","idle")):
            raise RuntimeError("the speed measurement left idle guest practice")
        return time.monotonic(), block
    try:
        t0, a = read()
        time.sleep(2.4)
        t1, b = read()
    finally:
        io.cursor.close()
    delta = int(b["values"]["cpu.4.ai_thinks"]) - int(a["values"]["cpu.4.ai_thinks"])
    joined_panel.admit(seats, visit)
    return {"delta":delta, "elapsed_s":t1-t0, "callbacks_per_second":delta/(t1-t0),
            "before":a, "after":b}


def popup_state(ctx, boot):
    io = routes.BridgePickerIO(ctx)
    until = time.monotonic() + 2
    try:
        while (remaining := until - time.monotonic()) > 0:
            block = io.read("tr.menu", remaining).block
            values = block["values"]
            if (block["boot"] != boot or block.get("filtered") is not False
                    or tuple(values.get(key) for key in ("scene", "open", "keyboard")) != ("lobby", "0", "0")):
                raise RuntimeError("The game speed popup crossed the admitted idle guest")
            if values.get("notice.header") == "Game speed":
                mode = " ".join(values.get("notice.body", "").split()[1:-1])
                if mode in POPUP_ORDER:
                    return {"mode": mode, "native": block}
                raise RuntimeError(f"Unknown native game speed popup: {values.get('notice.body')!r}")
    finally:
        io.cursor.close()
    raise RuntimeError("No native Game speed popup in the original Waiting visit")


def read_speed(seats, visit):
    joined_panel.admit(seats, visit)
    result = {}

    def read():
        result.update(popup_state(seats["guest"], visit["boots"]["guest"]))

    routes.waiting_speed_popup(seats["guest"], "right", 0, read, lambda: None)
    return result


def before(seats, visit, write, *, preserve=lambda _: None):
    guest = seats["guest"]
    if routes._current_settings(guest, 6)["menu"]["game_speed"] != [int(i in (5,8)) for i in range(16)]:
        raise RuntimeError("joined speed controls require the measured R + Up chord")
    baseline = read_speed(seats, visit)
    if baseline["mode"] != "x1":
        raise RuntimeError("The joined guest speed comparison requires native x1 at admission")
    write("speed-initial-selection", baseline)
    preserve(baseline["mode"])
    series = []
    for i, label in enumerate(LABELS):
        if i:
            write("speed-popup-" + label, change(guest, "left", 1, label))
        series.append(measurement(seats, visit))
        write("speed-" + label, series[-1])
    write("speed-return-x1", change(guest, "right", 4, "x1"))
    restored = measurement(seats, visit)
    routes.verify_room_speed_series(series, restored)
    write("speed-restored", restored)
    write("speed-set-half-before-start", change(guest, "left", 2, "half-before-start"))
    half = measurement(seats, visit)
    if not 0 < half["callbacks_per_second"] < restored["callbacks_per_second"]:
        raise RuntimeError("pre-match guest practice did not slow from the measured x1")
    write("speed-repeat-half", half)
    return half


def timer(ctx, label):
    start = time.monotonic()
    picture = str(ctx.shot("joined-stock-match-timer-" + label))
    return {"before":start, "after":time.monotonic(), "picture":picture}


def after(seats, visit, half, write):
    back = measurement(seats, visit)
    if back["callbacks_per_second"] <= half["callbacks_per_second"]:
        raise RuntimeError("returned guest practice did not advance faster than the pre-match half-speed control")
    write("speed-returned-room", back)
    # Show the current selection without moving it.
    write("speed-returned-popup", change(seats["guest"], "right", 0, "after-stock-match", capture=True))


def restore_after_error(seats, visit, initial, write):
    guest = seats["guest"]
    boot = visit["boots"]["guest"]
    prior = read_speed(seats, visit)
    write("speed-cleanup-before", prior)
    count = POPUP_ORDER.index(initial) - POPUP_ORDER.index(prior["mode"])
    if not count:
        return

    def opening():
        if popup_state(guest, boot)["mode"] != prior["mode"]:
            raise RuntimeError("Native game speed changed before cleanup input")

    def selected():
        final = popup_state(guest, boot)
        write("speed-cleanup-after", final)
        if final["mode"] != initial:
            raise RuntimeError("Native game speed was not restored to its initial selection")

    joined_panel.admit(seats, visit)
    routes.waiting_speed_popup(guest, "right" if count > 0 else "left", abs(count), opening, selected)
