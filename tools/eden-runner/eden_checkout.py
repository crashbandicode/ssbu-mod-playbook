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

    def __init__(self, root):
        self.root = Path(root)
        if self.root.resolve() != self.root or not self.root.is_dir():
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

    def rmd(self, name):
        self.file(name).rmdir()

    def delete(self, name):
        self.file(name).unlink()


def closed_profile(instances_path, instance):
    instances = json.loads(instances_path.read_bytes())
    entry = instances[instance]
    if entry.get("hardware") or "profile" not in entry or not entry.get("pid"):
        raise ValueError("an owned Eden instance from Up is required")
    profile = Path(entry["profile"])
    if not profile.is_absolute() or profile.is_symlink():
        raise ValueError("invalid private Eden profile")
    client = runner.default_client_factory()(entry["socket"])
    try:
        reply = client.request("status", {})
        if not reply.get("ok") or reply["result"].get("running") is not False:
            raise RuntimeError("fresh status must show the game is closed before checkout")
    finally:
        client.close()
    return ProfileFiles(profile / "user/sdmc/ultimate/TrainingRooms"), {
        "profile": str(profile), "instance": instance, "pid": entry["pid"],
        "instances_sha256": hashlib.sha256(instances_path.read_bytes()).hexdigest()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("baseline", "restore-from-baseline"))
    parser.add_argument("session", type=Path)
    parser.add_argument("--instances", type=Path, required=True)
    parser.add_argument("--instance", required=True)
    args = parser.parse_args(argv)
    data = args.session / "data"
    disk, identity = closed_profile(args.instances, args.instance)
    if args.mode == "baseline":
        manifest = fixtures.checkout(disk, data)
        atomic_json(data / "eden.json", identity)
        inventory = {path: info["sha256"] for path, info in manifest["files"].items()}
        spec = args.session / "parity-session.json"
        previous = json.loads(spec.read_bytes()) if spec.exists() else {}
        for key, folder in (("save_inventory", "saves"), ("layout_inventory", "layouts")):
            previous[key] = {p: h for p, h in inventory.items() if PurePosixPath(p).parent == PurePosixPath(folder)
                             and p.endswith(".json")}
        atomic_json(spec, {**previous, "file_inventory": inventory})
    else:
        old = json.loads((data / "eden.json").read_bytes())
        if identity["profile"] != old["profile"] or identity["instance"] != old["instance"]:
            raise RuntimeError("fresh instance does not own this baseline's profile")
        from console_rows import native_owned, read
        for name, digest in native_owned(args.session).items():
            fixtures.record_owned(data, "native-game", name, digest)
        owned = read(data / "owned.json")
        fixtures.restore(disk, data, {name: entry["sha256"] for name, entry in owned.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
