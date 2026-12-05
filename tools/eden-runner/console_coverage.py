"""Compare a physical procedure register, shared packets and exact Eden execution receipts."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner
from physical_bridge import atomic_json


def load(path):
    return json.loads(Path(path).read_bytes())


def packet(name, manifest):
    gate = runner.up_check(manifest)
    if gate["errors"]:
        raise ValueError(f"{name}: {gate['errors']}")
    plan = runner.expand_library(load(manifest))
    rows = {r["id"]: r for r in plan["rows"]}
    if not re.fullmatch(r"hw-[a-z0-9-]+", name):
        raise ValueError("invalid packet family")
    catalog = load(HERE / "library/packets" / name / "catalog.json")
    claims = catalog["procedures"] if isinstance(catalog, dict) else catalog
    return rows, claims


def native_results(manifest, out):
    plan = load(manifest)
    ids = {r["id"] for r in runner.expand_library(plan)["rows"]}
    sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
    inputs = runner.packet_gate.inputs_identity(manifest.parent, plan)
    effects = {}
    for key in sorted(ids):
        path = out / (key + ".json")
        if not path.is_file():
            continue
        receipt = load(path)
        if (receipt.get("id") != key or receipt.get("manifest_sha256") != sha or not receipt.get("plan_identity")
                or receipt.get("inputs_identity") != inputs or not receipt.get("instances_sha256")
                or not receipt.get("started") or not receipt.get("ended") or receipt.get("not_executed")):
            continue
        effects[key] = {"grade": receipt.get("status"), "receipt": str(path), "manifest_sha256": sha,
                        "plugin_sha256": plan["target"]["plugin"]["nro_sha256"],
                        "inputs_identity": receipt["inputs_identity"]}
    return effects


def report(history, register, packets, proofs):
    prior = {r["row"]: r for r in history["rows"] if re.search(r"\b0\.5\.1\b", r["build"]) and r["grade"] == "PASS"}
    groups = defaultdict(list)
    for family, manifest in packets:
        rows, claims = packet(family, manifest)
        for claim in claims:
            key = claim.get("procedure") or claim["id"]
            ids = claim.get("rows", [claim["row"]] if claim.get("row") else [])
            if isinstance(ids, str):
                raise ValueError("expected a list of procedure rows")
            groups[key].append({"family":family, "rows":[i for i in ids if i in rows],
                                "missing_rows":[i for i in ids if i not in rows],
                                "covered":claim.get("coverage", claim.get("effect")),
                                "remaining":claim.get("uncovered") or claim.get("remaining")})
    qualified = defaultdict(list)
    for family, manifest, out in proofs:
        for row, effect in native_results(manifest, out).items():
            qualified[family, row].append(effect)
    def coverage(key):
        mappings = groups[key]
        linked = {(m["family"], row) for m in mappings for row in m["rows"]}
        passed = sorted((family, row) for family, row in linked if any(
            r["grade"] == "PASS" for r in qualified[family, row]))
        return {"id":key, "mapped":bool(linked), "linked_rows":len(linked),
                "eden_pass_rows":len(passed), "all_linked_rows_passed":bool(linked) and len(passed) == len(linked),
                "mappings":mappings, "eden_receipts":[dict(family=f, row=r, **v)
                    for f, r in sorted(linked) for v in qualified[f, r]]}
    november = {}
    for line in register.splitlines():
        match = re.match(r"^\| (EF-[A-Z]+-\d+) \| (.*?) \| (PASS|PARTIAL|PENDING-SETUP|PRODUCT FAIL|EXCLUDED|NOT PORTED) \|", line)
        if match:
            november[match[1]] = match[3]
    priority = [dict(coverage(k), historical_receipt=v["receipt"]) for k,v in sorted(prior.items())]
    rest = [dict(coverage(k), historical_grade=v) for k,v in sorted(november.items())]
    return {"priority": priority, "november":rest, "counts":{
        label: {"procedures":len(items), "mapped":sum(i["mapped"] for i in items),
                "all_linked_rows_passed":sum(i["all_linked_rows_passed"] for i in items)}
        for label,items in (("priority", priority), ("november", rest))}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--register", required=True, type=Path)
    parser.add_argument("--packet", action="append", nargs=2, metavar=("FAMILY","ROWS_JSON"), required=True)
    parser.add_argument("--proof", action="append", nargs=3, metavar=("FAMILY","RUN_MANIFEST","OUT"), default=[])
    parser.add_argument("--out", required=True, type=Path)
    opts = parser.parse_args()
    result = report(load(opts.inventory), opts.register.read_text(), [(k,Path(p)) for k,p in opts.packet],
                    [(k,Path(p),Path(o)) for k,p,o in opts.proof])
    atomic_json(opts.out, result)
    print(json.dumps(result["counts"]))


if __name__ == "__main__":
    main()
