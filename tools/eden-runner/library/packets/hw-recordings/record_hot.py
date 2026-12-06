"""Promote a cold native recording in the popup; verify Y on the same plain list."""
from contextlib import ExitStack
import hashlib
from io import BytesIO
import json
from pathlib import Path
import sys
import time

from PIL import Image
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hot_fixture as fixture
import recording_batch as batch
from hw_recordings import file_bytes, index, popup_tab, save, take, training
from record_file import macros, restore_active
from recording_library import page_order

MACRO_LIST = "recording/popup/8/1"
TARGET = "macro-1"
POPUP = "recording.popup.open"
ROLE = "recording.popup.role"
FOCUS = ("open", POPUP, ROLE, "list", "list.count", "list.index", "list.value")
PARKED = {"open": "0", "place.phase": "idle", "recording.capture.role": "", "playback.indicator": ""}


def check_promotion(before, after, identifier, role, *, active=None):
    expected = [identifier] + [key for key in before["hot"]["macro"] if key != identifier][:4]
    selected = {**before["active"], role: identifier} if active is None else active
    if after["active"] != selected or after["hot"]["macro"] != expected:
        raise RuntimeError(f"Expected {role} active {identifier} and newest five {expected}; got {after}")
    def outside(dictionary, omit):
        return {key: value for key, value in dictionary.items() if key not in omit}

    # Native publish_selection_at re-touches both active roles, including an unchanged role.
    before_used, after_used = (state.get("last_used", {}) for state in (before, after))
    touched = {item for item in selected.values() if item is not None}
    if (outside(before, {"active", "hot", "last_used"}) != outside(after, {"active", "hot", "last_used"})
            or outside(before["hot"], {"macro"}) != outside(after["hot"], {"macro"})
            or outside(before_used, {"macro"}) != outside(after_used, {"macro"})
            or outside(before_used.get("macro", {}), touched) != outside(after_used.get("macro", {}), touched)):
        raise RuntimeError("Macro promotion changed a separate binding")


def stable_y(before, after, first_bytes, last_bytes):
    fields = ("recording.popup.open", "recording.popup.role", "list", "list.count", "list.index", "list.value")
    if (before["list"] != MACRO_LIST or any(before[k] != after[k] for k in fields)
            or first_bytes != last_bytes):
        raise RuntimeError("Plain-popup Y changed the native focus, role or recording index")


def matches(state, fields):
    return all(state.values.get(key) == value for key, value in fields.items())


def same_focus(before, after):
    return matches(after, {key: before.values.get(key) for key in (*FOCUS, "ack", "place.first")})


def plain(state):
    if (not matches(state, {**PARKED, POPUP: "1"}) or state.values.get(ROLE) not in ("player", "cpu")
            or state.values.get("list.value") != ""):
        raise RuntimeError("Native Recording popup is outside its plain list")
    popup_tab(state.values)
    return state


class Popup:
    def __init__(self, ctx, cleanup):
        self.ctx = ctx
        self.io = routes.BridgePickerIO(ctx)
        cleanup.callback(self.io.cursor.close)
        self.anchor = routes._tr_current(self.io, time.monotonic() + 8)
        if not matches(self.anchor, {**PARKED, POPUP: "0"}):
            raise RuntimeError("Recording popup checkout needs idle closed Training")
        self.initial = None
        self.attempted_a = None
        self.attempted_y = None
        self.restored_y = None

    def observe(self, until=None):
        until = time.monotonic() + 8 if until is None else until
        state = routes._tr_current(self.io, until)
        routes.native_picker.same_epoch(self.anchor, state, in_flight=True)
        return state

    def wait(self, condition, label, *, cap=8):
        until = time.monotonic() + cap
        while time.monotonic() < until:
            state = self.observe(until)
            if condition(state):
                return state
            self.ctx.check_stop()
        raise RuntimeError(f"Native Recording popup did not confirm {label}")

    def open(self):
        before = self.observe()
        if not matches(before, {**PARKED, POPUP: "0"}):
            raise RuntimeError("Recording popup was not closed before its opening chord")
        self.ctx.play("record-popup")
        return self.wait(lambda state: matches(state, {POPUP: "1"}) and plain(state), "opening")

    def press(self, before, button, fields, *, on_send=None):
        current = plain(self.observe())
        if not same_focus(before, current):
            raise RuntimeError(f"Native Recording popup refocused before {button.upper()}")
        ack = routes.native_picker.number(current, "ack")
        if on_send is not None:
            on_send(current)
        self.ctx.press(button, 88)

        def confirmed(after):
            seen = routes.native_picker.number(after, "ack")
            if seen == ack:
                if not same_focus(current, after):
                    raise RuntimeError(f"Recording popup changed without its {button.upper()} ACK")
                return False
            if (seen != ack + 1 or after.values.get("ack.result") != "handled"
                    or after.block["rev"] <= current.block["rev"]):
                raise RuntimeError(f"Recording popup {button.upper()} expected one fresh handled ACK")
            return matches(after, fields)

        return self.wait(confirmed, f"{button.upper()} and its handled ACK")

    def show(self, state, list_id):
        role = plain(state).values[ROLE]
        group = list_id.rsplit("/", 1)[0] + "/"
        if not state.values["list"].startswith(group):
            # CPU is confined to the Saves & Macros tab by the native model.
            if role != "player":
                raise RuntimeError("The CPU popup cannot switch Recording tabs")
            state = self.press(state, "r", {ROLE: role, POPUP: "1"})
            if not plain(state).values["list"].startswith(group):
                raise RuntimeError("R did not reach the requested Recording tab")
        if state.values["list"] != list_id:
            state = self.press(state, "right" if list_id.endswith("/1") else "left",
                               {ROLE: role, POPUP: "1", "list": list_id})
        return state

    def focus(self, state, number, count):
        values = plain(state).values
        if int(values["list.count"]) != count or not 0 <= number < count:
            raise RuntimeError("Native popup list differs from the admitted files and the action rows")
        for _ in range(count):
            current = int(state.values["list.index"])
            if current == number:
                return state
            if not 0 <= current < count:
                raise RuntimeError("Native Recording popup focus is outside its list")
            delta = 1 if current < number else -1
            state = self.press(state, "down" if delta == 1 else "up", {
                POPUP: "1", ROLE: values[ROLE], "list": values["list"],
                "list.count": str(count), "list.index": str(current + delta),
            })
        raise RuntimeError("Could not reach the native Recording popup focus")


def identity_distances(source, document):
    size = tuple(document["display_size"])
    if source.width * size[1] != source.height * size[0]:
        raise RuntimeError("Recording popup still is not a full 16:9 game frame")
    frame = source.convert("RGB").resize(size, Image.Resampling.BOX)
    distances = {}
    for name, reference in document["references"].items():
        left, top, right, bottom = reference["box"]
        width = right - left
        mask = [bit == "1" for row in reference["rows"] for bit in f"{int(row, 16):0{width}b}"]
        distances[name] = routes.ink_mismatch(mask, routes._ink(frame.crop((left, top, right, bottom))))
    return distances


def picture_identity(popup, before, label):
    """Qualify the actual native CONNECTIONS macro and enabled start label."""
    refs = Path(__file__).resolve().parent / "refs" / "hot-popup-macro-1.json"
    document = json.loads(refs.read_bytes())
    still = popup.ctx.shot(label)
    raw = Path(still).read_bytes()
    with Image.open(BytesIO(raw)) as source:
        distances = identity_distances(source, document)
    if any(distance > .28 for distance in distances.values()):
        raise RuntimeError(f"Native Recording popup did not show Macro 1 and its enabled start: {distances}")
    after = plain(popup.observe())
    if not same_focus(before, after):
        raise RuntimeError("Native Recording popup changed during its identity still")
    record = popup.ctx.runner._still_record(still) or {}
    frame = record.get("frame")
    if (record.get("status") not in ("fresh", "same") or record.get("boot") != before.block["boot"]
            or type(frame) is not int or not before.block["frame"] <= frame <= after.block["frame"]
            or record.get("sha256") != hashlib.sha256(raw).hexdigest()):
        raise RuntimeError("Recording popup still is outside the fenced native focus frames")
    return after, {"still": str(still), "frame": frame, "boot": record["boot"],
                   "sha256": record["sha256"], "distances": distances}


def promoted(ctx, original, role):
    until = time.monotonic() + 8
    while time.monotonic() < until:
        current = index(ctx)
        if current != original:
            check_promotion(original, current, TARGET, role)
            return current
        ctx.check_stop()
    raise RuntimeError("Native recording index never published Macro 1's promotion")


def restore_place_first(popup, current):
    before = popup.attempted_y
    if before is None:
        return current
    focus = {key: before.values[key] for key in FOCUS}
    first = before.values["place.first"]
    old_ack = routes.native_picker.number(before, "ack")
    if routes.native_picker.number(current, "ack") == old_ack and matches(current, {**focus, "place.first": first}):
        # The dispatch transport may fail before the menu consumes the press. Observe briefly before closing.
        try:
            current = popup.wait(lambda s: routes.native_picker.number(s, "ack") != old_ack, "pending Y", cap=2)
        except RuntimeError:
            current = popup.observe()
            if same_focus(before, current):
                return current
            raise
    if (not matches(current, {**focus, "ack.result": "handled"})
            or routes.native_picker.number(current, "ack") != old_ack + 1):
        raise RuntimeError("Place First cleanup cannot attribute the changed popup to this row's Y")
    if current.values["place.first"] == first:
        current = popup.wait(lambda s: not matches(s, {"ack": str(old_ack + 1), "place.first": first}),
                             "Y's Place First publication")
        if not matches(current, {**focus, "ack": str(old_ack + 1), "ack.result": "handled"}):
            raise RuntimeError("Recording popup changed while settling Place First")
    if current.values["place.first"] != {"0": "1", "1": "0"}[first]:
        raise RuntimeError("Place First changed outside the issued Y")
    restored = popup.press(current, "y", {**focus, "place.first": first})
    popup.restored_y = restored
    popup.attempted_y = None
    return restored


def restore_ordinal(initial, names, original, current):
    ordinal = int(initial["list.index"])
    if initial["list"] != MACRO_LIST:
        return ordinal
    before, after = (page_order(names, state["hot"]["macro"]) + [None] for state in (original, current))
    if int(initial["list.count"]) != len(before) or not 0 <= ordinal < len(before):
        raise RuntimeError("The original popup focus does not identify an admitted macro or New chain")
    return after.index(before[ordinal])


def close_popup(popup, state):
    popup.press(state, "b", {**PARKED, POPUP: "0"})


def close_pending_popup(popup, role=None):
    current = popup.observe()
    if matches(current, {**PARKED, POPUP: "0"}):
        try:
            current = popup.wait(lambda state: matches(state, {POPUP: "1"}), "delayed opening", cap=2)
        except RuntimeError:
            current = popup.observe()
            if matches(current, {**PARKED, POPUP: "0"}):
                return
            raise
    if role is not None and current.values.get(ROLE) != role:
        raise RuntimeError("Recording popup role changed during opening")
    close_popup(popup, plain(current))


def checkout(popup, names, original):
    if popup.initial is None:
        close_pending_popup(popup)
        return

    role = popup.initial.values[ROLE]
    try:
        restore_place_first(popup, popup.observe())
    finally:
        current = popup.observe()
        if matches(current, {POPUP: "1", ROLE: role}):
            close_popup(popup, plain(current))
        elif not matches(current, {**PARKED, POPUP: "0"}):
            raise RuntimeError("Recording popup no longer belongs to this row's checkout")

    native = index(popup.ctx)
    attempted = popup.attempted_a
    if (native == original and attempted is not None
            and routes.native_picker.number(current, "ack") == routes.native_picker.number(attempted, "ack") + 1
            and current.values.get("ack.result") == "handled"):
        native = promoted(popup.ctx, original, role)
    if native != original:
        if attempted is None:
            raise RuntimeError("Recording index changed before the row's activation input")
        check_promotion(original, native, TARGET, role)
        if not matches(popup.observe(), {**PARKED, POPUP: "0"}):
            raise RuntimeError("Recording activation checkout requires idle closed Training")
        restore_active(popup.ctx, original["active"])
        restored = index(popup.ctx)
        check_promotion(native, restored, original["active"]["player"], "player", active=original["active"])
        native = restored

    opened = False
    try:
        state = popup.open()
        opened = True
        initial = popup.initial.values
        if state.values[ROLE] != role:
            raise RuntimeError("Recording popup reopened with a different role")
        state = popup.show(state, initial["list"])
        popup.focus(state, restore_ordinal(initial, names, original, native), int(initial["list.count"]))
    finally:
        if opened:
            current = popup.observe()
            if matches(current, {POPUP: "1", ROLE: role}):
                close_popup(popup, plain(current))
        else:
            close_pending_popup(popup, role)


def hot_five(ctx):
    training(ctx)
    fixture.verify_inventory(batch.originals(ctx))
    admitted = fixture.read_originals(lambda rel: file_bytes(ctx, rel))
    library = admitted["macros"]
    names = {key: macro["name"] for key, macro in library.items()}
    original = admitted["index"]
    save(ctx, "six-recording-admission", {"index": original, "originals": fixture.PINS,
         "lengths": {key: len(macro["frames"]) for key, macro in library.items()}})

    with take(ctx, "recording-hot-five", 240) as cue, ExitStack() as cleanup:
        popup = Popup(ctx, cleanup)
        cleanup.callback(checkout, popup, names, original)
        popup.initial = popup.open()
        role = popup.initial.values[ROLE]
        order = page_order(names, original["hot"]["macro"])
        state = popup.show(popup.initial, MACRO_LIST)
        cold = popup.focus(state, order.index(TARGET), len(order) + 1)
        cue("cold-recording-before-use")
        if index(ctx) != original:
            raise RuntimeError("Recording index changed before activation")
        cold, cold_identity = picture_identity(popup, cold, "cold-recording-before-use")
        selected = popup.press(cold, "a", {key: cold.values[key] for key in FOCUS},
                               on_send=lambda current: setattr(popup, "attempted_a", current))
        after = promoted(ctx, original, role)
        first = popup.focus(selected, 0, len(order) + 1)
        raw = file_bytes(ctx, "recording-index.json")
        if json.loads(raw) != after:
            raise RuntimeError("Recording selections changed before Y")
        cue("new-first-row-before-y")
        first, first_identity = picture_identity(popup, first, "new-first-row-before-y")
        prior = first.values["place.first"]
        last = popup.press(first, "y", {**{key: first.values[key] for key in FOCUS},
                                       "place.first": {"0": "1", "1": "0"}[prior]},
                           on_send=lambda current: setattr(popup, "attempted_y", current))
        now = file_bytes(ctx, "recording-index.json")
        stable_y(first.values, last.values, raw, now)
        cue("same-first-row-after-y")
        last, last_identity = picture_identity(popup, last, "same-first-row-after-y")
    restored_y = popup.restored_y
    if restored_y is None or restored_y.values.get("place.first") != prior:
        raise RuntimeError("No witnessed Place First restoration on the owned recording popup")
    if (macros(ctx) != library or index(ctx)["active"] != original["active"]
            or any(hashlib.sha256(file_bytes(ctx, name)).hexdigest() != pin["sha256"]
                   for name, pin in fixture.PINS.items() if name.startswith("saves/"))):
        raise RuntimeError("Original macro files or active roles differ after checkout")
    batch.index_receipt(ctx, "recording-hot-five")
    capture = json.loads((Path(ctx.row_dir) / "recording-hot-five-take.json").read_bytes())
    history = [{"id": TARGET, "name": names[TARGET], "before": original["hot"]["macro"],
                "after": after["hot"]["macro"], "focus": cold.values}]
    return save(ctx, "recording-hot-proof", {"history": history, "promoted_id":TARGET, "promoted_name":names[TARGET],
                "cold":cold.values, "first":first.values, "after_y":last.values, "before_y_frame":first.block["frame"],
                "after_y_frame":last.block["frame"], "y_index_sha256":hashlib.sha256(now).hexdigest(),
                "identities": {"cold": cold_identity, "first": first_identity, "after_y": last_identity},
                "place_first": {"before": prior, "after": last.values["place.first"],
                                "restored": restored_y.values["place.first"]},
                "y_ack": {"before": first.values["ack"], "after": last.values["ack"],
                          "restored": restored_y.values["ack"], "result": last.values["ack.result"]},
                "hot_after_promotion":after["hot"]["macro"], "capture":capture,
                "checkout":"Closed-title checkout restores the original hot order and index."})
