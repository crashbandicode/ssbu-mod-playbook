"""Read the new bridge provider at two native scenes before a physical packet."""
import hashlib
import json
from pathlib import Path

from console_observe import Observations
import physical_bridge
import native_picker
import routes
import runner

REQUIRED_PROVIDERS = ("ssbu.ui", "tr.menu", "tr.practice")
JOIN_FIELDS = ("focus.label", "ldn.host.name", "ldn.self.name", "ldn.prompt.name",
               "ldn.prompt.focus", "ldn.prompt.ready")


class ProviderSmokeFailed(RuntimeError):
    """A known stock scene positively demonstrated a missing bridge export."""


def providers(observer):
    entries = {}

    def read(line):
        if line.startswith("[Bridge] provider "):
            entry = physical_bridge.fields(line)
            name = entry.get("name")
            if not name or name in entries:
                raise RuntimeError("ambiguous provider list")
            entries[name] = entry
        elif line.startswith("[Bridge] req providers "):
            fence = physical_bridge.fields(line)
            if fence.get("boot") != observer.boot or fence.get("result") != "ok":
                raise RuntimeError("provider list did not qualify the admitted boot")
            if fence.get("count") != str(len(entries)):
                raise RuntimeError("provider list count does not match the exported entries")
            return entries
        return None

    return observer.request("providers", read)


def missing_exports(ui, listing):
    return ([f"provider {name}" for name in REQUIRED_PROVIDERS
             if listing.get(name, {}).get("version") != "1"]
            + [f"ssbu.ui.{field}" for field in JOIN_FIELDS if field not in ui])


def snapshot(observer, scene):
    ui = observer.state("ssbu.ui")
    sample = native_picker.Sample(ui, 0)
    values = ui["values"]
    qualified = (routes._main_top(sample) and values.get("dashboard") == "closed"
                 if scene == "main" else routes._fields_match(sample, routes.TRAINING_SCREEN))
    if not qualified:
        raise RuntimeError(f"provider smoke lost native {scene}: {values.get('screen')}/{values.get('dialog')}")
    listing = providers(observer)
    return {"ui": ui, "providers": listing, "missing": missing_exports(values, listing)}


def probe(ctx, observer, path, sha):
    evidence = {"bridge_sha256": sha, "boot": observer.boot}
    try:
        evidence["opening"] = routes.to_main(ctx)
        evidence["main"] = snapshot(observer, "main")
        evidence["route"] = routes.reach_training(ctx, p1="Pikachu", cpu="Link", stage="Battlefield", cap=245)
        evidence["training"] = snapshot(observer, "training")
        evidence["fighters"] = observer.positions()
        pair = evidence["fighters"]["bodies"]
        if (pair[0]["frame"] != pair[1]["frame"] or
                tuple(int(pair[i]["kind"]) for i in (0, 1)) !=
                tuple(routes.fighter_entry(fighter)["kind"] for fighter in ("Pikachu", "Link"))):
            raise RuntimeError("provider smoke did not positively observe the same-frame Training actors")
        evidence["return"] = routes.back_to_main(ctx)
        evidence["main_return"] = snapshot(observer, "main")
        missing = sorted({f"{scene}: {field}" for scene in ("main", "training", "main_return")
                          for field in evidence[scene]["missing"]})
        evidence["missing"] = missing
        if missing:
            checkout = evidence["main_return"]
            if checkout["ui"]["values"].get("screen.tab") == "games_and_more":
                evidence["checkout_focus"] = routes.main_menu_step(ctx, "left", "games_and_more", "smash")
                checkout = evidence["checkout_main"] = snapshot(observer, "main")
            if checkout["ui"]["values"].get("screen.tab") != "smash":
                raise RuntimeError("failed provider smoke did not reach the known Smash checkout tab")
    except Exception as error:
        physical_bridge.atomic_json(path, {**evidence, "state": "HELD", "reason": str(error)})
        raise
    evidence["state"] = "FAILED" if missing else "PASS"
    physical_bridge.atomic_json(path, evidence)
    if missing:
        raise ProviderSmokeFailed("; ".join(missing))
    return evidence


def run(rig, manifest, path, sha):
    instances = (rig.run / "instances.json").read_bytes()
    journal = json.loads((rig.run / "journal.json").read_bytes())
    observer = Observations(rig.run, journal["physical_identity"]["boot"])
    tool = runner.Runner(Path(manifest), json.loads(instances), path.parent / "bridge-smoke-input",
                         15, client_factory=rig.runner_client, on_failure="stop",
                         instances_sha256=hashlib.sha256(instances).hexdigest(), boot_directory=rig.run)
    try:
        return probe(runner.StepContext(tool, "sw"), observer, path, sha)
    finally:
        for client in tool.clients.values():
            client.close()
