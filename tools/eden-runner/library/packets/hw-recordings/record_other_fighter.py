"""Practise the recorded Mario jab link as Luigi after choosing Keep."""
from contextlib import ExitStack
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import file_bytes, index, menu, pair, save, take, training
from record_chain import toggle
from record_drills import change
from record_mismatch import header
from recording_inputs import contact_setup, controls, option
from recording_library import at


def check_attempt(identifier, kinds, before, hit, drill):
    if drill != {"kind": "combo", "id": identifier}:
        raise RuntimeError("The native active drill is not the selected foreign combo")
    for sample in (before, hit):
        if tuple(int(sample["positions"][seat]["kind"]) for seat in (0, 1)) != kinds:
            raise RuntimeError("Keep did not retain both fighters throughout the attempt")
    if float(hit["positions"][1]["dmg"]) <= float(before["positions"][1]["dmg"]):
        raise RuntimeError("The two physical jabs did not damage the CPU")


def jab_contact(before, after, kinds):
    a, b = (before["positions"][i] for i in (0, 1))
    c, d = (after["positions"][i] for i in (0, 1))
    dx = float(b["x"]) - float(a["x"])
    if (tuple(int(v["kind"]) for v in (a, b)) != kinds or tuple(int(v["kind"]) for v in (c, d)) != kinds
            or int(c["frame"]) <= int(a["frame"]) or c["frame"] != d["frame"] or a["frame"] != b["frame"]
            or a["y"] != b["y"] or dx * float(a["lr"]) <= 0 or dx * float(b["lr"]) >= 0
            or any(int(v["status"]) or int(v["situation"]) for v in (a, b))
            or float(d["dmg"]) <= float(b["dmg"])):
        return None
    return abs(dx)


def calibrate_jab(ctx, characters):
    kinds = tuple(routes.fighter_entry(name)["kind"] for name in characters)
    stage = routes.wait_native(ctx, lambda state: state.get("stage") == 0, fresh=("fighters",))["stage"]
    def probe(before, until):
        ctx.press(controls(ctx)["attack"], 133)
        while True:
            after = pair(ctx)
            reach = jab_contact(before, after, kinds)
            if reach is not None:
                return save(ctx, "foreign-jab-calibration", {"characters": characters, "stage_id": stage,
                            "build": ctx.runner.plan["target"]["plugin"], "before": before, "hit": after,
                            "separation": reach, "attack_ms": 133})
            if time.monotonic() >= until or int(after["positions"][0]["status"]) == 0:
                return None
    return contact_setup(ctx, characters, face_target=True, probe=probe)["separation"]


def restore_fighter(ctx, original, cpu, trial):
    current = pair(ctx)["positions"]
    kinds = tuple(int(current[seat]["kind"]) for seat in (0, 1))
    if kinds == (original["kind"], cpu["kind"]):
        return
    if kinds != (trial["kind"], cpu["kind"]):
        raise RuntimeError(f"Unexpected fighter pair before drill checkout: {kinds}")
    change(ctx, 0, original["name"], cpu["kind"])


def record_index_if_present(ctx):
    if file_bytes(ctx, "recording-index.json", missing=True) is not None:
        batch.index_receipt(ctx, "recording-other-fighter")


def other_fighter(ctx, identifier=None, sha256=None):
    # Both paths bind to genuine file bytes, acquired either this session or by its closed-title checkout.
    from record_connections import combo_fixture, focus_combo

    training(ctx)
    identifier = identifier or batch.load(ctx)["roles"]["combo"]
    combo = combo_fixture(ctx, identifier, sha256)
    links = combo["links"]
    if (combo["recorded_on"] != "Mario" or len(links) != 1 or
            (links[0]["from"], links[0]["to"], links[0]["from_shown"]["variant"], links[0]["to_shown"]["variant"])
            != ("jab", "jab", 1, 2)):
        raise RuntimeError("The admitted drill is not the pad-authored Mario Jab 1 to Jab 2")
    raw = file_bytes(ctx, "recording-index.json", missing=True)
    # RecordingIndex::fresh() has empty roles and no drill; an inactive drill is omitted on disk.
    selection = json.loads(raw) if raw is not None else {"active": {"player": None, "cpu": None}}
    if selection.get("drill") == {"kind": "combo", "id": identifier}:
        raise RuntimeError("The combo is already active; selecting it again does not request Fighter Mismatch")
    initial = pair(ctx)
    p1, cpu = (routes.fighter_entry(initial["positions"][seat]["kind"]) for seat in (0, 1))
    luigi = routes.fighter_entry("Luigi")
    with ExitStack() as cleanup, take(ctx, "other-fighter-drill", 240) as cue:
        old_helper = option(ctx, "combo_helper", "ON")
        cleanup.callback(option, ctx, "combo_helper", old_helper)
        old_after = option(ctx, "combo_after", "Keep playing")
        cleanup.callback(option, ctx, "combo_after", old_after)
        old_ask = toggle(ctx, "recording", "Ask before switching fighter", "fighter_prompt", True)
        cleanup.callback(toggle, ctx, "recording", "Ask before switching fighter", "fighter_prompt", old_ask)
        if p1["kind"] != luigi["kind"]:
            cleanup.callback(restore_fighter, ctx, p1, cpu, luigi)
            change(ctx, 0, "Luigi", cpu["kind"])
        # Set up contact before accepting the drill. A reset afterwards can reset the grade state.
        characters = ("Luigi", cpu["name"])
        reach = calibrate_jab(ctx, characters)
        ready = contact_setup(ctx, characters, face_target=True, measured_reach=reach)
        header(ctx, "before-foreign-drill", False)
        focused = focus_combo(ctx, identifier)
        menu(ctx, **{"list":"recording/page/9/1", "list.count":focused["list.count"],
                     "list.index":focused["list.index"], "recording.page.role":focused["recording.page.role"]})
        ctx.press("a", 88)
        at(ctx, "recording/file", 0)
        menu(ctx, **{"list":"recording/file", "list.index":"0", "list.value":"This becomes the drill"})
        raw = file_bytes(ctx, "recording-index.json", missing=True)
        current = json.loads(raw) if raw is not None else {"active":{"player":None, "cpu":None}}
        if (combo_fixture(ctx, identifier, sha256) != combo or current.get("drill") != selection.get("drill")
                or current["active"] != selection["active"]):
            raise RuntimeError("Combo file or admitted selections changed before activating the drill")
        cleanup.callback(record_index_if_present, ctx)
        ctx.press("a", 88)
        header(ctx, "foreign-drill-prompt", True)
        cue("keep-current-luigi", still=True)
        ctx.press("a", 88)
        header(ctx, "after-foreign-keep", False)
        if menu(ctx)["open"] == "1":
            routes.tr_close(ctx)
        menu(ctx, open="0")
        drill = index(ctx)["drill"]
        if drill != {"kind":"combo", "id":identifier} or combo_fixture(ctx, identifier, sha256) != combo:
            raise RuntimeError("The kept drill differs from the qualified combo before the attack")
        cue("foreign-drill-ready", still=True)
        attack = controls(ctx)["attack"]
        ctx.play("two-jabs-" + attack, among=("two-jabs-a", "two-jabs-x", "two-jabs-y"))
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            hit = pair(ctx)
            if float(hit["positions"][1]["dmg"]) > float(ready["positions"][1]["dmg"]):
                break
        else:
            raise RuntimeError("Luigi's two-jab attempt did not make native contact")
        check_attempt(identifier, (luigi["kind"], cpu["kind"]), ready, hit, drill)
        time.sleep(.65)  # The original combo grade row lets the two-hit grade settle here.
        cue("foreign-drill-grade", still=True)
    restored = pair(ctx)
    if any(int(restored["positions"][seat]["kind"]) != original["kind"] for seat, original in enumerate((p1, cpu))):
        raise RuntimeError("Original fighter roster was not restored")
    after = index(ctx)
    if after["active"] != selection["active"] or after["drill"] != drill:
        raise RuntimeError("The grade changed the active recording roles or lost the drill")
    return save(ctx, "foreign-drill-proof", {"id": identifier, "name": combo["name"], "recorded_on": "Mario",
                "kept": "Luigi", "grade_link": links[0], "before": ready, "hit": hit, "original_roster": initial,
                "restored_roster": restored, "index_before": selection, "index_preclose": after,
                "restore": "recording-index.json baseline at title close",
                "review": "At keep-current-luigi confirm Fighter Mismatch and Keep. At foreign-drill-ready and "
                          "foreign-drill-grade read the named Mario combo and its actual 1-link attempt on Luigi."})

