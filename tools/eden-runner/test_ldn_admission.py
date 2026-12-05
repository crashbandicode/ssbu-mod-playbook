"""The shared Join checks real bridge-field shapes before dispatch."""
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from collections import deque
from unittest import TestCase

import ldn_admission as join


HOST = "0x1234567890abcdef"
GUEST = "0x2234567890abcdef"
KEY = "abcdef01"
BSSID = "020000000001"
SESSION = "a" * 32


def block(boot, frame, **data):
    return {"name": "ssbu.ui", "filtered": False, "boot": boot, "frame": frame,
            "values": {"observation": str(frame), "observation.active": "yes", **data}}


def host(frame=1, *, size="1/8", pending="no", **extra):
    return block(HOST, frame, **{"screen": "ldn.waiting", "ldn.role": "host",
        "ldn.net.key": KEY, "ldn.net.bssid": BSSID, "ldn.net.session": SESSION,
        "ldn.net.nodes": size, "ldn.host.name": "Own Peer",
        "ldn.request_pending": pending, "dialog": "none", "input.owner": "native", **extra})


def guest(frame=3, **extra):
    return block(GUEST, frame, **{"screen": "ldn.room_list", "input.owner": "native", "input.ready": "yes",
        "dialog": "none", "focus.id": "ldn.room." + KEY, "focus.index": "1",
        "focus.label": "Own Peer", "ldn.room.key": KEY, "ldn.room.key.count": "1",
        "ldn.room.rows": "1", "ldn.room.ready": "yes", "ldn.scan.generation": "11",
        "ldn.self.name": "Session Guest", **extra})


def prompt(frame=7, **extra):
    return host(frame, size="2/8", pending="yes", **{
        "dialog": "ldn.challenger", "ldn.prompt": "challenger", "ldn.prompt.name": "Session Guest",
        "ldn.prompt.ready": "yes", "ldn.prompt.focus": "accept", "ldn.request.slot": "1",
        "input.owner": "ldn.challenger", **extra})


def request_wait(frame=6, **extra):
    return block(GUEST, frame, **{"screen": "ldn.room_list", "input.owner": "ldn.wait",
        "input.ready": "no", "dialog": "ldn.wait", "focus.id": "ldn.room_list.ldn.wait", **extra})


def membership(frame=12, **extra):
    return block(GUEST, frame, **{"screen": "ldn.waiting", "ldn.role": "guest",
        "ldn.net.key": KEY, "ldn.net.nodes": "2/8", "ldn.net.bssid": BSSID, "ldn.net.session": SESSION,
        "dialog": "none", **extra})


class IO:
    def __init__(self, hosts=(), guests=()):
        self.hosts = deque(hosts or [host(), host(2), prompt(), prompt(8), host(11, size="2/8")])
        self.guests = deque(guests or [guest(), guest(4), request_wait(), membership()])
        self.inputs = []
        self.evidence = []
        self.stamp = 0
        self.used = False
        self.ownership = {"boot": HOST, "owner": "owned", "label": "peer-run", "source_commit": "c" * 40,
                          "plugin_sha256": "d" * 64, "executable_sha256": "e" * 64}
        self.alter_claim = False

    def read(self, role):
        return (self.hosts if role == "host" else self.guests).popleft()

    def owned(self, boot):
        result = deepcopy(self.ownership)
        if self.alter_claim and self.inputs:
            result["owner"] = "replaced"
        return result

    def send(self, role, button, ms):
        self.inputs.append((role, button, ms))

    def once(self, *identity):
        if self.used:
            raise RuntimeError("used")
        self.used = True

    def check(self):
        pass

    def now(self):
        return self.stamp

    def delay(self):
        self.stamp += 1

    def save(self, phase, value):
        self.evidence.append((phase, value))


class JoinTests(TestCase):
    def test_exact_native_owned_pair_sends_once_each_and_confirms_two_sides(self):
        io = IO()
        data = join.run(io, cap=6)
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])
        self.assertEqual(data["room"]["network"], (KEY, BSSID, SESSION))
        self.assertEqual(data["room"]["boots"], {"host": HOST, "guest": GUEST})
        self.assertEqual([x[0] for x in io.evidence][-1], "joined")

    def test_join_wall_clock_includes_both_pad_holds_and_the_two_final_reads(self):
        io = IO()
        original = io.send
        def send(role, button, ms):
            original(role, button, ms)
            io.stamp += ms / 1000
        io.send = send
        result = join.run(io, cap=6)
        self.assertEqual(result["timing_seconds"], {"admission_to_membership": .2,
                         "request_to_approval": .1, "approval_to_membership": .1})

    def test_approved_native_css_is_readied_once_under_the_same_host_and_room(self):
        css = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                                "input.owner": "native", "input.ready": "yes", "dialog": "none"})
        for enable in (True, False):
            io = IO(hosts=[host(), host(2), prompt(), prompt(8), host(11, size="2/8"), host(12, size="2/8"), host(14, size="2/8")],
                    guests=[guest(), guest(4), request_wait(), css, membership(15)])
            picked = []
            ready = lambda native_before, check: picked.append((native_before, check()))
            if enable:
                self.assertEqual(join.run(io, cap=6, ready_guest=ready)["guest"]["frame"], 15)
                self.assertEqual(picked, [(css, True)])
            else:
                with self.assertRaisesRegex(RuntimeError, "unexpected native guest screen"):
                    join.run(io, cap=6)
                self.assertFalse(picked)
            self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_manual_pick_only_pauses_after_approval_and_reports_separate_wall_time(self):
        css = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                            "focus.source": "tile.cursor", "input.owner": "unknown", "dialog": "unknown"})
        io = IO(hosts=[host(), host(2), prompt(), prompt(8), host(11, size="2/8"),
                       host(12, size="2/8"), host(15, size="2/8")],
                guests=[guest(), guest(4), request_wait(), css, membership(16)])
        called = []
        def pilot(before, check):
            called.append(before)
            self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])
            self.assertTrue(check())
            io.stamp += 25
            return 25
        result = join.run(io, cap=3, manual_guest=pilot)
        self.assertEqual(called, [css])
        self.assertEqual(result["guest"]["frame"], 16)
        self.assertEqual(result["timing_seconds"]["manual_guest_registration"], 25)
        self.assertEqual(result["timing_seconds"]["admission_to_membership_bridge"], 1)
        self.assertEqual(result["timing_seconds"]["admission_to_membership"], 26)
        self.assertEqual(result["timing_seconds"]["approval_to_membership_bridge"], 1)
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])
        self.assertTrue(io.used)

    def test_slow_automatic_css_read_never_publishes_a_late_pilot_handoff(self):
        css = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                                 "focus.source": "tile.cursor", "dialog": "unknown", "input.owner": "unknown"})
        io = IO(guests=[guest(), guest(4), request_wait(), css])
        read = io.read
        def slow_read(role):
            state = read(role)
            if state == css:
                io.stamp += 7
            return state
        io.read = slow_read
        with self.assertRaisesRegex(RuntimeError, "timed out before the manual guest handoff"):
            join.run(io, cap=6, manual_guest=lambda *_: self.fail("late pilot handoff"))
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_pilot_is_never_called_for_foreign_modal_or_stale_fighter_select(self):
        base = {"screen": "css.smash", "screen.context": "local_wireless",
                "focus.source": "tile.cursor", "input.owner": "unknown", "dialog": "unknown"}
        for frame, fields in ((10, {"dialog": "system.error"}), (10, {"input.owner": "tr.menu"}),
                              (10, {"screen.context": "training"}), (3, {}),
                              (10, {"focus.source": "native"})):
            io = IO(guests=[guest(), guest(4), request_wait(), block(GUEST, frame, **(base | fields))])
            with self.subTest(frame=frame, fields=fields), self.assertRaises(RuntimeError):
                join.run(io, cap=6, manual_guest=lambda *_: self.fail("unqualified manual handoff"))
            self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_pilot_cannot_resume_or_retry_after_the_verified_host_room_changes(self):
        css = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                            "focus.source": "tile.cursor", "input.owner": "unknown", "dialog": "unknown"})
        io = IO(hosts=[host(), host(2), prompt(), prompt(8), host(11, size="2/8"),
                       host(12, size="2/8", **{"ldn.net.key": "abcdef02"})],
                guests=[guest(), guest(4), request_wait(), css])
        def pilot(before, check):
            io.stamp += 25
            check()
        with self.assertRaisesRegex(RuntimeError, "owned host room key"):
            join.run(io, cap=6, manual_guest=pilot)
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])
        self.assertTrue(io.used)

    def test_pilot_opt_in_without_a_css_visit_measures_only_bridged_join(self):
        io = IO()
        result = join.run(io, cap=6, manual_guest=lambda *_: self.fail("no CSS handoff needed"))
        self.assertEqual(result["timing_seconds"]["manual_guest_registration"], 0)
        self.assertEqual(result["timing_seconds"]["admission_to_membership_bridge"],
                         result["timing_seconds"]["admission_to_membership"])

    def test_real_pilot_adapter_publishes_owned_picture_without_dispatching_input(self):
        before = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                                   "focus.source": "tile.cursor", "dialog": "unknown", "input.owner": "unknown"})
        for stop in (False, True):
            with self.subTest(unexpected_dialog=stop), TemporaryDirectory() as root:
                picture = Path(root) / "owned-guest.png"
                picture.write_bytes(b"fake captured guest frame")
                backup = io.StringIO()
                shots, checks, evidence = [], [], {}
                probe = join.BridgeJoin.__new__(join.BridgeJoin)
                probe.seats = {"guest": SimpleNamespace(
                    shot=lambda label: (shots.append(label), picture)[1])}
                later = membership(12) if not stop else block(GUEST, 12, screen="system.error", dialog="system.error")
                states = deque([before, later])
                ticks = iter((42, 43, 44, 45, 46))
                probe.now = lambda: next(ticks)
                probe.check = lambda: None
                probe.read = lambda role: states.popleft()
                probe.delay = lambda: None
                probe.send = lambda *_: self.fail("pilot path sent a controller input")
                probe.save = lambda phase, data: evidence.update({phase: data})
                with redirect_stdout(backup):
                    if stop:
                        with self.assertRaisesRegex(RuntimeError, "unexpected native guest screen"):
                            probe.manual_guest_pick(before, lambda **_: checks.append("host"))
                    else:
                        probe.manual_guest_pick(before, lambda **_: checks.append("host"))
                handoff = evidence["manual-guest-pick-start"]
                self.assertEqual(shots, ["manual-guest-fighter-pick"])
                self.assertIn("MANUAL GUEST FIGHTER PICK", backup.getvalue())
                self.assertEqual(handoff["sha256"], hashlib.sha256(picture.read_bytes()).hexdigest())
                self.assertEqual(handoff["picture"], str(picture))
                self.assertEqual(checks, ["host", "host"] if stop else ["host", "host", "host"])
                if stop:
                    self.assertNotIn("manual-guest-pick-end", evidence)
                else:
                    self.assertEqual(evidence["manual-guest-pick-end"], {"guest": later, "seconds": 4})

    def test_manual_grant_is_bound_and_can_be_consumed_only_once_across_visits(self):
        with TemporaryDirectory() as root:
            session = Path(root)
            grant = {"session": root, "operator": "Pilot supervisor",
                     "authorized_at": "2026-12-05T18:07:50Z", "verbatim": "One hand-driven pick."}
            with self.assertRaisesRegex(ValueError, "different session"):
                join.manual_pick_authorization(grant | {"session": "/foreign"}, session)
            with self.assertRaisesRegex(ValueError, "UTC offset"):
                join.manual_pick_authorization(grant | {"authorized_at": "2026-12-05T18:07:50"}, session)
            receipt = join.bind_manual_pick_authorization(grant, session)
            self.assertEqual(receipt[1], grant)
            self.assertEqual(json.loads((session / "ldn-manual-guest-pick-grant.json").read_bytes()), grant)
            adapter = join.BridgeJoin.__new__(join.BridgeJoin)
            adapter.manual_authorization = receipt
            adapter.journal = session / "per-visit"
            adapter.once(HOST, GUEST, (KEY, BSSID, SESSION))
            used = json.loads((session / "ldn-manual-guest-pick-used.json").read_bytes())
            self.assertEqual(used["authorization"], grant)
            self.assertEqual((used["host_boot"], used["guest_boot"]), (HOST, GUEST))
            with self.assertRaisesRegex(RuntimeError, "already used"):
                adapter.once(HOST, "0x3234567890abcdef", ("abcdef02", BSSID, SESSION))
            with self.assertRaisesRegex(RuntimeError, "already used"):
                join.bind_manual_pick_authorization(grant, session)

    def test_unqualified_css_expiry_holds_without_input_and_writes_durable_receipt(self):
        with TemporaryDirectory() as root:
            session = Path(root)
            css = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                                     "focus.source": "tile.cursor", "dialog": "unknown", "input.owner": "unknown"})
            granted = {"session": root, "operator": "Pilot supervisor",
                       "authorized_at": "2026-12-05T18:07:50Z", "verbatim": "One hand-driven pick."}
            adapter = join.BridgeJoin.__new__(join.BridgeJoin)
            adapter.context = SimpleNamespace(runner=SimpleNamespace(
                ldn_ordered_leave=lambda *_: self.fail("Leave cannot input from an unowned picker")))
            adapter.manual_authorization = (session, granted)
            adapter.manual_dispatch = {"host_boot": HOST, "guest_boot": GUEST, "room": [KEY, BSSID, SESSION]}
            adapter.evidence = {}
            adapter.save = lambda key, value: adapter.evidence.update({key: value})
            adapter.check = lambda: None
            adapter.read = lambda _: css
            adapter.send = lambda *_: self.fail("expiry dispatched controller input")
            with self.assertRaisesRegex(join.ManualPickExpired, "timed out"):
                adapter.expire_manual_pick(css, css)
            stopped = json.loads((session / "ldn-manual-guest-pick-expired.json").read_bytes())
            self.assertEqual((stopped["pilot_seconds"], stopped["authorization"]), (90, granted))
            self.assertEqual(adapter.evidence["manual-guest-pick-leave"]["outcome"], "hold")
            self.assertIn("witnessed owner handback", adapter.evidence["manual-guest-pick-leave"]["reason"])

    def test_expiry_calls_only_the_qualified_leave_for_a_fresh_same_room_guest(self):
        for values, leaves in (({"input.owner": "native"}, True),
                               ({"input.owner": "unknown"}, False),
                               ({"input.owner": "native", "ldn.net.key": "abcdef02"}, False)):
            with self.subTest(values=values), TemporaryDirectory() as root:
                session = Path(root)
                css = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                                         "focus.source": "tile.cursor", "dialog": "unknown", "input.owner": "unknown"})
                waiting = membership(15, **values)
                adapter = join.BridgeJoin.__new__(join.BridgeJoin)
                departures, holds = [], []
                guest_seat = object()
                adapter.seats = {"guest": guest_seat}
                adapter.context = SimpleNamespace(runner=SimpleNamespace(
                    ldn_ordered_leave=lambda *args: (departures.append(args), {"main": "observed"})[1],
                    ldn_manual_hold=holds.append))
                adapter.manual_authorization = (session, {"session": root})
                adapter.manual_dispatch = {"host_boot": HOST, "guest_boot": GUEST, "room": [KEY, BSSID, SESSION]}
                adapter.evidence = {}
                adapter.save = lambda key, value: adapter.evidence.update({key: value})
                adapter.check = lambda: None
                adapter.read = lambda _: waiting
                adapter.send = lambda *_: self.fail("expiry independently dispatched controller input")
                with self.assertRaises(join.ManualPickExpired):
                    adapter.expire_manual_pick(css, waiting)
                receipt = json.loads((session / "ldn-manual-guest-pick-leave.json").read_bytes())
                if leaves:
                    self.assertEqual(departures, [(guest_seat, "guest", {
                        "boot": GUEST, "ldn.net.key": KEY, "ldn.net.bssid": BSSID, "ldn.net.session": SESSION})])
                    self.assertEqual(receipt["outcome"], "left")
                    self.assertFalse(holds)
                else:
                    self.assertFalse(departures)
                    self.assertEqual(receipt["outcome"], "hold")
                    self.assertEqual(holds, [receipt])

    def test_actual_pilot_loop_expires_at_ninety_even_if_waiting_was_read(self):
        with TemporaryDirectory() as root:
            picture = Path(root) / "owned-pilot.png"
            picture.write_bytes(b"captured CSS")
            before = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                                       "focus.source": "tile.cursor", "dialog": "unknown", "input.owner": "unknown"})
            late = membership()
            adapter = join.BridgeJoin.__new__(join.BridgeJoin)
            adapter.seats = {"guest": SimpleNamespace(shot=lambda _: picture)}
            adapter.read = lambda _: late
            adapter.save = lambda phase, _: self.assertNotEqual(phase, "manual-guest-pick-end")
            adapter.check = lambda: None
            ticks = iter((5, 94, 95))
            adapter.now = lambda: next(ticks)
            expired = []
            def expire(first, last):
                expired.append((first, last))
                raise join.ManualPickExpired("timed out")
            adapter.expire_manual_pick = expire
            with redirect_stdout(io.StringIO()), self.assertRaises(join.ManualPickExpired):
                adapter.manual_guest_pick(before, lambda **_: None)
            self.assertEqual(expired, [(before, late)])

    def test_transient_host_challenger_during_pilot_pick_ends_handoff(self):
        css = block(GUEST, 10, **{"screen": "css.smash", "screen.context": "local_wireless",
                                  "focus.source": "tile.cursor", "dialog": "unknown", "input.owner": "unknown"})
        with TemporaryDirectory() as root:
            shot = Path(root) / "guest.png"
            shot.write_bytes(b"pilot picture")
            probe = join.BridgeJoin.__new__(join.BridgeJoin)
            probe.seats = {"guest": SimpleNamespace(shot=lambda _: shot)}
            probe.check = probe.delay = lambda: None
            probe.save = lambda *_: None
            probe.now = lambda: 0
            states = iter((css, membership(12)))
            current = {"guest": css}
            def observe(role):
                current["guest"] = next(states)
                return current["guest"]
            probe.read = observe
            checks = []
            def host_check(**kwargs):
                if checks and current["guest"] is css:
                    raise RuntimeError("unexpected challenger")
                checks.append(True)
            with redirect_stdout(io.StringIO()), self.assertRaisesRegex(RuntimeError, "unexpected challenger"):
                probe.manual_guest_pick(css, host_check)

    def test_other_mode_or_modal_css_never_authorizes_fighter_input(self):
        for fields in ({"screen.context": "training"}, {"dialog": "unknown"}, {"input.owner": "tr.menu"}):
            values = {"screen": "css.smash", "screen.context": "local_wireless", "input.owner": "native",
                      "input.ready": "yes", "dialog": "none", **fields}
            io = IO(guests=[guest(), guest(4), request_wait(), block(GUEST, 10, **values)])
            with self.subTest(fields=fields), self.assertRaisesRegex(RuntimeError, "unexpected native guest screen"):
                join.run(io, cap=6, ready_guest=lambda *_: self.fail("unqualified CSS authorized input"))
            self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_changed_selected_name_key_generation_count_or_ownership_sends_no_a(self):
        changes = {"focus.label": "Neighbor", "ldn.room.key": "76543210", "ldn.scan.generation": "12",
                   "ldn.room.key.count": "2", "input.owner": "popup", "focus.index": "2",
                   "ldn.room.ready": "unknown", "ldn.self.name": "Other", "focus.id": "ldn.create_room"}
        for field, replacement in changes.items():
            with self.subTest(field=field):
                io = IO(guests=[guest(), guest(4, **{field: replacement})])
                with self.assertRaises(RuntimeError):
                    join.run(io, cap=6)
                self.assertEqual(io.inputs, [])

    def test_foreign_or_wrong_focus_or_missing_challenger_never_approves(self):
        for field, value in [("ldn.prompt.name", "Stranger"), ("ldn.prompt", "spread"),
                             ("ldn.prompt.ready", "unknown"), ("ldn.prompt.focus", "decline"),
                             ("ldn.request.slot", "2"), ("input.owner", "tr.menu"),
                             ("ldn.net.session", "b" * 32)]:
            with self.subTest(field=field):
                io = IO(hosts=[host(), host(2), prompt(), prompt(8, **{field: value})])
                with self.assertRaises(RuntimeError):
                    join.run(io, cap=6)
                self.assertEqual(io.inputs, [("guest", "a", 100)])

    def test_restarted_guest_or_wrong_prompt_blocks_host_approval(self):
        for state in ({**request_wait(), "boot": HOST}, request_wait(dialog="unknown"),
                      request_wait(**{"input.owner": "native"}), request_wait(4)):
            io = IO(guests=[guest(), guest(4), state])
            with self.subTest(state=state), self.assertRaises(RuntimeError):
                join.run(io, cap=6)
            self.assertEqual(io.inputs, [("guest", "a", 100)])

    def test_prompt_requires_new_same_boot_observation_after_guest_dispatch(self):
        broken = [prompt(2), {**prompt(7), "boot": GUEST}, prompt(7, **{"ldn.prompt.name": "unknown"})]
        for state in broken:
            with self.subTest(state=state):
                io = IO(hosts=[host(), host(2), state])
                with self.assertRaises(RuntimeError):
                    join.run(io, cap=6)
                self.assertEqual(io.inputs, [("guest", "a", 100)])

    def test_live_claim_changed_before_host_approval_fails(self):
        io = IO()
        io.alter_claim = True
        with self.assertRaisesRegex(RuntimeError, "ownership"):
            join.run(io, cap=6)
        self.assertEqual(io.inputs, [("guest", "a", 100)])

    def test_no_retry_after_timeout_or_an_ambiguous_send(self):
        io = IO(hosts=[host(), host(2), *[host(n) for n in range(4, 20)]])
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            join.run(io, cap=3)
        self.assertEqual(io.inputs, [("guest", "a", 100)])
        for ambiguous_ack in (False, True):
            io = IO()
            if ambiguous_ack:
                def send(role, button, ms):
                    io.inputs.append((role, button, ms))
                    raise RuntimeError("connection lost after dispatch")
                io.send = send
                with self.assertRaisesRegex(RuntimeError, "connection lost"):
                    join.run(io, cap=6)
            else:
                io.used = True
            io.hosts = deque([host(), host(2)])
            io.guests = deque([guest(), guest(4)])
            with self.assertRaisesRegex(RuntimeError, "used"):
                join.run(io, cap=6)
            self.assertEqual(len(io.inputs), int(ambiguous_ack))

    def test_unclassified_dialog_cannot_establish_membership_on_either_seat(self):
        for role in ("host", "guest"):
            with self.subTest(role=role):
                hosts = [host(), host(2), prompt(), prompt(8)]
                guests = [guest(), guest(4), request_wait()]
                for offset in range(3):
                    hosts.append(host(11 + 2 * offset, size="2/8",
                                      dialog="unknown" if role == "host" else "none"))
                    guests.append(membership(12 + 2 * offset,
                                             dialog="unknown" if role == "guest" else "none"))
                io = IO(hosts=hosts, guests=guests)
                with self.assertRaisesRegex(RuntimeError, "timed out waiting for both native members"):
                    join.run(io, cap=3)
                self.assertNotIn("joined", [phase for phase, _ in io.evidence])
                self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_transient_unclassified_dialog_on_each_seat_resolves_before_join(self):
        io = IO(hosts=[host(), host(2), prompt(), prompt(8),
                       host(11, size="2/8", dialog="unknown"), host(13, size="2/8"), host(15, size="2/8")],
                guests=[guest(), guest(4), request_wait(), membership(12), membership(14, dialog="unknown"),
                        membership(16)])
        effect = join.run(io, cap=3, ready_guest=lambda *_: self.fail("waiting did not authorize CSS input"))
        self.assertEqual((effect["host"]["frame"], effect["guest"]["frame"]), (15, 16))
        self.assertEqual((effect["host"]["values"]["dialog"], effect["guest"]["values"]["dialog"]), ("none", "none"))
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])
        self.assertEqual([phase for phase, _ in io.evidence].count("joined"), 1)

    def test_membership_reads_must_finish_before_the_deadline(self):
        io = IO()
        read = io.read

        def slow_final_read(role):
            result = read(role)
            if role == "guest" and result["values"].get("ldn.role") == "guest":
                io.stamp = 7
            return result

        io.read = slow_final_read
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            join.run(io, cap=6)
        self.assertNotIn("joined", [phase for phase, _ in io.evidence])

    def test_sdk_count_alone_never_establishes_membership(self):
        io = IO(guests=[guest(), guest(4), request_wait(), membership(**{"ldn.role": "host"})])
        with self.assertRaises(RuntimeError):
            join.run(io, cap=6)
        self.assertEqual(len(io.inputs), 2)

    def test_expected_room_is_not_confirmed_by_pre_dispatch_fenced_frames(self):
        for hosts, guests in (
            ([host(), host(2), prompt(), prompt(8), host(7, size="2/8")], [guest(), guest(4), request_wait(), membership()]),
            ([host(), host(2), prompt(), prompt(8), host(11, size="2/8")], [guest(), guest(4), request_wait(), membership(4)]),
        ):
            with self.subTest(host_frame=hosts[-1]["frame"], guest_frame=guests[-1]["frame"]):
                io = IO(hosts=hosts, guests=guests)
                with self.assertRaisesRegex(RuntimeError, "newer"):
                    join.run(io, cap=6)
                self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_moves_from_the_verified_create_row_to_single_owned_peer(self):
        create = guest(3, **{"focus.id": "ldn.create_room", "focus.index": "0",
                             "focus.label": "Create Room", "ldn.room.key": "unknown",
                             "ldn.room.rows": "unknown", "ldn.scan.generation": "unknown"})
        io = IO(guests=[create, guest(4), guest(5), request_wait(), membership()])
        join.run(io, cap=6)
        self.assertEqual(io.inputs, [("guest", "down", 35), ("guest", "a", 100), ("host", "a", 100)])

    def test_cursor_can_move_past_an_unrelated_row_but_never_after_changed_generation(self):
        stranger = guest(3, **{"focus.id": "ldn.room.11110000", "ldn.room.key": "11110000",
                               "focus.label": "Neighbor", "ldn.room.rows": "2"})
        for changed in (False, True):
            with self.subTest(changed=changed):
                result = guest(4, **{"focus.index": "2", "ldn.room.rows": "2",
                                    "ldn.scan.generation": "12" if changed else "11"})
                io = IO(guests=[stranger, result, deepcopy(result), request_wait(), membership()])
                if changed:
                    with self.assertRaisesRegex(RuntimeError, "generation"):
                        join.run(io, cap=6)
                    self.assertEqual(io.inputs, [("guest", "down", 35)])
                else:
                    join.run(io, cap=6)
                    self.assertEqual(io.inputs, [("guest", "down", 35), ("guest", "a", 100), ("host", "a", 100)])

    def test_expected_transport_arrival_can_precede_native_prompt(self):
        io = IO(hosts=[host(), host(2), host(5, size="2/8"), prompt(), prompt(8), host(11, size="2/8")])
        join.run(io, cap=6)
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_named_pending_prompt_can_wait_for_independent_sdk_poll_without_approving_early(self):
        first = prompt(6)
        first["values"]["ldn.net.nodes"] = "1/8"
        io = IO(hosts=[host(), host(2), first, prompt(), prompt(8), host(11, size="2/8")])
        join.run(io, cap=6)
        accepted = next(data for key, data in io.evidence if key == "approved")
        self.assertEqual(accepted["frame"], 8)
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])

    def test_known_exact_prompt_can_settle_and_close_without_another_press(self):
        opening = prompt(6, **{"ldn.prompt.ready": "no", "ldn.prompt.focus": "unknown"})
        closing = prompt(9, **{"dialog": "unknown", "input.owner": "unknown",
                               "ldn.prompt.ready": "unknown", "ldn.prompt.focus": "unknown"})
        io = IO(hosts=[host(), host(2), opening, prompt(), prompt(8), closing, host(11, size="2/8")],
                guests=[guest(), guest(4), request_wait(), membership(), membership(13)])
        join.run(io, cap=6)
        self.assertEqual(io.inputs, [("guest", "a", 100), ("host", "a", 100)])
        self.assertEqual(io.evidence[-1][0], "joined")


class ManagedAdmissionTests(TestCase):
    def test_only_an_issued_guest_request_can_close_one_known_failure_dialog(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import Mock, patch

        calls = []
        handler = lambda seat, reason: calls.append((seat, reason)) or {"state": "join-unable"}
        with TemporaryDirectory() as root:
            runner = SimpleNamespace(instances={"sw": {}, "peer": {}}, out=Path(root), row_dir=Path(root),
                                     ldn_join_dialog=handler)
            context = SimpleNamespace(runner=runner, check_stop=Mock())
            with patch("routes.BridgePickerIO"):
                bridge = join.BridgeJoin(context, "peer", "sw")
            actions = []
            for role, seat in bridge.seats.items():
                seat.press = lambda button, ms, role=role: actions.append((role, button, ms))
            self.assertIsNone(bridge.close_known_guest_dialog("selection was not committed"))
            bridge.send("guest", "down", 35)
            self.assertIsNone(bridge.close_known_guest_dialog("before ordinary Join A"))
            bridge.send("guest", "a", 100)
            self.assertEqual(bridge.close_known_guest_dialog("host timed out"), {"state": "join-unable"})
            self.assertIsNone(bridge.close_known_guest_dialog("second recovery is forbidden"))
            self.assertEqual(calls, [("sw", "host timed out")])
            self.assertEqual(actions, [("guest", "down", 35), ("guest", "a", 100)])

    def test_managed_host_uses_remote_bridge_and_same_marker_across_runner_outputs(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        with TemporaryDirectory() as path:
            root = Path(path)
            journal = root / "rig" / "ldn-join-dispatched"
            instances = {"peer": {"managed_peer": True}, "sw": {"bridge_log": str(root / "switch.log")}}
            picker = SimpleNamespace(read=lambda provider, cap: SimpleNamespace(block=guest()))

            def initialize(name, with_journal=True):
                runner = SimpleNamespace(instances=instances, out=root / name, row_dir=root / name,
                                         peer_ui=lambda on, cap: host() if (on, cap) == ("peer", 5) else None)
                if with_journal:
                    runner.ldn_join_journal = journal
                return join.BridgeJoin(SimpleNamespace(runner=runner), "peer", "sw")

            with patch("routes.BridgePickerIO", return_value=picker) as init:
                with self.assertRaisesRegex(RuntimeError, "persisted"):
                    initialize("missing", False)
                first = initialize("first")
                self.assertEqual(init.call_args.args[0].on, "sw")
                self.assertEqual(set(first.readers), {"guest"})
                self.assertEqual(first.read("host"), host())
                self.assertEqual(first.read("guest"), guest())
                first.once(HOST, GUEST, (KEY, BSSID, SESSION))
                with self.assertRaisesRegex(RuntimeError, "already used"):
                    initialize("recovery").once(HOST, GUEST, (KEY, BSSID, SESSION))
