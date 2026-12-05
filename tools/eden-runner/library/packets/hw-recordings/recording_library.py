
"""Navigate physical Recording library and stock keyboard, retaining the confirmed name readback."""
import time

from PIL import Image
import routes

from hw_recordings import menu


def section(ctx, group, column):
    routes.tr_open(ctx, page="recording")
    target = f"recording/page/{group}/"
    seen = set()
    while True:
        s = menu(ctx, page="recording", open="1")
        if s["list"].startswith(target):
            if int(s["list"].split("/")[-1]) != column:
                ctx.press("right" if column else "left", 88)
            return menu(ctx, **{"list": target + str(column), "open": "1"})
        mark = (s["focus"], s["list"], s["list.index"])
        if mark in seen:
            raise RuntimeError(f"Could not reach Recording group {group}: {s}")
        seen.add(mark)
        ctx.play("record-next-group")


def at(ctx, list_id, index):
    s = menu(ctx, **{"list": list_id})
    if not 0 <= index < int(s["list.count"]):
        raise RuntimeError(f"{list_id} has {s['list.count']} choices; requested {index}")
    while int(s["list.index"]) != index:
        delta = 1 if index > int(s["list.index"]) else -1
        current = int(s["list.index"])
        ctx.press("down" if delta > 0 else "up", 88)
        s = menu(ctx, **{"list": list_id, "list.index": str(current + delta)})
    return s


KEYS = ("1234567890@", "qwertyuiop+", "asdfghjkl_:", "zxcvbnm,.-/")


def keyboard_cursor(ctx):
    # The stock keyboard's cyan selection and physical 1280x720 cell centers
    # were measured by hw-console/rig/stock_name_keys.py on the recording session.
    image = routes.frame(ctx, "stock-name-keyboard")
    with Image.open(image) as source:
        frame = source.convert("RGB").resize((1280, 720), Image.Resampling.BOX)
    points = []
    for y in range(319, 595, 3):
        for x in range(1, 1100, 3):
            r, g, b = frame.getpixel((x, y))
            if g-r > 65 and b-r > 65 and g > 145 and b > 140:
                points.append((x, y))
    if len(points) <= 10:
        raise RuntimeError("Stock name keyboard has no observed selected key")
    xs, ys = zip(*points)
    x = (min(xs) + max(xs)) / 2
    y = (min(ys) + max(ys)) / 2
    col, row = round((x-96)/96), round((y-360)/64)
    if not (0 <= row < 4 and 0 <= col < len(KEYS[row]) and abs(x-96-col*96) < 17 and abs(y-360-row*64) < 17):
        raise RuntimeError(f"Unrecognized stock name cursor at {(x,y)}")
    return row, col


def type_name(ctx, start, name):
    row, col = start
    for ch in name:
        r, c = next((i, line.index(ch)) for i, line in enumerate(KEYS) if ch in line)
        for direction, count in (("down" if r >= row else "up", abs(r-row)),
                                 ("right" if c >= col else "left", abs(c-col))):
            for _ in range(count):
                ctx.press(direction, 90)
                time.sleep(.07)  # 90-ms press + release/gap completes the physical 210-ms cadence.
        ctx.press("a", 100)
        row, col = r, c
    ctx.press("plus", 100)
