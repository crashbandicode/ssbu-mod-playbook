"""Read released Deluxe pages from approved native picture references."""
from pathlib import Path
from typing import NamedTuple

import routes
from runner import digest, reference_approved


TRAINING = {"screen": "training", "pause.open": "no", "input.owner": "native"}
REQUIRED = {
    "hidden", "settings-you-stealth", "settings-you-streamer", "plugins",
    "stages-counterpick", "cpu-pilot", "performance", "window-options",
}


class View(NamedTuple):
    page: str
    focus: str | None
    shot: Path
    still: dict


def observer(ctx, boot=None):
    backend = "switch" if routes.on_switch(ctx) else "eden"
    prefix = f"deluxe-b3-{backend}-"
    tool = ctx.runner
    views = {name.removeprefix(prefix): gate for name, gate in tool.plan.get("gates", {}).items()
             if name.startswith(prefix)}
    if not REQUIRED <= views.keys() or any(
        gate.get("kind") != "image" or gate.get("recover") or gate.get("acquire")
        or "tolerance" not in gate or not reference_approved(tool.base, gate)
        for gate in views.values()
    ):
        raise RuntimeError(f"{backend} requires approved Deluxe picture references for the complete native profile")

    def read():
        nonlocal boot
        io = routes.BridgePickerIO(ctx)
        try:
            native = io.read("ssbu.ui", 6)
        finally:
            io.cursor.close()
        if boot is None:
            boot = native.block["boot"]
        if native.block["boot"] != boot or any(native.values.get(k) != v for k, v in TRAINING.items()):
            raise RuntimeError("Deluxe observation lost the owned Training boot")
        shot = ctx.shot("deluxe-native-view")
        still = tool._still_record(shot)
        if (not still or still.get("status") not in ("fresh", "same")
                or still.get("boot") != boot or still.get("on") != ctx.on
                or type(still.get("frame")) is not int or still["frame"] < native.block["frame"]
                or still.get("sha256") != digest(shot)):
            raise RuntimeError("Deluxe observation has no fresh owned native picture")
        matches = set()
        for label, gate in views.items():
            if not reference_approved(tool.base, gate):
                raise RuntimeError("Approved Deluxe picture reference changed")
            delta, _detail = tool.compare_region(shot, Path(tool.base) / gate["reference"], gate["roi"],
                                                 gate.get("reference_is_roi"), tool.image_scale(gate),
                                                 gate.get("frame"), gate["tolerance"])
            if delta <= gate["tolerance"]:
                matches.add("hidden" if label.startswith("hidden-") else label)
        if len(matches) != 1:
            raise RuntimeError(f"Native Deluxe view or focus is ambiguous: {sorted(matches)}")
        label = next(iter(matches))
        if label.startswith("settings-you-"):
            return View("settings", label.removeprefix("settings-you-"), Path(shot), still)
        return View(label, None, Path(shot), still)

    return read
