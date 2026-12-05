"""Compare a physical procedure register, shared packets and exact Eden execution receipts."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner
from console_evidence import LOW_PRIORITY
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


SHA = re.compile(r"[0-9a-f]{64}")
ROW = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
ATTEMPT_FIELDS = ("id", "role", "role_source", "start", "end", "manifest_sha256", "started", "ended")
EXECUTION_FIELDS = (*ATTEMPT_FIELDS, "instances_sha256", "inputs_identity", "plan_identity")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_optional(path):
    return load(path) if path.is_file() else {}


def matching_attempt(row, attempts):
    matches = [attempt for attempt in attempts
               if all(attempt.get(key) == row.get(key) for key in ATTEMPT_FIELDS)]
    if len(matches) == 1 and not matches[0].get("not_executed"):
        return matches[0]
    return {}


def attempts_at(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()] if path.is_file() else []


def seconds(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def row_executed(row, spec, plan, manifest_sha, inputs, instance_sha):
    return (spec is not None and row.get("id") == spec["id"]
            and row.get("role") == runner.row_role(spec) == "test"
            and all(row.get(key) == spec.get(key) for key in ("start", "end"))
            and not row.get("not_executed") and row.get("manifest_sha256") == manifest_sha
            and row.get("plan_identity") == runner.plan_identity(plan)
            and row.get("instances_sha256") == instance_sha and row.get("inputs_identity") == inputs
            and isinstance(inputs, str) and SHA.fullmatch(inputs)
            and seconds(row.get("started")) and seconds(row.get("ended")) and row["started"] < row["ended"])


def eden_seat(plan, spec, instances):
    if "session_recording" in plan or not instances or any(
            seat.get("hardware") or str(seat.get("socket", "")).startswith(runner.SWITCH_SCHEMES)
            for seat in instances.values()):
        return None
    name = spec.get("on") or (next(iter(instances)) if len(instances) == 1 else None)
    seat = instances.get(name, {})
    if (seat.get("managed_peer") or not all(isinstance(seat.get(key), str) and seat[key]
                                          for key in ("socket", "profile", "game"))):
        return None
    return name


def attempt_file(source, row):
    # Archival relocation may change the parent directories, but not the original row or basename.
    path = PurePosixPath(source.replace(chr(92), "/")) if isinstance(source, str) else None
    if path is None or not (path.parent.name == row or re.fullmatch(re.escape(row) + r"\.rerun-\d+", path.parent.name)):
        return None
    return path.name


def capture_records(value):
    if isinstance(value, dict):
        if "recorder" in value and "film_probe" in value:
            yield value
        else:
            for item in value.values():
                yield from capture_records(item)
    elif isinstance(value, list):
        for item in value:
            yield from capture_records(item)


def mp4_stream(path):
    # Read the container index. The recorder's film_probe already performed the full frame scan.
    try:
        value = json.loads(subprocess.check_output(
            [*LOW_PRIORITY, "ffprobe", "-v", "error", "-select_streams", "v",
             "-show_entries", "stream=codec_name,width,height,nb_frames,duration:format=format_name",
             "-of", "json", str(path)], timeout=15))
        stream, = value["streams"]
        if ("mp4" in value["format"]["format_name"].split(",") and stream["codec_name"]
                and int(stream["nb_frames"]) > 0 and 0 < float(stream["duration"]) < math.inf):
            return stream
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
        pass
    return None


def native_film(row, name, row_dir, selected=None, movie_sha=None):
    for result in row.get("results", []):
        if result.get("on") != name:
            continue
        for capture in capture_records(result.get("value")):
            recorder = capture.get("recorder") or {}
            probe = capture.get("film_probe") or {}
            source = capture.get("source")
            basename = attempt_file(source, row["id"])
            if (not basename or not basename.endswith(".mp4") or capture.get("backend") != "native"
                    or type(capture.get("capture_status")) is not int or capture["capture_status"] != 0
                    or recorder.get("path") != source or recorder.get("format") != "mp4"
                    or recorder.get("state") != "finished" or recorder.get("returncode") != 0):
                continue
            path = selected or row_dir / basename
            if path.name != basename or not path.is_file():
                continue
            try:
                duration = float(probe["duration"])
                frames = int(probe["frames"])
                size = int(probe["size"])
            except (KeyError, ValueError, TypeError):
                continue
            if (not seconds(duration) or duration == 0 or frames <= 0 or size <= 12
                    or path.stat().st_size != size or not capture.get("cues_after_first_bytes")):
                continue
            stream = mp4_stream(path)
            if not stream or any(stream.get(axis) != probe.get(axis) for axis in ("width", "height")):
                continue
            return {"file": str(path), "sha256": movie_sha or digest(path), "frames": frames, "duration": duration,
                    "stream": stream}
    return None


def native_visual(row, row_dir, selected=None):
    read = row.get("visual_read") or {}
    capture = read.get("capture") or {}
    if (read.get("state") != "read" or read.get("verdict") != "PASS"
            or not read.get("reader") or not read.get("text") or capture.get("row") != row["id"]
            or not runner.still_fresh.usable(capture.get("fresh"))):
        return None
    basename = attempt_file(read.get("still"), row["id"])
    if not basename or basename != capture.get("file"):
        return None
    fields = ("name", "file", "sha256", "utc", "status", "fresh")
    registered = [{"row": row["id"]} | {key: item[key] for key in fields if key in item}
                  for item in row.get("captures", []) if item.get("file") == basename
                  and all(key in item for key in fields)]
    if registered != [capture]:
        return None
    path = selected or row_dir / basename
    if (path.name != basename or not path.is_file() or digest(path) != read.get("still_sha256")
            or read["still_sha256"] != capture.get("sha256") or runner.judge_queue.image_issue(path) is not None):
        return None
    return {"reader": read["reader"], "still": str(path), "sha256": read["still_sha256"]}


def native_effects(row, spec, gates, name):
    declared = set()
    for step in spec.get("steps", []):
        if "run" in step and step.get("effect"):
            declared.add(("run", step["run"]))
        elif "gate" in step and (step.get("effect") or gates.get(step["gate"], {}).get("effect")):
            declared.add(("gate", step["gate"]))
    finished = set()
    for result in row.get("results", []):
        if result.get("on") != name:
            continue
        if (("run", result.get("run")) in declared
                and runner.judge_queue.effect_evidence(result.get("value"))):
            finished.add("run:" + result["run"])
        if ("gate", result.get("gate")) in declared and result.get("effect") is True:
            finished.add(result["gate"])
    return finished.intersection(row.get("effects_passed", []))


def native_grade(row, spec, gates, name, attempt, row_dir, *, movie=None, still=None, movie_sha=None):
    if not attempt:
        return None
    initial = attempt.get("status")
    final = row.get("status")
    if initial != final and (initial, final) != ("RAN-UNVERIFIED", "PASS"):
        return None
    evidence = native_film(row, name, row_dir, movie, movie_sha)
    if final != "PASS":
        return {"grade": final, **({"film": evidence} if evidence else {})}
    wanted = {clause["effect"] for clause in spec.get("clauses", []) if clause.get("effect")}
    effects = native_effects(row, spec, gates, name)
    needs_read = (initial != "PASS" or spec.get("outcome") == "visual"
                  or any(clause.get("visual") for clause in spec.get("clauses", [])))
    visual = native_visual(row, row_dir, still) if needs_read else None
    if initial == "RAN-UNVERIFIED" and visual:
        read = row["visual_read"]
        if not any(item.get("kind") == "visual" and item.get("reader") == read["reader"]
                   and item.get("utc") == read.get("utc") for item in row.get("cleared", [])):
            visual = None
    if (not evidence or row.get("gates_status") != "PASS" or row.get("blockers")
            or not wanted <= effects or (needs_read and not visual) or not (effects or visual)):
        return {"grade": "RAN-UNVERIFIED", **({"film": evidence} if evidence else {})}
    return {"grade": "PASS", "film": evidence, **({"visual_read": visual} if visual else {})}


def native_result(plan, spec, receipt, instances_path, attempts, inputs, *, movie=None, still=None, take=None, movie_sha=None):
    row = load(receipt)
    if not instances_path.is_file() or not row_executed(
            row, spec, plan, row["manifest_sha256"], inputs, digest(instances_path)):
        return None
    seat = eden_seat(plan, spec, load(instances_path))
    if seat is None:
        return None
    if take is not None:
        row = dict(row, results=[*row.get("results", []), {"on": seat, "value": take}])
    observed = native_grade(row, spec, plan.get("gates", {}), seat, matching_attempt(row, attempts),
                            receipt.parent / row["id"], movie=movie, still=still, movie_sha=movie_sha)
    if observed is None:
        return None
    return {**observed, "row_calls": spec.get("steps", []), "receipt": str(receipt),
            "manifest_sha256": row["manifest_sha256"], "inputs_identity": inputs,
            "plugin_sha256": plan["target"]["plugin"]["nro_sha256"]}


def native_results(manifest, out):
    manifest_sha = digest(manifest)
    snapshot = out / "manifests" / f"{manifest_sha}.json"
    if not snapshot.is_file() or digest(snapshot) != manifest_sha:
        return {}
    plan = runner.expand_library(load(snapshot))
    if "session_recording" in plan:
        return {}
    gate = read_optional(out / "packet-gate.json")
    inputs = runner.packet_gate.inputs_identity(manifest.parent, plan)
    if not (gate.get("manifest_sha256") == manifest_sha and gate.get("inputs_identity") == inputs
            and gate.get("plan_identity") == runner.plan_identity(plan) and gate.get("result") == "OK"
            and gate.get("errors") == [] and gate.get("target") == plan.get("target")):
        return {}
    instance_candidates = (out / "instances.json", out.parent / "state" / "instances.json")
    instances = next((path for path in instance_candidates if path.is_file()), instance_candidates[0])
    attempts = attempts_at(out / "attempts.jsonl")
    results = {}
    for spec in plan["rows"]:
        key = spec["id"]
        if not ROW.fullmatch(key):
            continue
        receipt = out / (key + ".json")
        if receipt.is_file() and load(receipt).get("manifest_sha256") == manifest_sha:
            effect = native_result(plan, spec, receipt, instances, attempts, inputs)
            if effect is not None:
                results[key] = effect
    return results


def original_log_attests(log_path, row, plan, original_status):
    """Bind the archived runner invocation, including the legacy packet-gate fields."""
    text = log_path.read_text(encoding="utf-8-sig")
    prefix = re.search(r"(?m)^\{[ \t]*$", text)
    if not prefix:
        return False
    opening, offset = json.JSONDecoder().raw_decode(text[prefix.start():])
    gate = opening.get("packet_gate", {})
    if (opening.get("errors") != [] or opening.get("manifest_sha256") != row["manifest_sha256"]
            or gate.get("result") != "OK" or gate.get("errors") != [] or gate.get("target") != plan["target"]
            or any(gate.get(key) != row[key] for key in ("inputs_identity", "plan_identity"))):
        return False
    wanted = {"row": row["id"], "status": original_status, "seconds": round(row["ended"] - row["started"], 1)}
    hits = []
    for line in text[prefix.start() + offset:].splitlines():
        if not line.startswith("{"):
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if (all(item.get(key) == value for key, value in wanted.items())
                and PurePosixPath(str(item.get("receipt")).replace(chr(92), "/")).name == row["id"] + ".json"):
            hits.append(item)
    return len(hits) == 1


def take_matches_attempt(take_path, attempts, row):
    candidates = [item for item in attempts if item.get("id") == row["id"] and not item.get("not_executed")]
    if len(candidates) == 1:
        return matching_attempt(row, candidates) != {}
    # Copies from some hosts retain only integral seconds. An overlap at a boundary
    # cannot disambiguate which attempt finished the take.
    saved = take_path.stat().st_mtime
    same_window = [item for item in candidates
                   if math.floor(item["started"]) <= saved <= item["ended"]]
    return len(same_window) == 1 and bool(matching_attempt(row, same_window))


def audited_results(index, root):
    """Recheck versioned attempt, registry and native media without rebuilding historic input IDs."""
    def verified(relative, checksum):
        path = (root / relative).resolve()
        if not path.is_relative_to(root.resolve()):
            raise ValueError("audit path escapes campaign")
        if digest(path) != checksum:
            raise ValueError("changed original artifact: " + str(path))
        return path

    for item in load(index)["rows"]:
        receipt = verified(item["receipt"], item["receipt_sha256"])
        row = load(receipt)
        if (row.get("id") != item["row"] or row.get("not_executed")
                or any(row.get(key) != item[key] for key in ("status", "manifest_sha256", "instances_sha256",
                                                              "inputs_identity", "plan_identity", "started", "ended"))):
            raise ValueError("native receipt differs from the audited execution")
        keys = ("original_manifest", "original_instances", "original_attempts", "native_movie")
        if not all(key in item for key in keys):
            # An older inventory names a checked receipt and log only. It is not proof of the attempt media.
            continue
        snapshot = verified(item["original_manifest"], row["manifest_sha256"])
        instances = verified(item["original_instances"], row["instances_sha256"])
        attempts = attempts_at(verified(item["original_attempts"], item["attempts_sha256"]))
        movie = verified(item["native_movie"], item["movie_sha256"])
        still = verified(item["visual_still"], row["visual_read"]["still_sha256"]) if "visual_still" in item else None
        plan = runner.expand_library(load(snapshot))
        spec = next((spec for spec in plan["rows"] if spec["id"] == row["id"]), None)
        if "original_execution" in item:
            raw = load(verified(item["original_execution"], item["execution_sha256"]))
            if (any(raw.get(key) != row.get(key) for key in (*EXECUTION_FIELDS, "gates_status",
                                                             "effects_passed", "results", "captures"))
                    or raw.get("status") != matching_attempt(row, attempts).get("status")):
                raise ValueError("visual verdict cannot replace the original native execution")
        elif "original_gate" in item:
            gate = load(verified(item["original_gate"], item["gate_sha256"]))
            if (gate.get("result") != "OK" or gate.get("errors") != [] or gate.get("target") != plan["target"]
                    or any(gate.get(key) != row[key] for key in ("manifest_sha256", "inputs_identity", "plan_identity"))):
                raise ValueError("original packet gate does not attest the archived execution")
        elif "original_log" in item:
            log = verified(item["original_log"], item["log_sha256"])
            if not original_log_attests(log, row, plan, matching_attempt(row, attempts).get("status")):
                raise ValueError("original runner log does not attest this attempt")
        else:
            continue
        take = None
        if "original_take" in item:
            # Older hooks saved the take beside the receipt instead of embedding it.
            take_path = verified(item["original_take"], item["take_sha256"])
            original_row_dir = receipt.parent / row["id"]
            if (take_path.parent != original_row_dir or movie.parent != original_row_dir
                    or not take_matches_attempt(take_path, attempts, row)):
                continue
            if take_path.name.removesuffix("-take.json") + "-1080p-capture.mp4" != movie.name:
                continue
            take = load(take_path)
        effect = native_result(plan, spec, receipt, instances, attempts, row["inputs_identity"],
                               movie=movie, still=still, take=take, movie_sha=item["movie_sha256"])
        if effect is not None:
            yield item["family"], item["row"], {**effect, "historical_execution": True}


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
                    and all(step.get("args", {}).get(k) == v for k,v in required.get("args", {}).items())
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
                    step.get("args", {}).get(k) == v for k,v in req.get("args", {}).items())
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
    categories = (("priority", priority), ("november", rest), ("features", features))
    scopes = {}
    for label, items in categories:
        linked = {(mapping["family"], row) for item in items
                  for mapping in item["mappings"] for row in mapping["rows"]}
        witnessed = {(receipt["family"], receipt["row"]) for item in items
                     for receipt in item["eden_receipts"] if receipt["grade"] == "PASS"}
        scopes[label] = {"unique_linked_rows": len(linked), "unique_eden_pass_rows": len(witnessed),
                         "procedures_with_eden_pass": sum(item["eden_pass_rows"] > 0 for item in items)}
    return {"priority": priority, "november": rest, "features": features, "qualification": scopes, "counts": {
        label: {"procedures": len(items), "mapped": sum(i["mapped"] for i in items),
                "all_linked_rows_passed": sum(i["all_linked_rows_passed"] for i in items)}
        for label, items in categories}}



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
                  f"All linked rows have a recorded Eden PASS for {counts['all_linked_rows_passed']} entries. "
                  f"At least one row passed for {result['qualification'][label]['procedures_with_eden_pass']} entries. "
                  f"{result['qualification'][label]['unique_eden_pass_rows']} of "
                  f"{result['qualification'][label]['unique_linked_rows']} distinct linked rows have a qualified Eden PASS.", "",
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
