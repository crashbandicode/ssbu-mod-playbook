"""Copy the shared room Eggs effect and its pinned Record inputs."""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMON = HERE.with_name("tr-smoke")
READS = ["ssbu.ui:screen", "ssbu.ui:ldn.role", "ssbu.ui:ldn.net.nodes",
         "tr.menu:open", "tr.menu:scene", "tr.practice:game", "tr.practice:score",
         "tr.practice:phase", "tr.practice:step"]


def stage(out, plan):
    for name in ("room_eggs.py", "eggs_menu.py"):
        (out / name).write_bytes((HERE / name).read_bytes())
    for name in ("smoke_common.py", "editor_hooks.py", "smoke_trace.py", "menu_steps.py",
                 "course_io.py", "item_ram.py"):
        (out / name).write_bytes((COMMON / name).read_bytes())
    donor = json.loads((HERE / "rows.json").read_bytes())
    for name in ("record-start", "record-stop"):
        config = donor["segments"][name]
        target = out / config["file"]
        target.parent.mkdir(exist_ok=True)
        target.write_bytes((COMMON / config["file"]).read_bytes())
        plan["segments"][name] = config
    binding = out / plan["target"]["settings"]
    actual = json.loads(binding.read_bytes())
    menu = actual.setdefault("menu", {})
    expected = json.loads((COMMON / "record-binding.json").read_bytes())["menu"]["input_record"]
    if "input_record" in menu and menu["input_record"] != expected:
        raise ValueError("Room Eggs requires the historical ZR + Down Record chord")
    menu["input_record"] = expected
    binding.write_text(json.dumps(actual, indent=2) + "\n", encoding="utf-8")
