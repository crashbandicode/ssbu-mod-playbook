"""Measure a real guest's practice rates before and after a stock local-wireless match."""
import time

import joined_panel
import routes

LABELS = ("x1", "two-thirds", "half", "quarter", "one-frame")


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


def before(seats, visit, write):
    guest = seats["guest"]
    if routes._current_settings(guest, 6)["menu"]["game_speed"] != [int(i in (5,8)) for i in range(16)]:
        raise RuntimeError("joined speed controls require the measured R + Up chord")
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
