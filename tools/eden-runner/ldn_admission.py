"""One bridge-authorized native Local Wireless request to an owned peer."""
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import time


def _require(condition, message):
    if not condition:
        raise RuntimeError("Local Wireless Join: " + message)


def _hex(value, digits, prefix=""):
    return bool(isinstance(value, str) and re.fullmatch(prefix + "[0-9a-f]{" + str(digits) + "}", value)
                and int(value, 16))


def _text(value):
    return (isinstance(value, str) and 0 < len(value.encode("utf-8")) <= 128
            and value not in ("unknown", "none") and value.strip() and value.isprintable())


def _positive(value, maximum=None):
    return (isinstance(value, str) and value.isascii() and value.isdecimal()
            and 0 < int(value) and (maximum is None or int(value) <= maximum))


def _block(state, boot=None, *, require_active=True):
    _require(state.get("name") == "ssbu.ui" and state.get("filtered") is False
             and _hex(state.get("boot"), 16, "0x") and (boot is None or state["boot"] == boot)
             and isinstance(state.get("values"), dict) and type(state.get("frame")) is int,
             "native provider boot or fenced frame changed")
    values = state["values"]
    _require((not require_active or values.get("observation.active") == "yes")
             and _positive(values.get("observation")),
             "native provider is not actively observing this screen")
    return values


def _identity(values):
    token = tuple(values.get(field) for field in ("ldn.net.key", "ldn.net.bssid", "ldn.net.session"))
    _require(all(_hex(value, size) for value, size in zip(token, (8, 12, 32))),
             "native room identity is incomplete")
    return token


def _host_ready(values, count, pending="no"):
    _require((values.get("screen"), values.get("ldn.role"), values.get("ldn.net.nodes"),
              values.get("ldn.request_pending")) == ("ldn.waiting", "host", count, pending),
             "owned host is not in the expected native Waiting state")


def _owned(io, boot):
    rec = io.owned(boot)
    _require(isinstance(rec, dict) and rec.get("boot") == boot and _text(rec.get("owner"))
             and _text(rec.get("label")) and _hex(rec.get("source_commit"), 40)
             and _hex(rec.get("plugin_sha256"), 64) and _hex(rec.get("executable_sha256"), 64),
             "peer ownership, source, executable, or game boot could not be verified")
    return {key: rec[key] for key in ("boot", "owner", "label", "source_commit", "plugin_sha256", "executable_sha256")}


def _list(values):
    _require((values.get("screen"), values.get("input.owner"), values.get("input.ready"),
              values.get("dialog")) == ("ldn.room_list", "native", "yes", "none"),
             "guest does not own a ready native Rooms List")


def _cursor(values):
    _list(values)
    index = values.get("focus.index")
    if (index, values.get("focus.id"), values.get("focus.label")) == ("0", "ldn.create_room", "Create Room"):
        return 0, None, None
    key, rows, generation = (values.get(field) for field in ("ldn.room.key", "ldn.room.rows", "ldn.scan.generation"))
    _require(_hex(key, 8) and _positive(rows, 50) and _positive(index, int(rows))
             and _positive(generation) and values.get("ldn.room.ready") == "yes"
             and values.get("focus.id") == f"ldn.room.{key}", "native Rooms List selection is unsettled")
    return int(index), int(rows), int(generation)


def _focus_target(io, guest, key, name, deadline, *, selection=None, inspect_list=None):
    boot = guest["boot"]
    values = _block(guest, boot)
    index, rows, generation = _cursor(values)
    if inspect_list:
        inspect_list(values)
    while values.get("ldn.room.key") != key:
        _require(rows is None or index < rows, "owned peer key is absent from the ready native Rooms List")
        _require(io.now() < deadline, "timed out selecting the owned peer")
        io.check()
        io.send("guest", "down", 35)
        while io.now() < deadline:
            io.check()
            current = io.read("guest")
            found = _block(current, boot)
            _list(found)
            if current["frame"] <= guest["frame"] or int(found["observation"]) <= int(values["observation"]):
                io.delay()
                continue
            if found.get("ldn.room.ready") == "no":
                io.delay()
                continue
            next_index, next_rows, next_generation = _cursor(found)
            if inspect_list:
                inspect_list(found)
            _require(rows is None or (next_rows, next_generation) == (rows, generation),
                     "native Rooms List size or scan generation changed during focus")
            if next_index == index:
                io.delay()
                continue
            _require(next_index == index + 1, "one Down did not move to exactly the next native room")
            index, rows, generation = next_index, next_rows, next_generation
            guest, values = current, found
            break
        else:
            raise RuntimeError("Local Wireless Join: timed out verifying the next native row")
    return guest, values, (selection or _selection)(values, key, name)


def _selection(values, key, name):
    _list(values)
    _require((values.get("ldn.room.key"), values.get("focus.label"), values.get("focus.id"),
              values.get("ldn.room.key.count"), values.get("ldn.room.ready")) ==
             (key, name, f"ldn.room.{key}", "1", "yes")
             and _positive(values.get("ldn.room.rows"), 50)
             and _positive(values.get("focus.index"), int(values["ldn.room.rows"]))
             and _positive(values.get("ldn.scan.generation")),
             "room name, unique key, focus, or ready scan is absent or mismatched")
    _require(_text(values.get("ldn.self.name")), "guest's native name is unreadable")
    return tuple(values[key] for key in ("focus.index", "ldn.scan.generation", "ldn.self.name"))


def _same_host(state, boot, token, name):
    values = _block(state, boot)
    _require(_identity(values) == token and values.get("ldn.host.name") == name,
             "owned host room key or advertised name changed")
    return values


def _pending(state, values, before, guest_name, *, after_approval=False):
    count = values.get("ldn.net.nodes")
    _require(count == "2/8" or (not after_approval and count == "1/8"),
             "unexpected host transport count on the native challenger")
    _host_ready(values, count, "yes")
    _require(state["frame"] > before["frame"]
             and int(values["observation"]) > int(before["values"]["observation"]),
             "challenger prompt is not newer than the pre-request host observation")
    slot = values.get("ldn.request.slot")
    _require((values.get("ldn.prompt"), values.get("ldn.prompt.name")) == ("challenger", guest_name)
             and _positive(slot, 7), "native challenger does not name the expected guest")
    owner = values.get("dialog"), values.get("input.owner")
    ready = values.get("ldn.prompt.ready"), values.get("ldn.prompt.focus")
    if owner == ("unknown", "unknown") and ready == ("unknown", "unknown"):
        return slot, False
    _require(owner == ("ldn.challenger", "ldn.challenger"), "native challenger does not own the input")
    if ready == ("no", "unknown"):
        return slot, False
    _require(ready == ("yes", "accept"), "native challenger does not have accept focus")
    return slot, count == "2/8"


def _guest_css(values):
    return (values.get("screen"), values.get("screen.context"), values.get("observation.active"),
            values.get("dialog"), values.get("input.owner"), values.get("input.ready")) == (
                "css.smash", "local_wireless", "yes", "none", "native", "yes")


MANUAL_PICK_CAP_SECONDS = 90


class ManualPickExpired(RuntimeError):
    """The supplied pilot interval expired and cannot be resumed."""


def pick_requires_authorization(rows):
    return any(step.get("run") == "routes_online:ldn_join"
               and step.get("args", {}).get("manual_guest_pick") is True
               for row in rows for step in row["steps"])


def manual_pick_authorization(grant, session):
    fields = {"session", "operator", "authorized_at", "verbatim"}
    if (not isinstance(grant, dict) or set(grant) != fields
            or not all(isinstance(value, str) and value.strip() for value in grant.values())):
        raise ValueError("Manual guest pick authorization requires session, operator, authorized_at and verbatim")
    if session is None or grant["session"] != str(Path(session).resolve()):
        raise ValueError("Manual guest pick authorization belongs to a different session")
    if datetime.fromisoformat(grant["authorized_at"]).utcoffset() is None:
        raise ValueError("Manual guest pick authorization must record a time with its UTC offset")
    return grant.copy()


def _write_once(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def bind_manual_pick_authorization(grant, session):
    session = Path(session).resolve()
    record = manual_pick_authorization(grant, session)
    path = session / "ldn-manual-guest-pick-grant.json"
    used = session / "ldn-manual-guest-pick-used.json"
    _require(not used.exists() and not used.is_symlink(), "this session already used its manual guest pick")
    try:
        _write_once(path, record)
    except FileExistsError:
        if path.is_symlink() or json.loads(path.read_bytes()) != record:
            raise ValueError("This run already recorded a different manual guest pick authorization")
    return session, record


def _pilot_css(values):
    # This only identifies the screen where the pilot can look at the picture.
    # The withheld Tile Cursor owner fields never authorize runner input.
    return ((values.get("screen"), values.get("screen.context"), values.get("observation.active"),
             values.get("focus.source")) == ("css.smash", "local_wireless", "yes", "tile.cursor")
            and values.get("dialog") in ("none", "unknown")
            and values.get("input.owner") in ("native", "unknown"))


def run(io, *, cap, ready_guest=None, manual_guest=None):
    """Execute bridge-authorized Join, optionally pausing for a pilot at guest CSS."""
    _require(ready_guest is None or manual_guest is None, "choose one guest registration path")
    started = io.now()
    deadline = started + cap
    host, guest = io.read("host"), io.read("guest")
    hv, gv = _block(host), _block(guest)
    hb, gb = host["boot"], guest["boot"]
    _require(hb != gb, "host and guest must be different native boots")
    owner = _owned(io, hb)
    _host_ready(hv, "1/8")
    _require((hv.get("dialog"), hv.get("input.owner")) == ("none", "native"), "unexpected host prompt already present")
    name, token = hv.get("ldn.host.name"), _identity(hv)
    _require(_text(name), "owned host did not publish its native room name")
    guest, gv, select = _focus_target(io, guest, token[0], name, deadline)
    io.save("selection", {"host": host, "guest": guest, "owner": owner})
    host = io.read("host")
    hv = _same_host(host, hb, token, name)
    _host_ready(hv, "1/8")
    _require((hv.get("dialog"), hv.get("input.owner")) == ("none", "native") and _owned(io, hb) == owner, "host prompt or ownership changed")
    io.check()
    io.once(hb, gb, token)
    current = io.read("guest")
    final = _block(current, gb)
    _require(current["frame"] >= guest["frame"] and int(final["observation"]) >= int(gv["observation"])
             and _selection(final, token[0], name) == select, "native room selection changed before dispatch")
    requested = io.now()
    _require(requested < deadline, "timed out before request dispatch")
    io.send("guest", "a", 100)
    io.save("requested", {"host": host, "guest": current})
    while io.now() < deadline:
        io.check()
        sample = io.read("host")
        cv = _same_host(sample, hb, token, name)
        if cv.get("ldn.request_pending") == "no":
            count = cv.get("ldn.net.nodes")
            _require(count in ("1/8", "2/8"), "unexpected host transport count while awaiting prompt")
            _host_ready(cv, count)
            _require(cv.get("dialog") == "none", "unexpected host prompt")
            io.delay()
            continue
        slot, ready = _pending(sample, cv, host, select[2])
        if not ready:
            io.delay()
            continue
        io.save("challenger", sample)
        _require(_owned(io, hb) == owner, "host ownership changed before approval")
        io.check()
        guest_wait = io.read("guest")
        waiting = _block(guest_wait, gb)
        _require(guest_wait["frame"] > current["frame"] and
                 int(waiting["observation"]) > int(current["values"]["observation"]) and
                 (waiting.get("screen"), waiting.get("dialog"), waiting.get("input.owner"), waiting.get("input.ready"))
                 == ("ldn.room_list", "ldn.wait", "ldn.wait", "no"),
                 "requesting guest is no longer in its verified native wait popup")
        io.save("guest_before_approval", guest_wait)
        last = io.read("host")
        final = _same_host(last, hb, token, name)
        _require(last["frame"] >= sample["frame"] and int(final["observation"]) >= int(cv["observation"])
                 and _pending(last, final, host, select[2]) == (slot, True), "native challenger changed before approval")
        approved = io.now()
        _require(approved < deadline, "timed out before approval dispatch")
        io.send("host", "a", 100)
        io.save("approved", last)
        break
    else:
        raise RuntimeError("Local Wireless Join: timed out waiting for the named challenger")
    def approved_host(*, include_deadline=True):
        io.check()
        approved = _same_host(io.read("host"), hb, token, name)
        _host_ready(approved, "2/8")
        _require(approved.get("dialog") == "none" and _owned(io, hb) == owner
                 and (not include_deadline or io.now() < deadline),
                 "approved host, room or deadline changed during guest registration")
        return True

    registering = False
    pilot_seconds = 0.0
    has_registration = ready_guest is not None or manual_guest is not None
    while io.now() < deadline:
        io.check()
        a, b = io.read("host"), io.read("guest")
        hv, gv = _same_host(a, hb, token, name), _block(b, gb, require_active=not has_registration)
        pending = hv.get("ldn.request_pending")
        host_dialog = hv.get("dialog")
        if pending == "yes":
            _require(_pending(a, hv, host, select[2], after_approval=True)[0] == slot, "unexpected challenger after approval")
        else:
            _host_ready(hv, "2/8")
            _require(host_dialog in ("none", "unknown"), "unexpected host dialog after approval")
        host_closed = pending == "no" and host_dialog == "none"
        if (gv.get("screen"), gv.get("observation.active")) == ("ldn.waiting", "yes"):
            guest_dialog = gv.get("dialog")
            _require(gv.get("ldn.role") == "guest" and guest_dialog in ("none", "unknown")
                     and gv.get("ldn.net.nodes") == "2/8" and _identity(gv) == token,
                     "guest membership differs from the owned host room")
            if host_closed and guest_dialog == "none":
                _require(a["frame"] > last["frame"] and b["frame"] > guest_wait["frame"]
                         and int(hv["observation"]) > int(last["values"]["observation"])
                         and int(gv["observation"]) > int(waiting["observation"]),
                         "both native membership observations must be newer than their input fences")
                data = {"room": {"network": token, "boots": {"host": hb, "guest": gb}}, "host": a, "guest": b}
                observed = io.now()
                _require(observed < deadline, "timed out confirming native membership")
                data["timing_seconds"] = {
                    "admission_to_membership": observed - started,
                    "request_to_approval": approved - requested,
                    "approval_to_membership": observed - approved,
                }
                if manual_guest is not None:
                    data["timing_seconds"].update({
                        "manual_guest_registration": pilot_seconds,
                        "admission_to_membership_bridge": observed - started - pilot_seconds,
                        "approval_to_membership_bridge": observed - approved - pilot_seconds,
                    })
                    data["guest_registration"] = "hand-driven" if registering else "no-css-handoff"
                io.save("joined", data)
                return data
        elif ((ready_guest is not None and _guest_css(gv))
              or (manual_guest is not None and _pilot_css(gv))):
            if not registering and host_closed:
                _require(b["frame"] > current["frame"] and int(gv["observation"]) > int(current["values"]["observation"]),
                         "guest character select predates the native request")
                registering = True
                if manual_guest is not None:
                    _require(io.now() < deadline, "timed out before the manual guest handoff")
                    pilot_seconds = manual_guest(b, approved_host)
                    deadline += pilot_seconds
                else:
                    ready_guest(b, approved_host)
        else:
            waiting_for_approval = (gv.get("screen"), gv.get("dialog")) == ("ldn.room_list", "ldn.wait")
            inactive_transition = (has_registration
                                   and gv.get("observation.active") == "no" and gv.get("screen") == "unknown"
                                   and gv.get("dialog") in ("none", "unknown"))
            css_settling = (has_registration and gv.get("screen") == "css.smash"
                            and gv.get("screen.context") == "local_wireless"
                            and gv.get("input.ready") == "no"
                            and gv.get("dialog") in ("none", "unknown")
                            and gv.get("input.owner") in ("native", "unknown"))
            _require(waiting_for_approval or inactive_transition or css_settling,
                     "unexpected native guest screen after request")
        io.delay()
    raise RuntimeError("Local Wireless Join: timed out waiting for both native members")


class BridgeJoin:
    def __init__(self, ctx, host, guest):
        from runner import StepContext
        import routes

        self.context = ctx
        self.seats = {"host": StepContext(ctx.runner, host), "guest": StepContext(ctx.runner, guest)}
        self.readers = {role: routes.BridgePickerIO(seat) for role, seat in self.seats.items()
                        if seat.instance.get("managed_peer") is not True}
        journal = getattr(ctx.runner, "ldn_join_journal", None)
        if any(seat.instance.get("managed_peer") is True for seat in self.seats.values()) and journal is None:
            raise RuntimeError("Managed native Join needs the persisted session dispatch journal")
        self.journal = Path(journal) if journal is not None else Path(ctx.runner.out) / "ldn-join-dispatched"
        self.routes = routes
        self.evidence = {}
        self.request_dispatched = False
        self.dialog_checked = False
        self.manual_authorization = None
        self.manual_dispatch = None

    def enable_manual_pick(self):
        self.manual_authorization = getattr(self.context.runner, "ldn_manual_authorization", None)
        _require(self.manual_authorization is not None, "hand-driven guest pick lacks this run's startup authorization")
        self.save("manual-guest-pick-authorization", self.manual_authorization[1])

    def read(self, role):
        seat = self.seats[role]
        if seat.instance.get("managed_peer") is True:
            return seat.runner.peer_ui(seat.on, 5)
        return self.readers[role].read("ssbu.ui", 5).block

    def ready_guest(self, fighter, before, approved_host):
        seat = self.seats["guest"]
        approved_host()
        current = self.read("guest")
        _require(_guest_css(_block(current, before["boot"])) and current["frame"] >= before["frame"],
                 "guest no longer owns native character select")
        entry = self.routes.fighter_entry(fighter)
        chosen = self.routes.pick_local_fighter(seat, fighter, take_back=True, expected_context="local_wireless")
        _require(chosen.get("kind") == str(fighter) and chosen.get("name") == entry["name"],
                 "guest native fighter identity differs after placement")
        approved_host()
        tile = self.readers["guest"].read("tile.cursor", 5).block
        values = tile.get("values", {})
        _require(tile.get("name") == "tile.cursor" and tile.get("filtered") is False and tile.get("boot") == before["boot"]
                 and (values.get("screen"), values.get("local.token"), values.get("carried"),
                      values.get("placed.kind"), values.get("placed.name"), values.get("placed.form")) ==
                     ("css", "placed", "none", str(fighter), entry["name"], "default"),
                 "guest native fighter changed before Ready")
        final = self.read("guest")
        _require(_guest_css(_block(final, before["boot"])) and final["frame"] >= current["frame"],
                 "guest native character select changed before Ready")
        self.save("fighter", {"fighter": chosen, "screen": final, "tile": tile})
        self.send("guest", "plus", 120)

    def manual_guest_pick(self, before, check_host):
        """Pause at witnessed CSS so the pilot can use the owned guest's live picture."""
        guest = self.seats["guest"]
        picture = guest.shot("manual-guest-fighter-pick")
        try:
            with Path(picture).open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except OSError as error:
            raise RuntimeError("Local Wireless Join: the owned pilot picture could not be retained") from error
        check_host()
        started = self.now()
        handoff = {"guest": before, "picture": str(picture), "sha256": digest,
                   "cap_seconds": MANUAL_PICK_CAP_SECONDS, "deadline_monotonic": started + MANUAL_PICK_CAP_SECONDS}
        self.save("manual-guest-pick-start", handoff)
        print(json.dumps({"status": "MANUAL GUEST FIGHTER PICK", **handoff}), flush=True)
        state = before
        while self.now() - started < MANUAL_PICK_CAP_SECONDS:
            self.check()
            state = self.read("guest")
            elapsed = self.now() - started
            if elapsed >= MANUAL_PICK_CAP_SECONDS:
                break
            values = _block(state, before["boot"], require_active=False)
            screen = values.get("screen")
            if (screen, values.get("observation.active")) == ("ldn.waiting", "yes"):
                _require(state["frame"] > before["frame"]
                         and int(values["observation"]) > int(before["values"]["observation"]),
                         "guest Waiting predates the pictured fighter pick")
                check_host(include_deadline=False)
                self.save("manual-guest-pick-end", {"guest": state, "seconds": elapsed})
                return elapsed
            transition = (screen, values.get("observation.active")) == ("unknown", "no")
            _require(_pilot_css(values) or (transition and values.get("dialog") in ("none", "unknown")),
                     "unexpected native guest screen during the hand-driven pick")
            check_host(include_deadline=False)
            self.delay()
        self.expire_manual_pick(before, state)

    def expire_manual_pick(self, before, last):
        session, grant = self.manual_authorization
        expired = {"authorization": grant, "pilot_seconds": MANUAL_PICK_CAP_SECONDS,
                   "before": before, "last": last, "dispatch": self.manual_dispatch}
        receipt = session / "ldn-manual-guest-pick-expired.json"
        _write_once(receipt, expired)
        self.save("manual-guest-pick-expired", expired)
        leave = {"outcome": "hold", "receipt": str(receipt)}
        try:
            self.check()
            waiting = self.read("guest")
            values = _block(waiting, before["boot"])
            _require((values.get("screen"), values.get("ldn.role"), values.get("ldn.net.nodes"),
                      values.get("input.owner"), values.get("dialog")) ==
                     ("ldn.waiting", "guest", "2/8", "native", "none")
                     and waiting["frame"] > before["frame"]
                     and int(values["observation"]) > int(before["values"]["observation"])
                     and _identity(values) == tuple(self.manual_dispatch["room"]),
                     "verified same-room native guest Waiting is unavailable for qualified Leave")
            cleanup = getattr(self.context.runner, "ldn_ordered_leave", None)
            _require(callable(cleanup), "this seat has no qualified native Leave route")
            owner = {"boot": waiting["boot"], **{k: values[k] for k in ("ldn.net.key", "ldn.net.bssid", "ldn.net.session")}}
            leave = {"outcome": "left", "receipt": str(receipt),
                     "leave": cleanup(self.seats["guest"], "guest", owner)}
        except Exception as error:
            leave["reason"] = str(error) + "; witnessed owner handback required"
            hold = getattr(self.context.runner, "ldn_manual_hold", None)
            if callable(hold):
                hold(leave)
        finally:
            _write_once(session / "ldn-manual-guest-pick-leave.json", leave)
            self.save("manual-guest-pick-leave", leave)
        raise ManualPickExpired("Local Wireless Join: hand-driven guest pick timed out after 90 seconds")

    def owned(self, boot):
        return self.context.runner.verify_ldn_peer(self.seats["host"].on, boot)

    def check(self):
        self.context.check_stop()

    def once(self, host, guest, room):
        if self.manual_authorization is not None:
            session, grant = self.manual_authorization
            self.manual_dispatch = {"authorization": grant, "host_boot": host, "guest_boot": guest, "room": room}
            try:
                _write_once(session / "ldn-manual-guest-pick-used.json", self.manual_dispatch)
            except FileExistsError as error:
                raise RuntimeError("Local Wireless Join: this session already used its manual guest pick") from error
        key = hashlib.sha256(json.dumps([host, guest, room]).encode()).hexdigest()
        receipt = self.journal / (key + ".json")
        receipt.parent.mkdir(parents=True, exist_ok=True)
        try:
            with receipt.open("x", encoding="utf-8") as stream:
                json.dump({"host_boot": host, "guest_boot": guest, "room": room}, stream)
                stream.flush()
                os.fsync(stream.fileno())
        except FileExistsError as error:
            raise RuntimeError("Local Wireless Join: this native visit already used its dispatch") from error

    def send(self, role, button, ms):
        if (role, button) == ("guest", "a"):
            self.request_dispatched = True
        self.seats[role].press(button, ms)

    def close_known_guest_dialog(self, reason):
        handler = getattr(self.context.runner, "ldn_join_dialog", None)
        if not self.request_dispatched or self.dialog_checked or not callable(handler):
            return None
        self.check()
        self.dialog_checked = True
        return handler(self.seats["guest"].on, reason)

    now = staticmethod(time.monotonic)

    @staticmethod
    def delay():
        time.sleep(.15)

    def save(self, phase, value):
        self.evidence[phase] = value
        self.routes._save(self.context, "native-join", self.evidence)
