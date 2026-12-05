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


def before(seats, visit, write):
    admit(seats, visit)
    guest = seats["guest"]
    initial = routes._fetch_settings(guest)
    panel.tap(guest, "plus")
    write("partners-initial", panel.screen(guest, "joined-one-stop", ONE))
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
    write("partners-return-focus", panel.screen(guest, "joined-stock-return", ("leave","partners_selected")))
    panel.tap(guest, "down")
    write("partners-return-values", panel.screen(guest, "joined-return-two-attack", TWO))
    for button in ("right", "up", "left"):
        panel.tap(guest, button)
    write("partners-restored", panel.screen(guest, "joined-restored-one-stop", ONE))
    panel.tap(guest, "b")
    admit(seats, visit)
    if routes._fetch_settings(guest) != initial:
        raise RuntimeError("joined native partner controls changed TrainingRooms settings")
