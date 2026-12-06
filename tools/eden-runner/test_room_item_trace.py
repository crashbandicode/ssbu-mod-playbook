"""Offline contracts for the closed-room item trace collector."""
from contextlib import nullcontext
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parent / "library" / "packets" / "hw-btt" / "room_item_trace.py"
spec = importlib.util.spec_from_file_location("hw_room_item_trace", SOURCE)
room_item_trace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(room_item_trace)
sys.path[:0] = [str(SOURCE.parent), str(SOURCE.parent.parent / "tr-smoke")]
import room_controls

BEFORE = "main+0x10"
AFTER = "main+0x14"
TIMER = "main+0x18"
CREATE = "main+0x20"
REMOVE = "main+0x24"
STORE = "fixture.nro!store"
OTHER_STORE = "fixture.nro+0x24"
LOTTERY = "main+0x28"
OTHER_LOTTERY = "main+0x2c"
MODULES = [{"name": "main", "build_id": "a" * 64, "base": "0x1000", "size": "256"},
           {"name": "fixture.nro", "build_id": "b" * 64, "base": "0x2000", "size": "256"}]
ADDRESSES = {BEFORE: "0x1010", AFTER: "0x1014", TIMER: "0x1018", CREATE: "0x1020",
             REMOVE: "0x1024", STORE: "0x2020", OTHER_STORE: "0x2024",
             LOTTERY: "0x1028", OTHER_LOTTERY: "0x102c"}


class TraceServer:
    def __init__(self, output):
        self.instance = {"trace_jsonl": str(output)}
        self.output = output
        output.write_text("")
        self.modules = deepcopy(MODULES)
        self.points = {}
        self.disarmed = []
        self.records = []
        self.remaining = {}
        self.file_lost = self.lost = self.evicted = 0
        self.process = 33
        self.foreign = self.call("trace.arm", {"target": TIMER})["id"]

    def call(self, method, params=None, job_cap=15):
        if method == "modules.list":
            return {"modules": deepcopy(self.modules)}
        if method in ("trace.list", "trace.counters"):
            return {"points": list(deepcopy(self.points).values()), "output": str(self.output),
                    "output_error": "", "boot_error": "", "file_lost": str(self.file_lost)}
        if method == "trace.arm":
            point_id = str(len(self.points) + 1)
            target = params["target"]
            self.points[point_id] = {
                "id": point_id, "target": target, "process_id": str(self.process),
                "address": ADDRESSES[target], "state": "armed", "mode": params.get("mode", "records"),
                **{key: "0" for key in room_item_trace._COUNTERS},
            }
            if "max_hits" in params:
                self.remaining[point_id] = params["max_hits"]
            return {"id": point_id}
        if method == "trace.read":
            assert 1 <= params["limit"] <= 128
            records = [row for row in self.records if int(row["sequence"]) > int(params["after"])]
            records = records[:params["limit"]]
            return {"records": deepcopy(records), "next": records[-1]["sequence"] if records else params["after"],
                    "lost": str(self.lost), "evicted": str(self.evicted)}
        if method == "trace.disarm":
            point_id = params["id"]
            self.points[point_id]["state"] = "disarmed"
            self.disarmed.append(point_id)
            return {}
        raise AssertionError(method)

    def active(self, target, mode):
        return [key for key, point in self.points.items() if point["target"] == target
                and point["state"] == "armed" and point["mode"] == mode and key != self.foreign][-1]

    def visit(self, target, *, registers=None, captures=None, mode="records", point_id=None):
        point_id = point_id or self.active(target, mode)
        point = self.points[point_id]
        for key in ("hits", "matched"):
            point[key] = str(int(point[key]) + 1)
        if mode == "records":
            point["recorded"] = str(int(point["recorded"]) + 1)
            self.records.append({"schema": 1, "event": "entry", "point_id": point_id,
                                 "sequence": str(len(self.records) + 1), "frame": "177",
                                 "process_id": str(self.process), "thread_id": "4",
                                 "registers": registers or {}, "captures": captures or []})
            if point_id in self.remaining:
                self.remaining[point_id] -= 1
                if not self.remaining[point_id]:
                    point["state"] = "completed"


def signed_timer(value, *, error=""):
    return [{"expression": "x19+0x4", "type": "i32", "error": error,
             "hex": struct.pack("<i", value).hex()}]


class RoomItemTraceTests(unittest.TestCase):
    def setUp(self):
        path = TemporaryDirectory()
        self.addCleanup(path.cleanup)
        root = Path(path.name)
        self.points = root / "points.json"
        self.samples = root / "samples.json"
        self.server = TraceServer(root / "original.jsonl")

        def counter(target):
            return {"target": target, "mode": "counters"}

        def register(target):
            return {"target": target, "registers": ["x0"]}

        timer = {"target": TIMER, "captures": [{"expression": "x19+0x4", "type": "i32"}]}
        self.contract = {
            "schema": 2, "modules": {m["name"]: m["build_id"] for m in MODULES},
            "symbol_offsets": {STORE: "0x20"}, "suppress_points": [STORE, OTHER_STORE],
            "points": [counter(BEFORE), counter(AFTER), counter(STORE), counter(OTHER_STORE),
                       register(CREATE), register(REMOVE), register(LOTTERY), register(OTHER_LOTTERY)],
            "readbacks": {
                "timer": {"target": TIMER, "capture": "x19+0x4", "type": "i32"},
                "switch": {"target": STORE, "register": "x0", "bits": 32},
                "factory": {"target": CREATE, "register": "x0"},
                "other_switch": {"target": OTHER_STORE, "register": "x0", "bits": 32},
                "lottery": {"target": LOTTERY, "register": "x0", "bits": 32},
                "other_lottery": {"target": OTHER_LOTTERY, "register": "x0", "bits": 32},
            },
            "predicates": [
                {"name": "stock guard", "kind": "eligibility", "producer": "ordinary", "signal": "timer",
                 "op": "lt", "value": 0, "before": BEFORE, "after": AFTER},
                {"name": "trainingrooms store", "kind": "trainingrooms", "producer": "switch",
                 "signal": "switch", "op": "ne", "before": STORE, "value": 0},
                {"name": "trainingrooms second store", "kind": "trainingrooms", "producer": "other switch",
                 "signal": "other_switch", "op": "mask-set", "before": OTHER_STORE, "value": 1},
                {"name": "lottery lost", "kind": "lottery", "producer": "timed",
                 "signal": "lottery", "op": "mask-zero", "before": LOTTERY, "value": 1},
                {"name": "second lottery lost", "kind": "lottery", "producer": "budget",
                 "signal": "other_lottery", "op": "mask-zero", "before": OTHER_LOTTERY, "value": 1},
            ],
            "creation_checks": [{"producer": "factory", "signal": "factory", "op": "ne", "value": 0}],
            "removal_id": {"target": REMOVE, "register": "x0", "bits": 32},
        }
        self.points.write_text(json.dumps(self.contract))
        self.samples.write_text(json.dumps({"points": [dict(timer, max_hits=2),
                                                        dict(register(STORE), max_hits=2),
                                                        dict(register(OTHER_STORE), max_hits=2)]}))
        self.trace = room_item_trace.RoomItemTrace(self.server, self.points, self.samples)

    def enter_off(self, trace):
        trace.checkpoint("off")
        trace.sample("off")

    def enter_on(self, trace):
        trace.checkpoint("off_end")
        trace.checkpoint("on")
        trace.sample("on")

    def visit_guard(self, passed=False, value=-1, error=""):
        self.server.visit(BEFORE, mode="counters")
        self.server.visit(TIMER, captures=signed_timer(value, error=error))
        if passed:
            self.server.visit(AFTER, mode="counters")

    def test_decline_requires_positive_visit_and_a_valid_rejecting_branch_sample(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.visit_guard()
            trace.checkpoint("final")
        data = trace.report()
        self.assertEqual(data["assessment"]["outcome"], "native_declined")
        self.assertEqual(data["assessment"]["decisions"][0]["values"][0]["value"], -1)
        self.assertEqual(data["assessment"]["counter_deltas"][AFTER]["hits"], 0)
        self.assertEqual(data["assessment"]["decisions"][0]["producer"], "ordinary")
        self.assertEqual(data["assessment"]["lotteries"]["timed"]["visits"], 0)
        self.assertTrue(data["records"])
        self.assertCountEqual(self.server.disarmed, data["points"].keys())
        self.assertEqual(self.server.points[self.server.foreign]["state"], "armed")

    def test_absent_after_counter_cannot_replace_the_actual_rejecting_value(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.visit_guard(error="unmapped")
            trace.checkpoint("final")
        data = trace.report()["assessment"]
        self.assertEqual(data["outcome"], "inconclusive")
        self.assertFalse(data["readbacks"]["timer"])

    def test_foreign_and_off_samples_cannot_explain_a_closed_on_window(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.visit_guard()
            off_point = self.server.active(TIMER, "records")
            self.enter_on(trace)
            self.server.visit(BEFORE, mode="counters")
            for point_id in (off_point, self.server.foreign):
                self.server.visit(TIMER, captures=signed_timer(-1), point_id=point_id)
            trace.checkpoint("final")
        data = trace.report()
        self.assertEqual(data["assessment"]["outcome"], "inconclusive")
        self.assertEqual(data["off_control"]["readbacks"]["timer"][0]["value"], -1)
        self.assertFalse(data["assessment"]["readbacks"]["timer"])
        self.assertNotIn(self.server.foreign, {row["point_id"] for row in data["records"]})

    def test_reaching_the_accept_branch_and_factory_prevents_a_native_decline(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.visit_guard(passed=True)
            self.server.visit(CREATE, registers={"x0": "0x7f9"})
            trace.checkpoint("final")
        data = trace.report()["assessment"]
        self.assertEqual(data["outcome"], "inconclusive")
        self.assertEqual(data["creation_paths"], ["factory"])

    def test_store_requires_an_on_window_write_and_previous_eligibility(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.visit_guard()
            self.server.visit(STORE, mode="counters")
            self.server.visit(STORE, registers={"x0": "0x100000000"})
            trace.checkpoint("final")
        data = trace.report()["assessment"]
        self.assertEqual(data["outcome"], "inconclusive")
        self.assertEqual(data["readbacks"]["switch"][0]["value"], 0)

    def test_observed_store_over_old_eligibility_identifies_the_trainingrooms_branch(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.server.visit(STORE, mode="counters")
            self.server.visit(STORE, registers={"x0": "0x100000001"})
            trace.checkpoint("final")
        data = trace.report()["assessment"]
        self.assertEqual(data["outcome"], "trainingrooms_suppressed")
        self.assertEqual(data["decisions"][0]["values"][0]["value"], 1)

    def test_lottery_losses_alone_are_inconclusive(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.server.visit(LOTTERY, registers={"x0": "0x0"})
            self.server.visit(OTHER_LOTTERY, registers={"x0": "0x0"})
            trace.checkpoint("final")
        data = trace.report()["assessment"]
        self.assertEqual(data["outcome"], "inconclusive")
        self.assertEqual(data["lotteries"], {
            "timed": {"visits": 1, "wins": 0, "losses": 1, "unread_verdicts": 0},
            "budget": {"visits": 1, "wins": 0, "losses": 1, "unread_verdicts": 0},
        })

    def test_lottery_wins_and_losses_survive_an_independent_gate_declining(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.visit_guard()
            for value in ("0x0", "0x1"):
                self.server.visit(LOTTERY, registers={"x0": value})
            self.server.visit(OTHER_LOTTERY, registers={"x0": "0x0"})
            self.server.visit(OTHER_LOTTERY)
            trace.checkpoint("final")
        data = trace.report()["assessment"]
        self.assertEqual(data["outcome"], "native_declined")
        self.assertEqual(data["decisions"][0]["producer"], "ordinary")
        self.assertEqual(data["lotteries"]["timed"],
                         {"visits": 2, "wins": 1, "losses": 1, "unread_verdicts": 0})
        self.assertEqual(data["lotteries"]["budget"],
                         {"visits": 2, "wins": 0, "losses": 1, "unread_verdicts": 1})

    def test_other_producers_store_counter_cannot_validate_this_saved_value(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.server.visit(STORE, mode="counters")
            self.enter_on(trace)
            self.server.visit(STORE, registers={"x0": "0x1"})
            self.server.visit(OTHER_STORE, mode="counters")
            trace.checkpoint("final")
        data = trace.report()["assessment"]
        self.assertEqual(data["outcome"], "inconclusive")
        self.assertFalse(data["decisions"])
        self.assertEqual(data["trainingrooms_store_visits"], {"switch": 0, "other switch": 1})

    def test_missing_records_make_a_rejecting_sample_inconclusive(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.visit_guard()
            self.server.lost = 1
            trace.checkpoint("final")
        self.assertEqual(trace.report()["assessment"]["outcome"], "inconclusive")
        self.assertTrue(trace.report()["issues"])

    def test_ring_evictions_that_reader_already_consumed_do_not_invalidate_removal(self):
        with self.trace as trace:
            self.enter_off(trace)
            self.enter_on(trace)
            self.server.visit(REMOVE, registers={"x0": "0x55"})
            trace.checkpoint("final")
            self.server.visit(REMOVE, registers={"x0": "0xab00000031"})
            self.server.evicted = 900
            trace.checkpoint("cleared")
        self.assertEqual(trace.report()["removal_ids"], [49])
        self.assertFalse(trace.report()["issues"])

    def test_disarm_failure_reports_the_cleanup_and_original_error(self):
        for fail_during_setup in (True, False):
            with self.subTest(fail_during_setup=fail_during_setup):
                trace = room_item_trace.RoomItemTrace(self.server, self.points, self.samples)
                original = "setup failed after arming" if fail_during_setup else "no item observed"

                def arm():
                    trace.active.add("17")
                    if fail_during_setup:
                        raise RuntimeError(original)

                with (patch.object(trace, "_arm", side_effect=arm),
                      patch.object(self.server, "call", side_effect=OSError("disarm reply lost")) as call,
                      self.assertRaisesRegex(RuntimeError, "Room item trace disarm failed") as raised):
                    with trace:
                        raise RuntimeError(original)
                self.assertIn(original, str(raised.exception))
                self.assertIn("disarm reply lost", str(raised.exception))
                self.assertEqual(str(raised.exception.__cause__), original)
                call.assert_called_once_with("trace.disarm", {"id": "17"}, job_cap=2)

    def test_items_keeps_disarm_and_no_spawn_errors_if_restore_fails(self):
        ctx = SimpleNamespace(runner=SimpleNamespace(base=self.points.parent))
        owner = {"boot": "owned"}
        data = {}
        call = self.server.call

        def unavailable(method, args=None, **kwargs):
            if method == "trace.disarm" and self.trace.ids[args["id"]]["target"] == BEFORE:
                raise OSError("persistent disarm reply lost")
            return call(method, args, **kwargs)

        def observe(_ctx, _owner, data, _cue, trace):
            self.enter_off(trace)
            self.enter_on(trace)
            data["on_attempted"] = True
            return []

        with (patch.dict(sys.modules, {"room_item_trace": room_item_trace}),
              patch.object(room_item_trace, "RoomItemTrace", return_value=self.trace),
              patch.object(self.server, "call", side_effect=unavailable),
              patch.object(room_controls.routes, "on_switch", return_value=False),
              patch.object(room_controls.room, "entered_identity", return_value=owner),
              patch.object(room_controls, "idle"),
              patch.object(room_controls.item_ram, "attest"),
              patch.object(room_controls.item_ram, "attest_factory"),
              patch.object(room_controls, "lobby_items"),
              patch.object(room_controls, "select_speed"),
              patch.object(room_controls.common, "take", return_value=nullcontext(Mock())),
              patch.object(room_controls, "observe_natural_items", side_effect=observe),
              patch.object(room_controls, "restore_items", side_effect=RuntimeError("Off handback failed")) as restore,
              patch.object(room_controls.common, "save") as save,
              self.assertRaises(RuntimeError) as raised):
            room_controls.traced_items(ctx, [0, 1], data)

        message = str(raised.exception)
        self.assertIn("No active item before the native recording cap: inconclusive", message)
        self.assertIn("persistent disarm reply lost", message)
        self.assertIn("Off handback failed", message)
        self.assertIn("Room item trace disarm failed", str(raised.exception.__cause__))
        restore.assert_called_once_with(ctx, owner, [0, 1], data)
        save.assert_called_once_with(ctx, "solo-room-natural-item-clear", data)
        self.assertEqual(len(data["trace"]["cleanup_errors"]), 1)
        self.assertEqual(len(self.trace.active), 1)
        self.assertNotIn(self.server.foreign, self.server.disarmed)

    def test_unqualified_module_never_arms_a_point(self):
        self.server.modules[0]["build_id"] = "c" * 64
        with self.assertRaisesRegex(RuntimeError, "Exact registered item trace module"):
            with self.trace:
                self.fail("entered without an exact module")
        self.assertEqual(list(self.server.points), [self.server.foreign])
        self.assertFalse(self.server.disarmed)

    def test_wrong_resolution_refuses_and_disarms_only_the_owned_points(self):
        self.trace.persistent[AFTER]["target"] = BEFORE
        with self.assertRaisesRegex(RuntimeError, "exact resolution"):
            with self.trace:
                self.fail("entered without an exact point")
        self.assertCountEqual(self.server.disarmed, self.trace.ids)
        self.assertNotIn(self.server.foreign, self.server.disarmed)

    def test_replaced_receipt_refuses_and_disarms_owned_points(self):
        with self.assertRaisesRegex(RuntimeError, "replaced or truncated"):
            with self.trace as trace:
                substitute = self.server.output.with_suffix(".temp")
                substitute.write_text("replacement")
                substitute.replace(self.server.output)
                trace.checkpoint("off")
        self.assertCountEqual(self.server.disarmed, self.trace.ids)
        self.assertNotIn(self.server.foreign, self.server.disarmed)


if __name__ == "__main__":
    unittest.main()