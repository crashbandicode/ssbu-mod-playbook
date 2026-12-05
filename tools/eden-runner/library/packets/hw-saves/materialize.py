"""Materialize Save and speed controls with shared native admission."""
import argparse
import importlib.util
import json
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
CPU = HERE.with_name("hw-cpu-vis")


def materialize(out, instance, tree, bridge_tree, pins, hardware=False, *, commit=None, nro_sha256=None):
    spec = importlib.util.spec_from_file_location("cpu_vis_materialize",CPU/"materialize.py")
    common = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(common)
    if (commit is None) != (nro_sha256 is None):
        raise ValueError("Supply both release pins")
    release = {} if commit is None else {"commit":commit, "nro_sha256":nro_sha256}
    plan = common.materialize(out,instance,tree,bridge_tree,pins,hardware,**release)
    plan.update(about="Named Setup, numbered Saves, damage, auto-load and speed controls", segments={})
    rows = [row for row in plan["rows"] if row["id"] in ("boot","training")]
    state = rows[-1]["end"]
    procedures = (("v051-EF-SAV-03","cloud","run"), ("v051-EF-SAV-04","named_setup","run"),
                  ("EF-SAV-01","save_controls","mirroring"), ("EF-SAV-02","save_controls","damage"),
                  ("EF-SAV-05","save_controls","auto_load"), ("EF-SAV-06","save_controls","game_speed"))
    for tag, hook, function in procedures:
        row = {"id":tag,"on":instance,"role":"test","start":state,"end":state,"on_failure":"stop",
               "budget_min":12,
               "reads":["ssbu.ui:screen","tr.menu:keyboard","tr.menu:open","tr.menu:row_id"],
               "footprint":[{"path":path,"restore":"baseline"} for path in ("settings.json","recording-index.json","save_states.json")],
               "steps":[{"run":hook+".py:"+function,"check":True}]}
        if function == "game_speed" or hook == "cloud":
            row["outcome"] = "visual"
        else:
            # These four hooks check the saved files, both fighters and their restore controls.
            row["steps"][0]["effect"] = True
        if hook == "named_setup":
            row["reads"].extend((
                "ssbu.ui:pause.open", "ssbu.ui:input.owner",
                "tr.practice:game", "tr.practice:phase",
                "tr.menu:scene", "tr.menu:page", "tr.menu:depth", "tr.menu:editor", "tr.menu:row",
                "tr.menu:ack", "tr.menu:ack.result", "tr.menu:notice.header", "tr.menu:notice.body",
            ))
        rows.append(row)
    plan["rows"] = rows
    for name in ("cloud.py","named_setup.py","save_controls.py","save_support.py","catalog.json","setup-glyphs.json"):
        shutil.copyfile(HERE/name,out/name)
    shutil.copyfile(HERE.with_name("tr-smoke")/"c_predicates.py",out/"c_predicates.py")
    (out/"rows.json").write_text(json.dumps(plan,indent=2)+"\n")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out",type=Path)
    cli.add_argument("--instance",required=True)
    cli.add_argument("--tree",type=Path,required=True)
    cli.add_argument("--bridge-tree",type=Path,required=True)
    cli.add_argument("--pins",type=Path,required=True)
    cli.add_argument("--commit")
    cli.add_argument("--nro-sha256")
    cli.add_argument("--hardware",action="store_true")
    materialize(**vars(cli.parse_args()))
