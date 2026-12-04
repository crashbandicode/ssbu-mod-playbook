"""Native read-only ItemManager observations and optional Eden module metadata."""
import hashlib
import json
from pathlib import Path
import re
import struct
import time
import routes

DATA = re.compile(r"^\[Bridge\] peek_data addr=(0x[\da-f]+) hex=([\da-f]+) frame=(\d+) wall=(\d+)$")
REPLY = re.compile(r"^\[Bridge\] req peek result=ok addr=(0x[\da-f]+) rel=\S+ len=(\d+) frame=(\d+) wall=(\d+)$")
MAIN = "21450c647b8c5940ed5b68218ea128fd3c5d597d000000000000000000000000"


def reads(ctx, requests):
    cursor=routes.LogCursor(routes.instance_path(ctx,"bridge_log"),hold=False)
    data, out = {}, {}
    try:
        routes.bridge_v2(ctx, *requests)
        deadline = time.monotonic()+4
        while time.monotonic()<deadline:
            ctx.check_stop()
            for line in cursor.read():
                if cursor.rotations or routes.state_gate.BOUNDARY.search(line):
                    raise RuntimeError("Bridge epoch changed")
                if line.startswith("[Bridge] req peek result=refused"):
                    raise RuntimeError(line)
                if hit:=DATA.fullmatch(line):
                    addr, raw, frame, wall = hit.groups()
                    data[(addr,frame,wall)] = raw
                if hit:=REPLY.fullmatch(line):
                    addr, count, frame, wall = hit.groups()
                    match=[raw for (a,f,w),raw in data.items() if a==addr and f==frame and
                           0<=int(wall)-int(w)<=1 and len(raw)==2*int(count)]
                    if len(match)==1:
                        out[int(addr,16)]={"hex":match[0],"frame":int(frame),"wall":int(wall)}
                    if len(out)==len(requests):
                        return out
            time.sleep(.02)
    finally:
        cursor.close()
    raise RuntimeError(f"Expected {len(requests)} paired peek replies, received {list(out)}")


def raw(row):
    return bytes.fromhex(row["hex"])


def address(value):
    return value>0x100000000 and value<0x8000000000 and value%8==0


def attest(ctx):
    main=[m for m in ctx.call("modules.list")["modules"] if m["name"]=="main"]
    if len(main)!=1 or main[0]["build_id"].lower()!=MAIN:
        raise RuntimeError(f"Exact main identity refused: {main}")
    return main[0]


# Unhooked callee body, bytes 16..63 of stock 13.0.5 lockon_create's 64-byte
# guard (Training Rooms data/tables/sites_lockon.CALLEES.tsv). Compare the
# same bounded module-relative read on both backends before following pointers.
FACTORY_TAIL_SHA256 = "bc9a79b6e3c8593453926914d283b1886d5c3fb731426ed2b69ddb32e2ed54be"


def attest_factory(ctx):
    [reply] = reads(ctx, ("peek main+0x15db0c0 48",)).values()
    body = raw(reply)
    observed = hashlib.sha256(body).hexdigest()
    if len(body) != 48 or observed != FACTORY_TAIL_SHA256:
        raise RuntimeError("Native 13.0.5 item factory guard differs")
    return {"relative_address":"main+0x15db0c0","length":len(body),"sha256":observed}


def snapshot(ctx):
    [bounds] = reads(ctx,("chain main+0x52c4070 +0x28 16",)).values()
    begin,end=struct.unpack("<2Q",raw(bounds))
    if begin==end:
        return {"bounds":bounds,"items":[]}
    if not(address(begin) and address(end) and begin<end<=begin+16*8):
        raise RuntimeError(f"Invalid or out-of-scope item vector: {begin:#x} {end:#x}")
    vector=reads(ctx,(f"peek {begin:#x} {end-begin}",))[begin]
    objects=struct.unpack("<"+"Q"*((end-begin)//8),raw(vector))
    if any(not address(obj) for obj in objects) or len(set(objects))!=len(objects):
        raise RuntimeError(f"Invalid objects in active vector: {objects}")
    records=reads(ctx,[f"peek {obj+0x08:#x} 8" for obj in objects]+
                       [f"peek {obj+0x250:#x} 24" for obj in objects])
    items=[]
    for obj in objects:
        header, owners = records[obj+8], records[obj+0x250]
        iid,kind=struct.unpack("<2I",raw(header))
        owner_words=[struct.unpack_from("<I",raw(owners),offset)[0] for offset in (0,0x14)]
        items.append({"obj":obj,"id":iid,"kind":kind,"owner_words":owner_words,"header":header,"owners":owners})
    return {"bounds":bounds,"vector":vector,"items":items}


def plugin_symbol(ctx, field):
    pin = json.loads(Path(__file__).with_name("native-symbols.json").read_bytes())
    if pin["nro_sha256"] != ctx.runner.plan["target"]["plugin"]["nro_sha256"]:
        raise RuntimeError("Native symbol does not belong to the nominated NRO")
    modules = [m for m in ctx.call("modules.list")["modules"]
               if m.get("build_id", "").lower() == pin["plugin_build_id"]]
    if len(modules) != 1:
        raise RuntimeError(f"Paired release module unavailable for native observation: {modules}")
    module = modules[0]
    offset = pin[field]
    return {"module": module, "offset": offset, "address": int(module["base"], 16) + offset}


def wait_stock_admission(ctx):
    binding = plugin_symbol(ctx, "input_owners_offset")
    address = binding["address"]
    deadline = time.monotonic() + 5
    records = []
    while time.monotonic() < deadline:
        ctx.check_stop()
        [reply] = reads(ctx, (f"peek {address:#x} 1",)).values()
        owners, = raw(reply)
        records.append({**reply, "owners": owners})
        if owners & ~2 == 0:
            return {**binding, "samples": records}
        time.sleep(.10)
    raise RuntimeError(f"Native input-owner byte remained blocking: {records}")
