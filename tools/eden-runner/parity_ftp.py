"""Verify the SD-only DBI plugin lineup and stage or remove the pinned hardware test bridge."""
import argparse
import datetime
import ftplib
import hashlib
import json
import re
from pathlib import Path, PurePosixPath

PLUGINS = "/atmosphere/contents/01006A800016E000/romfs/skyline/plugins"
NAME = "libssbu_hw_bridge.nro"
SHA = "5917e54f60d3b855d3c091cda81cf29213b7d31aac94b2bfb558f010c5ce320e"
CANDIDATE_SHA = "82a50521abd3d5178158d5c162234c13c23350b0938c7f44cf083cabbbfcc00b"
SIZE = 327680
BRIDGE_SIZES = {SHA: SIZE, CANDIDATE_SHA: SIZE}
STAGE = "/ultimate/TrainingRooms/install/libssbu_hw_bridge-5917e54f60d3b855.stage"


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def listing(ftp, folder):
    ftp.cwd(folder)
    names = []
    for entry in ftp.nlst():
        path = PurePosixPath(entry)
        require(str(path.parent) in (".", folder) and path.name not in (".", "..", ""), "unexpected listing path")
        names.append(path.name)
    require(len(names) == len(set(names)), "duplicate listing entry")
    return sorted(names)


def retrieve(ftp, path, destination, size):
    require(not destination.exists(), "local readback exists")
    with destination.open("xb") as stream:
        def write(data):
            require(stream.tell() + len(data) <= size, "unexpected file length " + path)
            stream.write(data)
        ftp.retrbinary("RETR " + path, write)
    require(destination.stat().st_size == size, "short file " + path)
    return hashlib.sha256(destination.read_bytes()).hexdigest()


def run(a):
    receipt = json.loads(a.baseline.read_text())
    expected = {PurePosixPath(op["args"][0]).name: (op["sha256"], op["bytes"])
                for op in receipt.get("commands", []) if op.get("op") == "copy-from-card"
                and str(PurePosixPath("/" + op["args"][0]).parent) == PLUGINS}
    if "files" in receipt:
        require(receipt.get("phase") == "verified" and not expected, "ambiguous baseline inventory")
        expected = {name: (entry["sha256"], entry["bytes"]) for name, entry in receipt["files"].items()}
    require(all(re.fullmatch(r"[A-Za-z0-9_.-]+\.nro", name) and re.fullmatch(r"[0-9a-f]{64}", sha)
                and isinstance(size, int) and size > 0 for name, (sha, size) in expected.items()),
            "invalid baseline plugin")
    require(len(expected) == 20 and NAME not in expected, "baseline must contain the original twenty plugins")
    tr = "libtraining_rooms.nro"
    bridge_sha = getattr(a, "bridge_sha", None) or SHA
    require(bridge_sha in BRIDGE_SIZES, "unknown installed bridge")
    bridge_size = BRIDGE_SIZES[bridge_sha]
    if bridge_sha != SHA and a.mode != "add":
        require(a.current and a.mode in ("remove", "bridge-swap"), "need verified current bridge journal")
    if a.mode in ("replace", "remove", "bridge-swap") and a.current:
        prior = json.loads(a.current.read_text())
        require(prior[-1]["phase"] == "verified", "current receipt incomplete")
        actual = next(op["files"] for op in reversed(prior) if op["phase"] == "after")
        require(set(actual) == set(expected) | {NAME}, "current lineup mismatch")
        for name, (sha, size) in expected.items():
            if name != tr:
                require(actual[name] == {"sha256": sha, "bytes": size}, "foreign current plugin")
        require(actual[NAME] == {"sha256": bridge_sha, "bytes": bridge_size}, "unexpected current bridge")
        expected[tr] = actual[tr]["sha256"], actual[tr]["bytes"]
    if a.mode in ("add", "remove", "replace", "bridge-swap"):
        require(expected[tr][0] == a.training_sha, "training baseline disagrees")
    if a.mode == "replace":
        require(a.current and a.source and re.fullmatch("[0-9a-f]{64}", a.new_sha or ""), "missing swap identity")
        new_size = a.source.stat().st_size
        require(0 < new_size == a.new_size <= 12_000_000, "candidate size mismatch")
        require(hashlib.sha256(a.source.read_bytes()).hexdigest() == a.new_sha != a.training_sha, "candidate hash mismatch")
    if a.mode == "bridge-swap":
        require(a.current and a.source and {bridge_sha, a.new_sha} == {SHA, CANDIDATE_SHA}, "bridge swap identity mismatch")
        require(a.new_size == SIZE and a.source.stat().st_size == SIZE, "bridge length mismatch")
        require(hashlib.sha256(a.source.read_bytes()).hexdigest() == a.new_sha, "bridge source hash mismatch")
    if a.mode == "add":
        require(a.source and a.source.stat().st_size == bridge_size and hashlib.sha256(a.source.read_bytes()).hexdigest() == bridge_sha,
                "bridge source mismatch")
    a.out.mkdir(parents=True, exist_ok=False)
    journal = []
    def mark(phase, **data):
        journal.append(dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(), phase=phase, **data))
        tmp = a.out / "journal.tmp"
        tmp.write_text(json.dumps(journal, indent=2) + "\n")
        tmp.replace(a.out / "journal.json")

    def inventory(ftp, label, manifest):
        names = listing(ftp, PLUGINS)
        mark(label + "-names", names=names)
        require(names == sorted(manifest), "plugin names differ")
        folder = a.out / label
        folder.mkdir()
        result = {}
        for name in names:
            digest, size = manifest[name]
            actual = retrieve(ftp, PLUGINS + "/" + name, folder / name, size)
            require(actual == digest, "plugin hash differs: " + name)
            result[name] = {"sha256": actual, "bytes": size}
        mark(label, files=result)

    mark("started", mode=a.mode, host=a.host, port=a.port)
    try:
        with ftplib.FTP(timeout=15) as ftp:
            ftp.connect(a.host, a.port)
            ftp.login()
            with_bridge = dict(expected, **{NAME: (bridge_sha, bridge_size)})
            inventory(ftp, "before", with_bridge if a.mode in ("replace", "remove", "bridge-swap") else expected)
            if a.mode == "add":
                stage = f"/ultimate/TrainingRooms/install/libssbu_hw_bridge-{bridge_sha[:16]}.stage"
                parent = str(PurePosixPath(stage).parent)
                require(PurePosixPath(stage).name not in listing(ftp, parent), "stage already exists")
                mark("uploading", path=stage)
                with a.source.open("rb") as stream:
                    ftp.storbinary("STOR " + stage, stream)
                require(retrieve(ftp, stage, a.out / "stage-readback.nro", bridge_size) == bridge_sha, "stage readback mismatch")
                mark("stage-verified", path=stage, sha256=bridge_sha)
                require(listing(ftp, PLUGINS) == sorted(expected), "lineup changed before placement")
                mark("placing", destination=PLUGINS + "/" + NAME)
                ftp.rename(stage, PLUGINS + "/" + NAME)
                require(retrieve(ftp, PLUGINS + "/" + NAME, a.out / "placed-readback.nro", bridge_size) == bridge_sha, "placed hash differs")
                mark("placed-verified", sha256=bridge_sha)
                inventory(ftp, "after", with_bridge)
            if a.mode == "replace":
                stage = "/ultimate/TrainingRooms/install/tr-" + a.new_sha[:16] + ".stage"
                backup = "/ultimate/TrainingRooms/backups/pre-" + a.new_sha[:16] + ".nro"
                live = PLUGINS + "/" + tr
                for path in (stage, backup):
                    loc = PurePosixPath(path)
                    require(loc.name not in listing(ftp, str(loc.parent)), "transaction path already exists: " + path)
                mark("uploading", path=stage, bytes=new_size, sha256=a.new_sha)
                with a.source.open("rb") as stream:
                    ftp.storbinary("STOR " + stage, stream)
                require(retrieve(ftp, stage, a.out / "stage-readback.nro", new_size) == a.new_sha, "unverified stage")
                mark("stage-verified", path=stage)
                require(listing(ftp, PLUGINS) == sorted(with_bridge), "lineup changed")
                mark("preserving-old", source=live, to=backup)
                ftp.rename(live, backup)
                require(retrieve(ftp, backup, a.out / "rollback-readback.nro", expected[tr][1]) == a.training_sha,
                        "unverified rollback")
                mark("rollback-verified", path=backup, sha256=a.training_sha)
                mark("placing", source=stage, destination=live)
                ftp.rename(stage, live)
                require(retrieve(ftp, live, a.out / "placed-readback.nro", new_size) == a.new_sha, "unverified placed file")
                mark("placed-verified", sha256=a.new_sha)
                inventory(ftp, "after", {**with_bridge, tr: (a.new_sha, new_size)})
            if a.mode == "bridge-swap":
                parent = "/ultimate/TrainingRooms/install"
                stage = f"{parent}/libssbu_hw_bridge-{a.new_sha[:16]}.stage"
                superseded = f"{parent}/libssbu_hw_bridge-{bridge_sha[:16]}.superseded"
                live = f"{PLUGINS}/{NAME}"
                original_names = listing(ftp, parent)
                for candidate in (stage, superseded):
                    require(PurePosixPath(candidate).name not in original_names, "bridge transaction path exists")
                mark("uploading", path=stage, sha256=a.new_sha, bytes=SIZE)
                with a.source.open("rb") as stream:
                    ftp.storbinary("STOR " + stage, stream)
                require(retrieve(ftp, stage, a.out / "stage-readback.nro", SIZE) == a.new_sha, "unverified bridge stage")
                mark("stage-verified", path=stage, sha256=a.new_sha)
                require(listing(ftp, PLUGINS) == sorted(with_bridge), "lineup changed before swap")
                mark("moving-old", source=live, to=superseded, local_rollback=str(a.out / "before" / NAME))
                ftp.rename(live, superseded)
                require(retrieve(ftp, superseded, a.out / "superseded-readback.nro", bridge_size) == bridge_sha, "old bridge mismatch")
                mark("old-verified", sha256=bridge_sha)
                mark("placing", source=stage, destination=live)
                ftp.rename(stage, live)
                require(retrieve(ftp, live, a.out / "placed-readback.nro", SIZE) == a.new_sha, "unverified installed bridge")
                mark("placed-verified", sha256=a.new_sha)
                inventory(ftp, "after", {**expected, NAME: (a.new_sha, SIZE)})
                mark("removing-superseded", path=superseded)
                ftp.delete(superseded)
                require(listing(ftp, parent) == original_names, "staging directory differs after swap")
                mark("staging-restored", stage=stage, superseded=superseded)
            if a.mode == "remove":
                mark("removing", path=PLUGINS + "/" + NAME)
                ftp.delete(PLUGINS + "/" + NAME)
                inventory(ftp, "after", expected)
            mark("verified")
    except Exception as exc:
        mark("stopped", reason=str(exc))
        raise


def verify_inventory(ftp, expected, directory, prefix=""):
    names = listing(ftp, PLUGINS)
    require(names == sorted(expected), "unexpected recovery lineup")
    for name in names:
        item = expected[name]
        digest = retrieve(ftp, PLUGINS + "/" + name, directory / (prefix + name), item["bytes"])
        require(digest == item["sha256"], "recovery hash mismatch: " + name)


def reconcile_session(ftp, folder, original, bridge_sha, mode):
    """Finish an interrupted session add/remove only when full readbacks prove its outcome."""
    import tempfile
    from physical_bridge import atomic_json
    folder = Path(folder)
    journal_path = folder / "journal.json"
    journal = json.loads(journal_path.read_bytes())
    require(mode in ("add", "remove") and journal and journal[0].get("mode") == mode,
            "wrong interrupted transaction")
    require(bridge_sha in BRIDGE_SIZES and NAME not in original and len(original) == 20,
            "invalid reconciliation lineup")
    bridge_size = BRIDGE_SIZES[bridge_sha]
    phases = {entry["phase"] for entry in journal}
    installed = {**original, NAME: {"sha256":bridge_sha, "bytes":bridge_size}}
    before, after = (original, installed) if mode == "add" else (installed, original)
    require(any(e.get("phase") == "before" and e.get("files") == before for e in journal),
            "no complete original readback")
    stage = f"/ultimate/TrainingRooms/install/libssbu_hw_bridge-{bridge_sha[:16]}.stage"
    staged_only = mode == "add" and "placing" not in phases and any(
        entry.get("phase") == "stage-verified" and entry.get("path") == stage
        and entry.get("sha256") == bridge_sha for entry in journal)
    require(staged_only or ("placing" if mode == "add" else "removing") in phases,
            "mutation has neither recorded intent nor a verified stage")
    with tempfile.TemporaryDirectory(dir=folder, prefix="recover-") as scratch:
        directory = Path(scratch)
        names = listing(ftp, PLUGINS)
        if staged_only:
            require(names == sorted(before), "lineup changed before recorded placement")
        path = PurePosixPath(stage)
        if mode == "add":
            present = path.name in listing(ftp, str(path.parent))
            require(present == (NAME not in names), "ambiguous staged bridge")
        if names == sorted(before):
            verify_inventory(ftp, before, directory, "before-")
            if mode == "add":
                require(retrieve(ftp, stage, directory / "stage", bridge_size) == bridge_sha, "stage changed")
                destination = PLUGINS + "/" + NAME
                if staged_only:
                    journal.append({"phase": "placing", "destination": destination, "recovered": True})
                    atomic_json(journal_path, journal)
                ftp.rename(stage, destination)
            else:
                ftp.delete(PLUGINS+"/"+NAME)
        verify_inventory(ftp, after, directory, "after-")
        if mode == "add":
            require(path.name not in listing(ftp,str(path.parent)), "stage remains after placement")
    journal.extend([{"phase":"after","files":after,"recovered":True},{"phase":"verified","recovered":True}])
    atomic_json(journal_path, journal)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["verify", "add", "remove", "replace", "bridge-swap"])
    parser.add_argument("--host", required=True, help="address witnessed on the Browse SD card screen")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--training-sha")
    parser.add_argument("--source", type=Path)
    parser.add_argument("--current", type=Path, help="last verified 21-file transaction journal")
    parser.add_argument("--bridge-sha", help="exact installed bridge hash from the last verified journal")
    parser.add_argument("--new-sha")
    parser.add_argument("--new-size", type=int)
    run(parser.parse_args())

