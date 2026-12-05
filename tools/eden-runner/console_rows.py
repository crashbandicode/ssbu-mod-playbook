"""Execute the same packet on a claimed Switch, with per-row file custody and bindings."""
import hashlib
import json
from pathlib import Path

import console_evidence
import console_fixtures as files
import console_mapping
import runner
from console_observe import Observations
from physical_bridge import atomic_json


def read(path, default=None):
    path = Path(path)
    return json.loads(path.read_bytes()) if path.exists() else default


def footprint(row):
    entries = row.get("footprint", [])
    if not isinstance(entries, list):
        raise ValueError(f"{row['id']}: footprint must be a list")
    seen = set()
    for item in entries:
        name = item["path"]
        files.components(name)
        if name in seen:
            raise ValueError(f"{row['id']}: duplicate footprint {name}")
        seen.add(name)
        if "requires_preclose" in item and not isinstance(item["requires_preclose"], str):
            raise ValueError("cold read needs its setter row ID")
        if item.get("restore") not in (None, "baseline", "remove-owned") or not (
                "restore" in item or "requires_preclose" in item):
            raise ValueError("footprint needs an original, an owned output, or a preceding cold pair")
    return entries


def native_owned(directory):
    ledgers = [read(Path(directory) / name, {}) for name in ("parity-course-cleanup.json", "parity-owned-files.json")]
    if ledgers[0].keys() & ledgers[1].keys():
        raise RuntimeError("duplicate native output custody")
    return {**ledgers[0], **ledgers[1]}


def reconcile_file_intents(baseline, directory, observer):
    """Recover a game-created output after input dispatch lost its final row receipt."""
    for name, intent in read(Path(directory) / "parity-file-intents.json", {}).items():
        if intent.get("was_absent") is not True or not intent.get("row"):
            raise RuntimeError("incomplete file intent: " + name)
        parts = files.components(name)
        if (len(parts) != 2 or parts[0] not in files.OWNED_DIRS or
                name in read(Path(baseline) / "baseline.json")["files"]):
            raise RuntimeError("file intent does not name a disposable output: " + name)
        digest = observer.file_digest(name, allow_absent=True)
        if digest is None:
            continue
        prior = read(Path(baseline) / "owned.json", {}).get(name)
        if prior and prior["sha256"] != digest:
            raise RuntimeError("owned intent changed after its receipt: " + name)
        if not prior:
            files.record_owned(baseline, intent["row"], name, digest)


def verify_owned_logs(baseline, observer):
    def mirrored(name):
        digest = observer.file_digest(name, allow_absent=True)
        if digest is None:
            return None
        data = (observer.run / "bridge/files" / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError("native diagnostic changed in the controller mirror: " + name)
        return data

    files.observe_native_outputs(baseline, observer.boot, mirrored)
    for name in sorted((read(Path(baseline) / "owned.json", {}).keys() & files.APPEND_LOGS) - files.NATIVE_OUTPUTS):
        digest = observer.file_digest(name)
        files.preclose_log(baseline, name, observer.run / "bridge/files" / name, digest)


class RowChecks:
    def __init__(self, baseline, directory, observer, measure_after=(), tap=None):
        self.baseline = Path(baseline)
        self.observer = observer
        self.directory = Path(directory)
        self.measure_after = set(measure_after)
        self.tap = tap
        self.original = read(self.baseline / "baseline.json")["files"]
        self.history_path = self.baseline / "row-hashes.json"

    def before(self, row, receipt):
        history = read(self.history_path, {})
        for item in footprint(row):
            name = item["path"]
            if item.get("restore") == "baseline" and name not in self.original:
                if name not in files.ROOT_BOOKKEEPING:
                    raise runner.UnmetRecovery(f"baseline lacks {name}")
                existing = self.observer.file_digest(name, allow_absent=True)
                if existing:
                    files.record_owned(self.baseline, row["id"] + ":before", name, existing)
                receipt.setdefault("absent_at_checkout", {})[name] = existing
            if item.get("restore") == "remove-owned" and name in self.original:
                raise runner.UnmetRecovery(f"{name} belongs to the original fixture")
            setter = item.get("requires_preclose")
            if setter:
                prior = history.get(setter, {}).get(name)
                if (not prior or not prior["preclose_sha"] or prior["boot"] == self.observer.boot
                        or self.observer.file_digest(name) != prior["preclose_sha"]):
                    raise runner.UnmetRecovery(f"{setter}/{name}: cold boot or preclose hash differs")

    def after(self, row, receipt):
        key = row["id"]
        history = read(self.history_path, {})
        outcomes = {}
        for item in footprint(row):
            if not item.get("restore"):
                continue
            name = item["path"]
            optional = item["restore"] == "baseline" and name not in self.original and name in files.ROOT_BOOKKEEPING
            digest = self.observer.file_digest(name, allow_absent=True) if optional else self.observer.file_digest(name)
            if name not in self.original and digest:
                files.record_owned(self.baseline, key, name, digest)
            outcomes[name] = {"preclose_sha": digest, "boot": self.observer.boot, "restore": item["restore"],
                              "checkout": "present" if name in self.original else "absent",
                              "observed": "present" if digest else "absent"}
        for name, expected in native_owned(self.directory).items():
            owned = read(self.baseline / "owned.json", {})
            if owned.get(name, {}).get("sha256") == expected:
                continue
            digest = self.observer.file_digest(name)
            if digest != expected:
                raise RuntimeError("incomplete native course custody: " + name)
            files.record_owned(self.baseline, key, name, digest)
        if outcomes:
            history[key] = outcomes
            atomic_json(self.history_path, history)
            receipt["preclose"] = outcomes
        if isinstance(self.observer, Observations):
            verify_owned_logs(self.baseline, self.observer)
        if key in self.measure_after:
            path = self.observer.run / "control-mapping.json"
            result = console_mapping.measure(self.observer, self.tap, path)
            receipt["control_mapping"] = {"path": str(path), "boot": result["boot"], "bindings": result["bindings"]}


def carry_observations(packet, paths, destination, baseline):
    """Copy only named evidence from this session's completed native setter."""
    for item in packet.get("carry", []):
        src = Path(paths[item["packet"]])
        row, file = item["row"], item["file"]
        import re
        if not re.fullmatch(r"[A-Za-z0-9_-]+", row) or not re.fullmatch(r"[A-Za-z0-9_-]+\.json", file):
            raise ValueError("invalid cold artifact name")
        setter = read(src / (row + ".json"))
        if not setter or setter["id"] != row or setter.get("status") not in ("PASS", "RAN-UNVERIFIED"):
            raise RuntimeError("cold artifact lacks a completed setter row: " + row)
        history = read(Path(baseline) / "row-hashes.json", {}).get(row)
        if not history or setter.get("preclose") != history:
            raise RuntimeError("cold setter has no matching boot and file receipts")
        prior = src / row / file
        if prior.resolve() != prior:
            raise ValueError("indirect cold artifact")
        contents = prior.read_bytes()
        json.loads(contents)
        target = destination / row / file
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            if target.read_bytes() != contents:
                raise RuntimeError("copied cold artifact differs")
        else:
            with target.open("xb") as out:
                out.write(contents)
        atomic_json(destination / row / (file + ".origin.json"),
                    {"from": str(prior), "sha256": hashlib.sha256(contents).hexdigest(), "preclose": history})


def play_packet(spec, rig, baseline, directory):
    manifest = Path(spec["manifest"]).resolve()
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    gate = runner.up_check(manifest)
    if gate["errors"]:
        raise RuntimeError("packet gate failed: " + repr(gate["errors"]))
    atomic_json(directory / "packet-gate.json", {**gate["packet_gate"], "manifest_sha256": gate["manifest_sha256"]})
    instance_bytes = (rig.run / "instances.json").read_bytes()
    instances = json.loads(instance_bytes)
    peer = rig.peer if spec.get("managed_peer") else None
    if peer:
        instances["peer"] = {"managed_peer": True, "socket": peer.endpoint, "screenshot_target": "screen"}
    def client(socket):
        return peer if peer and socket == peer.endpoint else rig.runner_client(socket)
    tool = runner.Runner(manifest, instances, directory, 15, client_factory=client,
                         on_failure="stop", instances_sha256=hashlib.sha256(instance_bytes).hexdigest())
    journal = read(rig.run / "journal.json")
    observer = Observations(rig.run, journal["physical_identity"]["boot"])
    def tap(button, ms):
        tool.call("sw", "input.button", {"button": button, "state": "tap", "duration_ms": ms, "lease_ms": ms + 500})
    if peer:
        peer.attach(tool)
        tool.ldn_join_dialog = rig.join_failure
    tool.require_row_recording = True
    tool.session_checks = RowChecks(baseline, directory.parent, observer, spec.get("measure_after", ()), tap)
    try:
        if spec.get("return_to_main"):
            import routes
            ctx = runner.StepContext(tool, "sw")
            ctx.row_dir = directory
            routes.back_to_main(ctx)
        return tool.run(set(spec["rows"]) if "rows" in spec else None)
    finally:
        for client in tool.clients.values():
            client.close()


def certify_packet(spec, directory, stats_log=None):
    rows = runner.expand_library(read(spec["manifest"]))["rows"]
    if "rows" in spec:
        rows = [row for row in rows if row["id"] in spec["rows"]]
    directory.mkdir(parents=True, exist_ok=True)
    return console_evidence.certify_session(directory, rows=rows, stats_log=stats_log)
