"""Prepare and restore a uniquely allocated, pad-created two-role Save for the candidate packet."""
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import routes
from cloud import binding, confirm_numbered_write, index as save_index, next_save, numbered_target, saves
from hw_recordings import save, training
from native import set_option
from recording_library import section
from save_support import claim, ledger, observed_file, reserve, reserve_numbered
from session_discard import index_state, observe, prepare_before_save, same_f32, settled_pose

FIGHTERS = ("Pikachu", "Link")
SAVE_OPTIONS = {"save_state_enable": [1, 0], "save_state_autoload": [1, 0],
                "save_state_mirroring": [1, 0, 0]}
MIRROR = ("None", "Alternate", "Random")


def set_binding(ctx, records, key, enabled):
    section(ctx, 8, 0)
    binding(ctx, records, key, enabled, prove_open=True)


def create_numbered(ctx, old):
    records = saves(ctx)  # Every admitted Save is hashed before choosing a new name.
    key = next_save(records)
    path = f"saves/{key}.json"
    sidecar = path + ".bak"
    if sidecar in ledger(ctx, "parity-session.json")["file_inventory"] or observed_file(ctx, sidecar, allow_absent=True) is not None:
        raise RuntimeError("Creating this Save would share a name with an existing backup: " + sidecar)
    reserve(ctx, path, transaction_files=True)
    target = numbered_target(ctx, chords=True)
    boot = target[0]
    if old:
        reserve_numbered(ctx, boot=boot)
        set_binding(ctx, records, old, False)
    if index_state(ctx).get("bound_save"):
        raise RuntimeError("A Save is still bound; the Save chord would overwrite it")
    before = settled_pose(ctx)
    if old:
        reserve(ctx, path, transaction_files=True)
    if numbered_target(ctx, chords=True) != target:
        raise RuntimeError("The verified numbered Save target changed before dispatch")
    reserve_numbered(ctx, boot=boot)
    if save_index(ctx, expected_boot=boot).get("bound_save") is not None:
        raise RuntimeError("A Save is still bound; the Save chord would overwrite it")
    ctx.check_stop()
    chord = routes.play(ctx, "tr-save")
    deadline = time.monotonic() + 8
    while save_index(ctx, expected_boot=boot, until=deadline).get("bound_save") != key:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Native Save did not bind the reserved {path}")
        ctx.check_stop()
    raw = observed_file(ctx, path, expected_boot=boot)
    sha = claim(ctx, path, raw)
    stored = json.loads(raw)
    for i, role in enumerate(("player","cpu")):
        actor = stored[role]
        if (actor["fighter_kind"] != int(before[i]["kind"]) or actor["situation_kind"] != 0
                or any(not same_f32(actor[k], before[i][k]) for k in ("x", "y", "lr"))):
            raise RuntimeError(f"The new Save does not contain the observed {role} body")
    confirm_numbered_write(ctx, target, stored)
    saves(ctx)  # Recheck the original files as well as the newly claimed path.
    return {"id":key,"path":path,"sha256":sha,"accepted":chord,"saved":stored}


def options(ctx, target):
    for key, value in target.items():
        if key == "save_state_mirroring":
            set_option(ctx, "saves", key, "list", value, MIRROR)
        else:
            set_option(ctx, "saves", key, "toggle", value)
    routes.tr_close(ctx)
    actual = json.loads(routes._fetch_settings(ctx))["menu"]
    if any(actual.get(key) != value for key, value in target.items()):
        raise RuntimeError("Native Save options differ after leaving the menu")


def prepare(ctx):
    training(ctx)
    raw = routes._fetch_settings(ctx)
    settings = json.loads(raw)["menu"]
    old = index_state(ctx).get("bound_save")
    # After creating the bound scratch Save, all original Saves will show Bind Off.
    if old and set(saves(ctx)) != {old}:
        raise RuntimeError("Cannot identify the original Save for later rebinding")
    reserve_numbered(ctx, boot=numbered_target(ctx, chords=True)[0])
    originals = {"options":{k:settings[k] for k in SAVE_OPTIONS}, "bound_save":old,
                 "settings_before_sha256":hashlib.sha256(raw).hexdigest()}
    # Persist original values before the first setting change. Terminal checkout retains the byte-exact originals.
    save(ctx, "original-save-options", originals)
    prepare_before_save(ctx)
    options(ctx, SAVE_OPTIONS)
    created = create_numbered(ctx, old)
    boot = observe(ctx, "ssbu.ui", {"screen":"training","input.owner":"native"}).clock[0]
    save(ctx, "prepared-save", {**originals, "created": created})
    return save(ctx, "ko-native-save", {"boot": boot, "bound": {
        "id": created["id"], "path": created["path"], "sha256": created["sha256"],
        "player": created["saved"]["player"], "cpu": created["saved"]["cpu"],
    }})


def prepared(ctx):
    return json.loads((Path(ctx.runner.out)/"recording-discard-load"/"prepared-save.json").read_bytes())


def require_bound_fixture(ctx, proof):
    created = proof["created"]
    if (index_state(ctx).get("bound_save") != created["id"]
            or hashlib.sha256(observed_file(ctx, created["path"])).hexdigest() != created["sha256"]):
        raise RuntimeError("The native bound save differs from the accepted-load fixture")


def main(ctx, previous):
    path = routes.back_to_main(ctx)
    state = observe(ctx, "ssbu.ui", {"screen":"main_menu","screen.layer":"top","input.owner":"native"})
    if state.clock[0] != previous.clock[0]:
        raise RuntimeError("Stock Main belongs to a different boot")
    return {"boot":state.clock[0],"route":path,"ui":state.values}


def leave(ctx):
    proof = prepared(ctx)
    require_bound_fixture(ctx, proof)
    old = observe(ctx, "ssbu.ui", {"screen":"training","input.owner":"native"})
    return save(ctx, "training-exit", main(ctx, old))


def restore_binding(ctx, old, created):
    current = index_state(ctx).get("bound_save")
    if current not in (old, created):
        raise RuntimeError(f"Unexpected Save binding at restoration: {current}")
    if current != old:
        records = saves(ctx)
        if old:
            set_binding(ctx, records, old, True)
        else:
            set_binding(ctx, records, created, False)
    if index_state(ctx).get("bound_save") != old:
        raise RuntimeError("Original native Load binding did not return")


def restore(ctx):
    proof = prepared(ctx)
    initial = observe(ctx, "ssbu.ui", {"screen":"main_menu","screen.layer":"top","input.owner":"native"})
    routes.reach_training(ctx, p1=FIGHTERS[0], cpu=FIGHTERS[1], stage="Battlefield", cap=245)
    training(ctx)
    require_bound_fixture(ctx, proof)
    live_options = json.loads(routes._fetch_settings(ctx))["menu"]
    if any(live_options.get(k) != value for k, value in SAVE_OPTIONS.items()):
        raise RuntimeError("The prepared Save options changed before checkout")
    restore_binding(ctx, proof["bound_save"], proof["created"]["id"])
    # Keep Save States accessible until its subsidiary settings have returned.
    options(ctx, dict(reversed(list(proof["options"].items()))))
    final = main(ctx, initial)
    return save(ctx, "session-checkout", {"restored_options":proof["options"],"restored_binding":proof["bound_save"],
                "owned_save":proof["created"]["path"],"owned_sha256":proof["created"]["sha256"],
                "main":final,"terminal":"The parity session removes the newly owned Save after title close."})
