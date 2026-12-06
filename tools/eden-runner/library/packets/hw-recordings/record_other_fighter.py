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
from record_connections import combo_fixture, focus_combo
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


def restore_fighter(ctx, original, cpu, trial):
    current = pair(ctx)["positions"]
    kinds = tuple(int(current[seat]["kind"]) for seat in (0, 1))
    if kinds == (original["kind"], cpu["kind"]):
        return
    if kinds != (trial["kind"], cpu["kind"]):
        raise RuntimeError(f"Unexpected fighter pair before drill checkout: {kinds}")
    change(ctx, 0, original["name"], cpu["kind"])


def restore_pair(ctx, original):
    current = [int(body["kind"]) for _, body in sorted(pair(ctx)["positions"].items())]
    for seat, fighter in enumerate(original):
        if current[seat] != fighter["kind"]:
            change(ctx, seat, fighter["name"], current[1-seat])
            current[seat] = fighter["kind"]


def record_index_if_present(ctx):
    if file_bytes(ctx, "recording-index.json", missing=True) is not None:
        batch.index_receipt(ctx, "recording-other-fighter")


def focus_drill_action(ctx, identifier, sha256, combo, selection):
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


def verify_fighter_choice(choice, before, after, recorded, identifier, drill, swapping):
    players = [int(body[0]["kind"]) for body in (before["positions"], after["positions"])]
    if choice not in ("keep", "switch") or players[0] == recorded:
        raise RuntimeError("The starting player must differ from the recorded fighter")
    expected = players[0] if choice == "keep" else recorded
    if players[1] != expected or int(before["positions"][1]["kind"]) != int(after["positions"][1]["kind"]):
        raise RuntimeError("The native fighter pair does not match the selected mismatch answer")
    if any(int(after["positions"][seat]["frame"]) <= int(before["positions"][seat]["frame"]) for seat in (0, 1)):
        raise RuntimeError("Both native fighter samples must advance after the answer")
    if swapping != [0, 1] or drill != {"kind": "combo", "id": identifier}:
        raise RuntimeError("The drill selection or Player Swapping Off setting differs from the trial")


def fighter_choices(ctx):
    from recording_fixtures import MARIO, KIRBY, ORIGINALS
    from record_drills import roster

    training(ctx)
    first = pair(ctx)
    player, cpu = [routes.fighter_entry(first["positions"][seat]["kind"]) for seat in (0, 1)]
    raw = file_bytes(ctx, "recording-index.json", missing=True)
    selection = json.loads(raw) if raw is not None else {"active": {"player": None, "cpu": None}}
    settings = json.loads(routes._fetch_settings(ctx))["menu"]
    paths = [KIRBY, MARIO]
    if selection.get("drill") == {"kind": "combo", "id": Path(KIRBY).stem}:
        paths.reverse()
    donors = [(Path(path).stem, ORIGINALS[path], combo_fixture(ctx, Path(path).stem, ORIGINALS[path])) for path in paths]
    fighters = [routes.fighter_entry(combo["recorded_on"]) for _, _, combo in donors]
    if player["kind"] in (fighters[0]["kind"], fighters[1]["kind"]):
        raise RuntimeError("This drill needs a player different from both recorded fighters")
    results = {}
    with ExitStack() as restore, take(ctx, "drill-fighter-choices", 240) as cue:
        for page, label, key, enabled in (("fighters_stages", "Player Swapping", "trio_practice", False),
                                          ("recording", "Ask before switching fighter", "fighter_prompt", True)):
            restore.callback(toggle, ctx, page, label, key, bool(settings[key][0]))
            toggle(ctx, page, label, key, enabled)
        restore.callback(restore_pair, ctx, (player, cpu))
        restore.callback(record_index_if_present, ctx)
        for choice, (identifier, digest, combo), fighter in zip(("keep", "switch"), donors, fighters, strict=True):
            before = pair(ctx)
            focus_drill_action(ctx, identifier, digest, combo, selection)
            if json.loads(routes._fetch_settings(ctx))["menu"]["trio_practice"] != [0, 1]:
                raise RuntimeError("Player Swapping must be Off before activating either drill")
            ctx.press("a", 88)
            header(ctx, choice + "-drill-mismatch", True)
            if choice == "switch":
                ctx.press("down", 88)
            cue(choice + "-answer")
            ctx.press("a", 88)
            if choice == "switch":
                header(ctx, choice + "-drill-answered", False)
            if menu(ctx)["open"] == "1":
                routes.tr_close(ctx)
            expected = player["kind"] if choice == "keep" else fighter["kind"]
            roster.settled(ctx, [expected, cpu["kind"]])
            after = pair(ctx)
            observed = index(ctx)
            swapping = json.loads(routes._fetch_settings(ctx))["menu"]["trio_practice"]
            verify_fighter_choice(choice, before, after, fighter["kind"], identifier, observed.get("drill"), swapping)
            if observed["active"] != selection["active"] or combo_fixture(ctx, identifier, digest) != combo:
                raise RuntimeError("Answering Fighter Mismatch changed another recording selection or the combo")
            cue(choice + "-native-pair")
            results[choice] = {"id": identifier, "combo_sha256": digest, "recorded_on": combo["recorded_on"],
                               "before": before, "after": after, "swapping": swapping, "drill": observed["drill"]}
            selection = observed
    returned = pair(ctx)
    final = json.loads(routes._fetch_settings(ctx))["menu"]
    if ([int(returned["positions"][i]["kind"]) for i in (0, 1)] != [player["kind"], cpu["kind"]]
            or any(final[key] != settings[key] for key in ("fighter_prompt", "trio_practice"))):
        raise RuntimeError("The original fighter pair and options did not return")
    return save(ctx, "drill-fighter-choice-proof", {"choices": results, "restored": returned,
                "capture": json.loads((Path(ctx.row_dir)/"drill-fighter-choices-take.json").read_bytes()),
                "index_checkout": "restore the original recording index after title close"})


def other_fighter(ctx, identifier=None, sha256=None):
    # Both paths bind to genuine file bytes, acquired either this session or by its closed-title checkout.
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
        ready = contact_setup(ctx, ("Luigi", cpu["name"]), face_target=True)
        header(ctx, "before-foreign-drill", False)
        focus_drill_action(ctx, identifier, sha256, combo, selection)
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

