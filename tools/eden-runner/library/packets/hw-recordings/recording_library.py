
"""Navigate physical Recording library and stock keyboard, retaining the confirmed name readback."""
import time

from PIL import Image
import routes

from hw_recordings import menu, save


def require_unique_name(library, identifier):
    name = library[identifier]["name"]
    if sum(file["name"] == name for file in library.values()) != 1:
        raise RuntimeError(f"Ambiguous recording name {name!r} for {identifier}")


def page_order(names, hot, chains=()):
    """v0.5.2 builds a catalog in rr_runtime, then recording_menu::ordered sorts its cold tail."""
    catalog = sorted(names, key=lambda key: (key in chains, names[key].lower(), key))
    recent = list(dict.fromkeys(key for key in hot if key in names))
    # The visible menu compares the original (case-sensitive) names. Its stable sort
    # retains catalog order on equal names, including ordinary macros before chains.
    return recent + sorted((key for key in catalog if key not in recent), key=names.__getitem__)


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


EDEN_KEYS = ("1234567890-", "qwertyuiop/", "asdfghjkl:'", "zxcvbnm,.?!")

def eden_name_text(nodes):
    by_id = {n["id"]: n for n in nodes}
    for edit in nodes:
        prop = {"text_edit_osk":"plainText", "line_edit_osk":"text"}.get(edit.get("name"))
        if not edit.get("visible") or not prop:
            continue
        node = edit
        while node:
            if (node["class"] == "QtSoftwareKeyboardDialog" and node["visible"]
                    and node["properties"]["isActiveWindow"]["value"]):
                return edit["properties"][prop]["value"]
            node = by_id.get(node.get("parent"))
    raise RuntimeError("The private Eden instance has no active naming dialog with a visible text field")


def observe_name(ctx, expected):
    until = time.monotonic() + 3
    while True:
        text = eden_name_text(ctx.call("ui.tree"))
        if text == expected:
            return
        if time.monotonic() >= until:
            raise RuntimeError(f"After pad entry expected {expected!r}, saw {text!r}")
        time.sleep(.05)


def keyboard_cursor(ctx):
    if not routes.on_switch(ctx):
        # The native Qt applet opens at (0,0), the 1 key. Verify a fresh blank field.
        observe_name(ctx, "")
        return (0, 0)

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


def type_name(ctx, start, name, *, before_submit=None):
    row, col = start
    eden = not routes.on_switch(ctx)
    layout = EDEN_KEYS if eden else KEYS
    for offset, ch in enumerate(name):
        r, c = next((i, line.index(ch)) for i, line in enumerate(layout) if ch in line)
        for direction, count in (("down" if r >= row else "up", abs(r-row)),
                                 ("right" if c >= col else "left", abs(c-col))):
            for _ in range(count):
                ctx.press(direction, 90)
                time.sleep(.07)  # 90-ms press + release/gap completes the physical 210-ms cadence.
        ctx.press("a", 100)
        if eden:
            observe_name(ctx, name[:offset + 1])
        row, col = r, c
    if eden:
        # Submit on the native OK cell. The Plus shortcut also opened stock Training pause.
        for _ in range(3 - row):
            ctx.press("down", 90)
            time.sleep(.07)
        left, right = col + 1, 11 - col
        for _ in range(min(left, right)):
            ctx.press("left" if left <= right else "right", 90)
            time.sleep(.07)
        if before_submit:
            before_submit()
        ctx.press("a", 100)
        end = time.monotonic() + 3
        while time.monotonic() < end:
            nodes = ctx.call("ui.tree")
            if not any(n["class"] == "QtSoftwareKeyboardDialog" and n["visible"]
                       and n["properties"]["isActiveWindow"]["value"] for n in nodes):
                save(ctx, "native-name-submit", {"typed":name, "submit":"pad A on OK", "closed":True})
                break
            time.sleep(.05)
        else:
            text = eden_name_text(nodes)
            save(ctx, "native-name-submit", {"typed":name, "submit":"pad A on OK", "closed":False, "observed":text})
            raise RuntimeError(f"Native OK did not close the naming dialog; printed {text!r}")
    else:
        if before_submit:
            before_submit()
        ctx.press("plus", 100)
