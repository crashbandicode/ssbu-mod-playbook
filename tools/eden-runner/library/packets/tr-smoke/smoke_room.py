"""One native host, same-boot Battlefield motion and stock departure."""
import json
import math
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
from console_fixtures import session_root
import routes
import smoke_c_battlefield as terrain
import smoke_common as common


def room_port(ctx):
    value = ctx.runner.plan.get("room_port")
    if value is None:
        config = json.loads((session_root(ctx.runner) / "config.json").read_bytes())
        value = config.get("room_port")
    if type(value) is not int or not 1 <= value <= 65535:
        raise RuntimeError("Stage the owned Eden UDP port with --room-port or run config room_port")
    return value


def boot_network(ctx):
    if routes.on_switch(ctx):
        return {"backend": "physical", "transport": "admitted native console"}
    port = room_port(ctx)
    config = json.loads((session_root(ctx.runner) / "config.json").read_bytes())
    interface = config.get("network_interface")
    tools = Path(routes.__file__).resolve().parents[1] / "eden-test"
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from eden_test import host_interface_problem
    if problem := host_interface_problem(interface):
        raise RuntimeError(f"Eden room interface {interface!r} {problem}")
    network = routes.host_network(ctx, interface=interface, room=True, lan_online=False, ldn_mitm=False)
    ctx.call("settings.save", {})
    if (ctx.call("status") or {}).get("powered_on"):
        raise RuntimeError("Eden room network must be qualified before game load")
    for key in ("core.volume", "core.network_interface"):
        value = ctx.call("settings.get", {"key": key})["value"]
        if str(value) != ("0" if key == "core.volume" else interface):
            raise RuntimeError(f"Eden room preflight readback differs for {key}: {value}")
    return common.save(ctx, "room-boot-network", {"room_port": port, "network": network})


def identity(block):
    result = {}
    for field, length in (("ldn.net.key", 8), ("ldn.net.bssid", 12), ("ldn.net.session", 32)):
        value = block["values"].get(field)
        if not isinstance(value, str) or not re.fullmatch(f"[0-9a-fA-F]{{{length}}}", value) or not int(value, 16):
            raise RuntimeError(f"Native room identity missing or invalid: {field}={value!r}")
        result[field] = value
    return {"boot": block["boot"], **result}


SOLO_HOST = {"screen": "ldn.waiting", "ldn.role": "host", "ldn.net.nodes": "1/8",
             "ldn.request_pending": "no", "observation.active": "yes"}
PRACTICE_HOST = {**SOLO_HOST, "input.owner": "native", "input.ready": "yes",
                 "dialog": "none"}


def entered_identity(ctx, row="solo-room-entry"):
    return common.read_prior(ctx, row, "solo-room-entry")["entered"]["identity"]


def practice_ready(ctx, owner):
    """Qualify settled stock controls around a fresh native fighter read."""
    def checked_screen():
        screen = editor.state(ctx, "ssbu.ui", PRACTICE_HOST, cap=8, fields=("screen.gen",))
        if identity(screen) != owner:
            raise RuntimeError("Settled practice room or boot differs from the admitted host")
        return screen

    first = checked_screen()
    native = routes.fenced_room_fighters(ctx, first["boot"], first["frame"])
    last = checked_screen()
    if first["values"]["screen.gen"] != last["values"]["screen.gen"] or last["frame"] < native["frame"]:
        raise RuntimeError("Native Waiting changed during the settled room observation")
    return {"identity": owner, "screen": last, "screen_before_fighters": first, "native": native}


def waiting(ctx, owner=None, *, stock=False, stage=0):
    expected = dict(SOLO_HOST)
    if stock:
        expected.update({"room.go": "no", "room.fighters": "p,a,a,a"})
    screen = editor.state(ctx, "ssbu.ui", expected, cap=14)
    current = identity(screen)
    if owner is not None and current != owner:
        raise RuntimeError("Solo host departed or changed room/boot during motion")
    native = routes.wait_native(ctx, lambda state: (
        state.get("stage") == stage and (scene := state.get("scene", {})).get("class") == "local_wireless"
        and scene.get("ldn") == "access_point_created" and scene.get("netplay") is False and scene.get("battle") is True
        and (p1 := state.get("fighters", {}).get(0, {})).get("situation") == 0 and p1.get("dead") == 0
        and all(math.isfinite(float(p1.get(k, "nan"))) for k in ("x", "y"))),
        cap=10, fresh=("scene", "fighters"))
    menu = editor.state(ctx, "tr.menu", {"scene": "lobby", "open": 0})
    return {"identity": current, "screen": screen, "native": native, "menu": menu}


def frontend(ctx):
    if routes.on_switch(ctx):
        return {"backend": "physical", "transport": "native local wireless"}
    port = room_port(ctx)
    result = routes.frontend_room(ctx, role="host", port=port, room_name="BttSmokeC", members=1)
    if result.get("port_verified") is not True or result.get("member_count") != 1 or int(result["port"]) != port:
        raise RuntimeError(f"Unverified solo Eden frontend room: {result}")
    return result


def require_new_room(previous, current):
    if current["boot"] != previous["boot"] or any(
            current[key] == previous[key] for key in ("ldn.net.key", "ldn.net.session")):
        raise RuntimeError("Re-entry requires a new native network key and session on the original boot")


def enter(ctx, reenter=False):
    data = {}
    previous = None
    if reenter:
        previous = entered_identity(ctx)
        returned = common.read_prior(ctx, "solo-room-return", "solo-room-return")["training"]
        now = editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
        if returned["boot"] != now["boot"] or now["boot"] != previous["boot"]:
            raise RuntimeError("Items re-entry requires the proved same-boot ordinary Training return")
        wanted_fighters = {i: routes.fighter_entry(name)["kind"] for i, name in enumerate(("Pikachu", "Link"))}
        data["return_scene"] = routes.wait_native(ctx, lambda live: (
            live.get("stage") == 0 and (scene := live.get("scene", {})).get("class") == "training"
            and scene.get("battle") is True and all(live.get("fighters", {}).get(role, {}).get("kind") == kind
                                                    for role, kind in wanted_fighters.items())),
            fresh=("scene", "fighters"), cap=10)
        data["return_training"] = now
    with common.take(ctx, "solo-room-entry", data, cap=240) as cue:
        common.stop(ctx)
        wanted = {**terrain.SETTINGS, "lobby_practice": [1, 0], "lobby_items": [0, 1]}
        common.configure_settings(ctx, values=wanted)
        settings = routes._current_settings(ctx, 8)["menu"]
        if any(settings.get(key) != value for key, value in wanted.items()):
            raise RuntimeError("Native pre-room settings did not read back")
        routes.tr_close(ctx)
        if routes.on_switch(ctx) or ctx.runner.plan.get("native_settings_only"):
            import native_settings
            data["stage_selection"] = native_settings.lobby_battlefield(ctx)
        data["training_quit"] = routes.back_to_main(ctx, solo_room=True)
        routes.to_main(ctx)
        data["main"] = common.still(ctx, "stock-main-before-own-room")
        data["frontend"] = frontend(ctx)
        routes.to_main(ctx)
        routes.bridge_alive(ctx)
        cue("Host a native local wireless room")
        data["route"] = routes.wireless_room(ctx, ready_cap=60)
        entered = waiting(ctx, stock=True)
        if entered["native"]["fighters"][0]["kind"] != int(data["route"]["tile"]["p1.placed.kind"]):
            raise RuntimeError("Live lobby fighter differs from the native CSS token")
        if previous is not None:
            require_new_room(previous, entered["identity"])
            data["previous_room"] = previous
        data["entered"] = entered
        data["settings"] = terrain.witness_settings(ctx, scene="lobby")
        data["waiting_still"] = common.still(ctx, "one-native-host-in-waiting-room")
    data["entry_capture"] = data.pop("capture")
    return common.save(ctx, "solo-room-entry", data)


def motion(ctx, owner, admission, data):
    data["before_motion"] = admission(ctx, owner)
    data["action"] = routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", "btt_place"], then="press")
    editor.placement(ctx)
    data["motion"] = terrain.release_motion(ctx, scene="lobby")
    data["after_motion"] = admission(ctx, owner)
    routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", "start.2"], then="press")
    editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
    routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", "btt_place"], then="press")
    editor.placement(ctx)
    import smoke_snap
    data["snap"] = smoke_snap.prove_chain(ctx, room=True)
    data["after_snap"] = admission(ctx, owner)


def restore_motion(ctx, owner):
    ctx.check_stop()
    scene = practice_ready(ctx, owner)
    current = editor.state(ctx, "tr.practice", cap=8, fields=("game", "phase"))
    if current["boot"] != owner["boot"]:
        raise RuntimeError("Motion cleanup belongs to a different boot")
    if current["values"]["game"] == "btt":
        routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", "start.2"], then="press")
    elif (current["values"]["game"], current["values"]["phase"]) != ("none", "idle"):
        raise RuntimeError("The room does not own an idle or BTT motion state")
    end = editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
    if end["boot"] != owner["boot"]:
        raise RuntimeError("Room idle after Motion belongs to a different boot")
    return {"before": scene, "practice": end, "after": practice_ready(ctx, owner)}


def proof(ctx, after_controls=False, separate_leave=False):
    data = common.read_prior(ctx, "solo-room-entry", "solo-room-entry") if after_controls else enter(ctx)
    owner = data["entered"]["identity"]
    if separate_leave:
        try:
            motion(ctx, owner, practice_ready, data)
        finally:
            try:
                data["restored_motion"] = restore_motion(ctx, owner)
            except Exception as error:
                data["restoration_error"] = str(error)
                ctx.runner.stop_input(ctx.runner.current_row, f"Room motion restoration unverified: {error}")
                raise
            finally:
                common.save(ctx, "solo-room", data)
    else:
        motion(ctx, owner, practice_ready if after_controls else waiting, data)
        data["departed"] = leave(ctx, owner, settled=after_controls)
        common.save(ctx, "solo-room", data)
    return data


def after_panel(ctx, reenter=False):
    entry = "solo-room-items-entry" if reenter else "solo-room-entry"
    owner = entered_identity(ctx, entry)
    panel = common.read_prior(ctx, "solo-room-panel", "solo-room-panel")
    if panel.get("restored_idle", {}).get("identity") != owner:
        raise RuntimeError("No completed native panel handback for this room")
    return practice_ready(ctx, owner)


def before_return(ctx):
    """The first room can be left without a panel or Motion test."""
    import room_controls as control

    return control.idle(ctx, entered_identity(ctx))


def after_motion(ctx):
    owner = entered_identity(ctx)
    proof = common.read_prior(ctx, "solo-room-motion", "solo-room")
    if proof.get("restored_motion", {}).get("after", {}).get("identity") != owner:
        raise RuntimeError("No completed motion handback for this room")
    return practice_ready(ctx, owner)


def depart(ctx):
    owner = entered_identity(ctx)
    data = {"entered": {"identity": owner}, "departed": leave(ctx, owner, settled=True)}
    return common.save(ctx, "solo-room-departure", data)


def leave(ctx, owner, *, stage=0, settled=False):
    data = {}
    with common.take(ctx, "stock-room-exit", data, cap=90) as cue:
        cue("Stop placement and leave the native room")
        if common.observe(ctx).get("game") == "btt":
            routes.tr_menu_in_room(ctx, page="fighters_stages", path=["game.2", "start.2"], then="press")
        editor.state(ctx, "tr.practice", {"game": "none", "phase": "idle"})
        routes.tr_menu_in_room(ctx, then="close")
        data["before_leave"] = practice_ready(ctx, owner) if settled else waiting(ctx, owner, stage=stage)
        if routes.on_switch(ctx):
            ordered_leave = getattr(ctx.runner, "ldn_ordered_leave", None)
            if ordered_leave is None:
                raise RuntimeError("Physical room departure requires the ordered Leave route")
            data["ordered_leave"] = ordered_leave(ctx, "host", owner)
            main = data["ordered_leave"]["main"]
        else:
            ctx.play("ldn-leave-stock")
            until = time.monotonic() + 10
            while (remaining := until - time.monotonic()) > 0:
                block = editor.state(ctx, "ssbu.ui", cap=remaining)
                if block["boot"] != owner["boot"]:
                    raise RuntimeError("Native boot changed after stock Leave")
                values = block["values"]
                if values.get("observation.active") == "yes":
                    if values.get("screen") == "ldn.room_list":
                        ctx.play("ldn-rooms-back")
                        break
                    if values.get("screen") == "main_menu":
                        break
                time.sleep(.1)
            else:
                routes.to_main(ctx, cap=25)
            main = editor.state(ctx, "ssbu.ui", {"screen": "main_menu", "observation.active": "yes"}, cap=12)
        if main["boot"] != owner["boot"]:
            raise RuntimeError("Main menu belongs to another boot after leaving the room")
        data["main_after_leave"] = main
        data["main_still"] = common.still(ctx, "main-after-stock-leave")
    return data
