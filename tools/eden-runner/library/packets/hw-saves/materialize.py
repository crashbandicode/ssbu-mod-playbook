"""Materialize the two hardware-proven Save rows with the shared native admission."""
import argparse
import importlib.util
import json
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
CPU = HERE.with_name("hw-cpu-vis")


def materialize(out, instance, tree, bridge_tree, pins, hardware=False):
    spec = importlib.util.spec_from_file_location("cpu_vis_materialize",CPU/"materialize.py")
    common = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(common)
    plan = common.materialize(out,instance,tree,bridge_tree,pins,hardware)
    plan.update(about="Cloud Limit on Load and named Setup restore", segments={})
    rows = [row for row in plan["rows"] if row["id"] in ("boot","training")]
    state = rows[-1]["end"]
    for tag, hook in (("v051-EF-SAV-03","cloud"),("v051-EF-SAV-04","named_setup")):
        row = {"id":tag,"on":instance,"role":"test","start":state,"end":state,"on_failure":"stop",
               "outcome":"visual","budget_min":12,
               "reads":["ssbu.ui:screen","tr.menu:keyboard","tr.menu:open","tr.menu:row_id"],
               "footprint":[{"path":path,"restore":"baseline"} for path in ("settings.json","recording-index.json")],
               "steps":[{"run":hook+".py:run","check":True}]}
        if hook == "named_setup":
            row["reads"].extend((
                "ssbu.ui:pause.open", "ssbu.ui:input.owner",
                "tr.practice:game", "tr.practice:phase",
                "tr.menu:scene", "tr.menu:page", "tr.menu:depth", "tr.menu:editor", "tr.menu:row",
                "tr.menu:ack", "tr.menu:ack.result", "tr.menu:notice.header", "tr.menu:notice.body",
            ))
        rows.append(row)
    plan["rows"] = rows
    for name in ("cloud.py","named_setup.py","save_support.py","catalog.json","setup-glyphs.json"):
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
    cli.add_argument("--hardware",action="store_true")
    materialize(**vars(cli.parse_args()))
