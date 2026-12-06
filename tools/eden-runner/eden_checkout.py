"""Use console fixture custody on a nominated, owned Eden profile before and after game load."""
import argparse
import hashlib
import json
import shutil
from pathlib import Path, PurePosixPath

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import console_fixtures as fixtures
import runner
from physical_bridge import atomic_json


class ProfileFiles:
    """Local private SD tree with the same counted reads and checked writes as DBI."""
    private_profile = True

    def __init__(self, root, *, allow_missing=False):
        self.root = Path(root)
        self.missing = allow_missing and not self.root.exists()
        if self.root.resolve() != self.root or not (self.root.is_dir() or self.missing):
            raise ValueError("private data root must be an actual directory")

    def file(self, remote):
        prefix = fixtures.ROOT
        if remote == prefix:
            return self.root
        if not remote.startswith(prefix + "/"):
            raise ValueError("path outside TrainingRooms data")
        result = self.root.joinpath(*fixtures.components(remote[len(prefix)+1:]))
        if result.resolve() != result:
            raise ValueError("indirect fixture path")
        return result

    def cwd(self, remote):
        self.directory = self.file(remote)

    def retrlines(self, cmd, receive):
        if cmd != "LIST":
            raise ValueError(cmd)
        if self.missing and self.directory == self.root and not self.root.exists():
            return
        for path in self.directory.iterdir():
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError("indirect or special file in the profile")
            kind = "d" if path.is_dir() else "-"
            receive(f"{kind}rw------- 1 owner group {path.stat().st_size} Jan 1 00:00 {path.name}")

    def retrbinary(self, cmd, receive):
        verb, name = cmd.split(" ", 1)
        if verb != "RETR":
            raise ValueError(verb)
        with self.file(name).open("rb") as src:
            while block := src.read(65536):
                receive(block)

    def storbinary(self, cmd, contents):
        verb, name = cmd.split(" ", 1)
        dest = self.file(name)
        if verb != "STOR" or not dest.parent.is_dir() or dest.is_dir():
            raise ValueError("restore requires the original file")
        with dest.open("wb") as target:
            shutil.copyfileobj(contents, target)

    def mkd(self, name):
        self.file(name).mkdir()

    def rmd(self, name):
        self.file(name).rmdir()

    def delete(self, name):
        self.file(name).unlink()


class ClosedFiles:
    boot = None

    def __init__(self, disk):
        self.disk = disk

    def file_digest(self, name, *, allow_absent=False):
        file = self.disk.file(fixtures.ROOT + "/" + name)
        if not file.exists() and allow_absent:
            return None
        with file.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()


def closed_profile(instances_path, instance):
    instances_path = Path(instances_path)
    instances = json.loads(instances_path.read_bytes())
    entry = instances[instance]
    if entry.get("hardware") or "profile" not in entry or not entry.get("control_log"):
        raise ValueError("an owned Eden instance from Up is required")
    profile = Path(entry["profile"])
    if not profile.is_absolute() or profile.is_symlink():
        raise ValueError("invalid private Eden profile")
    journal = json.loads((Path(entry["control_log"]).parent / "run.json").read_bytes())
    owned = journal["owned_pids"]
    if not owned or not all(type(item.get("pid")) is int and item["pid"] > 0 for item in owned):
        raise ValueError("missing owned process receipt")
    # Both Eden transports own the connection for the duration of request().
    client = runner.default_client_factory()(entry["socket"])
    reply = client.request("status", {})
    if not reply.get("ok") or reply["result"].get("running") is not False:
        raise RuntimeError("fresh status must show the game is closed before checkout")
    return ProfileFiles(profile / "user/sdmc/ultimate/TrainingRooms", allow_missing=True), {
        "profile": str(profile), "instance": instance, "owned_pids": owned,
        "instances_sha256": hashlib.sha256(instances_path.read_bytes()).hexdigest()}


def title_requests(raw):
    if raw and not raw.endswith(b"\n"):
        raise ValueError("incomplete Eden control journal")
    for line in raw.splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        if entry.get("event") == "request" and entry.get("method") in ("game.load", "game.stop", "game.close"):
            yield entry["method"], entry.get("time")


def closed_recording_start(instances_path, instance, identity):
    """Anchor the exclusive pre-load interval to the owned frontend and its control log."""
    from console_rows import read
    entry = read(instances_path, {}).get(instance, {})
    if not entry.get("control_log"):
        return None
    control = Path(entry["control_log"])
    journal = read(control.parent / "run.json", {})
    if (not journal.get("token") or journal.get("profile") != identity["profile"]
            or journal.get("owned_pids") != identity["owned_pids"]):
        return None
    raw = control.read_bytes()
    if any(title_requests(raw)):
        return None
    return {"owner_sha256": hashlib.sha256(journal["token"].encode()).hexdigest(),
            "log": str(control.resolve()), "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest()}


class EdenRowChecks:
    """The boot and bridge spool become available after the packet's native launch row."""
    def __init__(self, tool, session, instance):
        self.tool, self.session, self.instance = tool, session, instance

    def admit_recording_startup(self, ctx, receipt):
        """Observe immediately after this owned title's first bridge activation."""
        from console_observe import Observations
        from console_rows import read
        import routes
        if ctx.on != self.instance or receipt["reused"] or receipt["chord"].get("chord") == "already on":
            return
        data = self.session / "data"
        if (data / fixtures.RECORDING_STARTUP).exists() or not fixtures.recording_baseline_absent(data):
            return
        identity = read(data / "eden.json", {})
        launch = identity.get("recording_start")
        if not launch or not ctx.instance.get("control_log"):
            return
        run = fixtures.session_root(self.tool)
        marker = read(run / "state/fixture-checkout.json", {})
        journal = read(run / "state/lifecycle.json", {})
        control = Path(ctx.instance["control_log"])
        log = routes.instance_path(ctx, "bridge_log")
        capture = read(log.parent / "capture.json", {})
        token = journal.get("token")
        seats = [seat for seat in journal.get("instances", ()) if seat.get("key") == self.instance]
        if (self.tool is not ctx.runner or marker.get("session") != str(self.session)
                or marker.get("instance") != self.instance
                or journal.get("phase") != "up" or journal.get("claimed") is not True
                or journal.get("released") or journal.get("release_pending")
                or not token or marker.get("token") != token
                or launch["owner_sha256"] != hashlib.sha256(token.encode()).hexdigest()
                or len(seats) != 1 or seats[0].get("profile") != identity.get("profile")
                or not Path(identity["profile"]).resolve().is_relative_to(run.resolve() / "work")
                or identity.get("instance") != self.instance or identity.get("profile") != ctx.instance.get("profile")
                or identity.get("instances_path") != str(run / "state/instances.json")
                or not control.resolve().is_relative_to(run.resolve() / "state")
                or launch["log"] != str(control.resolve())
                or not log.resolve().is_relative_to(Path(self.tool.out).resolve())
                or capture.get("instance") != self.instance
                or capture.get("bridge_log") != str(log) or receipt["capture"]["bridge_log"] != str(log)
                or type(capture.get("pid")) is not int or capture["pid"] <= 0
                or capture["pid"] != receipt["capture"]["pid"]
                or capture.get("port") != receipt["capture"]["port"]):
            return
        control_run = read(control.parent / "run.json", {})
        if (control_run.get("token") != token or control_run.get("profile") != identity["profile"]
                or control_run.get("owned_pids") != identity["owned_pids"]):
            return
        raw = control.read_bytes()
        if hashlib.sha256(raw[:launch["bytes"]]).hexdigest() != launch["sha256"]:
            return
        methods = list(title_requests(raw[launch["bytes"]:]))
        if len(methods) != 1 or methods[0][0] != "game.load" or not methods[0][1]:
            return
        event = receipt["chord"].get("event") or ""
        if "phase=on gen=1 " not in event or "source=pad_chord" not in event:
            return
        boot = routes._bridge_on_receipt_qualifies(receipt, event, receipt["capture"]["port"])
        if not boot:
            return
        if receipt["witness"] == "stub-on" and (
                receipt["chord"]["pre_chord"]["journal"]["game_load_time"] != methods[0][1]):
            return
        io = routes.BridgePickerIO(ctx)
        def native():
            return io.read("ssbu.ui", 6)

        first = native()
        if first.block["boot"] != boot:
            return
        observer = Observations(log.parent, boot)
        observer.log = log
        fixtures.observe_recording_startup(data, run, log, first, observer.file_digest, native)

    def checks(self):
        import console_rows
        from console_observe import Observations
        import routes
        ctx = runner.StepContext(self.tool, self.instance)
        boot = routes.BridgePickerIO(ctx).read("ssbu.ui", 6).block["boot"]
        log = routes.instance_path(ctx, "bridge_log")
        obs = Observations(log.parent, boot)
        obs.log = log
        data = self.session / "data"
        marker = data / "startup-boot.json"
        if console_rows.read(marker, {}).get("boot") != boot:
            fixtures.startup_files(data, boot, obs.file_digest)
            atomic_json(marker, {"boot": boot})
        return console_rows.RowChecks(data, fixtures.session_root(self.tool), obs)

    def before(self, row, receipt):
        if not row.get("footprint"):
            return
        if self.tool.instances[self.instance].get("bridge_log"):
            self.checks().before(row, receipt)
            return
        # The launch row owns game.load. Its closed profile is independently observed
        # before dispatch; the bridge can first publish a boot ID after that load.
        from console_rows import RowChecks, read
        data = self.session / "data"
        identity = read(data / "eden.json")
        path = fixtures.session_root(self.tool) / "state/instances.json"
        disk, current = closed_profile(path, self.instance)
        if current["profile"] != identity["profile"]:
            raise RuntimeError("launch row belongs to another fixture")
        hooks = RowChecks(data, fixtures.session_root(self.tool), ClosedFiles(disk))
        hooks.before(row, receipt)
        receipt["closed_fixture_before"] = current


    def after(self, row, receipt):
        from console_rows import native_owned, verify_owned_logs
        if not self.tool.instances[self.instance].get("bridge_log") and row.get("footprint"):
            raise RuntimeError("row ended without the bridge needed to certify its fixture effects")
        if self.tool.instances[self.instance].get("bridge_log"):
            check = self.checks()
            if row.get("footprint") or native_owned(fixtures.session_root(self.tool)):
                if "closed_fixture_before" in receipt:
                    from console_rows import footprint, read
                    history = read(check.history_path, {})
                    for item in footprint(row):
                        setter = item.get("requires_preclose")
                        if setter and history[setter][item["path"]]["boot"] == check.observer.boot:
                            raise RuntimeError("cold reader remained in the setter boot")
                check.after(row, receipt)
            else:
                verify_owned_logs(check.baseline, check.observer)


def bind(tool, session, instances_path, instance):
    session = Path(session).resolve()
    if not (session/"data"/"baseline.json").exists():
        main(["baseline", str(session), "--instances", str(instances_path), "--instance", instance])
    identity = json.loads((session/"data"/"eden.json").read_bytes())
    entry = tool.instances[instance]
    if entry.get("hardware") or identity["profile"] != entry.get("profile") or identity["instance"] != instance:
        raise ValueError("fixture checkout belongs to another Eden run")
    run = Path(instances_path).resolve().parent.parent
    # Native row hooks share the run-root inventory even when the local baseline
    # directory has an independent lifetime across two private boots.
    target = run / "parity-session.json"
    source = session / "parity-session.json"
    if target != source:
        exported = json.loads(source.read_bytes())
        spec = json.loads(target.read_bytes()) if target.exists() else {}
        for field in ("file_inventory", "save_inventory", "layout_inventory"):
            spec[field] = exported[field]
        atomic_json(target, spec)
    marker = run / "state/fixture-checkout.json"
    token = json.loads((run / "state/lifecycle.json").read_bytes()).get("token")
    if not token:
        raise ValueError("missing lifecycle token for fixture checkout")
    record = {"session": str(session), "instance": instance, "token": token}
    if marker.exists() and json.loads(marker.read_bytes()) != record:
        raise RuntimeError("fixture session changed within this owned run")
    atomic_json(marker, record)
    tool.boot_directory = run
    tool.session_checks = EdenRowChecks(tool, session, instance)


def restore_private(run, session, instance, *, stopped):
    data = session / "data"
    old = json.loads((data / "eden.json").read_bytes())
    instances = json.loads((run / "state/instances.json").read_bytes())
    profile = Path(instances[instance]["profile"])
    if (profile.resolve() != profile or not profile.is_relative_to(run.resolve() / "work")
            or str(profile) != old["profile"] or instance != old["instance"]):
        raise RuntimeError("closed profile does not belong to this fixture checkout")
    disk = ProfileFiles(stopped / "user/sdmc/ultimate/TrainingRooms", allow_missing=old.get("root_absent", False))
    # Lifecycle moves the completed private profile here before restoring its
    # boot snapshot. Preserve the original output bytes before checkout.
    preserved = data / "terminal-output"
    if not (preserved / "baseline.json").exists():
        import tempfile
        with tempfile.TemporaryDirectory(dir=data) as temp:
            snapshot = Path(temp) / "terminal"
            fixtures.checkout(disk, snapshot)
            snapshot.rename(preserved)
    from console_rows import terminal_footprint, terminal_file_claims, terminal_layout_loads
    fixtures.restore(disk, data, terminal_footprint(data, run), claimed_files=terminal_file_claims(run),
                     pending_loads=terminal_layout_loads(run), collisions=fixtures.terminal_collisions(run),
                     recording_index_boots=(run,))
    if old.get("root_absent") and disk.root.exists():
        disk.root.rmdir()  # Only an empty directory can return to its original absence.
    atomic_json(data / "restored-profile.json", {"profile": str(profile), "instance": instance,
                "terminal_profile": str(stopped), "terminal_observed": True})


def restore_after_down(run):
    marker = run / "state/fixture-checkout.json"
    if not marker.is_file():
        return
    record = json.loads(marker.read_bytes())
    journal = json.loads((run / "state/lifecycle.json").read_bytes())
    if (journal.get("token") != record["token"] or not record["token"] or journal.get("phase") != "down"
            or journal.get("cleanup_failures") or journal.get("release_pending")
            or not (journal.get("released") or journal.get("claimed") is False)):
        raise RuntimeError("lifecycle did not confirm this private guest stopped")
    key = record["instance"]
    if not key or Path(key).name != key or key in (".", ".."):
        raise RuntimeError("invalid fixture seat key")
    matches = [i for i in journal["instances"] if i["key"] == key]
    if len(matches) != 1 or not all(matches[0].get(k) for k in ("restored", "verified")):
        raise RuntimeError("the lifecycle did not restore the boot snapshot of this fixture seat")
    expected = run / "state" / ("post-run-" + key)
    session = Path(record["session"])
    identity = json.loads((session / "data/eden.json").read_bytes())
    if (identity["profile"] != matches[0]["profile"] or expected.resolve() != expected
            or Path(matches[0]["snapshot"]) != run / "state" / ("snapshot-" + key)):
        raise RuntimeError("terminal profile does not belong to the checked-out lifecycle seat")
    if not expected.is_dir():
        receipt = session / "data/restored-profile.json"
        if receipt.is_file() and json.loads(receipt.read_bytes()).get("terminal_profile") == str(expected):
            return
        raise RuntimeError("lifecycle retained no completed private profile for this seat")
    restore_private(run, session, key, stopped=expected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("baseline", "restore-from-baseline"))
    parser.add_argument("session", type=Path)
    parser.add_argument("--instances", type=Path)
    parser.add_argument("--instance")
    args = parser.parse_args(argv)
    data = args.session / "data"
    if args.mode == "restore-from-baseline":
        old = json.loads((data / "eden.json").read_bytes())
        args.instance = args.instance or old["instance"]
        args.instances = args.instances or Path(old["instances_path"])
        run = args.instances.resolve().parent.parent
        marker = run / "state/fixture-checkout.json"
        if not marker.is_file():
            raise RuntimeError("terminal fixture recovery needs the original owned lifecycle marker")
        active = json.loads(marker.read_bytes())
        if active["session"] != str(args.session.resolve()) or active["instance"] != args.instance:
            raise ValueError("checkout is from another session")
        restore_after_down(run)
        return 0
    if not args.instances or not args.instance:
        parser.error("baseline requires --instances and --instance")
    disk, identity = closed_profile(args.instances, args.instance)
    manifest = fixtures.checkout(disk, data, before_launch=True)
    startup = closed_recording_start(args.instances, args.instance, identity)
    atomic_json(data / "eden.json", {**identity, "root_absent": disk.missing,
                                   "instances_path": str(args.instances.resolve()),
                                   **({"recording_start": startup} if startup else {})})
    inventory = {path: info["sha256"] for path, info in manifest["files"].items()}
    spec = args.session / "parity-session.json"
    previous = json.loads(spec.read_bytes()) if spec.exists() else {}
    for key, folder in (("save_inventory", "saves"), ("layout_inventory", "layouts")):
        previous[key] = {p: h for p, h in inventory.items() if PurePosixPath(p).parent == PurePosixPath(folder)
                         and p.endswith(".json")}
    atomic_json(spec, {**previous, "file_inventory": inventory})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
