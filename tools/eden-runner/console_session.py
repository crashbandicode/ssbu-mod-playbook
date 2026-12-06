"""Run a physical parity campaign. Dry-run validates local inputs without opening a device."""
import argparse
import contextlib
from copy import deepcopy
import ftplib
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace

import sys

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import console_fixtures as fixtures
import console_provider_smoke
import console_rows
import parity_admission
import parity_ftp
import runner
from physical_bridge import atomic_json


def load(path):
    return json.loads(Path(path).read_bytes())


def hash_file(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def completed_add(journal, pins):
    if not journal or journal[-1]["phase"] != "verified":
        raise ValueError("bridge install transaction is incomplete")
    files = next(op["files"] for op in reversed(journal) if op["phase"] == "after")
    receipt = {"state": "verified_in_place", "all_operations_closed": True, "plugin_names_verify": sorted(files),
               "verify": {parity_admission.PLUGIN_DIR + "/" + name: value for name, value in files.items()}}
    parity_admission.verify_lineup(pins, receipt)
    return receipt


def prepare(config_path, out):
    """Bind checked-in packets using local source pins. This opens no rig clients."""
    config = load(config_path)
    parity_admission.require_switch_session_targets(config, config_path.resolve().parent)
    def path(value):
        return str((config_path.resolve().parent / value).resolve())
    rig = config["rig"]
    if isinstance(config.get("peer"), str):
        config["peer"] = load(path(config["peer"]))
    for field in ("pins", "navigation_profile"):
        rig[field] = path(rig[field])
    gate_root = config_path.resolve().parent
    if isinstance(rig["parity_session"], str):
        parity_path = Path(path(rig["parity_session"]))
        gate_root = parity_path.parent
        rig["parity_session"] = load(parity_path)
    for gate in ("cold_title", "post_chord_main"):
        spec = rig["parity_session"][gate]
        spec["reference"] = str((gate_root / spec["reference"]).resolve())
    for field in ("baseline", "source"):
        config["ftp"][field] = path(config["ftp"][field])
    original = deepcopy(config["packets"])
    bind_packets(config, out, path)
    if config.get("bridge_fallback") is not None:
        prepare_fallback(config, original, out, path)
    return config


def bind_packets(config, out, path):
    import subprocess
    rig = config["rig"]
    for packet in config["packets"]:
        if "manifest" in packet:
            packet["manifest"] = path(packet["manifest"])
            continue
        family = packet["family"]
        if not re.fullmatch(r"hw-[a-z0-9-]+", family) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", packet["name"]):
            raise ValueError("unexpected packet family or selection name")
        builder = HERE / "library" / "packets" / family / "materialize.py"
        dest = out / "materialized" / packet["name"]
        args = [sys.executable, str(builder), str(dest), "--instance", "sw", "--hardware",
                "--tree", path(config["source_tree"])]
        if family == "hw-btt" and packet.get("cold"):
            for field in ("cold", "cold_layout", "cold_save", "cold_control_save"):
                args.extend(("--" + field.replace("_", "-"), packet[field]))
        if family == "hw-btt" and packet.get("solo"):
            args.extend(("--solo", packet["solo"]))
            if packet.get("solo_combo"):
                args.extend(("--solo-combo", packet["solo_combo"]))
            if packet.get("solo_eggs"):
                args.extend(("--solo-eggs", "--bridge-tree", path(config["bridge_tree"])))
                if packet.get("bridge_pin"):
                    args.extend(("--bridge-pin", path(packet["bridge_pin"])))
            if packet.get("solo_follow_big"):
                args.append("--solo-follow-big")
        if family in ("hw-cpu-vis", "hw-saves"):
            args += ["--bridge-tree", path(config["bridge_tree"]), "--pins", rig["pins"]]
        if not builder.exists() and (builder.parent/"dependencies.json").is_file():
            target = config["release"]
            shared = builder.parent.parent/"tr-smoke"/"materialize.py"
            args = [sys.executable, str(shared), str(dest), "--packet", str(builder.parent),
                    "--instance", "sw", "--hardware", "--tree", path(config["source_tree"]),
                    "--commit", target["commit"], "--nro-sha256", target["sha256"], "--pins", rig["pins"]]
            for variant in packet.get("variants", []):
                args.extend(("--variant", variant))
        if family == "hw-ldn":
            args = [sys.executable, str(builder), str(dest), "--mode", packet["mode"],
                    "--tree", path(config["source_tree"]), "--bridge-tree", path(config["bridge_tree"]),
                    "--pins", rig["pins"]]
            args.append("--hardware")
            if packet.get("pair"):
                args.extend(("--pair", path(packet["pair"])))
            for option in ("guest_course", "guest_panel", "guest_speed", "guest_ready", "guest_eggs", "manual_guest_pick"):
                if packet.get(option):
                    args.append("--" + option.replace("_", "-"))
            if packet.get("tile_tree"):
                args.extend(("--tile-tree", path(packet["tile_tree"])))
            if packet.get("unpublished_create"):
                args.extend(("--unpublished-create", packet["unpublished_create"]))
            if packet.get("bridge_pin"):
                args.extend(("--bridge-pin", path(packet["bridge_pin"])))
        if family in ("hw-cpu-vis", "hw-saves", "hw-btt", "hw-ldn"):
            target = config["release"]
            args.extend(("--commit", target["commit"], "--nro-sha256", target["sha256"]))
            if family == "hw-btt":
                args.extend(("--pins", rig["pins"]))
        subprocess.run(args, check=True)
        packet["manifest"] = str(dest / "rows.json")


def packet_directory(config, out, packet):
    return out if len(config["packets"]) == 1 else out / "packets" / packet["name"]


def stage_rows(config, out):
    """Keep the packet and its relative inputs together, as Eden new does."""
    import shutil
    for packet in config["packets"]:
        directory = packet_directory(config, out, packet)
        source = Path(packet["manifest"])
        dest = directory / "rows"
        if dest.is_relative_to(source.parent):
            raise ValueError("the run directory must be outside the source packet")
        if source.parent == out / "materialized" / packet["name"]:
            dest.parent.mkdir(parents=True, exist_ok=True)
            source.parent.rename(dest)
        else:
            shutil.copytree(source.parent, dest, symlinks=True)
        if source.name != "rows.json":
            canonical = dest / "rows.json"
            manifest_bytes = (dest / source.name).read_bytes()
            canonical.unlink(missing_ok=True)
            with canonical.open("xb") as staged:
                staged.write(manifest_bytes)
        packet["manifest"] = str(dest / "rows.json")
        (directory / "out").mkdir()


def packet_rows(packet):
    rows = runner.expand_library(load(packet["manifest"]))["rows"]
    selected = packet.get("rows")
    return [row for row in rows if selected is None or row["id"] in selected]


def paired(packet):
    return (bool(packet.get("managed_peer")) or any(row.get("on") == "peer"
            for row in packet_rows(packet)))


def prepare_fallback(config, original, out, resolve):
    spec = config.pop("bridge_fallback")
    if (not isinstance(spec, dict) or not all(isinstance(spec.get(k), str) and spec[k]
            for k in ("source", "pins"))):
        raise ValueError("bridge_fallback requires the exact fallback source and pins")
    fallback = deepcopy(config)
    fallback.pop("peer", None)
    fallback.pop("manual_guest_authorization", None)
    fallback["rig"]["pins"] = resolve(spec["pins"])
    fallback["ftp"]["source"] = resolve(spec["source"])
    fallback["packets"] = []
    overrides = spec.get("manifests", {})
    if not isinstance(overrides, dict):
        raise ValueError("bridge_fallback.manifests must map packet names to offline manifests")
    skipped = []
    for packet, original_source in zip(config["packets"], original, strict=True):
        source = deepcopy(original_source)
        if paired(packet):
            skipped.append({"packet": packet["name"], "rows": [r["id"] for r in packet_rows(packet)]})
            continue
        if "manifest" in source:
            if not isinstance(overrides.get(packet["name"]), str):
                raise ValueError("bridge_fallback.manifests needs a fallback-pinned manifest for " + packet["name"])
            source["manifest"] = overrides[packet["name"]]
        else:
            source.pop("bridge_pin", None)
        fallback["packets"].append(source)
    if fallback["packets"]:
        bind_packets(fallback, out / "fallback", resolve)
    config["bridge_fallback"] = {"session": fallback, "paired_not_run": skipped}



EDEN_JOIN_BRIDGE = ("5b2d254ad491c1bcc2a1f906c0d69661b77671e816c3d82b650bf08380f4836b", 393216)


def validate(config, *, dry_run=False, session_out=None):
    if config.get("schema") != 1 or not config.get("packets"):
        raise ValueError("session needs schema 1 and a packet order")
    parity_admission.require_switch_session_targets(config, Path(session_out or "."))
    rig = config["rig"]
    from console_rig import validate_platform
    from console_navigation import dbi_mode, validate_profile
    validate_platform(rig)
    custody = dbi_mode(rig, session_out)
    validate_profile(rig["navigation_profile"])
    spec = rig["parity_session"] if isinstance(rig["parity_session"], dict) else load(rig["parity_session"])
    gates = {name: [spec[name]] for name in ("cold_title", "post_chord_main")}
    base = Path(rig["parity_session"]).parent if isinstance(rig["parity_session"], str) else None
    validate_profile({"schema":1,"states":gates}, base=base, required_states=set(gates))
    ftp = config["ftp"]
    if (ftp["host"].casefold() != rig["bridge_host"].rpartition(":")[0].casefold()
            or not 1 <= int(ftp["port"]) <= 65535):
        raise ValueError("SD FTP must name the nominated console")
    pins = load(rig["pins"])["plugins"]
    base = load(ftp["baseline"])
    bridge = pins[parity_ftp.NAME]
    admitted_bridges = {(parity_ftp.SHA, parity_ftp.SIZE), (parity_ftp.CANDIDATE_SHA, parity_ftp.SIZE)}
    if dry_run:
        admitted_bridges.add(EDEN_JOIN_BRIDGE)
    if (bridge, Path(ftp["source"]).stat().st_size) not in admitted_bridges or hash_file(ftp["source"]) != bridge:
        raise ValueError("bridge source differs from the approved pin")
    baseline = base.get("files", {})
    if base.get("phase") != "verified" or len(baseline) != 20 or len(pins) != 21 or {
            name: entry["sha256"] for name, entry in baseline.items()} != {n: sha for n, sha in pins.items() if n != parity_ftp.NAME}:
        raise ValueError("before and installed plugin lineups disagree")
    gates = []
    names = set()
    boot_probes = []
    needs_manual_guest = False
    for packet in config["packets"]:
        fresh_boot = not boot_probes or bool(packet.get("new_boot"))
        if fresh_boot:
            boot_probes.append([])
        name = packet["name"]
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]*", name) or name in names:
            raise ValueError("invalid or duplicate packet name")
        for item in packet.get("carry", []):
            if (item.get("packet") not in names or not re.fullmatch(r"[A-Za-z0-9_-]+", item.get("row", ""))
                    or not re.fullmatch(r"[A-Za-z0-9_-]+\.json", item.get("file", ""))):
                raise ValueError("cold artifact must name an earlier packet and a row JSON")
        names.add(name)
        manifest = Path(packet["manifest"])
        plan = load(manifest)
        gate = runner.up_check(manifest)
        if gate["errors"]:
            raise ValueError(f"{name}: {gate['errors']}")
        if plan["target"]["plugin"]["nro_sha256"] != pins[parity_admission.TR]:
            raise ValueError(f"{name}: TrainingRooms pin differs")
        if load(manifest.parent / "card-pins.json")["plugins"] != pins:
            raise ValueError(f"{name}: packet plugin set differs")
        rows = runner.expand_library(plan)["rows"]
        if any(row.get("on") == "peer" for row in rows) or packet.get("managed_peer"):
            import console_peer
            console_peer.validate(config["peer"])
            if (config["peer"]["plugin_sha256"] != pins[parity_admission.TR]
                    or config["peer"]["bridge_sha256"] != pins[parity_ftp.NAME]):
                raise ValueError("owned peer and console must have the same TrainingRooms and bridge pins")
            packet["managed_peer"] = True
        ids = {r["id"] for r in rows}
        selected = packet.get("rows", [r["id"] for r in rows])
        if (not selected or len(set(selected)) != len(selected) or not set(selected) <= ids
                or not set(packet.get("measure_after", ())) <= set(selected)):
            raise ValueError(f"{name}: invalid selection or control probe")
        if "solo-first-entry" in ids and (
                not fresh_boot or selected[0] != "solo-first-entry"
                or ("solo-first-hitboxes" in selected and "solo-first-entry" not in packet.get("measure_after", ()))):
            raise ValueError(f"{name}: first solo practice must start the boot and measure Attack in Waiting")
        boot_probes[-1].extend([name, row] for row in packet.get("measure_after", ()))
        if packet.get("managed_peer") and "ldn-native-join" in selected:
            join = next(row for row in rows if row["id"] == "ldn-native-join")
            if not any(step.get("args", {}).get("manual_guest_pick") is True for step in join["steps"]
                       if step.get("run") == "routes_online:ldn_join"):
                raise ValueError(f"{name}: paired Join needs a person at the guest fighter pick; "
                                 "materialize this row with manual_guest_pick enabled")
            needs_manual_guest = True
            boot_probes[-1].append([name, "ldn-native-join"])
        ordered = packet.get("ordered_leave", False)
        if type(ordered) is not bool or (ordered and (
                not packet.get("managed_peer") or selected[-1] != console_rows.PAIRED_MATCH
                or next(row for row in reversed(rows) if row["id"] in selected)["id"] != console_rows.PAIRED_MATCH)):
            raise ValueError(f"{name}: ordered_leave requires the managed paired match as the final selected row")
        for row in rows:
            console_rows.footprint(row)
        if not plan.get("session_recording", {}).get("per_row_files") or plan["session_recording"].get("on") != "sw":
            raise ValueError(f"{name}: needs per-row OBS files on sw")
        gates.append({"packet": name, "selected": selected, "sha256": hash_file(manifest),
                      "inputs": runner.packet_gate.inputs_identity(manifest.parent, plan)})
    grant = config.get("manual_guest_authorization")
    if grant is not None and not needs_manual_guest:
        raise ValueError("manual guest authorization needs the selected assisted Join row")
    if needs_manual_guest:
        from ldn_admission import manual_pick_authorization
        manual_pick_authorization(grant, session_out)
    if not all(boot_probes):
        raise ValueError("each owned title boot needs a native gameplay control measurement")
    result = {"packets": gates, "dbi_mode": custody, "boot_control_probes": boot_probes, "plugins": pins,
              "baseline_sha256": hash_file(ftp["baseline"])}
    fallback = config.get("bridge_fallback")
    if bridge == EDEN_JOIN_BRIDGE[0]:
        if not fallback:
            raise ValueError("the paired bridge needs bridge_fallback source and pins for smoke-first checkout")
        child = fallback["session"]
        pins_with_fallback = {**pins, parity_ftp.NAME: parity_ftp.CANDIDATE_SHA}
        if (load(child["rig"]["pins"])["plugins"] != pins_with_fallback
                or {k: v for k, v in child["rig"].items() if k != "pins"}
                != {k: v for k, v in rig.items() if k != "pins"}
                or {k: v for k, v in child["ftp"].items() if k != "source"}
                != {k: v for k, v in ftp.items() if k != "source"}
                or hash_file(child["ftp"]["source"]) != parity_ftp.CANDIDATE_SHA
                or any(paired(packet) for packet in child["packets"])):
            raise ValueError("bridge fallback needs exact 82a50521 and the same original card lineup")
        result["bridge_fallback"] = {"paired_not_run": fallback["paired_not_run"],
                                     "bridge_sha256": parity_ftp.CANDIDATE_SHA}
        if child["packets"]:
            result["bridge_fallback"]["plan"] = validate(child, dry_run=dry_run, session_out=session_out)
    elif fallback:
        raise ValueError("bridge_fallback is only used with the nominated paired bridge")
    return result


class PacketFailed(RuntimeError):
    """The shared row runner returned a terminal failure."""


class Console:
    def __init__(self, config, out, rig):
        self.config, self.out, self.rig = config, Path(out), rig
        self.baseline = self.out / "data"
        self.pins = load(config["rig"]["pins"])
        self.history_path = self.out / "session-journal.json"
        self.history = load(self.history_path) if self.history_path.exists() else []
        self.manual_guest_authorization = None

    def mark(self, stage, state, **detail):
        import datetime
        event = {"stage": stage, "state": state, "utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), **detail}
        self.history.append(event)
        atomic_json(self.history_path, self.history)

    def done(self, name):
        return any(e["stage"] == name and e["state"] == "verified" for e in self.history)

    def stage(self, name, action, *, retry=False):
        if self.done(name):
            return
        if any(e["stage"] == name for e in self.history) and not retry:
            raise RuntimeError(f"{name}: interrupted; inspect the existing transaction before further input")
        self.mark(name, "started")
        try:
            action()
        except BaseException as exc:
            self.mark(name, "stopped", reason=str(exc))
            raise
        self.mark(name, "verified")

    @contextlib.contextmanager
    def sd(self):
        spec = self.config["ftp"]
        with ftplib.FTP(timeout=15) as ftp:
            ftp.connect(spec["host"], spec["port"])
            ftp.login()
            yield ftp

    def checkout(self):
        with self.sd() as ftp:
            fixtures.checkout(ftp, self.baseline, before_launch=True)

    def transaction(self, mode):
        ftp = self.config["ftp"]
        out = self.out / ("bridge-" + mode)
        current = self.out / "bridge-add" / "journal.json"
        if out.exists():
            prior = load(out / "journal.json")
            if prior[-1]["phase"] != "verified":
                with self.sd() as connection:
                    parity_ftp.reconcile_session(connection, out, load(ftp["baseline"])["files"],
                                                 self.pins["plugins"][parity_ftp.NAME], mode)
            if prior[0].get("mode") != mode:
                raise RuntimeError("existing transaction belongs to a different operation")
        else:
            parity_ftp.run(SimpleNamespace(mode=mode, host=ftp["host"], port=ftp["port"], out=out,
                            baseline=Path(ftp["baseline"]), source=Path(ftp["source"]), current=current if mode=="remove" else None,
                            training_sha=self.pins["plugins"][parity_admission.TR], bridge_sha=self.pins["plugins"][parity_ftp.NAME]))
        if mode == "add":
            atomic_json(self.out / "installed.json", completed_add(load(current), self.pins))
        else:
            after = next(e["files"] for e in reversed(load(out / "journal.json")) if e["phase"]=="after")
            if after != load(ftp["baseline"])["files"]:
                raise RuntimeError("removed bridge but baseline plugin readback differs")

    def admission_config(self):
        original = load(self.baseline / "baseline.json")["files"]
        spec = self.config["rig"]["parity_session"]
        spec = dict(spec) if isinstance(spec, dict) else load(spec)
        spec["file_inventory"] = {name: item["sha256"] for name, item in original.items()}
        for field, folder in (("layout_inventory", "layouts"), ("save_inventory", "saves")):
            spec[field] = {name: item["sha256"] for name, item in original.items() if
                           re.fullmatch(folder + r"/[^/]+\.json", name)}
        return spec

    def packets(self):
        for packet in self.config["packets"]:
            name = packet["name"]
            if packet.get("managed_peer") and not getattr(self.rig, "peer", None):
                import console_peer
                peer = console_peer.Peer(self.config["peer"], self.out / "peer")
                peer.start()
                self.rig.peer = peer
            if packet.get("new_boot"):
                self.stage("preclose-" + name, self.preclose, retry=True)
                self.stage("cold-" + name, self.cold_restart)
                self.stage("startup-" + name, self.startup_files)
            directory = packet_directory(self.config, self.out, packet) / "out"
            index = self.out / "packet-paths.json"
            paths = load(index) if index.exists() else {}
            console_rows.carry_observations(packet, paths, directory, self.baseline)
            paths[name] = str(directory)
            atomic_json(index, paths)
            def execute():
                options = ({"manual_guest_authorization": self.manual_guest_authorization}
                           if self.manual_guest_authorization else {})
                result = console_rows.play_packet(packet, self.rig, self.baseline, directory, **options)
                if result != "DONE":
                    raise PacketFailed(f"{name}: runner ended {result}")
            self.stage("packet-" + name, execute)

    def cold_restart(self):
        previous = self.rig.run
        verified = load(self.baseline / "preclose.json")
        owned = load(self.baseline / "owned.json")
        ledgers = {}
        for filename in ("parity-course-cleanup.json", "parity-owned-files.json"):
            entries = console_rows.read(previous / filename, {})
            for path, digest in entries.items():
                if verified.get(path) != digest or owned.get(path, {}).get("sha256") != digest:
                    raise RuntimeError("cold boot file lacks verified ownership: " + path)
            ledgers[filename] = entries
        self.rig.cold_restart(parity_session=self.admission_config(), card_receipt=self.out / "installed.json")
        if self.rig.run == previous:
            raise RuntimeError("cold boot did not establish a separate run")
        for filename, entries in ledgers.items():
            if entries:
                atomic_json(self.rig.run / filename, entries)

    def startup_files(self, *, first_launch=False):
        from types import SimpleNamespace
        from console_observe import Observations
        boot = load(self.rig.run / "journal.json")["physical_identity"]["boot"]
        obs = Observations(self.rig.run, boot)
        if (first_launch and self.rig.run == self.out / "rig" and self.done("admitted")
                and not any(event["stage"].startswith(("packet-", "cold-", "down"))
                            for event in self.history)
                and fixtures.recording_baseline_absent(self.baseline)):
            import routes
            import state_gate
            cursor = routes.LogCursor(obs.log, hold=False)
            connection = 0
            def native():
                nonlocal connection
                block = obs.state("ssbu.ui")
                lines = cursor.read()
                if cursor.rotations:
                    raise RuntimeError("Recording startup capture log rotated")
                connection += sum(bool(state_gate.BOUNDARY.search(line)) for line in lines)
                return SimpleNamespace(block=block, connection=connection)
            try:
                fixtures.observe_recording_startup(
                    self.baseline, self.rig.run, obs.log, native(), obs.file_digest, native)
            finally:
                cursor.close()
        fixtures.startup_files(self.baseline, boot, obs.file_digest)
        console_rows.verify_owned_logs(self.baseline, obs)

    def preclose(self):
        from console_observe import Observations
        journal = load(self.rig.run / "journal.json")
        obs = Observations(self.rig.run, journal["physical_identity"]["boot"])
        owned = load(self.baseline / "owned.json")
        console_rows.reconcile_file_intents(self.baseline, self.rig.run, obs)
        # Include native saves whose write completed during a row interrupted before after().
        for name, digest in console_rows.native_owned(self.rig.run).items():
            if owned.get(name, {}).get("sha256") != digest:
                observed = obs.file_digest(name)
                if observed != digest:
                    raise RuntimeError("unverified native output: " + name)
                fixtures.record_owned(self.baseline, "native-course", name, digest)
        console_rows.verify_owned_logs(self.baseline, obs)
        owned = load(self.baseline / "owned.json")
        named = {name for changes in console_rows.read(self.baseline / "row-hashes.json", {}).values()
                 for name, measurement in changes.items() if measurement["preclose_sha"]}
        current = {name: owned[name]["sha256"] if name in owned and name in fixtures.APPEND_LOGS
                   else obs.file_digest(name) for name in sorted(named | owned.keys())}
        if any(current[n] != entry["sha256"] for n, entry in owned.items()):
            raise RuntimeError("run-owned output changed after the final row")
        atomic_json(self.baseline / "preclose.json", current)

    def restore(self):
        if (not self.done("baseline") or
                any(e["stage"] == "launched" for e in self.history) and not self.done("game-closed-sd-only")):
            raise RuntimeError("terminal fixture restore requires a pre-title baseline and witnessed software Close")
        self.rig._owned()
        first = self.out / "rig"
        if first.resolve() != first:
            raise RuntimeError("fixture footprint has no owned first boot directory")
        boots = [path for path in first.glob("boot-*")
                 if re.fullmatch(r"boot-[1-9][0-9]*", path.name) and path.is_dir() and path.resolve() == path]
        boots.sort(key=lambda path: int(path.name.removeprefix("boot-")))
        declared = console_rows.terminal_footprint(self.baseline, first, *boots)
        claims = console_rows.terminal_file_claims(first, *boots)
        collisions = fixtures.terminal_collisions(first, *boots)
        with self.sd() as ftp:
            fixtures.restore(ftp, self.baseline, declared, claimed_files=claims, collisions=collisions,
                             pending_loads=console_rows.terminal_layout_loads(first, *boots),
                             recording_index_boots=(first, *boots))

    def recover(self):
        if self.done("released"):
            return
        self.rig.claim(existing=True)
        if not self.done("baseline"):
            return self.finish_before_install()
        if not self.done("sd-only"):
            raise RuntimeError("a verified baseline needs its original SD-only admission")
        self.rig.resume_checkout()
        if self.done("admitted"):
            self.cleanup()
            return
        # Before launch, an interrupted rename may already have installed the exact
        # original pin. Re-read the entire journaled inventory before removing it.
        launched = any(e["stage"] == "launched" for e in self.history)
        if not launched:
            self.rig._navigate("verify_sd", "observe-active-ftp")
            if (self.out / "bridge-add/journal.json").exists():
                self.stage("bridge-added", lambda: self.transaction("add"), retry=True)
            else:
                # No install was dispatched. Account for the untouched plugin set.
                import tempfile
                actual = load(self.config["ftp"]["baseline"])["files"]
                with self.sd() as ftp, tempfile.TemporaryDirectory(dir=self.out) as local:
                    parity_ftp.verify_inventory(ftp, actual, Path(local))
                directory = self.out / "bridge-remove"
                directory.mkdir(exist_ok=True)
                atomic_json(directory / "journal.json", [
                    {"mode":"unchanged","phase":"before","files":actual},
                    {"phase":"verified","files":actual}])
                self.mark("bridge-removed", "verified", operation="no install dispatched")
        elif self.done("bridge-added"):
            self.close_terminal()
        else:
            raise RuntimeError("launch has no verified bridge-install receipt")
        self.stage("data-restored", self.restore, retry=True)
        self.finish_checkout()

    def finish_before_install(self):
        allowed = {"claimed", "recording", "sd-only", "baseline", "home", "released", "handback"}
        if any(event["stage"] not in allowed for event in self.history):
            raise RuntimeError("card transaction started without a verified baseline")
        if any(event["stage"] == "sd-only" for event in self.history):
            if self.rig.state.get("navigation_stop"):
                observed = self.rig.resume_checkout()
                if observed and observed.get("state") in ("home-album", "home-smash"):
                    self.mark("home", "verified", observation=observed)
            if self.done("sd-only"):
                self.stage("home", self.rig.finish_home)
            else:
                # The operator returns an interrupted DBI navigation to HOME.
                # Observe passively even if pad-driven DBI was originally granted.
                self.stage("home", lambda: self.rig._navigate("home", "operator-exit-dbi"), retry=True)
        self.stage("released", self.rig.release_before_install, retry=True)

    def close_terminal(self):
        self.stage("game-closed-sd-only", self.rig.close_to_dbi,
                   retry=self.rig.witnessed_software_close())

    def cleanup(self):
        self.stage("down", self.rig.down, retry=True)
        self.close_terminal()
        self.stage("data-restored", self.restore, retry=True)
        self.finish_checkout()

    def finish_checkout(self):
        self.stage("bridge-removed", lambda: self.transaction("remove"), retry=True)
        self.stage("home", self.rig.finish_home)
        self.stage("obs-stopped", self.rig.stop_obs)
        checkout = {"verified": True, "plugins": str(self.out / "bridge-remove/journal.json"),
                    "fixtures": str(self.baseline / "restore.json")}
        self.stage("released", lambda: self.rig.release(checkout))

    def smoke_before_packets(self):
        bridge = self.pins["plugins"][parity_ftp.NAME]
        try:
            console_provider_smoke.run(self.rig, self.config["packets"][0]["manifest"],
                                       self.out / "bridge-provider-smoke.json", bridge)
        except console_provider_smoke.ProviderSmokeFailed:
            raise
        except Exception as error:
            if not self.rig.state.get("navigation_stop"):
                self.rig.state["navigation_stop"] = {
                    "reason": str(error), "receipt": str(self.out / "bridge-provider-smoke.json")}
                self.rig._save()
            raise

    def up(self):
        self.stage("recording", self.rig.start_obs)
        self.stage("sd-only", self.rig.open_dbi)
        self.stage("baseline", self.checkout)
        self.stage("bridge-added", lambda: self.transaction("add"), retry=True)
        self.rig.config.update(card_receipt=self.out / "installed.json", parity_session=self.admission_config())
        self.stage("launched", self.rig.launch)
        self.stage("admitted", self.rig.admit)
        self.stage("startup-files", lambda: self.startup_files(first_launch=True))
        if self.pins["plugins"].get(parity_ftp.NAME) == EDEN_JOIN_BRIDGE[0]:
            self.stage("bridge-provider-smoke", self.smoke_before_packets)
            first = self.config["packets"][0]
            if not first.get("new_boot") and packet_rows(first)[0]["id"] == "solo-first-entry":
                self.stage("preclose-smoke", self.preclose, retry=True)
                self.stage("cold-after-smoke", self.cold_restart)
                self.stage("startup-after-smoke", self.startup_files)

        self.mark("ready-for-rows", "verified")

    def run_rows(self):
        if any(event["stage"] == "down" for event in self.history):
            raise RuntimeError("terminal checkout has begun; resume down instead of running rows")
        if not self.done("ready-for-rows") or self.done("released") or self.rig.state.get("navigation_stop"):
            raise RuntimeError("row execution requires the admitted session and a verified startup footprint")
        if grant := self.config.get("manual_guest_authorization"):
            from ldn_admission import bind_manual_pick_authorization
            self.manual_guest_authorization = bind_manual_pick_authorization(grant, self.out)
        try:
            self.packets()
        finally:
            if getattr(self.rig, "peer", None):
                self.rig.peer.finish()
                self.rig.peer = None

    def finish(self):
        if self.rig.state.get("navigation_stop"):
            stop = self.rig.state["navigation_stop"]
            self.mark("handback", "stopped", reason=stop.get("reason", "unrecognized native dialog"),
                      observation=stop)
        elif self.done("admitted"):
            self.cleanup()
        else:
            self.recover()

    def run(self):
        self.stage("claimed", self.rig.claim)
        try:
            self.up()
            self.run_rows()
        finally:
            self.finish()


FALLBACK_MARKER = "bridge-fallback.json"


@contextlib.contextmanager
def fallback_session(candidate, out):
    from console_rig import RigAdapter
    out = Path(out).resolve()
    child = out / "fallback"
    if child.resolve() != child:
        raise RuntimeError("bridge fallback must use its owned session child directory")
    config = candidate.config["bridge_fallback"]["session"]
    snapshot = child / "session.json"
    if snapshot.exists():
        if load(snapshot) != config:
            raise RuntimeError("persisted fallback configuration changed")
    else:
        validate(config, session_out=out)
        child.mkdir(exist_ok=True)
        atomic_json(snapshot, config)
    rig = RigAdapter(config["rig"], child, grant_session=out)
    try:
        yield Console(config, child, rig)
    finally:
        rig.close()


def begin_fallback(candidate, out, error):
    if not candidate.done("released") or not candidate.config.get("bridge_fallback"):
        raise error
    receipt = console_rows.read(out / "bridge-provider-smoke.json", {})
    if receipt.get("state") != "FAILED" or receipt.get("bridge_sha256") != EDEN_JOIN_BRIDGE[0]:
        raise RuntimeError("fallback needs a failed smoke receipt from the nominated bridge") from error
    spec = candidate.config["bridge_fallback"]
    pending = spec["paired_not_run"]
    snapshot = {"state": "active" if spec["session"]["packets"] else "no-nonpaired-packets",
                "reason": str(error), "bridge_sha256": parity_ftp.CANDIDATE_SHA,
                "paired_not_run": [{"status": "NOT-RUN", **item} for item in pending]}
    atomic_json(out / FALLBACK_MARKER, snapshot)
    return spec


def run_session(candidate, out):
    try:
        candidate.run()
    except console_provider_smoke.ProviderSmokeFailed as error:
        spec = begin_fallback(candidate, out, error)
        if spec["session"]["packets"]:
            with fallback_session(candidate, out) as fallback:
                try:
                    fallback.run()
                finally:
                    if fallback.done("admitted"):
                        report(fallback.config, Path(out) / "fallback")


def recover_session(candidate, out):
    marker = console_rows.read(out / FALLBACK_MARKER)
    if not marker:
        return candidate.recover()
    if not candidate.done("released"):
        raise RuntimeError("fallback has no verified candidate checkout")
    if (marker.get("state") not in ("active", "no-nonpaired-packets")
            or marker.get("bridge_sha256") != parity_ftp.CANDIDATE_SHA):
        raise RuntimeError("unexpected bridge fallback receipt")
    if marker["state"] == "no-nonpaired-packets" or not (out / "fallback/session-journal.json").is_file():
        return  # No fallback hardware operation was dispatched.
    with fallback_session(candidate, out) as fallback:
        fallback.recover()


def report(config, out):
    paths = console_rows.read(out / "packet-paths.json", {})
    docs = []
    for spec in config["packets"]:
        directory = Path(paths.get(spec["name"], packet_directory(config, out, spec) / "out"))
        docs.append((spec["name"], console_rows.certify_packet(spec, directory, out / "rig" / "obs-stats.jsonl")))
    totals = {grade: sum(doc["totals"][grade] for _, doc in docs) for grade in console_rows.console_evidence.GRADES}
    row_totals = {grade: sum(doc["row_totals"][grade] for _, doc in docs) for grade in console_rows.console_evidence.ROW_GRADES}
    result = {"totals": totals, "row_totals": row_totals, "packets": [name for name, _ in docs]}
    text = ["# Console session"]
    smoke = console_rows.read(out / "bridge-provider-smoke.json")
    if smoke:
        result["bridge_provider_smoke"] = smoke["state"]
        text += ["", f"Bridge provider smoke **{smoke['state']}**. [Receipt](bridge-provider-smoke.json)"]
    fallback = console_rows.read(out / FALLBACK_MARKER)
    if fallback:
        result["fallback"] = fallback
        text += ["", "## Candidate checkout and fallback", "", fallback["reason"], ""]
        for packet in fallback["paired_not_run"]:
            text += [f"- {packet['packet']} / {row} **NOT-RUN**" for row in packet["rows"]]
        if (out / "fallback/RESULTS.md").is_file():
            text += ["", "[Fallback results](fallback/RESULTS.md)"]
    atomic_json(out / "results.json", result)
    text += ["", "| Grade | Rows | Clauses |", "| --- | ---: | ---: |"] + [
        f"| {grade} | {count} | {totals.get(grade, '—')} |" for grade, count in row_totals.items()]
    for spec, (name, _) in zip(config["packets"], docs, strict=True):
        folder = Path(paths.get(name, packet_directory(config, out, spec) / "out"))
        text += ["", "## " + name, "", (folder / "CONSOLE-RESULTS.md").read_text()]
    (out / "RESULTS.md").write_text("\n".join(text) + "\n")


def verify_prepared(config, out, *, offline=False):
    plan = validate(config, dry_run=offline, session_out=out)
    if plan != load(out / "dry-run.json"):
        raise RuntimeError("the packet inputs or admission plan changed after new")


class PhaseOwner:
    """The same process owns the pad claim and OBS sampler through split phases."""

    def __init__(self, candidate, resources):
        self.candidate = candidate
        self.session = candidate
        self.resources = resources

    def admit(self, session):
        if session.history:
            raise RuntimeError("up requires a fresh prepared session")
        session.stage("claimed", session.rig.claim)
        try:
            session.up()
        except BaseException:
            session.finish()
            raise

    def phase(self, mode):
        candidate = self.candidate
        if mode == "up":
            try:
                self.admit(candidate)
            except console_provider_smoke.ProviderSmokeFailed as error:
                spec = begin_fallback(candidate, candidate.out, error)
                self.session = None
                if spec["session"]["packets"]:
                    self.session = self.resources.enter_context(fallback_session(candidate, candidate.out))
                    self.admit(self.session)
            return 0
        if mode not in ("run", "down"):
            raise ValueError("unsupported split phase")
        try:
            if mode == "run" and self.session:
                verify_prepared(candidate.config, candidate.out)
                self.session.run_rows()
            elif mode == "down":
                if self.session:
                    self.session.recover()
        except PacketFailed as error:
            print(error, file=sys.stderr)
            return 3
        finally:
            if self.session and self.session is not candidate and self.session.done("admitted"):
                report(self.session.config, self.session.out)
            if candidate.done("admitted"):
                report(candidate.config, candidate.out)
        return 0


@contextlib.contextmanager
def open_eden_owner(out):
    from console_rig import RigAdapter
    out = Path(out).resolve()
    config = load(out / "session.json")
    verify_prepared(config, out)
    with contextlib.ExitStack() as resources:
        rig = RigAdapter(config["rig"], out)
        resources.callback(rig.close)
        yield PhaseOwner(Console(config, out, rig), resources)


def eden_phase(mode, run):
    """Reopen a prepared Switch run. Read-only phases never construct a rig."""
    out = Path(run).resolve()
    config = load(out / "session.json")
    if mode in ("down", "pace"):
        parity_admission.require_switch_session_targets(config, out)
    if mode == "pace":
        for packet in config["packets"]:
            folder = packet_directory(config, out, packet) / "out"
            statuses = {r["id"]: console_rows.read(folder / (r["id"] + ".json"), {}).get("status", "NOT-RUN")
                        for r in packet_rows(packet)}
            print(json.dumps({"packet": packet["name"], "rows": statuses}))
        return 0
    if mode not in ("up", "run", "down", "all", "check"):
        raise ValueError("unknown Switch lifecycle phase " + mode)
    if mode != "down":
        verify_prepared(config, out, offline=mode == "check")
        if mode == "check":
            return 0
    if mode in ("up", "run"):
        from console_phases import execute
        return execute(mode, out)
    from console_rig import RigAdapter
    rig = RigAdapter(config["rig"], out)
    session = Console(config, out, rig)
    try:
        if mode == "all":
            if session.history:
                raise RuntimeError("all requires a fresh prepared run")
            run_session(session, out)
        elif session.history:
            recover_session(session, out)
    except PacketFailed as error:
        print(error, file=sys.stderr)
        return 3
    finally:
        rig.close()
        if session.done("admitted") and mode != "up":
            report(config, out)
    return 0


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("dry-run", "run", "restore-from-baseline", "report"))
    cli.add_argument("session", type=Path, help="configuration for run/dry-run, output directory for restore/report")
    cli.add_argument("--out", type=Path)
    args = cli.parse_args(argv)
    if args.mode in ("restore-from-baseline", "report"):
        out = args.session.resolve()
        config = load(out / "session.json")
        parity_admission.require_switch_session_targets(config, out)
    else:
        if not args.out:
            cli.error("specify a fresh --out on host storage")
        out = args.out.resolve()
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
        config = prepare(args.session, out)
        plan = validate(config, dry_run=args.mode == "dry-run", session_out=out)
        stage_rows(config, out)
        plan = validate(config, dry_run=args.mode == "dry-run", session_out=out)
        atomic_json(out / "session.json", config)
        atomic_json(out / "dry-run.json", plan)
        if args.mode == "dry-run":
            print(f"Dry-run validated {len(plan['packets'])} packet(s): {out}")
            return 0
    if args.mode == "report":
        report(config, out)
        return 0
    if args.mode == "restore-from-baseline" and (out / "console-owner").is_dir():
        from console_phases import execute
        return execute("down", out)
    from console_rig import RigAdapter
    rig = RigAdapter(config["rig"], out)
    session = Console(config, out, rig)
    try:
        if args.mode == "restore-from-baseline":
            recover_session(session, out)
        else:
            run_session(session, out)
    finally:
        rig.close()
        if session.done("admitted"):
            report(config, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
