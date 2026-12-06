
"""Inputs shared by recording and combo-grade procedures; physical donor is v051-record-p1."""
from contextlib import contextmanager
import time

import routes
from hw_recordings import menu, pair, save


def controls(ctx):
    # Admission binds these to the controls for this boot/scene. Confirm the move from its saved actions.
    return {action: routes.gameplay_button(ctx, action) for action in ("attack", "jump")}


def combo_approach_step(bodies):
    mario, ryu = (bodies[i] for i in (0, 1))
    dx = float(ryu["x"]) - float(mario["x"])
    direction = 1 if dx > 0 else -1
    # Physical v051-save-live-combo/mario-facing-ryu placed Mario here for Jab 1 → Jab 2.
    if abs(dx) > 46.92652 - 38.73356:
        return "walk", direction
    if float(mario["y"]) != float(ryu["y"]):
        return "jump", 0
    if dx * float(mario["lr"]) < 0:
        return "turn", direction
    return "ready", 0


def contact_setup(ctx, characters, *, face_target=False, probe=None, measured_reach=None):
    ctx.play("quick-reset")
    until = time.monotonic() + 8
    while True:
        initial = pair(ctx)["positions"]
        if (float(initial[0]["x"]) < 0 < float(initial[1]["x"])
                and all(int(initial[i]["situation"]) == 0 and float(initial[i]["dmg"]) == 0 for i in (0, 1))):
            break
        if time.monotonic() >= until:
            raise RuntimeError(f"Quick Reset did not return both fighters grounded at zero: {initial}")
    kinds = [routes.fighter_entry(name)["kind"] for name in characters]
    if [int(initial[i]["kind"]) for i in (0, 1)] != kinds:
        raise RuntimeError(f"Expected {characters}, saw {initial}")
    ctx.stick(1, 0, ms=610)
    ctx.stick(.55, 0, ms=240)
    ctx.press(controls(ctx)["jump"], 155)
    time.sleep(1.1)
    until = time.monotonic() + 5
    while True:
        result = pair(ctx)
        p1, cpu = (result["positions"][i] for i in (0, 1))
        dx = float(cpu["x"]) - float(p1["x"])
        settled = p1["frame"] == cpu["frame"] and all(
            int(p["status"]) == int(p["situation"]) == 0 and float(p["dmg"]) == 0
            for p in (p1, cpu))
        if settled:
            action, direction = combo_approach_step(result["positions"]) if face_target else ("ready", 0)
            if p1["y"] == cpu["y"] and (probe is not None or measured_reach is not None):
                direction = 1 if dx > 0 else -1
                if dx * float(p1["lr"]) < 0:
                    action = "turn"
                elif dx * float(cpu["lr"]) < 0:
                    if probe is not None:
                        hit = probe(result, until)
                        if hit is not None:
                            return hit
                        action = "walk"
                    else:
                        action = "ready" if abs(dx) <= measured_reach else "walk"
            if action == "walk":
                ctx.stick(direction * .55, 0, ms=240)
            elif action == "jump":
                ctx.press(controls(ctx)["jump"], 155)
                time.sleep(1.1)
            elif action == "turn":
                ctx.stick(direction * .48, 0, ms=75)
            elif (float(p1["y"]) == float(cpu["y"])
                  and dx * float(p1["lr"]) > 0 and dx * float(cpu["lr"]) < 0):
                return save(ctx, "same-platform-start", result)
        if time.monotonic() >= until:
            raise RuntimeError(f"Same-frame grounded facing contact geometry was not established: {result}")


def focus_option(ctx, action):
    routes.tr_open(ctx, page="recording")
    seen = set()
    while True:
        state = menu(ctx, open="1", page="recording")
        if state["row_id"] == action:
            return state
        marker = (state["focus"], state["list"], state["list.index"])
        if marker in seen:
            raise RuntimeError(f"Recording menu repeated before {action}: {state}")
        seen.add(marker)
        if state["list"].startswith("recording/page/"):
            ctx.play("record-next-group")
        else:
            ctx.press("down", 88)


def option(ctx, action, value, *, state=None):
    if state is None:
        state = focus_option(ctx, action)
    original = state["list.value"].strip(" <>[]")
    seen = set()
    while state["list.value"].strip(" <>[]") != value:
        current = state["list.value"]
        if current in seen:
            raise RuntimeError(f"Recording option {action} does not offer {value}: {seen}")
        seen.add(current)
        ctx.press("a" if current.startswith("[") else "right", 88)
        state = menu(ctx, open="1", page="recording", row_id=action)
    routes.tr_close(ctx)
    return original


@contextmanager
def temporary_option(ctx, action, value):
    """Remember the native setting before the first input, including a lost setting ACK."""
    io = routes.BridgePickerIO(ctx)
    try:
        def snapshot():
            return routes._tr_current(io, time.monotonic() + 8)

        start = snapshot()

        def qualified_focus():
            current = snapshot()
            routes.native_picker.same_epoch(start, current, in_flight=True)
            if (current.values.get("place.phase") != "idle"
                    or current.values.get("recording.capture.role") != ""
                    or current.values.get("recording.popup.open") != "0"
                    or current.values.get("playback.indicator") != ""):
                raise RuntimeError("Recording controls are busy during setting checkout")
            focus_option(ctx, action)
            current = snapshot()
            routes.native_picker.same_epoch(start, current, in_flight=True)
            fields = current.values
            if (fields.get("open"), fields.get("page"), fields.get("row_id")) != ("1", "recording", action):
                raise RuntimeError(f"Recording option {action} lost focus before input")
            if not fields.get("list.value", "").strip(" <>[]"):
                raise RuntimeError(f"Recording option {action} has no observed value")
            return fields

        state = qualified_focus()
        original = state["list.value"].strip(" <>[]")
        try:
            option(ctx, action, value, state=state)
            yield original
        except BaseException as failure:
            try:
                option(ctx, action, original, state=qualified_focus())
            except Exception as cleanup_error:
                failure.add_note(f"Setting {action} awaits terminal checkout: {cleanup_error}")
            raise
        else:
            option(ctx, action, original, state=qualified_focus())
    finally:
        io.cursor.close()
