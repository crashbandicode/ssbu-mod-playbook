"""Guest-only native partner controls across a match in the same two-member room."""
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


def admit(seats, visit):
    if paired.joined(paired._ui(seats["host"]), paired._ui(seats["guest"])) != visit:
        raise RuntimeError("Partner options belong to a different Waiting visit")
    guest = seats["guest"]
    io = routes.BridgePickerIO(guest)
    try:
        for provider, fields in (("tr.menu", {"open":"0", "keyboard":"0"}),
                                 ("tr.practice", {"game":"none", "phase":"idle"})):
            block = io.read(provider, 6).block
            if (block["boot"] != visit["boots"]["guest"] or block.get("filtered") is not False
                    or any(block["values"].get(key) != value for key, value in fields.items())):
                raise RuntimeError("Partner controls need an idle guest and a closed practice menu")
    finally:
        io.cursor.close()


def before(seats, visit, write, *, preserve=lambda _: None):
    admit(seats, visit)
    guest = seats["guest"]
    initial = routes._fetch_settings(guest)
    panel.tap(guest, "plus")
    write("partners-initial", panel.screen(guest, "joined-one-stop", ONE))
    preserve(initial)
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


def restore_after_error(seats, visit, initial, write):
    admit(seats, visit)
    guest = seats["guest"]
    panel.screen(guest, "joined-cleanup-panel-closed", ("leave",), visible=False)
    panel.tap(guest, "plus")
    time.sleep(.24)
    still = str(guest.shot("joined-cleanup-panel-focus"))
    record = guest.runner.still_records.get(still, {})
    if record.get("status") not in ("fresh", "same"):
        raise RuntimeError("Stock panel recovery focus picture is unavailable")
    distances = panel.caption_distances(still, tuple(dict.fromkeys((*ONE, *TWO))))
    found = {name for name, distance in distances.items() if distance <= panel.LIMIT}
    write("partners-cleanup-focus", {"still": still, "distance": distances})
    initial_values = set(ONE) <= found
    if initial_values and set(TWO) <= found:
        raise RuntimeError("Stock panel recovery values are ambiguous")
    if not initial_values:
        if not set(TWO) <= found:
            if not set(PARTNERS_FOCUS) <= found:
                raise RuntimeError("Stock panel recovery focus is unknown")
            panel.tap(guest, "down")
            panel.screen(guest, "joined-cleanup-two-attack", TWO)
        for button in ("right", "up", "left"):
            panel.tap(guest, button)
    write("partners-cleanup-restored", panel.screen(guest, "joined-cleanup-one-stop", ONE))
    panel.tap(guest, "b")
    admit(seats, visit)
    if routes._fetch_settings(guest) != initial:
        raise RuntimeError("joined native partner cleanup changed TrainingRooms settings")
