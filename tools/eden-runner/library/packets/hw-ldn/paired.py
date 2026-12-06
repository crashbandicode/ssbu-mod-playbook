"""Native Local Wireless host, discovery and already-joined match hooks."""
from contextlib import ExitStack
import json
import math
from pathlib import Path
import re
import time

from PIL import Image

import console_navigation
import routes
from runner import StepContext

WAITING = "ldn.waiting"
NETWORK_FIELDS = ("ldn.net.key", "ldn.net.bssid", "ldn.net.session")
NETWORK_LENGTHS = (8, 12, 32)
RESULTS = frozenset(("winner", "score", "details", "summary"))
SEAT_STILLS = RESULTS | {"ready", "stage-vote", "css-ready"}
MOTION_MS = 200


def network_key(block, nodes="2/8"):
    values = block.get("values", {})
    token = tuple(values.get(key, "") for key in NETWORK_FIELDS)
    if (block.get("name") != "ssbu.ui" or block.get("filtered") is not False
            or not re.fullmatch(r"0x[0-9a-f]{16}", block.get("boot") or "")
            or values.get("ldn.net.nodes") != nodes
            or not all(isinstance(value, str) and re.fullmatch(r"[0-9a-f]{" + str(size) + "}", value)
                       and int(value, 16) for value, size in zip(token, NETWORK_LENGTHS))):
        raise RuntimeError(f"Expected fenced native membership {nodes} with known room identity")
    return token


def waiting(block, role, nodes="2/8"):
    values = block.get("values", {})
    if (values.get("screen"), values.get("observation.active"), values.get("ldn.role")) != (WAITING, "yes", role):
        raise RuntimeError(f"Expected active native {role} Waiting")
    occupant = (values.get("input.owner"), values.get("input.ready"), values.get("dialog"))
    if role == "host" and nodes == "2/8":
        if occupant != ("native", "yes", "none") or values.get("room.go") != "yes":
            raise RuntimeError("Native host Waiting GO or input ownership is missing")
    elif any(value not in (expected, "unknown") for value, expected in zip(occupant, ("native", "yes", "none"))):
        raise RuntimeError(f"Expected no competing input owner in the {role} Waiting room")
    if role == "host" and values.get("ldn.request_pending") != "no":
        raise RuntimeError("Expected request-free native host Waiting")
    return network_key(block, nodes)


def joined(host, guest, *, require_guest_input=False):
    token = waiting(host, "host")
    if waiting(guest, "guest") != token or host["boot"] == guest["boot"]:
        raise RuntimeError("Host and guest must be different boots in the same native room")
    if require_guest_input:
        fields = guest["values"]
        if tuple(fields.get(key) for key in ("input.owner", "input.ready", "dialog")) != ("native", "yes", "none"):
            raise RuntimeError("Guest Waiting input ownership is unconfirmed")
    return {"room": token, "boots": {"host": host["boot"], "guest": guest["boot"]}}


def same_visit(block, visit, role):
    if block.get("boot") != visit["boots"][role] or network_key(block) != tuple(visit["room"]):
        raise RuntimeError(f"The {role} native boot or room identity changed")


def native_match(state):
    scene = state.get("scene", {})
    return (scene.get("class"), scene.get("battle"), scene.get("netplay"),
            scene.get("init"), scene.get("melee")) == ("local_wireless", True, True, True, 1)


def bodies(state, kinds):
    if not native_match(state):
        raise RuntimeError("A stock initialized Local Wireless match is required")
    fighters = state.get("fighters", {})
    if set(fighters) != {0, 1}:
        raise RuntimeError("Expected both native match entries and no extra fighter")
    result = {}
    for role, slot in (("host", 0), ("guest", 1)):
        row = fighters[slot]
        if (row.get("kind") != kinds[role] or row.get("dead") != 0 or row.get("situation") != 0
                or any(type(row.get(key)) not in (int, float) or not math.isfinite(row[key]) for key in ("x", "y", "dmg"))
                or type(row.get("frame")) is not int):
            raise RuntimeError(f"Expected the bound, grounded {role} fighter with a fresh position")
        result[role] = row
    return result


def movement(before, after, role, direction, kinds):
    a, b = bodies(before, kinds), bodies(after, kinds)
    other = "guest" if role == "host" else "host"
    if any(b[seat]["frame"] <= a[seat]["frame"] for seat in a):
        raise RuntimeError("The native fighter callback did not advance on both entries")
    if any(a[seat]["dmg"] != b[seat]["dmg"] for seat in a):
        raise RuntimeError("Damage changed during the independent movement probe")
    dx = b[role]["x"] - a[role]["x"]
    stationary = math.hypot(*(b[other][axis] - a[other][axis] for axis in ("x", "y")))
    if direction * dx < 2 or stationary > .25 or abs(b[role]["y"] - a[role]["y"]) > .25:
        raise RuntimeError(f"{role} movement was not independent: dx={dx}, other movement={stationary}")
    return {"moving": role, "dx": dx, "stationary_movement": stationary,
            "before": a, "after": b}


def _ui(ctx):
    if ctx.instance.get("managed_peer") is True:
        return ctx.runner.peer_ui(ctx.on, 5)
    return routes.BridgePickerIO(ctx).read("ssbu.ui", 5).block


def counter_sample(ui, native, block):
    keys = tuple(f"cpu.{slot}.ai_thinks" for slot in range(1, 8))
    frame = native.get("scene", {}).get("frame")
    sample = {"boot": ui["boot"], "frame": frame, "raw": block}
    values = block.get("values", {})
    if ((block.get("name"), block.get("filtered"), block.get("boot")) == ("tr.practice", False, ui["boot"])
            and type(frame) is int
            and all(isinstance(values.get(key), str) and re.fullmatch(r"[0-9]+", values[key]) for key in keys)):
        sample["counts"] = {key: int(values[key]) for key in keys}
    return sample


def counter_comparison(before, after):
    if ("counts" not in before or "counts" not in after or before["boot"] != after["boot"]
            or before["frame"] >= after["frame"]):
        return {"status": "unavailable"}
    delta = {key: after["counts"][key] - value for key, value in before["counts"].items()}
    status = "reset-or-wrapped" if min(delta.values()) < 0 else "advanced" if any(delta.values()) else "unchanged"
    return {"status": status, "frames": [before["frame"], after["frame"]], "delta": delta}


def _practice_sample(ctx, ui, native):
    try:
        if ctx.instance.get("managed_peer") is True:
            block = ctx.runner.peer_block(ctx.on, "tr.practice", 4)
        else:
            block = routes.BridgePickerIO(ctx).read("tr.practice", 4).block
        return counter_sample(ui, native, block)
    except (OSError, RuntimeError, ValueError) as error:
        return {"boot": ui["boot"], "unavailable": str(error)[:300]}


def _room_options(ctx):
    data = {}
    try:
        if ctx.instance.get("managed_peer") is True:
            data["settings"] = ctx.runner.peer_settings(ctx.on, 4)
        else:
            data["settings"] = routes.room_options_observation(ctx, 4)
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        data["settings_unavailable"] = str(error)[:300]
    try:
        data["speed"] = routes.native_state(ctx, fresh=("speed",), cap=4)["speed"]
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        data["speed_unavailable"] = str(error)[:300]
    return data


def _pair_settings():
    root = Path(__file__).resolve().parent
    cfg = json.loads((root / "pair.json").read_bytes())
    if (set(cfg) != {"host", "guest"} or {seat["instance"] for seat in cfg.values()} != {"sw", "peer"}
            or cfg["host"]["instance"] != "peer"):
        raise ValueError("Pair configuration requires peer host and sw guest")
    if (any(type(seat.get("fighter")) is not int or seat["fighter"] < 0 for seat in cfg.values())
            or cfg["host"]["fighter"] == cfg["guest"]["fighter"]):
        raise ValueError("Use two distinct named fighters with exact native kind IDs")
    profiles = {}
    for role, seat in cfg.items():
        path = root / seat["screens"]
        profile = json.loads(path.read_bytes())
        states = set(profile.get("states", {}))
        if not {"ready"} <= states <= SEAT_STILLS:
            raise ValueError(f"{role}: require Ready and only explicitly recognized result/return states")
        profiles[role] = console_navigation.validate_profile(profile, base=path.parent, required_states=states)
    return cfg, profiles


def _picture(ctx, states, cue):
    path = Path(ctx.shot(cue))
    record = ctx.runner.still_records.get(str(path), {})
    if record.get("status") not in ("fresh", "same"):
        raise RuntimeError(f"{ctx.on}: picture freshness is unavailable for {cue}; retained {path}")
    with Image.open(path) as image:
        frame = image.convert("RGB")
    matches = {}
    for state, crops in states.items():
        detail = console_navigation._match(frame, crops)
        if "reference_sha256" in detail:
            matches[state] = detail
    ctx.log({"paired_picture": str(path), "matches": matches, "cue": cue})
    return (next(iter(matches)) if len(matches) == 1 else None), str(path), matches


def _live(ctx):
    return routes.native_state(ctx, fresh=("scene", "fighters"), cap=5)


def pretitle(ctx, interface):
    """After external owned-card admission and before the owned title is loaded."""
    if ctx.on != "peer":
        raise RuntimeError("Pretitle applies only to the admitted Eden peer")
    routes.configure_boot(ctx, volume=0)
    found = routes.host_network(ctx, interface=interface, lan_online=False, ldn_mitm=True, room=True)
    ctx.call("settings.save", {})
    ldn = ctx.call("ldn.status", {})
    if (str(found["readback"]["core.ldn_mitm"]).lower() != "true"
            or ldn.get("configured_backend") != "ldn_mitm" or ldn.get("configured_interface") != interface
            or str(ctx.call("settings.get", {"key": "core.volume"}).get("value")) != "0"):
        raise RuntimeError("Muted native LDN interface/backend was not confirmed on the peer")
    if not found.get("bridge_file_transport"):
        raise RuntimeError("Expected canonical peer file transport before the Local Wireless title")
    return routes._save(ctx, "peer-native-pretitle", {"settings": found, "network": ldn})


def host_room(ctx, unpublished_create="refuse", fighter=None):
    if ctx.on != "peer":
        raise RuntimeError("The peer host route requires the owned Eden instance")
    if ctx.instance.get("managed_peer") is True:
        return ctx.runner.host_ldn_peer(ctx.on, unpublished_create, fighter=fighter)
    ldn = ctx.call("ldn.status", {})
    if (ldn.get("configured_backend") != "ldn_mitm" or ldn.get("lan_online") is not False
            or ldn.get("configured_interface") in (None, "", "lo")
            or (ctx.call("status") or {}).get("running") is not True):
        raise RuntimeError("Peer does not have the admitted native LDN configuration")
    route = routes.wireless_room(ctx, unpublished_create=unpublished_create, fighter=fighter)
    state = _ui(ctx)
    waiting(state, "host", "1/8")
    ldn = ctx.call("ldn.status", {})
    if ldn.get("active_backend") != "ldn_mitm" or ldn.get("role") != "host" or ldn.get("peers") != 0:
        raise RuntimeError("Eden did not report an empty native LDN host room")
    return routes._save(ctx, "peer-native-room", {"waiting": state, "route": route,
                        "network": ldn, "picture": str(ctx.shot("peer-native-room"))})


def rooms_list(ctx, native_film=False):
    """Route to the native list; stop at discovery without selecting a room."""
    if native_film:
        import film

        if film.physical_instance(ctx):
            raise ValueError("Eden discovery film needs the local guest's native recorder")
        with film.take(ctx, "owned-guest-rooms-list", 120, stop_after_body=True, backend="native") as cue:
            cue("Native Main before opening the Local Wireless list")
            result = _rooms_list(ctx)
            cue("Native room discovery, no Join dispatched")
        return result
    return _rooms_list(ctx)


def _rooms_list(ctx):
    route = routes.wireless_room_list(ctx)
    return routes._save(ctx, "switch-native-rooms-list", {
        "native_list": route["room_list"], "list_ready": route["list_ready"],
        "picture": str(ctx.shot("native-rooms-list")), "join": "not-requested",
    })


def _still_ready(seats, profiles, cue, receipt):
    for role, ctx in seats.items():
        state, path, match = _picture(ctx, profiles[role], cue)
        receipt[role] = {"picture": path, "match": match}
        if state != "ready":
            raise RuntimeError(f"{role}: both Ready native picture is unqualified; retained {path}")


def _ready_picture(path, role):
    _, profiles = _pair_settings()
    with Image.open(path) as image:
        frame = image.convert("RGB")
    matches = {state: result for state, crops in profiles[role].items()
               if "reference_sha256" in (result := console_navigation._match(frame, crops))}
    return matches.get("ready") if set(matches) == {"ready"} else False


def ready_picture(path, _gate):
    """Match recovery gate for the fresh host Ready picture."""
    return _ready_picture(path, "host")


def guest_ready_picture(path, _gate):
    """Guest Eggs recovery gate for the fresh guest Ready picture."""
    return _ready_picture(path, "guest")


def recover_guest_eggs(ctx):
    """Verify original membership and guest idle after a failed optional course."""
    return recover_joined(StepContext(ctx.runner, "peer"))


def recover_joined(ctx):
    """After an optional course failure, resume only from the same idle native visit."""
    settings, profiles = _pair_settings()
    seats = {role: StepContext(ctx.runner, val["instance"]) for role, val in settings.items()}
    if ctx.on != seats["host"].on:
        raise RuntimeError("Joined recovery must be anchored on the owned peer")
    receipt = Path(ctx.runner.out) / "ldn-native-join/native-join.json"
    completed = json.loads(receipt.read_bytes())["completed"]["room"]
    expected = {"room": tuple(completed["network"]), "boots": completed["boots"]}
    blocks = {role: _ui(seat) for role, seat in seats.items()}
    visit = joined(blocks["host"], blocks["guest"])
    if visit != expected:
        raise RuntimeError("Optional guest course lost the admitted native room or boot")
    claim = ctx.runner.verify_ldn_peer(seats["host"].on, visit["boots"]["host"])
    if not isinstance(claim, dict) or claim.get("boot") != visit["boots"]["host"]:
        raise RuntimeError("Owned peer no longer matches the joined course")
    io = routes.BridgePickerIO(seats["guest"])
    menu, practice = (io.read(provider, 4).block for provider in ("tr.menu", "tr.practice"))
    if (any(block.get("boot") != visit["boots"]["guest"] or block.get("filtered") is not False
            for block in (menu, practice))
            or menu["values"].get("open") != "0"
            or (practice["values"].get("game"), practice["values"].get("phase")) != ("none", "idle")):
        raise RuntimeError("Guest course did not return to idle with the editor closed")
    pictures = {}
    _still_ready(seats, profiles, "course-recovery-native-ready", pictures)
    return routes._save(ctx, "course-recovery", {
        "visit": visit, "native": blocks, "menu": menu, "practice": practice, "ready": pictures,
    })


def _return(seats, visit, profiles, limit, write):
    sent = {role: set() for role in seats}
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        states = {}
        remaining = {}
        for role, ctx in seats.items():
            ctx.check_stop()
            block = _ui(ctx)
            same_visit(block, visit, role)
            if block.get("values", {}).get("screen") == WAITING:
                same_visit(block, visit, role)
                states[role] = block
                continue
            if native_match(routes.native_state(ctx, fresh=("scene",), cap=5)):
                continue
            state, _, _ = _picture(ctx, profiles[role], "paired-return")
            if state is None:
                # Progressing match/transition gets time. Never send input on an unknown view.
                continue
            remaining[role] = state
        if len(states) == 2:
            if joined(states["host"], states["guest"]) != visit:
                raise RuntimeError("Native return did not match the original two-seat visit")
            picture = {}
            _still_ready(seats, profiles, "paired-returned-ready", picture)
            write("returned", {"members": states, "ready": picture})
            return states
        for role, state in remaining.items():
            if state == "ready" or state in sent[role]:
                continue
            ctx = seats[role]
            current = _ui(ctx)
            same_visit(current, visit, role)
            if current["values"].get("screen") == WAITING:
                continue
            active, path, matches = _picture(ctx, profiles[role], "paired-return-dispatch")
            if active != state:
                continue
            # Requalify the page after the other seat's reads. One native press per page.
            sent[role].add(state)
            button = "plus" if state == "css-ready" else "a"
            write(f"{role}-dispatch-{state}", {"picture": path, "match": matches, "button": button})
            ctx.press(button, 88)
        time.sleep(.5 if remaining else 2)
    raise RuntimeError("Native result/return was not qualified within the declared budget; no Join was sent")


def already_joined(ctx, return_cap=720, guest_native_film=False, guest_panel=False, guest_speed=False):
    """One stock L+R, one independent movement per seat, qualified same-room return."""
    if not 30 <= return_cap <= 900 or isinstance(return_cap, bool):
        raise ValueError("The native result cap must be 30–900 seconds")
    settings, profiles = _pair_settings()
    seats = {role: StepContext(ctx.runner, val["instance"]) for role, val in settings.items()}

    def conduct(cue=lambda _: None):
        with ExitStack() as recovery:
            result = _already_joined(ctx, return_cap, settings, profiles, seats, cue,
                                     guest_panel=guest_panel, guest_speed=guest_speed, recovery=recovery)
            recovery.pop_all()
            return result

    if guest_native_film:
        import film

        if film.physical_instance(seats["guest"]):
            raise ValueError("Eden match film needs the local guest's native recorder")
        with film.take(seats["guest"], "owned-guest-native-match", return_cap + 90,
                       stop_after_body=True, backend="native") as cue:
            return conduct(cue)
    return conduct()


def restore_waiting_option(seats, visit, profiles, write, name, restore, initial, *, may_be_open=False):
    try:
        for seat in seats.values():
            seat.check_stop()
        if joined(_ui(seats["host"]), _ui(seats["guest"])) != visit:
            raise RuntimeError("The original Waiting visit is unavailable")
        def ready():
            pictures = {}
            _still_ready(seats, profiles, name + "-cleanup-ready", pictures)
            write(name + "-cleanup-ready", pictures)

        if may_be_open:
            restore(seats, visit, initial, write, ready=ready)
        else:
            ready()
            restore(seats, visit, initial, write)
    except Exception as error:
        write(name + "-cleanup-handback", {"reason": str(error)})


def _already_joined(ctx, return_cap, settings, profiles, seats, cue, *, guest_panel, guest_speed, recovery):
    if ctx.on != seats["host"].on:
        raise RuntimeError("Run paired effects through the host instance")
    host_instance, guest_instance = seats["host"].instance, seats["guest"].instance
    managed_host = host_instance.get("managed_peer") is True
    if not guest_instance.get("bridge_log") or not (managed_host or host_instance.get("bridge_log")):
        raise RuntimeError("Both admitted devices need independent bridge sources")
    if not managed_host and Path(host_instance["bridge_log"]).resolve() == Path(guest_instance["bridge_log"]).resolve():
        raise RuntimeError("Both devices were routed to the same bridge")
    kinds = {role: val["fighter"] for role, val in settings.items()}
    full = {"join": "not-requested", "effects": {}}

    def write(name, value):
        full["effects"][name] = value
        routes._save(ctx, "paired-native", full)

    ldn = seats["host"].call("ldn.status", {})
    if (ldn.get("active_backend"), ldn.get("role"), ldn.get("peers")) != ("ldn_mitm", "host", 1):
        raise RuntimeError("The owned Eden host must have exactly one native guest")
    blocks = {role: _ui(seat) for role, seat in seats.items()}
    visit = joined(blocks["host"], blocks["guest"])
    if managed_host:
        claim = ctx.runner.verify_ldn_peer(seats["host"].on, visit["boots"]["host"])
        if not isinstance(claim, dict) or claim.get("boot") != visit["boots"]["host"]:
            raise RuntimeError("Managed Eden peer ownership or native boot changed")
    same = {}
    _still_ready(seats, profiles, "paired-before-start", same)
    cue("Both native Ready before host L+R")
    write("admission", {"room": visit, "members": blocks, "ready": same})
    room_before = {}
    for role, seat in seats.items():
        state = routes.native_state(seat, fresh=("scene",), cap=4)
        room_before[role] = _room_options(seat)
        room_before[role]["practice"] = _practice_sample(seat, blocks[role], state)
    write("room-options-before", room_before)
    if guest_speed:
        import joined_speed
        half_rate = joined_speed.before(seats, visit, write, preserve=lambda initial:
            recovery.callback(restore_waiting_option, seats, visit, profiles, write,
                              "speed", joined_speed.restore_after_error, initial))
    if guest_panel:
        import joined_panel
        cue("Two guest training partners attack before the match")
        panel_settings = joined_panel.before(seats, visit, write, preserve=lambda initial:
            recovery.callback(restore_waiting_option, seats, visit, profiles, write,
                              "partners", joined_panel.restore_after_error, initial, may_be_open=True))
    # Re-read the two native roles after acquiring both pictures.
    if joined(_ui(seats["host"]), _ui(seats["guest"])) != visit:
        raise RuntimeError("Membership changed before native Start")
    start = routes.play(seats["host"], "ready-start",
                        requalify=lambda: joined(_ui(seats["host"]), _ui(seats["guest"])) == visit)
    if not isinstance(start, str) or not re.fullmatch(r"[0-9a-f]{64}", start):
        raise RuntimeError("Native L+R dispatch was not acknowledged")
    write("start", {"segment": start})

    early_counters = {}
    for role, seat in seats.items():
        state = routes.wait_native(seat, native_match, cap=35, fresh=("scene",))
        current_ui = _ui(seat)
        same_visit(current_ui, visit, role)
        write(role + "-stock-match", {"scene": state["scene"], "picture": str(seat.shot("paired-stock-match"))})
        early_counters[role] = _practice_sample(seat, current_ui, state)
        write("match-counters-initial", early_counters)
    if guest_speed:
        timer_first = joined_speed.timer(seats["guest"], "start")
        write("stock-timer-first", timer_first)
    # Both devices must independently observe the correct local fighter moving.
    for role, direction in (("guest", -1), ("host", 1)):
        for other, seat in seats.items():
            same_visit(_ui(seat), visit, other)
        before = {observer: _live(seat) for observer, seat in seats.items()}
        for state in before.values():
            bodies(state, kinds)
        cue(f"Only the {role} moves")
        seats[role].stick(direction * .62, 0, ms=MOTION_MS)
        after = {observer: _live(seat) for observer, seat in seats.items()}
        result = {"movement": {observer: movement(before[observer], after[observer], role, direction, kinds)
                               for observer in seats}, "lease_ms": MOTION_MS}
        result["pictures"] = {other: str(seat.shot("paired-" + role + "-move")) for other, seat in seats.items()}
        write(role + "-movement", result)
    if guest_speed:
        # The historical comparison occupied 98.54 s of the seven-minute match.
        while time.monotonic() - timer_first["after"] < 98.54:
            ctx.check_stop()
            same_visit(_ui(seats["guest"]), visit, "guest")
            if not native_match(routes.native_state(seats["guest"], fresh=("scene",), cap=4)):
                raise RuntimeError("the native stock match ended during the timer comparison")
            time.sleep(.5)
        write("stock-timer-second", joined_speed.timer(seats["guest"], "end"))
    late_counters = {}
    for role, seat in seats.items():
        current_ui = _ui(seat)
        same_visit(current_ui, visit, role)
        state = routes.native_state(seat, fresh=("scene",), cap=4)
        if not native_match(state):
            raise RuntimeError(f"{role}: the initialized native match ended before the second paired observation")
        late_counters[role] = _practice_sample(seat, current_ui, state)
    write("match-counters-late", late_counters)
    write("match-counter-window", {role: counter_comparison(early_counters[role], late_counters[role])
                                   for role in seats})
    returned = _return(seats, visit, profiles, return_cap, write)
    cue("Both native Ready in the original room")
    room_after = {role: _room_options(seat) for role, seat in seats.items()}
    write("room-options-after", room_after)
    for role, seat in seats.items():
        same_visit(_ui(seat), visit, role)
    comparisons = {}
    for role in returned:
        first = room_before[role].get("settings", {}).get("menu")
        last = room_after[role].get("settings", {}).get("menu")
        comparisons[role] = {key: "unchanged" if first[key] == last[key] else "changed"
                             for key in first.keys() & last.keys()} if first and last else {}
    write("room-settings-comparison", comparisons)
    if guest_speed:
        joined_speed.after(seats, visit, half_rate, write)
    if guest_panel:
        cue("Return to the two guest partner settings and restore one stopped partner")
        joined_panel.after(seats, visit, panel_settings, write)
    return full
