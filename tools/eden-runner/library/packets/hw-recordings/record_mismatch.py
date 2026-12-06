
"""Keep, cancel and Switch on a verified native Fighter Mismatch prompt."""
from contextlib import contextmanager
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
from record_chain import temporary_toggle
from record_drills import change, roster_checkout
from record_playback import load_owned_macro, temporary_loop
from recording_inputs import require_roster, restore_on_exit, training_epoch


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
    matched = distance <= limit
    if present is not None and matched != present:
        raise RuntimeError(f"{label}: expected header={present}, observed distance {distance}")
    return matched


@contextmanager
def mismatch_prompt(ctx, player_id, label, observe):
    def qualify(*, playback=False):
        state = observe(playback=playback)
        if state["open"] != "0" or index(ctx)["active"]["player"] != player_id:
            raise RuntimeError("Fighter Mismatch lost its native donor or gameplay surface")

    def confirm_prompt():
        qualify()
        require_roster(ctx, "Link", "Ryu")
        header(ctx, label + "-before-answer", True)
        qualify()

    def retire():
        qualify(playback=True)
        if header(ctx, label + "-pending-check", None):
            confirm_prompt()
            ctx.press("b", 100)
            header(ctx, label + "-pending-cancelled", False)
        menu(ctx, **{"playback.indicator": ""})
        qualify()

    qualify()
    require_roster(ctx, "Link", "Ryu")
    header(ctx, label + "-before-play", False)
    qualify()
    with restore_on_exit(retire, "Fighter Mismatch prompt"):
        ctx.play("play-player")
        header(ctx, label + "-prompt", True)
        yield confirm_prompt


def mismatch(ctx):
    training(ctx)
    player_id = batch.load(ctx)["roles"]["player"]
    if index(ctx)["active"]["player"] != player_id:
        raise RuntimeError("Native active P1 recording is not this session's Pikachu fixture")
    before = require_roster(ctx, "Pikachu", "Link")
    macro, _ = load_owned_macro(ctx, player_id)
    if macro["start"]["fighter_kind"] != before[0]:
        raise RuntimeError("Run-owned mismatch donor is not the recorded Pikachu")
    with (training_epoch(ctx) as observe,
          restore_on_exit(lambda: batch.index_receipt(ctx, "recording-mismatch"), "Index receipt"),
          temporary_loop(ctx, "player", 1),
          temporary_toggle(ctx, "fighters_stages", "Player Swapping", "trio_practice", False),
          temporary_toggle(ctx, "recording", "Ask before switching fighter", "fighter_prompt", True),
          roster_checkout(ctx, choices=(("Link",), ("Ryu",)), observe=observe)):
        change(ctx, 1, "Ryu", before, observe)
        change(ctx, 0, "Link", require_roster(ctx, "Pikachu", "Ryu"), observe)
        return probe_choices(ctx, player_id, observe)


def probe_choices(ctx, player_id, observe):
    with take(ctx, "mismatch-cancel", 45) as cue:
        cue("strip-before")
        with mismatch_prompt(ctx, player_id, "cancel", observe) as confirm:
            cue("prompt-strip-hidden", still=True)
            confirm()
            ctx.press("b", 100)
            header(ctx, "after-cancel", False)
            cue("strip-back")
        cancel = menu(ctx, **{"playback.indicator":""})
        require_roster(ctx, "Link", "Ryu")
        cancelled = pair(ctx)
    choices = {}
    for choice, name in (("keep", "Link"), ("switch", "Pikachu")):
        expected = routes.fighter_entry(name)["kind"]
        with take(ctx,"mismatch-"+choice,60) as cue, mismatch_prompt(ctx, player_id, choice, observe) as confirm:
            cue("prompt")
            confirm()
            if choice == "switch":
                ctx.press("down",88)
                confirm()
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
            require_roster(ctx, name, "Ryu")
            cue("native-fighter")
            choices[choice] = observed
    return save(ctx,"mismatch-fighters",{"cancel":cancel,"cancelled":cancelled,"choices":choices})
