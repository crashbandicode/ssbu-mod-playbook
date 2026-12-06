"""Collect the registered release's guest trace for the solo-room Items row."""
import json
import math
from pathlib import Path
import re
import struct


_BATCH = 128
_MAX_BATCHES = 4
_MAX_RECORDS = 16384
_CAPTURE_FORMAT = {"u8": "<B", "u16": "<H", "u32": "<I", "u64": "<Q", "i32": "<i", "f32": "<f"}
_COUNTERS = ("hits", "matched", "recorded", "dropped", "return_overflow", "abandoned_returns")


def _require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def _uint(value):
    _require(type(value) in (str, int) and str(value).isascii() and str(value).isdecimal(),
             f"Expected an unsigned trace integer, got {value!r}")
    result = int(value)
    _require(result < 1 << 64, "Trace integer exceeds u64")
    return result


def _word(value):
    _require(isinstance(value, str) and re.fullmatch(r"0x[0-9a-fA-F]{1,16}", value),
             "Expected a hexadecimal trace register or address")
    return int(value, 16)


def _value(record, field):
    if "register" in field:
        value = record.get("registers", {}).get(field["register"])
        if value is None:
            return None
        return _word(value) & ((1 << field.get("bits", 64)) - 1)
    hits = [row for row in record.get("captures", ()) if row.get("expression") == field["capture"]]
    if len(hits) != 1 or hits[0].get("error") or hits[0].get("type") != field["type"]:
        return None
    try:
        value, = struct.unpack(_CAPTURE_FORMAT[field["type"]], bytes.fromhex(hits[0]["hex"]))
    except (KeyError, ValueError, TypeError, struct.error):
        return None
    return value if math.isfinite(value) else None


def _matches(rule, value):
    expected = rule["value"]
    match rule["op"]:
        case "eq":
            return value == expected
        case "ne":
            return value != expected
        case "lt":
            return value < expected
        case "mask-zero":
            return value & expected == 0
        case "mask-set":
            return value & expected != 0
    raise RuntimeError("Unrecognized registered item predicate")


def _read(path):
    return json.loads(Path(path).read_bytes())


def _points(points, sampled):
    _require(isinstance(points, list) and 0 < len(points) <= 64, "Unbounded room item point list")
    by_target = {}
    for point in points:
        target = point["target"]
        _require(isinstance(target, str) and target not in by_target, "Ambiguous room item point")
        _require(set(point) <= {"target", "mode", "registers", "captures", "max_hits"},
                 "Unsupported room item trace option")
        mode = point.get("mode", "records")
        _require(mode in ("records", "counters") and len(point.get("captures", ())) <= 8,
                 "Invalid room item trace mode or capture count")
        _require((point.get("max_hits"), mode) == (2, "records") if sampled else "max_hits" not in point,
                 "Room item samples need a two-hit cap and persistent probes must stay armed")
        by_target[target] = point
    return by_target


class RoomItemTrace:
    """Own trace IDs and receipts for one already-qualified solo-room row."""

    def __init__(self, ctx, points_path, samples_path):
        self.ctx = ctx
        self.contract = _read(points_path)
        _require(self.contract.get("schema") == 2, "Unknown registered room item trace schema")
        self.persistent = _points(self.contract["points"], False)
        self.samples = _points(_read(samples_path)["points"], True)
        self._check_contract()
        self.targets = {}
        self.process = None
        self.output = None
        self.output_id = None
        self.output_size = None
        self.cursor = 0
        self.ids = {}
        self.active = set()
        self.current_samples = set()
        self.checkpoints = {}
        self.records = []
        self.reads = []
        self.resolutions = []
        self.issues = []
        self.cleanup = []
        self.modules = {}
        self.last_counters = {}

    def _check_contract(self):
        known = self.persistent.keys() | self.samples.keys()
        signals = self.contract["readbacks"]
        _require(self.contract["modules"] and all(signal["target"] in known for signal in signals.values()),
                 "An item trace signal is missing its registered probe")
        _require(self.contract["suppress_points"]
                 and all(target in self.persistent for target in self.contract["suppress_points"])
                 and self.contract["removal_id"]["target"] in self.persistent,
                 "The registered item trace is missing a suppression or removal probe")
        for rule in self.contract["predicates"] + self.contract["creation_checks"]:
            _require(rule["signal"] in signals and rule["producer"]
                     and all(rule[key] in self.persistent for key in ("before", "after") if key in rule),
                     "An item decision is missing its registered producer")
        for rule in self.contract["predicates"]:
            _require(rule["kind"] in ("eligibility", "lottery", "creation", "trainingrooms"),
                     "Unknown item decision kind")
            if rule["kind"] in ("lottery", "trainingrooms"):
                target = signals[rule["signal"]]["target"]
                _require(target == rule["before"] and target in self.persistent
                         and (rule["kind"] == "lottery" or target in self.contract["suppress_points"]),
                         "An item decision and its instruction counter disagree")

    def __enter__(self):
        try:
            self._arm()
        except BaseException as error:
            self._finish(error)
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        self._finish(exc)
        return False

    def _finish(self, failure):
        self._disarm(self.active)
        if self.cleanup:
            message = f"Room item trace disarm failed: {self.cleanup}"
            if failure is not None:
                message += f" (original failure: {failure})"
            raise RuntimeError(message) from failure

    def _arm(self):
        modules = self.ctx.call("modules.list")["modules"]
        for name, build_id in self.contract["modules"].items():
            matches = [row for row in modules if row["name"] == name]
            _require(len(matches) == 1 and matches[0]["build_id"].lower() == build_id,
                     f"Exact registered item trace module unavailable: {name}")
            self.modules[name] = matches[0]
        for target in self.persistent.keys() | self.samples.keys():
            if "!" in target:
                name, _ = target.split("!", 1)
                offset = _word(self.contract["symbol_offsets"][target])
            else:
                name, offset_text = target.rsplit("+", 1)
                offset = _word(offset_text)
            module = self.modules[name]
            _require(offset % 4 == 0 and offset + 4 <= _uint(module["size"]),
                     f"Item trace point lies outside the qualified module: {target}")
            self.targets[target] = _word(module["base"]) + offset
        baseline = self.ctx.call("trace.list")
        self.output = baseline["output"]
        _require(self.output and not baseline["boot_error"] and not baseline["output_error"],
                 "The owned trace sink must be configured before the Items row")
        _require(Path(self.output).resolve() == Path(self.ctx.instance["trace_jsonl"]).resolve(),
                 "The trace server is writing outside the owned receipt")
        self._check_output()
        self.file_lost = _uint(baseline["file_lost"])
        _require(self._drain(keep=False), "The baseline trace cursor did not catch up")
        self._arm_points(self.persistent, "persistent")

    def _arm_points(self, points, phase):
        result = set()
        for target, params in points.items():
            reply = self.ctx.call("trace.arm", params)
            point_id = str(_uint(reply["id"]))
            _require(point_id != "0" and point_id not in self.ids,
                     "The trace server reused an owned point ID")
            self.ids[point_id] = {"target": target, "mode": params.get("mode", "records"),
                                  "phase": phase, "arm_reply": reply}
            self.active.add(point_id)
            result.add(point_id)
        self._snapshot("trace.list")
        return result

    def _check_output(self):
        file = Path(self.output).stat()
        identity = (file.st_dev, file.st_ino)
        _require(self.output_id is None or (identity == self.output_id and file.st_size >= self.output_size),
                 "The owned item trace file was replaced or truncated")
        self.output_id = identity
        self.output_size = file.st_size

    def _snapshot(self, method):
        reply = self.ctx.call(method)
        self.resolutions.append(reply)
        _require(reply["output"] == self.output and not reply["output_error"] and not reply["boot_error"],
                 "The owned room trace sink changed or failed")
        self._check_output()
        if _uint(reply["file_lost"]) != self.file_lost:
            self._issue("Eden lost records from the trace output file")
        rows = {}
        for point in reply["points"]:
            point_id = str(_uint(point["id"]))
            if point_id not in self.active:
                continue
            spec = self.ids[point_id]
            process = _uint(point["process_id"])
            states = ("armed",) if spec["phase"] == "persistent" else ("armed", "completed")
            _require(point_id not in rows and process > 0 and point["target"] == spec["target"]
                     and point["mode"] == spec["mode"] and point["state"] in states
                     and _word(point["address"]) == self.targets[spec["target"]],
                     f"Owned trace point did not retain its exact resolution: {spec['target']}")
            if self.process is None:
                self.process = process
            _require(process == self.process, "Room item trace process identity changed")
            counts = {key: _uint(point[key]) for key in _COUNTERS}
            old = self.last_counters.get(point_id, {})
            _require(all(value >= old.get(key, 0) for key, value in counts.items()),
                     "Room item trace counters went backwards")
            self.last_counters[point_id] = counts
            rows[point_id] = counts
        _require(set(rows) == self.active, "An owned room item probe disappeared from the trace")
        return rows

    def _issue(self, issue):
        if issue not in self.issues:
            self.issues.append(issue)

    def _drain(self, keep=True):
        for _ in range(_MAX_BATCHES):
            after = self.cursor
            reply = self.ctx.call("trace.read", {"after": str(after), "limit": _BATCH}, job_cap=2)
            lost = _uint(reply["lost"])
            cursor = _uint(reply["next"])
            records = reply["records"]
            _require(isinstance(records, list) and len(records) <= _BATCH and cursor >= after,
                     "Room item trace cursor or batch bounds changed")
            self.cursor = cursor
            self.reads.append({"after": after, "next": cursor, "lost": lost,
                               "evicted": _uint(reply["evicted"]), "records": len(records)})
            if keep and lost:
                self._issue("Eden trace records were missed between cursor reads")
            previous = after
            for row in records:
                sequence = _uint(row["sequence"])
                _require(previous < sequence <= cursor, "Room item trace sequence was repeated or reversed")
                previous = sequence
                point_id = str(_uint(row["point_id"]))
                if keep and point_id in self.ids:
                    _require(type(row["schema"]) is int and row["schema"] == 1 and row["event"] == "entry"
                             and _uint(row["process_id"]) == self.process and _uint(row["thread_id"]) > 0,
                             "An owned room item record is from the wrong process or event")
                    if len(self.records) == _MAX_RECORDS:
                        self._issue("Bounded receipt reached its record limit; retain the original JSONL")
                    else:
                        self.records.append(row)
            _require(not records or previous == cursor, "Room item cursor does not match its final record")
            if len(records) < _BATCH:
                return True
        return False

    def collect(self):
        """Drain bounded batches while the wrapper observes the native room."""
        return self._drain()

    def checkpoint(self, name):
        """Fence one named sample window after the wrapper verifies room and menu ownership."""
        before = {"off": None, "off_end": "off", "on": "off_end", "final": "on", "cleared": "final"}
        _require(name in before and name not in self.checkpoints
                 and (before[name] is None or before[name] in self.checkpoints),
                 f"Unexpected room item trace checkpoint: {name}")
        snapshot = self._snapshot("trace.counters")
        if not self.collect():
            self._issue("A named room item checkpoint could not drain the bounded trace backlog")
        self.checkpoints[name] = {"cursor": self.cursor, "counters": snapshot}

    def sample(self, phase):
        """Arm the registered two-hit probes at the current qualified boundary."""
        checkpoint = {"off": "off", "on": "on", "terminal": "on"}.get(phase)
        _require(checkpoint in self.checkpoints and "final" not in self.checkpoints
                 and not any(point["phase"] == phase for point in self.ids.values()),
                 f"Room item sample is outside its checkpoint: {phase}")
        if self.current_samples:
            if not self.collect():
                self._issue("A completed room item sample could not drain its backlog")
            self._snapshot("trace.counters")
            self._disarm(self.current_samples)
            _require(not self.cleanup, "Could not replace the previous room item samples")
        self.current_samples = self._arm_points(self.samples, phase)

    def _disarm(self, ids):
        for point_id in sorted(ids, key=int):
            try:
                self.ctx.call("trace.disarm", {"id": point_id}, job_cap=2)
            except Exception as error:
                self.cleanup.append({"id": point_id, "error": str(error)})
            else:
                self.active.discard(point_id)

    def _records_between(self, start, end):
        low = self.checkpoints[start]["cursor"]
        high = self.checkpoints[end]["cursor"]
        return [row for row in self.records if low < _uint(row["sequence"]) <= high]

    def _values(self, records, signal, phases=("persistent", "on", "terminal")):
        for record in records:
            spec = self.ids[str(_uint(record["point_id"]))]
            if spec["target"] != signal["target"] or spec["phase"] not in phases:
                continue
            value = _value(record, signal)
            if value is not None:
                yield {"value": value, "id": str(record["point_id"]), "sequence": str(record["sequence"]),
                       "frame": str(record["frame"]), "thread": str(record["thread_id"]),
                       "phase": spec["phase"]}

    def _deltas(self, start, end):
        low = self.checkpoints[start]["counters"]
        high = self.checkpoints[end]["counters"]
        return {spec["target"]: {key: high[point_id][key] - low[point_id][key] for key in _COUNTERS}
                for point_id, spec in self.ids.items() if spec["phase"] == "persistent"}

    def _assessment(self):
        reasons = list(self.issues)
        if self.cleanup:
            reasons.append("An owned room item probe could not be disarmed")
        if not {"on", "final"}.issubset(self.checkpoints):
            return {"outcome": "inconclusive", "reasons": reasons + ["Missing an ordered closed On trace window"]}
        records = self._records_between("on", "final")
        deltas = self._deltas("on", "final")
        hits = {target: counts["hits"] for target, counts in deltas.items()}
        if any(delta["dropped"] or delta["return_overflow"] or delta["abandoned_returns"]
               for delta in deltas.values()):
            reasons.append("An owned persistent trace probe lost records")
        for point_id, spec in self.ids.items():
            if spec["phase"] in ("on", "terminal") and self.last_counters.get(point_id, {}).get("dropped"):
                reasons.append("An owned On sample probe lost records")
                break
        readbacks = {name: list(self._values(records, signal))
                     for name, signal in self.contract["readbacks"].items()}
        evidence = []
        lotteries = {}
        for rule in self.contract["predicates"]:
            values = readbacks[rule["signal"]]
            matched = [value for value in values if _matches(rule, value["value"])]
            if rule["kind"] == "lottery":
                losses = len(matched)
                visits = hits[rule["before"]]
                if len(values) > visits:
                    reasons.append(f"Lottery samples exceed the recorded visits: {rule['producer']}")
                lotteries[rule["producer"]] = {
                    "visits": visits, "wins": len(values) - losses,
                    "losses": losses, "unread_verdicts": max(0, visits - len(values)),
                }
                continue
            if ("before" in rule and not hits[rule["before"]]) or (
                    "after" in rule and hits[rule["after"]]):
                continue
            if matched:
                evidence.append({"decision": rule["name"], "kind": rule["kind"],
                                 "producer": rule["producer"], "values": matched,
                                 "instruction": self.contract["readbacks"][rule["signal"]]["target"]})
        creation = [rule["producer"] for rule in self.contract["creation_checks"]
                    if any(_matches(rule, row["value"]) for row in readbacks[rule["signal"]])]
        suppressed = [entry["producer"] for entry in evidence if entry["kind"] == "trainingrooms"]
        eligibility = [entry["producer"] for entry in evidence if entry["kind"] == "eligibility"]
        tr_stores = {rule["producer"]: hits[rule["before"]] for rule in self.contract["predicates"]
                     if rule["kind"] == "trainingrooms"}
        unattributed = [producer for producer, count in tr_stores.items() if count and producer not in suppressed]
        if unattributed:
            reasons.append("A TrainingRooms store lacked its original eligibility value: " + ", ".join(unattributed))
        if creation:
            reasons.append("A creation path also ran; resolve spawn from the live ItemManager")
        if suppressed and not reasons:
            outcome = "trainingrooms_suppressed"
        elif eligibility and not any(tr_stores.values()) and not reasons:
            outcome = "native_declined"
        else:
            outcome = "inconclusive"
            if not eligibility and not suppressed:
                reasons.append("No exact positive call and rejecting eligibility precondition were established")
        return {"outcome": outcome, "reasons": reasons, "decisions": evidence,
                "counter_deltas": deltas, "readbacks": readbacks, "lotteries": lotteries,
                "trainingrooms_store_visits": tr_stores, "creation_paths": creation}

    def report(self):
        """Retain raw owned receipts and conservative interpretation, without grading the film."""
        removal_ids = []
        if {"final", "cleared"}.issubset(self.checkpoints) and not self.issues and not self.cleanup:
            records = self._records_between("final", "cleared")
            signal = self.contract["removal_id"]
            counts = self._deltas("final", "cleared")[signal["target"]]
            if not any(counts[key] for key in _COUNTERS[3:]):
                removal_ids = sorted({row["value"] for row in self._values(records, signal)})
        off_control = None
        if {"off", "off_end"}.issubset(self.checkpoints):
            rows = self._records_between("off", "off_end")
            off_control = {"counter_deltas": self._deltas("off", "off_end"),
                           "readbacks": {name: list(self._values(rows, signal, ("persistent", "off")))
                                         for name, signal in self.contract["readbacks"].items()}}
        return {"assessment": self._assessment(), "off_control": off_control,
                "removal_ids": removal_ids, "modules": self.modules,
                "output": self.output, "points": self.ids, "resolutions": self.resolutions,
                "checkpoints": self.checkpoints, "reads": self.reads, "records": self.records,
                "issues": self.issues, "cleanup_errors": self.cleanup}
