"""Qualify the pad-recorded six-macro library before selecting a native row."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

DIRECTORY = Path(__file__).resolve().parent / "fixtures/hot-five"
MANIFEST_SHA = "11b05776a5f65401d2c86f7cc54c98ef3c4b82cd99a7da137953d134af0ee795"
LENGTHS = (41, 44, 42, 44, 47, 43)
IDS = tuple(f"macro-{n}" for n in range(1, 7))


def original_pins(directory):
    raw = (directory / "originals.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST_SHA:
        raise ValueError("The original six-recording manifest differs from its reviewed digest")
    return json.loads(raw)


PINS = original_pins(DIRECTORY)


def verify_inventory(inventory):
    macros = {p for p in inventory if p.startswith("macros/") and p.endswith(".json")}
    if macros != {f"macros/{identifier}.json" for identifier in IDS}:
        raise ValueError("The closed-title baseline must contain the six original macro IDs")
    for rel, pin in PINS.items():
        if inventory.get(rel) != pin["sha256"]:
            raise ValueError(f"Closed-title baseline differs at {rel}")


def read_originals(read):
    docs = {}
    for rel, pin in PINS.items():
        raw = read(rel)
        if raw is None or len(raw) != pin["bytes"] or hashlib.sha256(raw).hexdigest() != pin["sha256"]:
            raise ValueError(f"Native bytes differ at {rel}")
        docs[rel] = json.loads(raw)
    index = docs["recording-index.json"]
    if (index["active"] != {"player": "macro-6", "cpu": None}
            or index["hot"]["macro"] != list(reversed(IDS[1:]))
            or set(index["last_used"]["macro"]) != set(IDS)):
        raise ValueError("Native recording index differs in active, hot or used IDs")
    macros = {}
    for n, (identifier, frames) in enumerate(zip(IDS, LENGTHS), 1):
        macro = docs[f"macros/{identifier}.json"]
        start = docs[f"saves/{identifier}-start.json"]
        if (macro["name"] != f"Macro {n}" or macro["start_save"] != f"{identifier}-start"
                or macro["game_version"] != "13.0.5" or macro["start"]["fighter_kind"] != 0
                or len(macro["frames"]) != frames or start["name"] != f"Macro {n} · start"):
            raise ValueError(f"Native identity, linked start or frame length differs for {identifier}")
        macros[identifier] = macro
    return {"index": index, "macros": macros}


def bind(run, instance):
    """Declare the originals only in this private, prepared Eden run."""
    run = run.resolve()
    path = run / "config.json"
    config = json.loads(path.read_bytes())
    plan_path = run / "rows/rows.json"
    plan = plan_path.read_bytes()
    seats = [seat for seat in config["instances"] if seat["key"] == instance]
    if (config["label"] != run.name or Path(config["state_dir"]).resolve() != run / "state"
            or (run / "state/lifecycle.json").exists() or len(seats) != 1
            or Path(config["rows"]["path"]).resolve() != plan_path
            or config["rows"]["sha256"] != hashlib.sha256(plan).hexdigest()):
        raise ValueError("Expected a matching private run and bound row plan before Up")
    row = next((r for r in json.loads(plan)["rows"] if r["id"] == "recording-hot-five"), None)
    if not row or row["on"] != instance or not set(PINS) <= {
            f["path"] for f in row["footprint"] if f.get("restore") == "baseline"}:
        raise ValueError("Expected the hot-five row and all thirteen baseline paths")
    source_dir = run / "rows/fixtures/hot-five"
    original_pins(source_dir)
    read_originals(lambda rel: (source_dir / rel).read_bytes())
    files = seats[0].setdefault("files", [])
    for relative, pin in PINS.items():
        destination = "user/sdmc/ultimate/TrainingRooms/" + relative
        entry = {"to": destination, "path": str(source_dir / relative), "sha256": pin["sha256"]}
        existing = [f for f in files
                    if os.path.normcase(os.path.normpath(f["to"].replace(chr(92), "/")))
                    == os.path.normcase(os.path.normpath(destination))]
        if existing and existing != [entry]:
            raise ValueError(f"Conflicting private session file pin at {destination}")
        if not existing:
            files.append(entry)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=run, delete=False) as temp:
        json.dump(config, temp, indent=2)
        temp.write("\n")
    Path(temp.name).replace(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--instance")
    mode.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    if args.baseline:
        verify_inventory(json.loads((args.run / "parity-session.json").read_bytes())["file_inventory"])
    else:
        bind(args.run, args.instance)
    print(json.dumps(PINS, indent=2))
