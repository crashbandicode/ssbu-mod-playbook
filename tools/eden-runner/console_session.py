"""Run a physical parity campaign. Dry-run validates local inputs without opening a device."""
import argparse
import contextlib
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
    import subprocess
    config = load(config_path)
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
        if family == "hw-ldn":
            args = [sys.executable, str(builder), str(dest), "--mode", packet["mode"],
                    "--tree", path(config["source_tree"]), "--bridge-tree", path(config["bridge_tree"]),
                    "--pins", rig["pins"]]
            args.append("--hardware")
            if packet.get("pair"):
                args.extend(("--pair", path(packet["pair"])))
            for option in ("guest_course", "guest_panel", "guest_speed", "guest_ready"):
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
    return config


EDEN_JOIN_BRIDGE = ("5b2d254ad491c1bcc2a1f906c0d69661b77671e816c3d82b650bf08380f4836b", 393216)


def validate(config, *, dry_run=False):
    if config.get("schema") != 1 or not config.get("packets"):
        raise ValueError("session needs schema 1 and a packet order")
    rig = config["rig"]
    from console_navigation import validate_profile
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
        boot_probes[-1].extend((name, row) for row in packet.get("measure_after", ()))
        if packet.get("managed_peer") and "ldn-native-join" in selected:
            boot_probes[-1].append((name, "ldn-native-join"))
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
    if not all(boot_probes):
        raise ValueError("each owned title boot needs a native gameplay control measurement")
    return {"packets": gates, "boot_control_probes": boot_probes, "plugins": pins,
            "baseline_sha256": hash_file(ftp["baseline"])}


class Console:
    def __init__(self, config, out, rig):
        self.config, self.out, self.rig = config, Path(out), rig
        self.baseline = self.out / "data"
        self.pins = load(config["rig"]["pins"])
        self.history_path = self.out / "session-journal.json"
        self.history = load(self.history_path) if self.history_path.exists() else []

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
            fixtures.checkout(ftp, self.baseline)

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
            directory = self.rig.run / ("packet-" + name)
            index = self.out / "packet-paths.json"
            paths = load(index) if index.exists() else {}
            console_rows.carry_observations(packet, paths, directory, self.baseline)
            paths[name] = str(directory)
            atomic_json(index, paths)
            def execute():
                result = console_rows.play_packet(packet, self.rig, self.baseline, directory)
                if result != "DONE":
                    raise RuntimeError(f"{name}: runner ended {result}")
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

    def startup_files(self):
        from console_observe import Observations
        boot = load(self.rig.run / "journal.json")["physical_identity"]["boot"]
        obs = Observations(self.rig.run, boot)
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
        # The terminal directory and every original byte are independently checked via DBI.
        with self.sd() as ftp:
            journal = console_rows.read(self.rig.run / "journal.json", {}) if self.done("admitted") else {}
            boot = journal.get("physical_identity", {}).get("boot")
            preclose = fixtures.closed_native_outputs(ftp, self.baseline, boot, load(self.baseline / "preclose.json"))
            atomic_json(self.baseline / "preclose.json", preclose)
            fixtures.restore(ftp, self.baseline, preclose)

    def recover(self):
        if not self.done("baseline") or not self.done("sd-only"):
            raise RuntimeError("recovery needs the original verified data baseline and SD-only admission")
        if self.done("released"):
            return
        self.rig.claim(existing=True)
        self.rig.resume_checkout()
        if self.done("admitted"):
            if self.done("preclose") or not any(e["stage"] == "preclose" for e in self.history):
                self.cleanup()
            else:
                # A lost provider can prevent the final live read. Recover only from
                # the same owned boot, verified software Close, and positive file custody.
                self.stage("down", self.rig.down, retry=True)
                if not self.done("game-closed-sd-only"):
                    self.stage("game-closed-sd-only", self.rig.close_to_dbi)
                self.stage("closed-file-custody", self.closed_file_custody, retry=True)
                self.stage("data-restored", self.restore, retry=True)
                self.finish_checkout()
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
            self.stage("game-closed-sd-only", self.rig.close_to_dbi)
        else:
            raise RuntimeError("launch has no verified bridge-install receipt")
        if not self.done("admitted"):
            with self.sd() as ftp:
                actual = fixtures.inventory(ftp)
            original = load(self.baseline / "baseline.json")
            if (actual["files"].keys() - original["files"].keys()
                    or actual["directories"].keys() - original["directories"].keys()):
                raise RuntimeError("failed admission left unknown files; retain card inventory for the owner")
            atomic_json(self.baseline / "preclose.json", {})
            self.stage("data-restored", self.restore, retry=True)
            self.finish_checkout()

    def closed_file_custody(self):
        if not self.done("game-closed-sd-only"):
            raise RuntimeError("offline custody requires witnessed software Close")
        with self.sd() as ftp:
            live = fixtures.inventory(ftp)["files"]
        class ClosedRead:
            def file_digest(self, name, *, allow_absent=False):
                item = live.get(name)
                if item is None and not allow_absent:
                    raise RuntimeError("missing native file: " + name)
                return item["sha256"] if item else None
        observer = ClosedRead()
        console_rows.reconcile_file_intents(self.baseline, self.rig.run, observer)
        for name, digest in console_rows.native_owned(self.rig.run).items():
            if observer.file_digest(name) != digest:
                raise RuntimeError("closed output differs from native write receipt: " + name)
            fixtures.record_owned(self.baseline, "native-course", name, digest)
        owned = load(self.baseline / "owned.json")
        atomic_json(self.baseline / "preclose.json", {name: v["sha256"] for name,v in owned.items()})
        atomic_json(self.baseline / "closed-custody.json", {"source":"SD readback after witnessed Close",
                    "live":live, "claimed":owned, "missing_live_preclose":True})

    def cleanup(self):
        self.stage("preclose", self.preclose, retry=True)
        self.stage("down", self.rig.down)
        self.stage("game-closed-sd-only", self.rig.close_to_dbi)
        self.stage("data-restored", self.restore, retry=True)
        self.finish_checkout()

    def finish_checkout(self):
        self.stage("bridge-removed", lambda: self.transaction("remove"), retry=True)
        self.stage("home", self.rig.finish_home)
        self.stage("obs-stopped", self.rig.stop_obs)
        checkout = {"verified": True, "plugins": str(self.out / "bridge-remove/journal.json"),
                    "fixtures": str(self.baseline / "restore.json")}
        self.stage("released", lambda: self.rig.release(checkout))

    def run(self):
        self.stage("claimed", self.rig.claim)
        self.stage("recording", self.rig.start_obs)
        self.stage("sd-only", self.rig.open_dbi)
        self.stage("baseline", self.checkout)
        try:
            self.stage("bridge-added", lambda: self.transaction("add"), retry=True)
            self.rig.config.update(card_receipt=self.out / "installed.json", parity_session=self.admission_config())
            self.stage("launched", self.rig.launch)
            self.stage("admitted", self.rig.admit)
            self.stage("startup-files", self.startup_files)
            self.packets()
        finally:
            try:
                if self.config.get("peer") and getattr(self.rig, "peer", None):
                    self.rig.peer.finish()
            finally:
                self.rig.peer = None
                if self.rig.state.get("navigation_stop"):
                    self.mark("handback", "stopped", reason="unrecognized native dialog",
                              observation=self.rig.state["navigation_stop"])
                elif self.done("admitted"):
                    self.cleanup()
                else:
                    self.recover()


def report(config, out):
    paths = console_rows.read(out / "packet-paths.json", {})
    docs = []
    for spec in config["packets"]:
        directory = Path(paths.get(spec["name"], out / "unflown" / spec["name"]))
        docs.append((spec["name"], console_rows.certify_packet(spec, directory, out / "rig" / "obs-stats.jsonl")))
    totals = {grade: sum(doc["totals"][grade] for _, doc in docs) for grade in console_rows.console_evidence.GRADES}
    row_totals = {grade: sum(doc["row_totals"][grade] for _, doc in docs) for grade in console_rows.console_evidence.ROW_GRADES}
    atomic_json(out / "results.json", {"totals": totals, "row_totals": row_totals, "packets": [name for name, _ in docs]})
    text = ["# Console session", "", "| Grade | Rows | Clauses |", "| --- | ---: | ---: |"] + [
        f"| {grade} | {count} | {totals.get(grade, '—')} |" for grade, count in row_totals.items()]
    for name, _ in docs:
        folder = Path(paths.get(name, out / "unflown" / name))
        text += ["", "## " + name, "", (folder / "CONSOLE-RESULTS.md").read_text()]
    (out / "RESULTS.md").write_text("\n".join(text) + "\n")


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("dry-run", "run", "restore-from-baseline", "report"))
    cli.add_argument("session", type=Path, help="configuration for run/dry-run, output directory for restore/report")
    cli.add_argument("--out", type=Path)
    args = cli.parse_args(argv)
    if args.mode in ("restore-from-baseline", "report"):
        out = args.session.resolve()
        config = load(out / "session.json")
    else:
        if not args.out:
            cli.error("specify a fresh --out on host storage")
        out = args.out.resolve()
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
        config = prepare(args.session, out)
        plan = validate(config, dry_run=args.mode == "dry-run")
        atomic_json(out / "session.json", config)
        atomic_json(out / "dry-run.json", plan)
        if args.mode == "dry-run":
            print(f"Dry-run validated {len(plan['packets'])} packet(s): {out}")
            return 0
    if args.mode == "report":
        report(config, out)
        return 0
    from console_rig import RigAdapter
    rig = RigAdapter(config["rig"], out)
    session = Console(config, out, rig)
    try:
        if args.mode == "restore-from-baseline":
            session.recover()
        else:
            session.run()
    finally:
        rig.close()
        if session.done("admitted"):
            report(config, out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
