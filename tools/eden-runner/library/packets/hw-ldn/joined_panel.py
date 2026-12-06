"""Guest-only native partner controls across a match in the same two-member room."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paired
import room_panel as panel
import routes

ONE = ("leave", "partners_selected", "one_selected", "stop_unselected")
TWO = ("leave", "two_unselected", "attack_selected")
PARTNERS_FOCUS = ("leave", "partners_selected")
TWO_STOP = (*PARTNERS_FOCUS, "two_unselected", "stop_unselected")
CAPTIONS = tuple(dict.fromkeys((*ONE, *TWO)))


def admit(seats, visit, *, stock_input=True):
    guest = seats["guest"]
    io = routes.BridgePickerIO(guest)
    try:
        for provider, fields in (("tr.menu", {"open":"0", "keyboard":"0", "scene":"lobby"}),
                                 ("tr.practice", {"game":"none", "phase":"idle"})):
            block = io.read(provider, 6).block
            if (block["boot"] != visit["boots"]["guest"] or block.get("filtered") is not False
                    or any(block["values"].get(key) != value for key, value in fields.items())):
                raise RuntimeError("Partner controls need an idle guest and a closed practice menu")
    finally:
        io.cursor.close()
    host_ui, guest_ui = paired._ui(seats["host"]), paired._ui(guest)
    if paired.joined(host_ui, guest_ui, require_guest_input=stock_input) != visit:
        raise RuntimeError("Partner options belong to a different Waiting visit")
    return guest_ui


def before(seats, visit, write, *, preserve=lambda _: None):
    admit(seats, visit)
    guest = seats["guest"]
    initial = routes._fetch_settings(guest)
    recovery = {"settings": initial, "changed": False}
    preserve(recovery)
    admit(seats, visit)
    guest.check_stop()
    panel.tap(guest, "plus")
    write("partners-initial", panel.screen(guest, "joined-one-stop", ONE))
    recovery["changed"] = True
    for button in ("right", "down", "left"):
        panel.tap(guest, button)
    write("partners-set", panel.screen(guest, "joined-two-attack", TWO))
    panel.tap(guest, "b")
    admit(seats, visit)
    base = panel.pair(guest, (0, 4, 5))
    until = time.monotonic() + 12
    while time.monotonic() < until:
        guest.check_stop()
        after = panel.pair(guest, (0, 4, 5))
        if any(delta > 0 for delta in panel.changed_damage(base, after).values()):
            break
    else:
        raise RuntimeError("two native partners were present but no attack dealt damage")
    write("partners-exchange", {"before":base,"after":after,"still":str(guest.shot("joined-live-strip"))})
    panel.tap(guest, "plus")
    write("partners-reopened", panel.screen(guest, "joined-panel-over-strip", TWO))
    panel.tap(guest, "b")
    admit(seats, visit)
    write("partners-strip-return", {"still":str(guest.shot("joined-strip-returned"))})
    return initial


def after(seats, visit, initial, write):
    admit(seats, visit)
    guest = seats["guest"]
    panel.tap(guest, "plus")
    # After a stock match the focus returns to Partners. Read the actual
    # control before going Down to verify both stored values in the same view.
    write("partners-return-focus", panel.screen(guest, "joined-stock-return", PARTNERS_FOCUS))
    panel.tap(guest, "down")
    write("partners-return-values", panel.screen(guest, "joined-return-two-attack", TWO))
    for button in ("right", "up", "left"):
        panel.tap(guest, button)
    write("partners-restored", panel.screen(guest, "joined-restored-one-stop", ONE))
    panel.tap(guest, "b")
    admit(seats, visit)
    if routes._fetch_settings(guest) != initial:
        raise RuntimeError("joined native partner controls changed TrainingRooms settings")


def recovery_picture(seats, visit, label, write):
    before = admit(seats, visit, stock_input=False)
    guest = seats["guest"]
    time.sleep(.24)
    still = Path(guest.shot(label))
    record = guest.runner._still_record(still) or {}
    after = admit(seats, visit, stock_input=False)
    frame = record.get("frame")
    fields = ("screen", "screen.gen", "input.owner", "input.ready", "dialog")
    raw = still.read_bytes()
    if (record.get("status") not in ("fresh", "same") or record.get("boot") != before["boot"]
            or type(frame) is not int or not before["frame"] <= frame <= after["frame"]
            or record.get("sha256") != sha256(raw).hexdigest()
            or any(before["values"].get(key) != after["values"].get(key) for key in fields)):
        raise RuntimeError("Stock panel recovery focus picture is unavailable")
    distances = panel.caption_distances(BytesIO(raw), CAPTIONS)
    write(label, {"still": str(still), "distance": distances, "sha256": record["sha256"]})
    found = {name for name, distance in distances.items() if distance <= panel.LIMIT}
    if {"one_selected", "two_unselected"} <= found or {"attack_selected", "stop_unselected"} <= found:
        raise RuntimeError("Stock panel recovery values are ambiguous")
    return found


def restore_after_error(seats, visit, initial, write, *, ready):
    guest = seats["guest"]
    found = recovery_picture(seats, visit, "partners-cleanup-focus", write)
    if "leave" not in found:
        ready()
        admit(seats, visit)
        if not initial["changed"]:
            if routes._fetch_settings(guest) != initial["settings"]:
                raise RuntimeError("joined native partner cleanup changed TrainingRooms settings")
            return
        guest.check_stop()
        panel.tap(guest, "plus")
        found = recovery_picture(seats, visit, "partners-cleanup-reopened", write)
    if initial["changed"]:
        if set(TWO_STOP) <= found:
            # Right landed while Partners was still focused. Only its inverse is needed.
            guest.check_stop()
            panel.tap(guest, "left")
        elif not set(ONE) <= found:
            if not set(TWO) <= found:
                if not set(PARTNERS_FOCUS) <= found or "two_unselected" not in found or "stop_unselected" in found:
                    raise RuntimeError("Stock panel recovery focus is unknown")
                guest.check_stop()
                panel.tap(guest, "down")
                found = recovery_picture(seats, visit, "partners-cleanup-behavior", write)
                if not set(TWO) <= found:
                    raise RuntimeError("Stock panel recovery behavior did not qualify")
            for button in ("right", "up", "left"):
                guest.check_stop()
                panel.tap(guest, button)
        found = recovery_picture(seats, visit, "partners-cleanup-restored", write)
        if not set(ONE) <= found:
            raise RuntimeError("Stock panel recovery did not restore one stopped partner")
    if not (set(PARTNERS_FOCUS) <= found or set(TWO) <= found):
        raise RuntimeError("Stock panel recovery can no longer prove the open panel")
    guest.check_stop()
    panel.tap(guest, "b")
    admit(seats, visit)
    if routes._fetch_settings(guest) != initial["settings"]:
        raise RuntimeError("joined native partner cleanup changed TrainingRooms settings")
