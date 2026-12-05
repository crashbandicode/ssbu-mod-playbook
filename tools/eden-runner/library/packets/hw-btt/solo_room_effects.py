"""Owned native solo-room comparisons from an admitted title."""
from pathlib import Path
import json
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import editor_hooks as editor
from hw_recordings import file_bytes
import room_display
import routes
import smoke_common as common
import smoke_room as room
from smoke_terrain import ordered_course_index


STAGE_RANK = {0: 2, 2: 4}


def stage_fixture(ctx, stage):
    settings = routes._current_settings(ctx, 8)
    ranks = settings["menu"].get("lobby_stages")
    rank = STAGE_RANK[stage]
    prefs = settings.get("stage_preferences") or {}
    forms = prefs.get("rotation_forms", [])
    mode = prefs.get("mode", "rotation")
    direct = (mode == "direct" and prefs.get("direct_stage") == stage
              and prefs.get("direct_form") == "normal")
    rotation = (mode == "rotation" and isinstance(ranks, list) and len(ranks) > rank
                and ranks == [int(i == rank) for i in range(len(ranks))]
                and (len(forms) < rank or forms[rank - 1] == "normal"))
    if not (direct or rotation) or settings["menu"].get("lobby_practice") != [1, 0]:
        raise RuntimeError(f"Declare the sole normal room stage and Lobby Practice On before admission: stage={stage}")
    return {"ranks": ranks, "stage_preferences": prefs, "lobby_practice": [1, 0]}


def enter_from_main(ctx, stage, data, *, follow_big=False):
    data["main"] = editor.state(ctx, "ssbu.ui", {"screen": "main_menu", "observation.active": "yes"})
    data["prepared_stage"] = stage_fixture(ctx, stage)
    if follow_big and data["prepared_stage"]["stage_preferences"]["mode"] != "direct":
        raise RuntimeError("One-boot Battlefield then Big Battlefield needs the admitted Direct Normal setting")
    common.observe(ctx, game="none", phase="idle")
    with common.take(ctx, "native-solo-practice-admission", data, cap=160) as cue:
        cue("Stock Main before hosting the native solo room")
        data["main_still"] = common.still(ctx, "main-before-solo-practice")
        data["frontend"] = room.frontend(ctx)
        routes.to_main(ctx)
        routes.bridge_alive(ctx)
        cue("Host the native solo room with Mario")
        data["route"] = routes.wireless_room(ctx, ready_cap=60, fighter="Mario")
        data["entered"] = room.waiting(ctx, stock=True, stage=stage)
        require_mario(data["entered"])
        if data["main"]["boot"] != data["entered"]["identity"]["boot"]:
            raise RuntimeError("Room entry crossed the photographed boot")
        data["room_still"] = common.still(ctx, "solo-native-waiting")
    return common.save(ctx, "solo-first-admission", data)


def enter(ctx, stage, follow_big=False):
    admission = routes.parity_main(ctx, room_setup=room.boot_network, packet_dir=Path(__file__).parent)
    return enter_from_main(ctx, stage, {"admission": admission}, follow_big=follow_big)


def change_native_stage(ctx, stage, owner):
    data = {}
    with common.take(ctx, f"native-room-stage-change-{stage}", data, cap=250) as cue:
        main = editor.state(ctx, "ssbu.ui", {"screen": "main_menu", "observation.active": "yes"})
        if main["boot"] != owner["boot"]:
            raise RuntimeError("Stage transition would use a different boot")
        cue("Enter ordinary Training and select normal stage in native Change Stage")
        names = {0: "Battlefield", 2: "Big Battlefield"}
        old_stage = 0 if stage == 2 else 2
        data["training"] = routes.reach_training(ctx, p1="Pikachu", cpu="Link", stage=names[old_stage], cap=220)
        native = routes.native_state(ctx, fresh=("scene", "fighters"), cap=8)
        if native.get("stage") != old_stage or native.get("scene", {}).get("class") != "training":
            raise RuntimeError(f"Stock {names[old_stage]} Training did not own the stage change")
        data["change"] = routes.tr_change_stage(ctx, names[stage])
        data["verified_stage"] = stage_fixture(ctx, stage)
        data["stock_main_route"] = routes.back_to_main(ctx)
        data["main"] = editor.state(ctx, "ssbu.ui", {"screen": "main_menu", "observation.active": "yes"})
        if data["main"]["boot"] != owner["boot"]:
            raise RuntimeError("Native stage transition changed the bridge boot")
    return data


def change_to_big(ctx):
    first = common.read_prior(ctx, "solo-first-entry", "solo-first-admission")
    owner = first["entered"]["identity"]
    transition = change_native_stage(ctx, 2, owner)
    return enter_from_main(ctx, 2, {"transition": transition})


def leave_and_restore(ctx):
    owner = admitted(ctx, 2)
    departure = room.leave(ctx, owner, stage=2)
    return {"departure": departure, "restored_stage": change_native_stage(ctx, 0, owner)}


def require_mario(state):
    fighters = state["native"]["fighters"]
    # The exact build's setup establishes default CSS Mario via the tile and checks live kind here.
    actor = fighters.get(0) or fighters.get("0")
    if not actor or actor.get("kind") != routes.fighter_entry("Mario")["kind"]:
        raise RuntimeError("Expected admitted owner Mario")


def admitted(ctx, stage=0):
    mode = "first" if stage == 0 else "big"
    data = common.read_prior(ctx, f"solo-{mode}-entry", "solo-first-admission")
    owner = data["entered"]["identity"]
    require_mario(room.waiting(ctx, owner, stock=True, stage=stage))
    return owner


def hitboxes(ctx):
    owner = admitted(ctx)
    initial = routes._current_settings(ctx, 8)["menu"]["hitbox_vis"]
    data = {"owner": owner, "original": initial, "trials": {}}
    with common.take(ctx, "first-host-matched-hitboxes", data, cap=130) as cue:
        try:
            for enabled in (False, True):
                mode = "on" if enabled else "off"
                wanted = [int(enabled), *initial[1:]]
                settings = room_display.set_hitbox(ctx, wanted)
                waiting = room.waiting(ctx, owner, stock=True)
                observations = room_display.exchange(ctx, cue, f"Hitboxes {mode}; grounded Mario Jab", 0)
                data["trials"][mode] = {"settings": settings, "waiting": waiting, "jab": observations}
                time.sleep(.5)
        finally:
            data["restored"] = room_display.set_hitbox(ctx, initial)
        if routes._current_settings(ctx, 8)["menu"]["hitbox_vis"] != initial:
            raise RuntimeError("Restored hitbox flags did not persist")
        data["after"] = room.waiting(ctx, owner, stock=True)
        data["visual"] = "Compare the same native Mario Jab in both marked sections for the geometric hitboxes."
    return data


def combo_snapshot(ctx, path):
    baseline = course_io.session(ctx)["file_inventory"]
    original = {name: digest for name, digest in baseline.items() if name.startswith("combos/")}
    if path not in original:
        raise RuntimeError("The named eligible Combo is absent from the original admitted inventory")
    documents = {}
    for name, sha in original.items():
        raw = file_bytes(ctx, name)
        if course_io.digest(raw) != sha:
            raise RuntimeError(f"Combo bytes differ from the original inventory: {name}")
        documents[name] = json.loads(raw)
    index = file_bytes(ctx, "recording-index.json")
    settings = routes._fetch_settings(ctx)
    return documents, index, settings


def selected_combo(documents, path):
    actor = {"ui_chara": "edaf3c863", "specials": [0, 0, 0, 0]}
    compatible = [name for name, value in documents.items()
                  if value.get("recorded_fighter") == actor and value.get("recorded_on") == "Mario"]
    if compatible != [path] or not documents[path].get("name"):
        raise RuntimeError("Declare exactly one eligible default-Mario Combo in the owned fixture")
    return documents[path]["name"]


def lobby_menu(ctx, **wanted):
    return editor.state(ctx, "tr.menu", {"scene": "lobby", "open": 1, **wanted})


def after_lobby_input(ctx, before):
    until = time.monotonic() + 6
    old = before["values"]
    while (remaining := until - time.monotonic()) > 0:
        current = editor.state(ctx, "tr.menu", {"scene": "lobby", "open": 1, "keyboard": 0},
                               cap=remaining)
        if int(current["values"]["ack"]) > int(old["ack"]):
            return current
    raise RuntimeError(f"Native room menu did not acknowledge input at {old}")


def rename(ctx, path):
    owner = admitted(ctx)
    documents, index, settings = combo_snapshot(ctx, path)
    name = selected_combo(documents, path)
    data = {"owner": owner, "path": path, "name": name,
            "sha256": {"settings": course_io.digest(settings), "index": course_io.digest(index),
                       "combo": course_io.session(ctx)["file_inventory"][path]}}
    with common.take(ctx, "eligible-room-combo-cancel-rename", data, cap=150) as cue:
        routes.tr_menu_in_room(ctx, page="recording")
        seen = set()
        focus = lobby_menu(ctx, keyboard=0)
        while not (current := focus["values"]["list"]).startswith("recording/page/9/"):
            group = (current, focus["values"]["focus"], focus["values"]["list.index"])
            if group in seen:
                raise RuntimeError("Native Recording group navigation did not reach Combo")
            seen.add(group)
            ctx.play("record-next-group")
            focus = after_lobby_input(ctx, focus)
        if current != "recording/page/9/1":
            ctx.press("right", 88)
        row = "recording/page/9/1"
        focus = lobby_menu(ctx, list=row, keyboard=0)
        for _ in range(int(focus["values"]["list.count"])):
            if focus["values"]["list.index"] == "1":
                break
            ctx.press("down", 88)
            focus = after_lobby_input(ctx, focus)
            if focus["values"]["list"] != row:
                raise RuntimeError("Native Combo list owner changed during file selection")
        data["eligible"] = lobby_menu(ctx, list=row, keyboard=0, **{"list.index": 1, "list.count": 3})
        data["eligible_still"] = common.still(ctx, "eligible-combo-original-name")
        ctx.press("a", 88)
        lobby_menu(ctx, list="recording/file", keyboard=0, **{"list.index": 0, "list.count": 4})
        ctx.press("down", 88)
        selected = {"list": "recording/file", "list.index": 1, "list.count": 4}
        data["rename"] = lobby_menu(ctx, keyboard=0, **selected)
        data["rename_still"] = common.still(ctx, "eligible-combo-native-rename")
        cue("Open the real stock Rename keyboard")
        ctx.press("a", 88)
        data["keyboard"] = lobby_menu(ctx, keyboard=1)
        data["keyboard_still"] = common.still(ctx, "room-combo-real-keyboard")
        cue("Press B once to cancel Rename without entering text")
        ctx.press("b", 88)
        data["cancelled"] = lobby_menu(ctx, keyboard=0, **selected)
        ctx.press("b", 88)
        lobby_menu(ctx, list=row, keyboard=0, **{"list.index": 1, "list.count": 3})
        data["same_name_still"] = common.still(ctx, "eligible-combo-same-name-after-cancel")
        data["visual"] = f"Read the same {name!r} before opening Rename and after the stock B."
        routes.tr_menu_in_room(ctx, then="close")
        data["after"] = room.waiting(ctx, owner, stock=True)
        if combo_snapshot(ctx, path) != (documents, index, settings):
            raise RuntimeError("Cancelled Rename changed original Combo, index or settings")
    return data


def room_action(ctx, action):
    return routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", action], then="press")


def course(ctx):
    owner = admitted(ctx, 2)
    data = {"owner": owner}
    with common.take(ctx, "big-battlefield-first-a-save-load", data, cap=155) as cue:
        room_action(ctx, "btt_place")
        editor.placement(ctx, 0)
        data["cursor"] = editor.cursor(ctx)
        cue("Place one red at the observed native cursor")
        ctx.press("a", 88)
        data["first_a_place"] = editor.placement(ctx, 1)
        target = course_io.prepare_save(ctx, stage=2)
        routes.play(ctx, "tr-save")
        saved = data["saved"] = course_io.collected(ctx, target, "native-room-save")
        targets = saved["layout"].get("targets", [])
        if (saved["layout"].get("stage") != 2 or len(targets) != 1
                or struct.pack("<2f", *targets[0]) != struct.pack("<2f", *data["cursor"])):
            raise RuntimeError("Native Save did not capture the actual Big Battlefield cursor at A")
        ctx.press("b", 88)
        data["removed"] = editor.placement(ctx, 0)

        index, data["layouts_before_load"] = ordered_course_index(target, course_io.inventory(ctx), stage=2)
        room_action(ctx, "btt_layouts")
        lobby_menu(ctx, editor="Layouts")
        for _ in range(index):
            ctx.press("down", 88)
            lobby_menu(ctx, editor="Layouts")
        data["layout_name_still"] = common.still(ctx, "native-saved-big-battlefield-layout")
        ctx.press("a", 88)
        data["load_action_still"] = common.still(ctx, "native-room-layout-load-action")
        cue("Load the exact native saved layout; recover the same one target")
        ctx.press("a", 88)
        data["loaded"] = course_io.accept_used(ctx, target, saved["layout"])
        routes.tr_menu_in_room(ctx, then="close")
        data["placed_after_load"] = editor.placement(ctx, 1)
        data["after_load_still"] = common.still(ctx, "native-room-red-restored")

        data["ready"] = common.fresh_ready(ctx, 1)
        routes.tr_menu_in_room(ctx, page="fighters_stages")
        routes.tr_menu_in_room(ctx, then="close")
        data["ready_handback"] = common.ready_zero(ctx, 1)
        cue("Fresh A starts the clock after the zero-frame Ready handback")
        ctx.press("a", 88)
        data["first_a_live"] = common.playing(ctx, 1)
        data["live_still"] = common.still(ctx, "native-room-first-a-clock")
        room_action(ctx, "start.2")
        routes.tr_menu_in_room(ctx, then="close")
        data["idle"] = common.observe(ctx, game="none", phase="idle")
        data["after"] = room.waiting(ctx, owner, stock=True, stage=2)
    return data


def leave(ctx, stage):
    return room.leave(ctx, admitted(ctx, stage), stage=stage)
