"""Bind the two released recording examples to a prepared private Eden session."""
import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


MARIO = "combos/combo-1.json"
KIRBY = "combos/kirby-tilt-up-2.json"
ORIGINALS = {
    MARIO: "d2b70ac7687d2ba6d9d33302cefbb984a43bc23e89e78fe83d56e1a55daf6f0b",
    KIRBY: "e01404ee61bdb215e82bc5d823168622d0bf3c9b152d604e7086095fac032a39",
}
ROW_INPUTS = {
    "recording-shared-combo": (KIRBY,),
    "recording-shared-combo-save": (KIRBY,),
    "recording-other-fighter": (MARIO,),
    "recording-combo-connections": (KIRBY,),
    "recording-drill-footer": (MARIO, KIRBY),
}


def verify_inventory(inventory, paths=ORIGINALS):
    for relative in paths:
        digest = ORIGINALS[relative]
        if inventory.get(relative) != digest:
            raise ValueError(f"Session baseline lacks the original {relative} ({digest})")
    return {relative: ORIGINALS[relative] for relative in paths}


def bind(run, instance):
    run = Path(run).resolve()
    config_file = run / "config.json"
    config = json.loads(config_file.read_bytes())
    seats = [item for item in config["instances"] if item["key"] == instance]
    if (len(seats) != 1 or config["label"] != run.name
            or Path(config["state_dir"]).resolve() != run / "state"
            or (run / "state/lifecycle.json").exists()):
        raise ValueError("Expected a prepared private run for this instance before lifecycle Up")
    plan_file = run / "rows/rows.json"
    plan_bytes = plan_file.read_bytes()
    if (Path(config["rows"]["path"]).resolve() != plan_file or
            hashlib.sha256(plan_bytes).hexdigest() != config["rows"]["sha256"]):
        raise ValueError("The prepared run has a different row plan")
    rows = {row["id"]: row for row in json.loads(plan_bytes)["rows"]}
    selected = set(rows) & ROW_INPUTS.keys()
    if not selected:
        raise ValueError("The plan contains no declared combo fixture consumers")
    required = set()
    for row_id in sorted(selected):
        paths = ROW_INPUTS[row_id]
        required.update(paths)
        row = rows[row_id]
        if row["on"] != instance:
            raise ValueError(f"Expected {row_id} on {instance}")
        footprint = {item["path"]: item.get("restore") for item in row["footprint"]}
        if any(footprint.get(path) != "baseline" for path in paths):
            raise ValueError(f"{row_id} must declare baseline restoration for its combo inputs")

    files = seats[0].setdefault("files", [])
    report = []
    for relative, digest in ORIGINALS.items():
        if relative not in required:
            continue
        source = plan_file.parent / "fixtures" / relative
        raw = source.read_bytes()
        if hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError(f"Bundled native combo differs from its original: {relative}")
        combo = json.loads(raw)
        destination = "user/sdmc/ultimate/TrainingRooms/" + relative
        pin = {"to":destination, "path":str(source), "sha256":digest}
        existing = [x for x in files
                    if os.path.normcase(os.path.normpath(x["to"].replace(chr(92), "/")))
                    == os.path.normcase(os.path.normpath(destination))]
        if existing and existing != [pin]:
            raise ValueError(f"Run already supplies a different pin for {destination}")
        if not existing:
            files.append(pin)
        report.append({**pin, "bytes":len(raw), "name":combo["name"], "fighter":combo["recorded_on"],
                       "directions":[event["dir"] for link in combo["links"] for event in link["events"]]})
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=run, delete=False) as tmp:
        json.dump(config, tmp, indent=2)
        tmp.write("\n")
    Path(tmp.name).replace(config_file)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path, help="fresh prepared Eden run, or fixture-session dir with --baseline")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--instance", help="Eden instance in the prepared run")
    mode.add_argument("--baseline", action="store_true", help="only verify the canonical closed-title file inventory")
    parser.add_argument("--plan", type=Path, help="materialized row plan for checking a fixture subset at baseline")
    args = parser.parse_args()
    if args.baseline:
        snapshot = json.loads((args.run / "parity-session.json").read_bytes())
        required = ORIGINALS
        if args.plan:
            rows = json.loads(args.plan.read_bytes())["rows"]
            required = {path for row in rows for path in ROW_INPUTS.get(row["id"], ())}
            if not required:
                raise ValueError("The materialized plan contains no declared combo fixture consumers")
        result = verify_inventory(snapshot["file_inventory"], required)
    else:
        result = bind(args.run, args.instance)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
