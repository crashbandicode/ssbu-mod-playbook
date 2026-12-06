"""Cloud's gauge after a native Load, with an independently owned disposable numbered Save."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import copy
import hashlib
import json
from pathlib import PurePosixPath
import time

import native
import routes
from predicates import require
from save_support import claim, ledger, near_pose, observed_file, reserve


def index(ctx):
    raw = observed_file(ctx, "recording-index.json", allow_absent=True)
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
    hot = list(dict.fromkeys(key for key in recent if key in records))
    return hot + sorted((key for key in records if key not in hot),key=lambda key:(records[key]["name"],key))


def binding(ctx, records, target, enable, *, prove_open=False):
    current = index(ctx)
    wanted = target if enable else None
    if current.get("bound_save") == wanted:
        return
    if not enable:
        require(current.get("bound_save") == target, "another save is bound")
    keys = order(records,current.get("hot",{}).get("save",[]))
    routes.tr_open(ctx,page="recording")
    menu = native.menu(ctx)
    def position(m):
        require(m.values.get("list") == "recording/page/8/0" and
                int(m.values["list.count"]) == len(keys),"ordinary native Save list does not match inventory")
        return int(m.values["list.index"])
    pos = position(menu)
    for _ in range(len(keys)+1):
        if pos == keys.index(target):
            break
        menu = native.tap_menu(ctx,menu,"main-menu-up" if pos > keys.index(target) else "main-menu-down")
        pos = position(menu)
    require(pos == keys.index(target),"could not focus the nominated save")
    menu = native.tap_menu(ctx,menu,"tap-a1")
    require(menu.values.get("list")=="recording/file" and menu.values.get("list.index")=="0"
            and menu.values.get("list.value")==("Off" if enable else "On"),"binding menu mismatch")
    if prove_open:
        # The native Save overlay supplies only Bind On/Off, never a file name.
        bound = index(ctx).get("bound_save")
        candidates = set(records) - {bound} if enable else {bound}
        if (bound != current.get("bound_save") or menu.values.get("list.count") != "5"
                or candidates != {target}):
            raise RuntimeError("Cannot identify the open Save before changing its binding")
    native.tap_menu(ctx,menu,"main-menu-right" if enable else "main-menu-left")
    routes.tr_close(ctx)
    require(index(ctx).get("bound_save") == wanted,"native binding readback differs")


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


def chord(ctx, direction):
    ctx.call("input.button",{"button":"zl","state":"press","lease_ms":650})
    try:
        ctx.press(direction, 120)
    finally:
        ctx.call("input.button",{"button":"zl","state":"release","lease_ms":100})


def run(ctx):
    pair = native.P1_CPU
    native.roles(ctx,pair=pair)
    docs = saves(ctx)
    original_binding = index(ctx).get("bound_save")
    scratch = next_save(docs)
    name = f"saves/{scratch}.json"
    reserve(ctx,name)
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
            if original_binding:
                binding(ctx,docs,original_binding,False)
            require(index(ctx).get("bound_save") is None, "a numbered Save is still bound")
            ctx.check_stop()
            chord(ctx,"down")
            deadline = time.monotonic()+8
            while (bound := index(ctx).get("bound_save")) is None and time.monotonic() < deadline:
                ctx.check_stop()
                time.sleep(.08)
            require(bound == scratch, "the native Save selected an unexpected file")
            raw = observed_file(ctx,name)
            proof["save_sha256"] = claim(ctx,name,raw)
            stored = docs[scratch] = json.loads(raw)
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
            require(observed_file(ctx,name)==raw,"the disposable Save changed")
        finally:
            # Only resume from this row's qualified Training menu or native idle.
            native.state(ctx, "tr.menu", {"keyboard":"0"})
            native.state(ctx, "ssbu.ui", {"screen":"training","pause.open":"no"})
            cloud_value(ctx,cloud_code(original))
            bound = index(ctx).get("bound_save")
            if bound not in (original_binding, scratch, None):
                raise RuntimeError("another Save owns the binding during Cloud checkout")
            if bound != original_binding:
                if original_binding:
                    binding(ctx,docs,original_binding,True)
                else:
                    binding(ctx,docs,scratch,False)
            native.set_option(ctx,"saves","save_state_enable","toggle",original["save_state_enable"])
            routes.reach_training(ctx, p1=pair[0], cpu=pair[1], stage="Battlefield")
            proof["picker_return"] = native.settings(ctx)["player_character"]
            require(proof["picker_return"] == proof["picker_before"], "the saved Player pick changed")
            native.roles(ctx,pair=pair)
    return proof
