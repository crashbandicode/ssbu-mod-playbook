"""Copy the common packet into a fresh run packet and bind its admitted instance and target."""
import argparse
import json
from pathlib import Path
import re
import shutil


def materialize(out, instance, tree, commit, nro_sha256, *, hardware=False, eden_diagnostics=False, pins=None):
    if not re.fullmatch("[a-zA-Z0-9_-]+", instance):
        raise ValueError("Invalid runner instance")
    if not re.fullmatch("[0-9a-f]{40}",commit) or not re.fullmatch("[0-9a-f]{64}",nro_sha256):
        raise ValueError("Expected full source commit and released NRO SHA-256")
    if hardware and (instance != "sw" or eden_diagnostics):
        raise ValueError("Hardware requires the sw instance and shared assertions")
    src = Path(__file__).resolve().parent
    plan = json.loads((src/"rows.json").read_bytes())
    plan["target"]["plugin"] = {"tree":str(tree.resolve()),"commit":commit,"nro_sha256":nro_sha256}
    for row in plan["rows"]:
        row["on"] = instance
    if hardware:
        plan["session_recording"] = {"on":"sw","marks":["row-start","row-end"],"per_row_files":False}
    if eden_diagnostics:
        plan["eden_diagnostics"] = True
    lineup = json.loads((pins or src/"card-pins.json").read_bytes())["plugins"]
    if (len(lineup) != 21 or lineup.get("libtraining_rooms.nro") != nro_sha256 or
            not all(re.fullmatch("[0-9a-f]{64}", sha) for sha in lineup.values())):
        raise ValueError("Staged lineup does not match the requested 21-plugin parity target")
    shutil.copytree(src,out,ignore=shutil.ignore_patterns("__pycache__","materialize.py","rows.json"))
    (out/"card-pins.json").write_text(json.dumps({"plugins":lineup},indent=2)+"\n",encoding="utf-8")
    (out/"rows.json").write_text(json.dumps(plan,indent=2)+"\n",encoding="utf-8")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path)
    cli.add_argument("--instance",required=True)
    cli.add_argument("--tree",type=Path,required=True)
    cli.add_argument("--commit",required=True)
    cli.add_argument("--nro-sha256",required=True)
    cli.add_argument("--pins",type=Path,help="Staged card-pins.json for the common 21-plugin lineup")
    cli.add_argument("--hardware",action="store_true")
    cli.add_argument("--eden-diagnostics",action="store_true")
    materialize(**vars(cli.parse_args()))
