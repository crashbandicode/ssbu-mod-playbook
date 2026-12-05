"""Verify the SD-only DBI plugin lineup and stage or remove the pinned hardware test bridge."""
import argparse
import datetime
import ftplib
import hashlib
import json
from pathlib import Path, PurePosixPath

PLUGINS = "/atmosphere/contents/01006A800016E000/romfs/skyline/plugins"
NAME = "libssbu_hw_bridge.nro"
SHA = "5917e54f60d3b855d3c091cda81cf29213b7d31aac94b2bfb558f010c5ce320e"
SIZE = 327680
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
                for op in receipt["commands"] if op.get("op") == "copy-from-card"
                and str(PurePosixPath("/" + op["args"][0]).parent) == PLUGINS}
    require(len(expected) == 20 and NAME not in expected, "baseline must contain the original twenty plugins")
    if a.mode in ("add", "remove"):
        require(expected.get("libtraining_rooms.nro", (None,))[0] == a.training_sha, "training baseline disagrees")
    if a.mode == "add":
        require(a.source and a.source.stat().st_size == SIZE and hashlib.sha256(a.source.read_bytes()).hexdigest() == SHA,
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
            with_bridge = dict(expected, **{NAME: (SHA, SIZE)})
            inventory(ftp, "before", with_bridge if a.mode == "remove" else expected)
            if a.mode == "add":
                parent = str(PurePosixPath(STAGE).parent)
                require(PurePosixPath(STAGE).name not in listing(ftp, parent), "stage already exists")
                mark("uploading", path=STAGE)
                with a.source.open("rb") as stream:
                    ftp.storbinary("STOR " + STAGE, stream)
                require(retrieve(ftp, STAGE, a.out / "stage-readback.nro", SIZE) == SHA, "stage readback mismatch")
                mark("stage-verified", path=STAGE, sha256=SHA)
                require(listing(ftp, PLUGINS) == sorted(expected), "lineup changed before placement")
                mark("placing", destination=PLUGINS + "/" + NAME)
                ftp.rename(STAGE, PLUGINS + "/" + NAME)
                require(retrieve(ftp, PLUGINS + "/" + NAME, a.out / "placed-readback.nro", SIZE) == SHA, "placed hash differs")
                mark("placed-verified", sha256=SHA)
                inventory(ftp, "after", with_bridge)
            if a.mode == "remove":
                mark("removing", path=PLUGINS + "/" + NAME)
                ftp.delete(PLUGINS + "/" + NAME)
                inventory(ftp, "after", expected)
            mark("verified")
    except Exception as exc:
        mark("stopped", reason=str(exc))
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["verify", "add", "remove"])
    parser.add_argument("--host", required=True, help="address witnessed on the Browse SD card screen")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--training-sha")
    parser.add_argument("--source", type=Path)
    run(parser.parse_args())

