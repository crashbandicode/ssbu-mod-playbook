"""Bind one Local Wireless packet to exact admitted sources."""
import argparse
import hashlib
import json
from pathlib import Path
import re


MODES = ("peer-host", "rooms-list", "native-join", "already-joined")
SHA = re.compile("[0-9a-f]{64}")


def pair_inputs(pair):
    settings = json.loads(pair.read_bytes())
    if (not isinstance(settings, dict) or set(settings) != {"host", "guest"}
            or any(not isinstance(seat, dict) or set(seat) != {"instance", "fighter", "screens"}
                   for seat in settings.values())
            or settings["host"]["instance"] != "peer" or settings["guest"]["instance"] != "sw"
            or any(type(seat["fighter"]) is not int or seat["fighter"] < 0 for seat in settings.values())
            or settings["host"]["fighter"] == settings["guest"]["fighter"]):
        raise ValueError("Private profile needs distinct native fighters from peer host and sw guest")
    sources = {}
    for role, seat in settings.items():
        path = (pair.resolve().parent / seat["screens"]).resolve(strict=True)
        profile = json.loads(path.read_bytes())
        for alternatives in profile["states"].values():
            for reference in alternatives:
                pixels = (path.parent / reference["reference"]).resolve(strict=True).read_bytes()
                digest = hashlib.sha256(pixels).hexdigest()
                if digest != reference["sha256"]:
                    raise ValueError(f"{role}: private reference differs from its pinned SHA-256")
                reference["reference"] = digest + ".png"
                sources["private/" + reference["reference"]] = pixels
        seat["screens"] = "private/" + role + ".json"
        sources[seat["screens"]] = (json.dumps(profile, indent=2) + "\n").encode()
    sources["pair.json"] = (json.dumps(settings, indent=2) + "\n").encode()
    return sources


def materialize(out, mode, tree, bridge_tree, pins, pair=None, unpublished_create=None,
                hardware=False, bridge_pin=None):
    if mode not in MODES:
        raise ValueError(f"Unknown Local Wireless packet mode: {mode}")
    if not tree.is_dir() or not bridge_tree.is_dir():
        raise ValueError("Expected both pinned source trees")
    src = Path(__file__).resolve().parent
    plan = json.loads((src / (mode + ".rows.json")).read_bytes())
    lineup = json.loads(pins.read_bytes())
    target = plan["target"]
    if bridge_pin is not None:
        proof = json.loads(bridge_pin.read_bytes())
        if (not isinstance(proof, dict) or set(proof) != {"commit", "nro_sha256"}
                or not isinstance(proof["commit"], str) or not re.fullmatch("[0-9a-f]{40}", proof["commit"])
                or not isinstance(proof["nro_sha256"], str) or not SHA.fullmatch(proof["nro_sha256"])):
            raise ValueError("Explicit bridge pin requires a source commit and release NRO SHA-256")
        if mode == "native-join" and (
                proof["commit"] == target["bridge"]["commit"] or proof["nro_sha256"] == target["bridge_sha256"]):
            raise ValueError("Narrow native Join requires an explicit non-legacy bridge pin")
        target["bridge"]["commit"] = proof["commit"]
        target["bridge_sha256"] = proof["nro_sha256"]
    elif mode == "native-join":
        raise ValueError("Narrow native Join requires an explicit bridge pin")
    plugins = lineup["plugins"]
    if (len(plugins) != 21 or plugins.get("libtraining_rooms.nro") != target["plugin"]["nro_sha256"]
            or plugins.get("libssbu_hw_bridge.nro") != target["bridge_sha256"]
            or not all(isinstance(sha, str) and SHA.fullmatch(sha) for sha in plugins.values())):
        raise ValueError("Full 21-entry card lineup does not match the exact TrainingRooms and bridge pins")
    target["plugin"]["tree"] = str(tree.resolve())
    target["bridge"]["tree"] = str(bridge_tree.resolve())
    if bool(pair) != (mode == "already-joined"):
        raise ValueError("Provide a private pair profile only for the already-joined packet")
    if unpublished_create is not None:
        if mode != "peer-host" or unpublished_create not in ("allow", "refuse"):
            raise ValueError("Unpublished Create policy applies only to peer hosting")
        plan["rows"][0]["steps"][0]["args"] = {"unpublished_create": unpublished_create}
    sources = pair_inputs(pair) if pair else {}
    if bridge_pin is not None:
        sources["bridge-release-pin.json"] = (json.dumps(proof, indent=2) + "\n").encode()
    if hardware:
        plan["session_recording"] = {
            "on": "sw", "marks": ["row-start", "shot", "row-end"], "per_row_files": True,
        }
    out.mkdir(parents=True, exist_ok=False)
    for name in ("paired.py", "bindings.json", "catalog.json"):
        (out / name).write_bytes((src / name).read_bytes())
    if pair:
        (out / "private").mkdir()
    for name, data in sources.items():
        (out / name).write_bytes(data)
    (out / "card-pins.json").write_text(json.dumps(lineup, indent=2) + "\n")
    (out / "rows.json").write_text(json.dumps(plan, indent=2) + "\n")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--mode", required=True, choices=MODES)
    cli.add_argument("--tree", type=Path, required=True)
    cli.add_argument("--bridge-tree", type=Path, required=True)
    cli.add_argument("--pins", type=Path, required=True)
    cli.add_argument("--pair", type=Path)
    cli.add_argument("--hardware", action="store_true")
    cli.add_argument("--bridge-pin", type=Path)
    cli.add_argument("--unpublished-create", choices=("allow", "refuse"))
    materialize(**vars(cli.parse_args()))
