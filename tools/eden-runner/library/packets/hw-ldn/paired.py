"""Native Local Wireless host, discovery and already-joined match hooks."""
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


def joined(host, guest):
    token = waiting(host, "host")
    if waiting(guest, "guest") != token or host["boot"] == guest["boot"]:
        raise RuntimeError("Host and guest must be different boots in the same native room")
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


def host_room(ctx, unpublished_create="refuse"):
    if ctx.on != "peer":
        raise RuntimeError("The peer host route requires the owned Eden instance")
    if ctx.instance.get("managed_peer") is True:
        return ctx.runner.host_ldn_peer(ctx.on, unpublished_create)
    ldn = ctx.call("ldn.status", {})
    if (ldn.get("configured_backend") != "ldn_mitm" or ldn.get("lan_online") is not False
            or ldn.get("configured_interface") in (None, "", "lo")
            or (ctx.call("status") or {}).get("running") is not True):
        raise RuntimeError("Peer does not have the admitted native LDN configuration")
    route = routes.wireless_room(ctx, unpublished_create=unpublished_create)
    state = _ui(ctx)
    waiting(state, "host", "1/8")
    ldn = ctx.call("ldn.status", {})
    if ldn.get("active_backend") != "ldn_mitm" or ldn.get("role") != "host" or ldn.get("peers") != 0:
        raise RuntimeError("Eden did not report an empty native LDN host room")
    return routes._save(ctx, "peer-native-room", {"waiting": state, "route": route,
                        "network": ldn, "picture": str(ctx.shot("peer-native-room"))})


def rooms_list(ctx):
    """Route to the native list; stop at discovery without selecting a room."""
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
            state, path, matches = _picture(ctx, profiles[role], "paired-return")
            if state is None:
                # Progressing match/transition gets time. Never send input on an unknown view.
                continue
            remaining[role] = (state, path, matches)
        if len(states) == 2:
            if joined(states["host"], states["guest"]) != visit:
                raise RuntimeError("Native return did not match the original two-seat visit")
            picture = {}
            _still_ready(seats, profiles, "paired-returned-ready", picture)
            write("returned", {"members": states, "ready": picture})
            return
        for role, (state, path, matches) in remaining.items():
            if state == "ready" or state in sent[role]:
                continue
            ctx = seats[role]
            same_visit(_ui(ctx), visit, role)
            # Positive image classification is per device. One native press per page.
            sent[role].add(state)
            button = "plus" if state == "css-ready" else "a"
            write(f"{role}-dispatch-{state}", {"picture": path, "match": matches, "button": button})
            ctx.press(button, 88)
        time.sleep(.5 if remaining else 2)
    raise RuntimeError("Native result/return was not qualified within the declared budget; no Join was sent")


def already_joined(ctx, return_cap=720):
    """One stock L+R, one independent movement per seat, qualified same-room return."""
    if not 30 <= return_cap <= 900 or isinstance(return_cap, bool):
        raise ValueError("The native result cap must be 30–900 seconds")
    settings, profiles = _pair_settings()
    seats = {role: StepContext(ctx.runner, val["instance"]) for role, val in settings.items()}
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
    write("admission", {"room": visit, "members": blocks, "ready": same})
    # Re-read the two native roles after acquiring both pictures.
    if joined(_ui(seats["host"]), _ui(seats["guest"])) != visit:
        raise RuntimeError("Membership changed before native Start")
    start = routes.play(seats["host"], "ready-start",
                        requalify=lambda: joined(_ui(seats["host"]), _ui(seats["guest"])) == visit)
    if not isinstance(start, str) or not re.fullmatch(r"[0-9a-f]{64}", start):
        raise RuntimeError("Native L+R dispatch was not acknowledged")
    write("start", {"segment": start})

    for role, seat in seats.items():
        state = routes.wait_native(seat, native_match, cap=35, fresh=("scene",))
        same_visit(_ui(seat), visit, role)
        write(role + "-stock-match", {"scene": state["scene"], "picture": str(seat.shot("paired-stock-match"))})
    # Both devices must independently observe the correct local fighter moving.
    for role, direction in (("guest", -1), ("host", 1)):
        for other, seat in seats.items():
            same_visit(_ui(seat), visit, other)
        before = {observer: _live(seat) for observer, seat in seats.items()}
        for state in before.values():
            bodies(state, kinds)
        seats[role].stick(direction * .62, 0, ms=MOTION_MS)
        after = {observer: _live(seat) for observer, seat in seats.items()}
        result = {"movement": {observer: movement(before[observer], after[observer], role, direction, kinds)
                               for observer in seats}, "lease_ms": MOTION_MS}
        result["pictures"] = {other: str(seat.shot("paired-" + role + "-move")) for other, seat in seats.items()}
        write(role + "-movement", result)
    _return(seats, visit, profiles, return_cap, write)
    return full
