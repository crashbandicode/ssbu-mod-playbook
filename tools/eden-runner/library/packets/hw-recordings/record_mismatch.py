
"""Keep, cancel and Switch on a verified native Fighter Mismatch prompt."""
import hashlib
import json
import sys
from pathlib import Path
import time

from PIL import Image
import routes
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
from hw_recordings import index, menu, pair, save, take, training
from record_chain import toggle
from record_drills import change


def header(ctx, label, present):
    refs = Path(ctx.runner.base) / "refs"
    metadata = json.loads((refs / "mismatch-references.json").read_bytes())
    masks = {}
    for kind, item in metadata["references"].items():
        f = refs / f"mismatch-{kind}.png"
        if hashlib.sha256(f.read_bytes()).hexdigest() != item["crop_sha256"]:
            raise RuntimeError(f"Wrong physical header reference {kind}")
        with Image.open(f) as img:
            masks[kind] = routes._ink(img)
    limit = metadata["permitted_limit"]
    if routes.ink_mismatch(masks["present"], masks["absent"]) <= limit:
        raise RuntimeError("Same-screen negative erroneously matched the physical Fighter Mismatch header")
    path = ctx.shot(label)
    with Image.open(path) as source:
        frame = source.convert("RGB").resize((1280,720), Image.Resampling.BOX)
    mask = routes._ink(frame.crop(tuple(metadata["roi_1280x720"])))
    distance = routes.ink_mismatch(masks["present"], mask)
    save(ctx, label + "-header", {"still":str(path),"distance":distance,"limit":limit,"expected_present":present})
    if (distance <= limit) != present:
        raise RuntimeError(f"{label}: expected header={present}, observed distance {distance}")


def mismatch(ctx):
    training(ctx)
    player_id = batch.load(ctx)["roles"]["player"]
    if index(ctx)["active"]["player"] != player_id:
        raise RuntimeError("Native active P1 recording is not this session's Pikachu fixture")
    initial = pair(ctx)["positions"]
    p1, cpu = (int(initial[i]["kind"]) for i in (0,1))
    pika, link, ryu = (routes.fighter_entry(n)["kind"] for n in ("Pikachu","Link","Ryu"))
    if (p1,cpu) != (pika,link):
        raise RuntimeError("Expected admitted Pikachu/Link before mismatch")
    old_swap = toggle(ctx,"fighters_stages","Player Swapping","trio_practice",False)
    old_prompt = toggle(ctx,"recording","Ask before switching fighter","fighter_prompt",True)
    change(ctx,1,"Ryu",pika)
    change(ctx,0,"Link",ryu)
    with take(ctx, "mismatch-cancel", 45) as cue:
        header(ctx,"before-prompt",False)
        cue("strip-before")
        ctx.play("play-player")
        header(ctx,"cancel-prompt",True)
        cue("prompt-strip-hidden", still=True)
        ctx.press("b",100)
        header(ctx,"after-cancel",False)
        cue("strip-back")
        cancel = menu(ctx, **{"playback.indicator":""})
        cancelled = pair(ctx)
        if int(cancelled["positions"][0]["kind"]) != link:
            raise RuntimeError("Cancel changed P1")
    choices = {}
    for choice, expected in (("keep",link),("switch",pika)):
        with take(ctx,"mismatch-"+choice,60) as cue:
            ctx.play("play-player")
            header(ctx,choice+"-prompt",True)
            cue("prompt")
            if choice == "switch":
                ctx.press("down",88)
            ctx.press("a",88)
            until = time.monotonic() + 24
            observed = []
            while time.monotonic()<until:
                sample = pair(ctx)
                observed.append(sample)
                p = sample["positions"][0]
                if int(p["kind"]) == expected and (int(p["status"]) in (1,39)
                        or float(sample["positions"][1]["dmg"]) > 0):
                    break
            else:
                raise RuntimeError(f"{choice}: matching fighter and native replay action not observed")
            menu(ctx, **{"playback.indicator":""})
            cue("native-fighter")
            choices[choice] = observed
    result = save(ctx,"mismatch-fighters",{"cancel":cancel,"cancelled":cancelled,"choices":choices})
    change(ctx,1,"Link",pika)
    toggle(ctx,"recording","Ask before switching fighter","fighter_prompt",old_prompt)
    toggle(ctx,"fighters_stages","Player Swapping","trio_practice",old_swap)
    batch.index_receipt(ctx,"recording-mismatch")
    return result
