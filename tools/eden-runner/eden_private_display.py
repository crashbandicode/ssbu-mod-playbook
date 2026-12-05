"""Select the screen captured by an owned Linux Eden seat for picture evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from physical_bridge import atomic_json
from portable_lock import lock_exclusive


def digest(data):
    return hashlib.sha256(data).hexdigest()


def admit(root, seat, token):
    state = Path(root).resolve() / "state"
    if not re.fullmatch(r"[A-Za-z0-9_-]+", seat) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("invalid lifecycle token or seat")
    with (state / ".lock").open("a+b") as lock:
        lock_exclusive(lock, blocking=False)
        journal_path = state / f"run-{seat}" / "run.json"
        instances_path = state / "instances.json"
        receipt_path = state / f"private-display-{seat}.json"
        sources = [state / "lifecycle.json", state / "port-allocation.json", journal_path, instances_path]
        if any(path.resolve() != path for path in [*sources, receipt_path]):
            raise ValueError("display admission requires files inside the owned state directory")
        raw = [path.read_bytes() for path in sources[:2]]
        lifecycle, ports = map(json.loads, raw)
        matches = [item for item in lifecycle["instances"] if item["key"] == seat]
        if (lifecycle["token"] != token or ports["token"] != token or lifecycle["phase"] != "up"
                or not lifecycle["claimed"] or not ports["claimed"] or lifecycle["released"] or ports["released"]
                or len(matches) != 1 or seat not in ports["instances"]):
            raise ValueError("no active lifecycle and port claim for this seat and token")
        native = matches[0]
        display = ports["instances"][seat]["display"]
        journal_raw = journal_path.read_bytes()
        journal = json.loads(journal_raw)
        before = instances_path.read_bytes()
        instances = json.loads(before)
        entry = instances[seat]
        if (not re.fullmatch(r":[1-9]\d*", display or "") or display != entry.get("display")
                or native["display"] != display or any(k != seat and s.get("display") == display
                    for k, s in ports["instances"].items())
                or journal["token"] != token or journal["owner"] != lifecycle["owner"]
                or journal["state"] not in ("frontend-ready", "running")
                or journal["profile"] != entry["profile"] or native["profile"] != entry["profile"]
                or entry["socket"] != str(journal_path.with_name("control.sock"))
                or entry.get("hardware")):
            raise ValueError("the private display, owner, profile or control socket differs from the live seat")

        old = entry.get("screenshot_target")
        if receipt_path.exists():
            receipt = json.loads(receipt_path.read_bytes())
            if (receipt["token"], receipt["seat"], receipt["display"], receipt["owner"]) != (
                    token, seat, display, lifecycle["owner"]):
                raise ValueError("existing display receipt belongs to a different lifecycle")
            if old == "screen":
                return receipt
            if digest(before) != receipt["before_sha256"]:
                raise ValueError("picture source changed since display admission")
        entry["screenshot_target"] = "screen"
        after = before if old == "screen" else (json.dumps(instances, indent=2) + "\n").encode()
        if not receipt_path.exists():
            receipt = dict(token=token, seat=seat, display=display, owner=lifecycle["owner"],
                           previous_target=old, target="screen", before_sha256=digest(before),
                           after_sha256=digest(after), sources={p.name:digest(b) for p,b in
                               zip(sources[:3], [*raw, journal_raw])})
            atomic_json(receipt_path, receipt)
        if before != after:
            atomic_json(instances_path, instances)
        return receipt


def admit_fixture(path, seat=None):
    path = Path(path).absolute()
    instances = json.loads(path.read_bytes())
    if seat is None:
        if len(instances) != 1:
            raise ValueError("a multi-instance fixture requires an explicit seat")
        seat = next(iter(instances))
    entry = instances[seat]
    if not sys.platform.startswith("linux") or entry.get("hardware") or not entry.get("display"):
        return None
    if path.name != "instances.json" or path.parent.name != "state":
        raise ValueError("private display admission requires the lifecycle state/instances.json")
    token = json.loads(path.with_name("lifecycle.json").read_bytes())["token"]
    return admit(path.parent.parent, seat, token)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--token", required=True)
    args = parser.parse_args()
    print(json.dumps(admit(args.run, args.instance, args.token), indent=2))
