"""Cloud's gauge after a native Load, with an independently owned disposable numbered Save."""
from contextlib import contextmanager
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import copy
import hashlib
from io import BytesIO
import json
from pathlib import PurePosixPath
import time

from PIL import Image

import console_fixtures
import native
import routes
from physical_bridge import atomic_json
from predicates import require
from save_support import NUMBERED_PATH, claim, ledger, near_pose, observed_file, reserve, reserve_numbered, session_path


def index(ctx, *, expected_boot=None, until=None):
    raw = observed_file(ctx, "recording-index.json", allow_absent=True, expected_boot=expected_boot, until=until)
    return json.loads(raw) if raw else {}


def saves(ctx):
    baseline = ledger(ctx,"parity-session.json")["file_inventory"]
    combined = {**baseline,**ledger(ctx,"parity-owned-files.json")}
    result = {}
    for path, digest in combined.items():
        p = PurePosixPath(path)
        if p.parent.as_posix() != "saves" or p.suffix != ".json":
            continue
        raw = observed_file(ctx,path)
        require(hashlib.sha256(raw).hexdigest() == digest, "save changed since its inventory: "+path)
        result[p.stem] = json.loads(raw)
    return result


def next_save(records):
    names = {doc["name"] for doc in records.values()}
    n = 1
    while "Save "+str(n) in names:
        n += 1
    stem = f"save-{n}"
    suffix = 2
    while stem in records:
        stem = f"save-{n}-{suffix}"
        suffix += 1
    return stem


def order(records, recent):
    # The catalog is initially ordered by lowercase name and ID. The native
    # menu then keeps the listed hot IDs once and stably sorts the rest by name.
    hot = list(dict.fromkeys(key for key in recent if key in records))
    cold = sorted(set(records) - set(hot), key=lambda key: (records[key]["name"].lower(), key))
    return hot + sorted(cold, key=lambda key: records[key]["name"])


def save_crumb(ctx, menu, label):
    path = ctx.shot(label)
    raw = Path(path).read_bytes()
    receipt = ctx.runner._still_record(path)
    require(receipt and receipt.get("status") == "fresh"
            and receipt.get("boot") == menu.block["boot"]
            and receipt.get("sha256") == hashlib.sha256(raw).hexdigest(), "Save title still is not fresh on this boot")
    with Image.open(BytesIO(raw)) as source:
        require(source.width * 9 == source.height * 16, "Save title requires a 16:9 game still")
        frame = source.convert("RGB").resize((1280, 720), Image.Resampling.BOX)
    crumb = routes._ink(frame.crop((50, 103, 1225, 124)))
    require(crumb is not None, "native Save breadcrumb is unreadable")
    return crumb


def binding(ctx, records, target, enable, *, unread=None, require_unbound=False, boot=None,
            remember=None, crumb=None, prove_open=False):
    current = index(ctx)
    wanted = target if enable else None
    if current.get("bound_save") == wanted:
        return
    if not enable:
        require(current.get("bound_save") == target, "another save is bound")
    else:
        if require_unbound:
            require(current.get("bound_save") is None, "another save is bound")
        if (prove_open or crumb is None) and set(records) - {current.get("bound_save")} != {target}:
            # Bind Off identifies a file only if every other candidate is excluded.
            raise RuntimeError("Cannot identify the open Save before changing its binding")
    recent = current.get("hot", {}).get("save", [])
    if unread is not None:
        # A successful numbered Save adds its ID to the native hot list even
        # if the bridge never delivers readable bytes. Only its hot position
        # is known, so never try to insert it into the name-sorted tail.
        require(unread in recent and unread not in records, "unread scratch Save is missing from the hot list")
        records = {**records, unread: None}
    keys = order(records, recent)
    require(target in keys, "the nominated save is not in the admitted catalog")
    target_position = keys.index(target)
    routes.tr_open(ctx,page="recording")
    menu = native.menu(ctx)
    require(boot is None or menu.block["boot"] == boot, "Training boot changed before Save binding input")
    def position(m):
        require(m.values.get("list") == "recording/page/8/0" and
                int(m.values["list.count"]) == len(keys),"ordinary native Save list does not match inventory")
        return int(m.values["list.index"])
    pos = position(menu)
    for _ in range(len(keys)+1):
        if pos == target_position:
            break
        menu = native.tap_menu(ctx,menu,"main-menu-up" if pos > target_position else "main-menu-down")
        pos = position(menu)
    require(pos == target_position,"could not focus the nominated save")
    menu = native.tap_menu(ctx,menu,"tap-a1")
    fields = {"list": "recording/file", "list.index": "0", "list.value": "Off" if enable else "On"}
    if prove_open and menu.values.get("list.count") != "5":
        raise RuntimeError("Cannot identify the open Save before changing its binding")
    if prove_open or remember is not None or crumb is not None or unread is not None:
        fields["list.count"] = "5"
    require(all(menu.values.get(key) == value for key, value in fields.items()), "binding menu mismatch")
    if remember is not None:
        remember(save_crumb(ctx, menu, "original-bound-save-title"))
    elif crumb is not None:
        require(save_crumb(ctx, menu, "original-save-before-rebind") == crumb,
                "Cannot identify the original Save from its native title")
    verified = index(ctx)
    if prove_open and verified.get("bound_save") != current.get("bound_save"):
        raise RuntimeError("Cannot identify the open Save before changing its binding")
    require(verified == current, "the recording index changed while focusing the Save binding")
    fresh = native.menu(ctx)
    require(fresh.block["boot"] == menu.block["boot"] and fresh.values.get("ack") == menu.values.get("ack")
            and all(fresh.values.get(key) == value for key, value in fields.items()),
            "Save binding focus changed before input")
    ctx.check_stop()
    native.tap_menu(ctx,fresh,"main-menu-right" if enable else "main-menu-left")
    routes.tr_close(ctx)
    require(index(ctx).get("bound_save") == wanted,"native binding readback differs")


def restore_numbered_binding(ctx, records, original, scratch, boot, save_attempted, before_unbind, crumb):
    require(native.menu(ctx).block["boot"] == boot, "Training boot changed before Save binding checkout")
    bound = index(ctx, expected_boot=boot).get("bound_save")
    require(bound in (original, scratch, None), "another Save owns the binding during checkout")
    if bound == original:
        return
    unread = None
    if bound == scratch:
        require(save_attempted, "the reserved Save was bound before its Save input")
        if scratch not in records:
            unread = scratch
        if before_unbind is not None:
            before_unbind()
        binding(ctx, records, scratch, False, unread=unread, boot=boot)
    if original is not None:
        require(crumb is not None, "original Save title was not captured before unbinding")
        binding(ctx, records, original, True, unread=unread, require_unbound=True, boot=boot, crumb=crumb)
    require(index(ctx, expected_boot=boot).get("bound_save") == original, "original Save binding did not return")


NUMBERED_RECEIPT = "parity-numbered-save.json"
NUMBERED_ROLES = ("player", "cpu")


def numbered_slots(raw):
    slots = json.loads(raw)
    if (not isinstance(slots, dict) or slots.keys() != set(NUMBERED_ROLES)
            or any(not isinstance(table, list) or len(table) != 5
                   or any(not isinstance(record, dict) or type(record.get("fighter_kind")) is not int
                          for record in table) for table in slots.values())):
        raise RuntimeError("Native numbered Save slots are unconfirmed")
    return slots


def numbered_target(ctx, *, chords=False):
    """Admit an empty numbered slot or an exact prior capture from this boot."""
    boot = native.menu(ctx).block["boot"]
    settings = native.settings(ctx)
    bits = settings.get("save_state_slot")
    if (not isinstance(bits, list) or len(bits) != 5
            or any(type(bit) is not int or bit not in (0, 1) for bit in bits) or sum(bits) != 1):
        raise RuntimeError("The native numbered Save slot is not identified")
    if chords:
        for key, buttons in (("save_state_save", {6, 9}), ("save_state_load", {6, 8})):
            if settings.get(key) != [int(i in buttons) for i in range(16)]:
                raise RuntimeError(f"Unexpected native chord binding for {key}")
    slot = bits.index(1)
    raw = observed_file(ctx, NUMBERED_PATH, allow_absent=True, expected_boot=boot)
    digest = hashlib.sha256(raw).hexdigest() if raw is not None else None
    admitted = ledger(ctx, "parity-session.json")["file_inventory"].get(NUMBERED_PATH)
    receipt = ledger(ctx, NUMBERED_RECEIPT)
    if receipt or digest != admitted:
        if digest is None or receipt != {"boot": boot, "slot": slot, "sha256": digest}:
            accepted = receipt.get("sha256") if isinstance(receipt, dict) else None
            if digest is not None and digest not in (admitted, accepted):
                console_fixtures.protect_collision(routes.fixture_directory(ctx), NUMBERED_PATH, digest)
            raise RuntimeError(f"Numbered Save slot {slot + 1} changed outside this boot's owned capture")
    elif raw is not None:
        slots = numbered_slots(raw)
        for role in NUMBERED_ROLES:
            if slots[role][slot]["fighter_kind"] != -1:
                raise RuntimeError(f"Numbered Save slot {slot + 1} is occupied for {role}")
    return boot, slot, raw


def confirm_numbered_write(ctx, target, expected):
    """Record ownership only after the writer publishes the exact two-role capture."""
    boot, slot, before = target
    original = numbered_slots(before) if before is not None else None
    deadline = time.monotonic() + 8
    while True:
        ctx.check_stop()
        raw = observed_file(ctx, NUMBERED_PATH, allow_absent=True, expected_boot=boot)
        if raw is not None:
            slots = numbered_slots(raw)
            if all(slots[role][slot] == expected[role] for role in NUMBERED_ROLES):
                for role in NUMBERED_ROLES:
                    for sibling, record in enumerate(slots[role]):
                        if sibling == slot:
                            continue
                        if original is None:
                            require(record["fighter_kind"] == -1, "unexpected new numbered Save in another slot")
                        else:
                            require(record == original[role][sibling], "another numbered Save slot changed")
                require(native.menu(ctx).block["boot"] == boot, "Training boot changed during numbered Save")
                receipt = {"boot": boot, "slot": slot, "sha256": hashlib.sha256(raw).hexdigest()}
                atomic_json(session_path(ctx, NUMBERED_RECEIPT), receipt)
                return receipt
        if time.monotonic() >= deadline:
            raise RuntimeError("Numbered Save writer did not publish the qualified two-role payload")
        time.sleep(.08)


def wait_numbered_binding(ctx, scratch, boot):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        ctx.check_stop()
        bound = index(ctx, expected_boot=boot, until=deadline).get("bound_save")
        if time.monotonic() >= deadline:
            break
        if bound == scratch:
            return
        require(bound is None, "native Save did not bind the reserved name: another Save owns the binding")
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(.08, remaining))
    raise RuntimeError("native Save did not bind the reserved name within eight seconds")


@contextmanager
def numbered_save(ctx, records, original, *, before_unbind=None, prepare=None, after_chord=None):
    """Reserve a temporary numbered Save and restore its starting native binding."""
    scratch = next_save(records)
    path = f"saves/{scratch}.json"
    reserve(ctx, path, transaction_files=True)
    require(index(ctx).get("bound_save") == original, "a numbered Save is still bound or the original binding changed")
    target = numbered_target(ctx, chords=True)
    boot = target[0]
    if original is not None:
        require(original in records, "original binding is not in the admitted Save catalog")
        names = [" ".join(doc["name"].casefold().split()) for doc in records.values()]
        names.append("save " + scratch.split("-")[1])
        original_label = " ".join(records[original]["name"].casefold().split())
        require(original_label and names.count(original_label) == 1,
                "Cannot identify the original Save for later rebinding")
    needs_preparation = original is not None or prepare is not None
    if needs_preparation:
        reserve_numbered(ctx, boot=boot)
    unbind_attempted = save_attempted = binding_wait_started = binding_observed = False
    crumb = None

    def arm_save():
        nonlocal save_attempted
        save_attempted = True

    def remember(title):
        nonlocal crumb
        crumb = title

    try:
        if original is not None:
            unbind_attempted = True
            binding(ctx, records, original, False, boot=boot, remember=remember)
        if prepare is not None:
            prepare()
        if needs_preparation:
            reserve(ctx, path, transaction_files=True)
            require(numbered_target(ctx, chords=True) == target, "Numbered Save target changed before dispatch")
        reserve_numbered(ctx, boot=boot)
        require(index(ctx, expected_boot=boot).get("bound_save") is None, "a numbered Save is still bound")
        ctx.check_stop()
        chord(ctx, "down", before_direction=arm_save)
        if after_chord is not None:
            after_chord()
        binding_wait_started = True
        wait_numbered_binding(ctx, scratch, boot)
        binding_observed = True
        raw = observed_file(ctx, path)
        digest = claim(ctx, path, raw)
        doc = json.loads(raw)
        require(isinstance(doc, dict) and isinstance(doc.get("name"), str), "invalid native numbered Save")
        confirm_numbered_write(ctx, target, doc)
        records[scratch] = doc
        yield scratch, digest
        require(observed_file(ctx, path) == raw, "disposable Save bytes changed after Load")
    except BaseException as failure:
        if unbind_attempted or save_attempted:
            try:
                if save_attempted and not binding_observed:
                    if binding_wait_started:
                        raise RuntimeError(f"Numbered Save publication remains unconfirmed: {failure}") from failure
                    # A lost tap reply or failed notice can precede the native writer.
                    # Only observe the reserved binding; a second Down could overwrite it.
                    wait_numbered_binding(ctx, scratch, boot)
                restore_numbered_binding(ctx, records, original, scratch, boot, save_attempted, before_unbind, crumb)
            except Exception as error:
                failure.add_note(f"Save binding awaits terminal checkout: {error}")
                if save_attempted:
                    try:
                        atomic_json(Path(ctx.row_dir) / "numbered-save-terminal-recovery.json",
                                    {"status": "required", "boot": boot, "path": path,
                                     "original_binding": original, "reason": str(error)})
                    except Exception as receipt_error:
                        failure.add_note(f"Could not write the Save recovery receipt: {receipt_error}")
        raise
    else:
        restore_numbered_binding(ctx, records, original, scratch, boot, save_attempted, before_unbind, crumb)


def press(ctx, menu, button):
    # Wait for the physical tap and neutral interval before the next numeric edge.
    ctx.press(button, 88)
    io = routes.BridgePickerIO(ctx)
    deadline = time.monotonic()+6
    while time.monotonic() < deadline:
        current = io.read("tr.menu", max(.01,deadline-time.monotonic()))
        if current.block["boot"] != menu.block["boot"] or current.values.get("open") != "1":
            raise RuntimeError("menu ownership changed during Cloud input")
        if current.values.get("ack") != menu.values["ack"]:
            require(int(current.values["ack"]) == int(menu.values["ack"])+1
                    and current.values.get("ack.result") == "handled","ambiguous Cloud menu input")
            return current
    raise RuntimeError("Cloud menu did not acknowledge "+button)


# The published Buffs::decode pads missing role cells with Natural.
CLOUD_CELL = 6
BUFF_CELLS = 71


def cloud_code(menu):
    cells = menu.get("player_buffs", [])
    return cells[CLOUD_CELL] if len(cells) > CLOUD_CELL else 0


def cloud_value(ctx, wanted):
    before = json.loads(observed_file(ctx,"settings.json"))
    old = cloud_code(before["menu"])
    if old == wanted:
        return
    require(0 <= old <= 101 and 0 <= wanted <= 101,"invalid Limit code")
    routes.tr_goto(ctx,page="saves",path=["player_buffs"])
    menu = native.tap_menu(ctx,native.menu(ctx),"tap-a1")
    require(int(menu.values["editor.sel"]) == routes.fighter_entry("Cloud")["tile"],
            "the native Buffs grid did not open on Cloud")
    menu = native.tap_menu(ctx,menu,"tap-a1")
    # The native editor counts Natural, 0%, …, 100% as 0 through 101.
    # Y can restore an operator's saved default; walk to the original value instead.
    menu = native.tap_menu(ctx, menu, "tap-a1")
    for _ in range(abs(wanted - old)):
        menu = press(ctx, menu, "up" if wanted > old else "down")
    menu = native.tap_menu(ctx, menu, "tap-a1")
    native.tap_menu(ctx, menu, "tap-b1")
    routes.tr_close(ctx)
    expected = copy.deepcopy(before["menu"])
    cells = expected.setdefault("player_buffs", [])
    cells.extend([0] * (BUFF_CELLS - len(cells)))
    cells[CLOUD_CELL] = wanted
    require(json.loads(observed_file(ctx,"settings.json"))["menu"] == expected,
            "Cloud change did not read back in exactly the Player cell")


def chord(ctx, direction, *, before_direction=None):
    ctx.call("input.button",{"button":"zl","state":"press","lease_ms":650})
    try:
        if before_direction is not None:
            before_direction()
        ctx.press(direction, 120)
    finally:
        ctx.call("input.button",{"button":"zl","state":"release","lease_ms":100})


def run(ctx):
    pair = native.P1_CPU
    native.roles(ctx,pair=pair)
    reserve_numbered(ctx)
    docs = saves(ctx)
    original_binding = index(ctx).get("bound_save")
    with native.taking(ctx,"cloud-limit-on-load",420) as (proof,cue):
        original = native.settings(ctx)
        proof["picker_before"] = original["player_character"]
        read = lambda: native.roles(ctx,pair=("Cloud",pair[1]))
        try:
            routes.reach_training(ctx, p1="Cloud", cpu=pair[1], stage="Battlefield")
            read()
            # The stock Training entry writes the current CSS fighter and costume.
            proof["picker_cloud"] = routes._roster_value(
                {"menu": native.settings(ctx)}, "player_character", routes.fighter_entry("Cloud")["kind"])
            native.set_option(ctx,"saves","save_state_enable","toggle",[1,0])
            require(original["save_state_mirroring"] == [1,0,0],"Cloud control requires mirrored placement Off")
            with numbered_save(ctx, docs, original_binding) as (scratch, digest):
                proof["save_sha256"] = digest
                stored = docs[scratch]
                for value in (1,101):
                    cloud_value(ctx,value)
                    pose = read()
                    ctx.stick(.82 if pose[0]["x"] < 0 else -.82,0,540)
                    require(abs(read()[0]["x"]-stored["player"]["x"])>3,"Cloud did not move away")
                    require(index(ctx).get("bound_save")==scratch,"Load binding changed")
                    chord(ctx,"up")
                    deadline = time.monotonic()+8
                    while True:
                        restored = read()
                        try:
                            differences = [near_pose(actor,stored[role]) for actor,role in zip(restored,("player","cpu"))]
                            break
                        except RuntimeError:
                            if time.monotonic() >= deadline:
                                raise
                    proof["samples"][str(value-1)] = {"pair":restored,"restore":differences}
                    cue(f"Cloud Limit {value-1}% after Load")
                    time.sleep(1)
        finally:
            # Only resume from this row's qualified Training menu or native idle.
            native.state(ctx, "tr.menu", {"keyboard":"0"})
            native.state(ctx, "ssbu.ui", {"screen":"training","pause.open":"no"})
            cloud_value(ctx,cloud_code(original))
            native.set_option(ctx,"saves","save_state_enable","toggle",original["save_state_enable"])
            routes.reach_training(ctx, p1=pair[0], cpu=pair[1], stage="Battlefield")
            proof["picker_return"] = native.settings(ctx)["player_character"]
            require(proof["picker_return"] == proof["picker_before"], "the saved Player pick changed")
            native.roles(ctx,pair=pair)
    return proof
