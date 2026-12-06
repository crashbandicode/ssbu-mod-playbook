"""List and drill a shipped combo, then save the current player's real exchange."""
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
import recording_batch as batch
from hw_recordings import file_bytes, menu, pair, save, take, training
from record_connections import KIRBY_ID, KIRBY_SHA, PAGE, calibrated_combo, check_focus, focus_combo
from record_drills import change, new_name
from record_other_fighter import open_qualified_drill, press_once, read_selection, snapshot
from recording_fixtures import KIRBY
from recording_inputs import contact_setup, controls, focus_option, temporary_option
from recording_library import at, keyboard_cursor, section, type_name


ROW = "recording-shared-combo"
NAME_ROW = "recording-shared-combo-save"


def verify_default(inventory, field, selection):
    if any(path in inventory for path in ("settings.json", "settings.json.bak", "settings.json.tmp")):
        raise RuntimeError("The private baseline already contained settings")
    if inventory.get(KIRBY) != KIRBY_SHA or selection.get("drill") is not None:
        raise RuntimeError("Expected the genuine shared Kirby combo and an empty prior drill")
    if (field.get("open"), field.get("page"), field.get("row_id"),
            field.get("list.value", "").strip(" <>[]")) != ("1", "recording", "combo_helper", "ON"):
        raise RuntimeError("The fresh Recording page did not show Combo helper On")


def verify_created(name, combo, donor, current_fighter, before, selected):
    if (combo.get("name") != name or name == donor["name"] or combo.get("recorded_on") != current_fighter
            or current_fighter == donor["recorded_on"]):
        raise RuntimeError("The newly named file did not record this player's fighter independently of the donor")
    if (selected.get("drill") != {"kind":"combo","id":name}
            or before.get("drill") != {"kind":"combo","id":KIRBY_ID}
            or selected.get("active") != before["active"]):
        raise RuntimeError("The new native file and the active drill or recording roles differ")
    links = combo.get("links", [])
    if len(links) != 1 or (links[0].get("from"), links[0].get("to"),
            links[0].get("from_shown", {}).get("variant"), links[0].get("to_shown", {}).get("variant")) != (
                "jab", "jab", 1, 2):
        raise RuntimeError("The newly saved file does not contain Mario's pad-authored two-jab exchange")


def kinds(sample):
    return tuple(int(sample["positions"][seat]["kind"]) for seat in (0, 1))


def restore_roster(ctx, original, attempted_pairs):
    current = kinds(pair(ctx))
    if current == original:
        return
    if current not in attempted_pairs:
        raise RuntimeError(f"Unexpected fighter pair during shared combo checkout: {current}")
    if current[1] != original[1]:
        change(ctx, 1, routes.fighter_entry(original[1])["name"], current[0])
    if current[0] != original[0]:
        change(ctx, 0, routes.fighter_entry(original[0])["name"], original[1])
    if kinds(pair(ctx)) != original:
        raise RuntimeError("Training did not restore the original fighter pair")


def submit_and_read(ctx, name, donor, current_fighter, prior):
    try:
        type_name(ctx, keyboard_cursor(ctx), name)
    except Exception as error:
        save(ctx, "shared-combo-name", {"requested":name, "status":"unconfirmed", "reason":str(error)})
        raise
    selection = read_selection(ctx)
    actual = selection.get("drill")
    if actual != {"kind":"combo", "id":name}:
        raise RuntimeError(f"Native naming returned a different drill than the reserved destination: {actual}")
    path = f"combos/{actual['id']}.json"
    def validate(created):
        verify_created(name, json.loads(created[path]), donor, current_fighter, prior, read_selection(ctx))
    raw = batch.readback(ctx, (path,), validate=validate)[path]
    return {"id":actual["id"], "sha256":hashlib.sha256(raw).hexdigest(), "file":json.loads(raw)}


def setup_contact(ctx, original, attempted_pairs):
    mario, ryu = (routes.fighter_entry(name)["kind"] for name in ("Mario", "Ryu"))
    attempted_pairs.append((mario, original[1]))
    change(ctx, 0, "Mario", original[1])
    attempted_pairs.append((mario, ryu))
    change(ctx, 1, "Ryu", mario)
    ready = contact_setup(ctx, ("Mario","Ryu"), face_target=True)
    return ready, mario, ryu


def play_jabs(ctx, selected, ready, mario, ryu, cue):
    if kinds(pair(ctx)) != (mario, ryu) or read_selection(ctx) != selected:
        raise RuntimeError("The selected drill or actual fighters changed before contact")
    cue("shared-helper-ready")
    attack = controls(ctx)["attack"]
    ctx.play("two-jabs-" + attack, among=("two-jabs-a", "two-jabs-x", "two-jabs-y"))
    until = time.monotonic() + 4
    while time.monotonic() < until:
        hit = pair(ctx)
        if kinds(hit) != (mario, ryu):
            raise RuntimeError("A fighter changed during the shared drill")
        if float(hit["positions"][1]["dmg"]) > float(ready["positions"][1]["dmg"]):
            break
    else:
        raise RuntimeError("The pad-authored jab input did not damage the CPU")
    return hit


def default_drill(ctx, io, anchor, original, previous, donor, inventory, attempted_pairs, cue):
    sequence = [row["id"] for row in ctx.runner.plan["rows"]]
    if sequence[:2] != ["recordings-training", ROW]:
        raise RuntimeError("The default needs first Training admission followed immediately by the helper observation")
    default = focus_option(ctx, "combo_helper")
    verify_default(inventory, default, previous)
    save(ctx, "fresh-combo-helper", {"baseline_settings":"absent", "native_option":default})
    routes.tr_close(ctx)
    ready, mario, ryu = setup_contact(ctx, original, attempted_pairs)
    target = {"kind":"combo", "id":KIRBY_ID}
    with temporary_option(ctx, "fighter_prompt", "OFF"):
        focused = open_qualified_drill(ctx, io, anchor, KIRBY_ID, previous)
        cue("listed-kirby-drill")
        check_focus(focused, snapshot(io, focused))
        press_once(ctx, io, focused)
        routes._close_menu(io, time.monotonic() + 20, after=anchor)
        selected = read_selection(ctx)
        if selected.get("drill") != target or selected["active"] != previous["active"]:
            raise RuntimeError("Recording did not activate the selected Kirby combo")
        batch.index_receipt(ctx, ROW)
    hit = play_jabs(ctx, selected, ready, mario, ryu, cue)
    time.sleep(.65)  # Established Recording grade cue after contact.
    if read_selection(ctx) != selected or calibrated_combo(ctx, KIRBY_ID, KIRBY_SHA) != donor:
        raise RuntimeError("The drill changed before the graded attempt")
    cue("shared-helper-grade", still=True)
    save(ctx, "shared-combo-attempt", {"boot":anchor.block["boot"], "option":default, "shared_id":KIRBY_ID, "sha256":KIRBY_SHA,
         "recorded_on":donor["recorded_on"], "before":ready, "hit":hit, "active":selected,
         "picture":"Read the shared file title, ready status and actual grade below the strip from the native film."})

    return {"id": KIRBY_ID, "index": selected}


def named_combo(ctx, io, anchor, original, selected, donor, inventory, attempted_pairs, cue):
    sibling = Path(ctx.row_dir).parent / ROW
    prior = json.loads((sibling / "shared-combo-attempt.json").read_bytes())
    completed = json.loads((sibling / "shared-combo-proof.json").read_bytes())
    if (prior["boot"] != anchor.block["boot"] or prior["active"] != selected
            or selected.get("drill") != {"kind":"combo", "id":KIRBY_ID}
            or prior["sha256"] != KIRBY_SHA or completed["result"]["index"] != selected):
        raise RuntimeError("The current boot and drill do not match the earlier shared-file take")
    ready, mario, ryu = setup_contact(ctx, original, attempted_pairs)
    hit = play_jabs(ctx, selected, ready, mario, ryu, cue)
    cue("current-player-jab-link")
    save(ctx, "authored-jab-input", {"boot":anchor.block["boot"], "before":ready, "hit":hit,
                                      "source_grade":str(sibling / "shared-combo-proof.json")})
    name = new_name(ctx, "combos", "combo")
    path = f"combos/{name}.json"
    for sidecar in (path + ".bak", path + ".tmp"):
        if sidecar in inventory or file_bytes(ctx, sidecar, missing=True) is not None:
            raise RuntimeError("The proposed new combo already has a transaction file: " + sidecar)
    batch.reserve(ctx, NAME_ROW, (path,), inventory)
    section(ctx, 9, 1)
    focused = at(ctx, PAGE, 0)
    if (focused.get("recording.page.role") != "player" or read_selection(ctx) != selected
            or kinds(pair(ctx)) != (mario, ryu) or calibrated_combo(ctx, KIRBY_ID, KIRBY_SHA) != donor):
        raise RuntimeError("Recording lost the original player, shared drill or Save last combo action")
    checked = snapshot(io, anchor)
    if (checked.values["list"], checked.values["list.index"], checked.values["ack"]) != (
            PAGE, "0", focused["ack"]):
        raise RuntimeError("The Save last combo action changed before activation")
    ctx.press("a", 88)
    fresh = submit_and_read(ctx, name, donor, routes.fighter_entry(mario)["name"], selected)
    batch.index_receipt(ctx, NAME_ROW)
    fresh["native_focus"] = focus_combo(ctx, fresh["id"])
    cue("named-current-player-combo", still=True)
    save(ctx, "shared-combo-name", fresh)
    return fresh


def run_case(ctx, action, film_name):
    training(ctx)
    inventory = batch.originals(ctx)
    original = kinds(pair(ctx))
    if original != tuple(routes.fighter_entry(name)["kind"] for name in ("Pikachu","Link")):
        raise RuntimeError("Expected the stock Pikachu/Link roster before the shared combo")
    stage = routes.wait_native(ctx, lambda scene: scene.get("stage") == 0, fresh=("fighters",))["stage"]
    donor = calibrated_combo(ctx, KIRBY_ID, KIRBY_SHA)
    previous = read_selection(ctx)
    io = routes.BridgePickerIO(ctx)
    attempted_pairs = []
    try:
        anchor = routes._tr_current(io, time.monotonic() + 8)
        routes._wait_training_owner(io, anchor, time.monotonic() + 8, "native")
        with take(ctx, film_name, 240) as cue:
            def checkout():
                state = snapshot(io, anchor)
                if state.values.get("keyboard") != "0":
                    raise RuntimeError("Naming applet is still open; retain the refusal and use closed-title checkout")
                routes._close_menu(io, time.monotonic() + 20, after=anchor)
                restore_roster(ctx, original, attempted_pairs)
                calibrated_combo(ctx, KIRBY_ID, KIRBY_SHA)
            try:
                result = action(ctx, io, anchor, original, previous, donor, inventory, attempted_pairs, cue)
            except BaseException as failure:
                try:
                    checkout()
                except Exception as cleanup_error:
                    failure.add_note(f"Live shared-combo checkout incomplete: {cleanup_error}")
                    save(ctx, "shared-combo-pending-checkout", {"reason":str(cleanup_error)})
                raise
            else:
                checkout()
    finally:
        io.cursor.close()
    return save(ctx, film_name + "-proof", {"stage": stage, "original_pair":original, "result":result,
          "donor":{"id":KIRBY_ID, "sha256":KIRBY_SHA, "recorded_on":donor["recorded_on"]},
          "capture":json.loads((Path(ctx.row_dir)/(film_name + "-take.json")).read_bytes()),
          "index_checkout":"original empty drill restored with the closed-title recording index"})


def shared_combo(ctx):
    return run_case(ctx, default_drill, "shared-combo")


def shared_combo_save(ctx):
    return run_case(ctx, named_combo, "shared-combo-save")
