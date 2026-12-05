"""Measure the active gameplay bindings from fighter callbacks after entering Training."""
import time

from physical_bridge import atomic_json

BUTTONS = ("x", "y", "r", "a", "zr", "l", "zl", "b")
STATUS = {"jump": 11, "attack": 39, "shield": 27, "grab": 55, "special": 476}


def qualified_button(receipt, boot, action):
    """Require the measurement for this physical boot and its observed action."""
    if not boot or receipt.get("boot") != boot:
        raise RuntimeError("control mapping is from a different physical boot")
    button = receipt.get("bindings", {}).get(action)
    if button not in BUTTONS or receipt.get("buttons", {}).get(button, {}).get("action") != action:
        raise RuntimeError(f"no measured physical binding for {action}")
    return button


def classify(samples):
    statuses = sorted({int(body["status"]) for body in samples})
    travel = max(float(body["y"]) for body in samples) - min(float(body["y"]) for body in samples)
    found = [action for action, status in STATUS.items()
             if status in statuses and (action != "jump" or travel > 0)]
    if len(found) > 1:
        raise RuntimeError(f"ambiguous isolated input: {statuses}")
    return {"action": found[0] if found else "unresolved", "status": statuses, "vertical_travel": travel}


def measure(observer, tap, path, *, required=("jump", "attack", "shield", "grab"), clock=time.monotonic, joined_guest=None):
    def ready():
        block = observer.state("ssbu.ui")
        ui = block["values"]
        if ui.get("screen") == "training":
            entries = (0, 1)
        elif (ui.get("screen") == "ldn.waiting" and ui.get("ldn.role") == "host"
              and ui.get("ldn.net.nodes") == "1/8" and ui.get("observation.active") == "yes"
              and ui.get("ldn.request_pending") == "no"):
            entries = (0, 4)
        elif ui.get("screen") == "ldn.waiting" and joined_guest is not None:
            joined_guest(block)
            entries = (0, 4)
        else:
            raise RuntimeError("measure controls in Training or an admitted solo local room")
        if (ui.get("pause.open") not in (None, "0", "no")
                or observer.state("tr.menu")["values"].get("open") != "0"
                or observer.state("tr.practice")["values"].get("phase") != "idle"):
            raise RuntimeError("measure controls with the drill idle and both menus closed")
        return entries
    entries = ready()
    trials, bindings = {}, {}
    identity = None
    for button in BUTTONS:
        if joined_guest is not None and ready() != entries:
            raise RuntimeError("paired Waiting owner changed before isolated input")
        deadline = clock() + 8
        while True:
            pose = observer.positions(entries)["bodies"][0]
            if identity is None:
                identity = pose["kind"]
            if pose["kind"] != identity:
                raise RuntimeError("fighter changed during control measurement")
            if int(pose["status"]) == 0:
                break
            if clock() >= deadline:
                raise RuntimeError("fighter did not settle before isolated " + button)
        deadline = clock() + 1.45
        samples = [pose, observer.positions(entries, after_arm=lambda: tap(button, 155))["bodies"][0]]
        while clock() < deadline:
            samples.append(observer.positions(entries)["bodies"][0])
        if any(body["kind"] != identity for body in samples):
            raise RuntimeError("fighter changed during control measurement")
        trial = classify(samples)
        trial["samples"] = samples
        trials[button] = trial
        if trial["action"] != "unresolved":
            bindings.setdefault(trial["action"], button)
        if len(bindings) == len(STATUS):
            break
    if ready() != entries:
        raise RuntimeError("native scene changed during control measurement")
    receipt = {"boot": observer.boot, "fighter": identity, "entries": entries, "bindings": bindings, "buttons": trials}
    atomic_json(path, receipt)
    if missing := set(required) - bindings.keys():
        raise RuntimeError("control mapping lacks a witnessed " + ", ".join(sorted(missing)))
    return receipt
