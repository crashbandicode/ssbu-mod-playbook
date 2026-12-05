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
    rows = {r["id"]: r for r in runner.expand_library(plan)["rows"]}
    sha = hashlib.sha256(manifest.read_bytes()).hexdigest()
    inputs = runner.packet_gate.inputs_identity(manifest.parent, plan)
    effects = {}
    for key in sorted(rows):
        path = out / (key + ".json")
        if not path.is_file():
            continue
        receipt = load(path)
        if (receipt.get("id") != key or receipt.get("manifest_sha256") != sha or not receipt.get("plan_identity")
                or receipt.get("inputs_identity") != inputs or not receipt.get("instances_sha256")
                or not receipt.get("started") or not receipt.get("ended") or receipt.get("not_executed")):
            continue
        effects[key] = {"row_calls": rows[key].get("steps", []), "grade": receipt.get("status"), "receipt": str(path), "manifest_sha256": sha,
                        "plugin_sha256": plan["target"]["plugin"]["nro_sha256"],
                        "inputs_identity": receipt["inputs_identity"]}
    return effects


def audited_results(index, root):
    """Recheck the original row receipt and its unique, hashed runner invocation."""
    def verified(relative, digest):
        candidate = (root / relative).resolve()
        if not candidate.is_relative_to(root.resolve()):
            raise ValueError("audit path escapes campaign")
        with candidate.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("changed original artifact: " + str(candidate))
        return candidate
    for item in load(index)["rows"]:
        receipt = verified(item["receipt"], item["receipt_sha256"])
        row = load(receipt)
        if (row.get("id") != item["row"] or row.get("not_executed")
                or any(row.get(key) != item[key] for key in ("status","manifest_sha256","instances_sha256",
                                                              "inputs_identity","plan_identity","started","ended"))):
            raise ValueError("native receipt differs from the audited execution")
        log, = item["matching_original_logs"]
        invocation = verified(log["file"], log["sha256"])
        original = invocation.read_text(encoding="utf-8")
        headers = []
        for start in re.finditer(r'(?m)^\{\s*\n\s*"manifest":', original):
            header, _ = json.JSONDecoder().raw_decode(original[start.start():])
            gate = header.get("packet_gate", {})
            if (header.get("manifest_sha256") == row["manifest_sha256"]
                    and gate.get("inputs_identity") == row["inputs_identity"]
                    and gate.get("plan_identity") == row["plan_identity"]
                    and gate.get("result") == "OK" and not gate["errors"]
                    and gate.get("target", {}).get("plugin") == log["target"]
                    and gate.get("gate_sha256") == log["gate_sha256"]
                    and gate.get("packet_sha256") == log["packet_sha256"]):
                headers.append(header)
        lines = [json.loads(line) for line in original.splitlines() if line.startswith('{"row":')]
        printed = log["printed_row"]
        if (len(headers) != 1 or lines.count(printed) != 1 or printed["row"] != row["id"]
                or (printed.get("status") != row["status"] and
                    (printed.get("status"), row["status"]) != ("RAN-UNVERIFIED", "PASS"))):
            raise ValueError("original invocation does not substantiate the indexed receipt")
        yield item["family"], item["row"], {"grade":row["status"], "receipt":str(receipt),
            "manifest_sha256":row["manifest_sha256"], "inputs_identity":row["inputs_identity"],
            "plugin_sha256":log["target"]["nro_sha256"], "invocation":str(invocation),
            "historical_execution":True}


def report(history, register, packets, proofs, audited=()):
    prior = {r["row"]: r for r in history["rows"] if re.search(r"\b0\.5\.1\b", r["build"]) and r["grade"] == "PASS"}
    groups = defaultdict(list)
    for family, manifest in packets:
        rows, claims = packet(family, manifest)
        for claim in claims:
            key = claim.get("procedure") or claim["id"]
            ids = claim.get("rows", [claim["row"]] if claim.get("row") else [])
            if "cold_rows" in claim:
                ids = [*ids, *claim["cold_rows"]]
            if isinstance(ids, str):
                raise ValueError("expected a list of procedure rows")
            required = claim.get("requires_call", {})
            def offered(row):
                return not required or any(step.get("run") == required["run"]
                    and all(step.get("args", {}).get(k) == v for k,v in required["args"].items())
                    for step in row.get("steps", []))
            mapped = {"family":family, "rows":[i for i in ids if i in rows and offered(rows[i])],
                                "requires_call":required,
                                "missing_rows":[i for i in ids if i not in rows],
                                "covered":claim.get("coverage", claim.get("effect")),
                                "remaining":claim.get("uncovered") or claim.get("remaining")}
            groups[key].append(mapped)
            for reference in claim.get("historical_receipts", []):
                matched = re.fullmatch(r"rows/([^/]+)/verdict\.json", reference)
                if not matched or matched[1] not in prior:
                    raise ValueError("historical mapping does not identify a recorded priority receipt: " + reference)
                if matched[1] != key:
                    groups[matched[1]].append(mapped)
    qualified = defaultdict(list)
    for family, manifest, out in proofs:
        for row, effect in native_results(manifest, out).items():
            qualified[family, row].append(effect)
    for family, row, value in audited:
        qualified[family, row].append(value)
    def coverage(key, aliases=()):
        mappings = [dict(mapping, catalog_procedure=name) for name in dict.fromkeys((key, *aliases))
                    for mapping in groups[name]]
        linked = {(m["family"], row) for m in mappings for row in m["rows"]}
        def qualifying(family, row, receipt):
            requirements = [m["requires_call"] for m in mappings
                            if m["family"] == family and row in m["rows"] and m["requires_call"]]
            return all(any(step.get("run") == req["run"] and all(
                    step.get("args", {}).get(k) == v for k,v in req["args"].items())
                for step in receipt.get("row_calls", [])) for req in requirements)
        passed = sorted((family, row) for family, row in linked if any(
            r["grade"] == "PASS" and qualifying(family, row, r) for r in qualified[family, row]))
        return {"id":key, "mapped":bool(linked), "linked_rows":len(linked),
                "eden_pass_rows":len(passed), "all_linked_rows_passed":bool(linked) and len(passed) == len(linked),
                "mappings":mappings, "eden_receipts":[dict(family=f, row=r, **v)
                    for f, r in sorted(linked) for v in qualified[f, r] if qualifying(f, r, v)]}
    november = {}
    features = []
    def receipt_ids(line):
        return list(dict.fromkeys(re.findall(r"\(rows/([^/()]+)/verdict\.json\)", line)))
    for line in register.splitlines():
        numbered = re.match(r"^\| (\d+) \| (.*?) \| (PASS|PARTIAL|PRODUCT FAIL|PENDING-SETUP|EXCLUDED) \|", line)
        if numbered:
            ids = receipt_ids(line)
            features.append(dict(coverage("#" + numbered[1], ids), title=numbered[2], historical_grade=numbered[3],
                                 cited_procedures=ids))
            continue
        match = re.match(r"^\| (EF-[A-Z]+-\d+) \| (.*?) \| (PASS|PARTIAL|PENDING-SETUP|PRODUCT FAIL|EXCLUDED|NOT PORTED) \|", line)
        if match:
            aliases = receipt_ids(line)
            november[match[1]] = (match[3], aliases)
    priority = [dict(coverage(k), historical_receipt=v["receipt"]) for k,v in sorted(prior.items())]
    rest = [dict(coverage(k, aliases), historical_grade=grade) for k,(grade, aliases) in sorted(november.items())]
    return {"priority": priority, "november":rest, "features":features, "counts":{
        label: {"procedures":len(items), "mapped":sum(i["mapped"] for i in items),
                "all_linked_rows_passed":sum(i["all_linked_rows_passed"] for i in items)}
        for label,items in (("priority", priority), ("november", rest), ("features", features))}}


def markdown(result):
    """Keep the historical population, runnable coverage and actual Eden receipts distinct."""
    def cell(value):
        return str(value).replace("|", "&#124;").replace("\n", " ")
    lines = ["# Console procedure coverage", "",
             "A shared row can exercise several historical procedures. The Eden column counts distinct linked rows with a verified PASS on a named release. A successful execution can cover only part of a historical procedure. Consult its listed limits.", ""]
    for label, title in (("priority","Historical v0.5.1 PASS procedures"),
                         ("november","November runbook"), ("features","Hardware feature register")):
        counts = result["counts"][label]
        lines += ["## " + title, "", f"{counts['mapped']} of {counts['procedures']} entries link to runnable rows. "
                  f"All linked rows have a recorded Eden PASS for {counts['all_linked_rows_passed']} entries.", "",
                  "| Procedure | Historical grade | Shared rows | Eden PASS | Coverage limits |",
                  "| --- | --- | --- | ---: | --- |"]
        for item in result[label]:
            rows = sorted({mapping['family'] + '/' + row for mapping in item['mappings'] for row in mapping['rows']})
            gaps = list(dict.fromkeys(str(mapping['remaining']) for mapping in item['mappings'] if mapping['remaining']))
            if not rows:
                gaps.append("No executable row linked in the current catalogs")
            lines.append("| " + " | ".join(map(cell, [item['id'] + (" " + item["title"] if "title" in item else ""),
                item.get("historical_grade","PASS"), ", ".join(rows) or "—",
                f"{item['eden_pass_rows']}/{item['linked_rows']}", ". ".join(gaps) or "See the row predicate"])) + " |")
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--register", required=True, type=Path)
    parser.add_argument("--packet", action="append", nargs=2, metavar=("FAMILY","ROWS_JSON"), required=True)
    parser.add_argument("--proof", action="append", nargs=3, metavar=("FAMILY","RUN_MANIFEST","OUT"), default=[])
    parser.add_argument("--audited", action="append", nargs=2, metavar=("AUDIT_INDEX","CAMPAIGN_ROOT"), default=[])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--markdown", type=Path, help="also write the human-readable per-procedure table")
    opts = parser.parse_args()
    result = report(load(opts.inventory), opts.register.read_text(), [(k,Path(p)) for k,p in opts.packet],
                    [(k,Path(p),Path(o)) for k,p,o in opts.proof],
                    (r for p,root in opts.audited for r in audited_results(Path(p),Path(root))))
    atomic_json(opts.out, result)
    if opts.markdown:
        opts.markdown.write_text(markdown(result), encoding="utf-8")
    print(json.dumps(result["counts"]))


if __name__ == "__main__":
    main()
