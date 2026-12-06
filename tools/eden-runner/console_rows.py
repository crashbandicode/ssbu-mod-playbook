"""Execute the same packet on a claimed Switch, with per-row file custody and bindings."""
import hashlib
import json
import re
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
        if item.get("restore"):
            files.declared_path(name)
    return entries


def terminal_footprint(baseline, *directories):
    """Exact paths declared before input, independent of bridge grading receipts."""
    rows = read(Path(baseline) / "fixture-footprint.json", {})
    names = {name for paths in rows.values() for name in paths}
    for directory in directories:
        directory = Path(directory)
        for name, intent in read(directory / "parity-file-intents.json", {}).items():
            if intent.get("was_absent") is True and intent.get("row"):
                names.add(name)
        # The course helper inserts the path before sending Save, then attaches its measured digest.
        names.update(read(directory / "parity-course-cleanup.json", {}))
        for name, entry in read(directory / "recording-footprint.json", {}).get("files", {}).items():
            if entry.get("state") in ("reserved", "created", "removed"):
                names.add(name)
    return {files.declared_path(name) for name in names}


def terminal_file_claims(*directories):
    """Collect completed native file digests across the owned boots."""
    claims = {}

    def collect(name, digest, kind):
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or claims.get(name, digest) != digest):
            raise RuntimeError(f"invalid or conflicting claimed {kind} digest: {name}")
        claims[files.declared_path(name)] = digest

    for directory in directories:
        directory = Path(directory)
        for name, digest in read(directory / "parity-owned-files.json", {}).items():
            if kind := files.terminal_claim_kind(name):
                collect(name, digest, kind)
        for name, digest in read(directory / "parity-course-cleanup.json", {}).items():
            if digest == "pending-native-save":
                continue
            if files.terminal_claim_kind(name) != "Layout" or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise RuntimeError("invalid claimed Layout digest: " + name)
            # Each verified cold boot inherits the last course receipt and can legitimately advance it.
            claims[files.declared_path(name)] = digest
        batch = read(directory / "recording-footprint.json", {}).get("files", {})
        for name, entry in batch.items():
            # A Save can be rewritten or deleted. Retain its latest parity receipt.
            # A reserved recording may have been created before native readback.
            if (files.terminal_claim_kind(name) == "recording"
                    and entry.get("state") == "created" and entry.get("restore") == "remove-owned"):
                collect(name, entry.get("preclose_sha"), "recording")
    return claims


def terminal_layout_loads(*directories):
    loads = {}
    for directory in directories:
        loads.update(read(Path(directory) / "pending-layout-loads.json", {}))
    return loads


def native_owned(directory):
    ledgers = [read(Path(directory) / name, {}) for name in ("parity-course-cleanup.json", "parity-owned-files.json")]
    if ledgers[0].keys() & ledgers[1].keys():
        raise RuntimeError("duplicate native output custody")
    return {**ledgers[0], **ledgers[1]}


def reconcile_file_intents(baseline, directory, observer):
    """Recover a game-created output after input dispatch lost its final row receipt."""
    intents = read(Path(directory) / "parity-file-intents.json", {})
    if not intents:
        return
    manifest = read(Path(baseline) / "baseline.json")
    original = manifest["files"]
    occupied = {path.casefold() for path in (*original, *manifest["directories"])}
    for name, intent in intents.items():
        if intent.get("was_absent") is not True or not intent.get("row"):
            raise RuntimeError("incomplete file intent: " + name)
        if name in files.ROOT_TRANSACTIONS:
            if name in occupied or intent.get("boot") != observer.boot:
                raise RuntimeError("unqualified root transaction intent: " + name)
            # Final transaction bytes are archived from the stopped checkout.
            continue
        parts = files.components(name)
        if (len(parts) != 2 or parts[0] not in files.OWNED_DIRS or
                name in original):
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
        entries = footprint(row)
        for item in entries:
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

        declared = sorted(item["path"] for item in entries if item.get("restore"))
        if declared:
            path = self.baseline / "fixture-footprint.json"
            seen = read(path, {})
            previous = seen.get(row["id"], [])
            atomic_json(path, {**seen, row["id"]: sorted(set(previous) | set(declared))})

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
        recording = read(self.directory / "recording-footprint.json", {})
        for name, item in recording.get("files", {}).items():
            if item.get("state") != "removed" or item.get("removed_by") != key:
                continue
            owned = read(self.baseline / "owned.json", {})
            if (name in self.original or name in native_owned(self.directory)
                    or self.observer.file_digest(name, allow_absent=True) is not None):
                raise RuntimeError("native removal has no matching absence: " + name)
            if name in owned:
                if owned[name]["sha256"] != item["preclose_sha"]:
                    raise RuntimeError("native removal differs from its creation receipt: " + name)
                del owned[name]
                atomic_json(self.baseline / "owned.json", owned)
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


PAIRED_MATCH = "ldn-already-joined"
ROOM_FIELDS = ("ldn.net.key", "ldn.net.bssid", "ldn.net.session")


def _leave_owner(block, role, boot, expected):
    values = block.get("values", {})
    if ((block.get("name"), block.get("filtered"), block.get("boot")) != ("ssbu.ui", False, boot)
            or (values.get("screen"), values.get("observation.active"), values.get("ldn.role"),
                values.get("ldn.net.nodes")) != ("ldn.waiting", "yes", role, {"host": "1/8", "guest": "2/8"}[role])
            or any(values.get(k) not in (known, "unknown") for k, known in
                   (("input.owner", "native"), ("input.ready", "yes"), ("dialog", "none")))
            or (role == "host" and values.get("ldn.request_pending") != "no")):
        raise RuntimeError("Ordered Leave requires the admitted native Waiting role and input owner")
    for key, size in zip(ROOM_FIELDS, (8, 12, 32)):
        value = values.get(key)
        if not isinstance(value, str) or not re.fullmatch(f"[0-9a-f]{{{size}}}", value) or not int(value, 16):
            raise RuntimeError("Ordered Leave requires the native room identity")
        if value != expected.get(key):
            raise RuntimeError("Ordered Leave room identity does not match the prior Waiting witness")
    if boot != expected.get("boot"):
        raise RuntimeError("Ordered Leave boot does not match the prior Waiting witness")


def ordered_room_leave(ctx, rig, boot, role, owner):
    """Leave only the physical seat, with separate native Waiting, Rooms List and Main witnesses."""
    import routes
    if role not in ("host", "guest") or ctx.on != "sw" or not routes.on_switch(ctx) or rig.state.get("navigation_stop"):
        raise RuntimeError("Ordered Leave requires an active, unblocked physical seat")
    path = Path(ctx.row_dir) / "ordered-native-leave.json"
    proof = {"role": role, "expected": owner}
    io = routes.BridgePickerIO(ctx)

    def read_state(label, provider):
        block = io.read(provider, 6).block
        proof[label] = block
        atomic_json(path, proof)
        if (block.get("name"), block.get("filtered"), block.get("boot")) != (provider, False, boot):
            raise RuntimeError("Ordered Leave provider or boot changed")
        return block

    def navigation(route, label):
        ctx.check_stop()
        proof[label] = rig.dismiss_dialog(route, context="ordered-leave")
        atomic_json(path, proof)

    try:
        menu = read_state("menu", "tr.menu")["values"]
        practice = read_state("practice", "tr.practice")["values"]
        if (menu.get("scene"), menu.get("open"), practice.get("game"), practice.get("phase")) != (
                "lobby", "0", "none", "idle"):
            raise RuntimeError("Ordered Leave requires closed TrainingRooms and idle practice")
        _leave_owner(read_state("waiting", "ssbu.ui"), role, boot, owner)
        proof["open_native_menu"] = {"button": "plus", "duration_ms": 88}
        atomic_json(path, proof)
        ctx.press("plus", 88)
        navigation("leave" if role == "host" else "leave-guest", "rooms_list_picture")
        listing = read_state("rooms_list", "ssbu.ui")["values"]
        if (listing.get("screen"), listing.get("observation.active")) != ("ldn.room_list", "yes"):
            raise RuntimeError("Ordered Leave did not reach the native Local Wireless Rooms List")
        navigation("leave-list-back", "main_picture")
        main = read_state("main", "ssbu.ui")["values"]
        if (main.get("screen"), main.get("observation.active")) != ("main_menu", "yes"):
            raise RuntimeError("Ordered Leave did not reach active native Main")
    except Exception as error:
        proof["error"] = str(error)
        if hasattr(error, "evidence"):
            proof["navigation_stop"] = error.evidence
        atomic_json(path, proof)
        raise
    return proof


def postmatch_owner(tool, directory, boot):
    if PAIRED_MATCH not in tool.executed_rows:
        raise RuntimeError("Ordered Leave needs this invocation's completed paired match")
    row = read(directory / (PAIRED_MATCH + ".json"), {})
    if not (row.get("status") == "PASS" or
            (row.get("status"), row.get("gates_status")) == ("RAN-UNVERIFIED", "PASS")):
        raise RuntimeError("Ordered Leave needs the paired match's successful native gates")
    evidence = read(directory / PAIRED_MATCH / "paired-native.json", {})
    guest = evidence.get("effects", {}).get("returned", {}).get("members", {}).get("guest", {})
    owner = {"boot": guest.get("boot"), **{k: guest.get("values", {}).get(k) for k in ROOM_FIELDS}}
    _leave_owner(guest, "guest", boot, owner)
    return owner


def play_packet(spec, rig, baseline, directory, *, manual_guest_authorization=None):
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
                         on_failure="stop", instances_sha256=hashlib.sha256(instance_bytes).hexdigest(), boot_directory=rig.run)
    journal = read(rig.run / "journal.json")
    observer = Observations(rig.run, journal["physical_identity"]["boot"])
    tool.ldn_ordered_leave = lambda ctx, role, owner: ordered_room_leave(ctx, rig, observer.boot, role, owner)
    def tap(button, ms):
        tool.call("sw", "input.button", {"button": button, "state": "tap", "duration_ms": ms, "lease_ms": ms + 500})
    if peer:
        peer.attach(tool)
        tool.ldn_join_dialog = rig.join_failure
        if manual_guest_authorization:
            tool.ldn_manual_authorization = manual_guest_authorization

            def hold_manual_guest(receipt):
                rig.state["navigation_stop"] = receipt
                rig._save()

            tool.ldn_manual_hold = hold_manual_guest

        def measure_joined(result):
            import ldn_admission
            visit = result["room"]
            host_boot, guest_boot = visit["boots"]["host"], visit["boots"]["guest"]
            if guest_boot != observer.boot:
                raise RuntimeError("control-map observer belongs to another guest boot")
            peer.verify("peer", host_boot)
            def same_guest(block):
                guest = ldn_admission._block(block, guest_boot)
                host = ldn_admission._block(tool.peer_ui("peer", 5), host_boot)
                ldn_admission._host_ready(host, "2/8")
                if ((guest.get("ldn.role"), guest.get("ldn.net.nodes")) != ("guest", "2/8")
                        or ldn_admission._identity(guest) != tuple(visit["network"])
                        or ldn_admission._identity(host) != tuple(visit["network"])):
                    raise RuntimeError("control measurement crossed the admitted Local Wireless room")
            measurement = console_mapping.measure(observer, tap, rig.run / "control-mapping.json", joined_guest=same_guest)
            atomic_json(directory / "joined-control-mapping.json", {"visit":visit, "mapping":measurement})

        tool.measure_joined_guest = measure_joined
    tool.require_row_recording = True
    tool.session_checks = RowChecks(baseline, rig.run, observer, spec.get("measure_after", ()), tap)
    try:
        if spec.get("return_to_main"):
            import routes
            ctx = runner.StepContext(tool, "sw")
            ctx.row_dir = directory
            routes.back_to_main(ctx)
        result = tool.run(set(spec["rows"]) if "rows" in spec else None)
        if result == "DONE" and spec.get("ordered_leave") is True:
            if not peer:
                raise RuntimeError("Post-match ordered Leave requires the managed native host")
            owner = postmatch_owner(tool, directory, observer.boot)
            ctx = runner.StepContext(tool, "sw")
            ctx.row_dir = directory
            tool.ldn_ordered_leave(ctx, "guest", owner)
        return result
    finally:
        for client in tool.clients.values():
            client.close()


def certify_packet(spec, directory, stats_log=None):
    manifest = Path(spec["manifest"])
    raw = manifest.read_bytes()
    manifest_sha = hashlib.sha256(raw).hexdigest()
    rows = runner.expand_library(json.loads(raw))["rows"]
    if "rows" in spec:
        rows = [row for row in rows if row["id"] in spec["rows"]]
    directory.mkdir(parents=True, exist_ok=True)
    from console_coverage import attempts_at, matching_attempt

    attempts = attempts_at(directory / "attempts.jsonl")
    expected_rows = {row["id"] for row in rows}
    receipts = [read(path) for key in expected_rows
                if (path := directory / (key + ".json")).is_file()]
    executed = [receipt for receipt in receipts if not receipt.get("not_executed")]
    if executed:
        snapshot = directory / "manifests" / (manifest_sha + ".json")
        if not snapshot.is_file() or snapshot.read_bytes() != raw:
            raise ValueError("Report manifest differs from the executed manifest snapshot")
        if any(receipt.get("manifest_sha256") != manifest_sha or not matching_attempt(receipt, attempts)
               for receipt in executed):
            raise ValueError("Row receipt is not bound to a unique attempt of the executed manifest")
    return console_evidence.certify_session(directory, rows=rows, stats_log=stats_log)
