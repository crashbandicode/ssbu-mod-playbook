import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import console_coverage as coverage
import console_rows


class CoverageTests(unittest.TestCase):
    def setUp(self):
        stream = {"codec_name": "h264", "width": 1920, "height": 1080, "nb_frames": "72", "duration": "1.2"}
        self.probe = self.enterContext(patch.object(coverage, "mp4_stream", return_value=stream))

    def test_different_builds_and_unflown_clauses_keep_their_own_denominator(self):
        row = {"row":"one", "build":"0.5.1 · release xyz","grade":"PASS","receipt":"r"}
        history = {"rows":[row, dict(row, row="two",grade="PARTIAL"), dict(row,row="old",build="0.5.0")]}
        claims = [{"procedure":"one","row":"action"}, {"procedure":"EF-CPU-07","rows":[], "uncovered":"setup open"}]
        with patch.object(coverage, "packet",return_value=({"action":{}},claims)):
            result = coverage.report(history, "| EF-CPU-07 | Demo | PENDING-SETUP | open |",
                                     [("hw-cpu-vis",Path("manifest"))], [])
        self.assertEqual(result["counts"]["priority"], {"procedures":1,"mapped":1,"all_linked_rows_passed":0})
        self.assertEqual(result["november"][0]["mappings"][0]["remaining"], "setup open")

    def test_november_register_resolves_the_exact_linked_versioned_receipt(self):
        history = {"rows":[{"row":"v051-EF-FS-06","build":"0.5.1","grade":"PASS","receipt":"r"}]}
        register = "| EF-FS-06 | Solo Popo | PARTIAL | [Physical receipt](rows/v051-EF-FS-06/verdict.json) |"
        claims = [{"procedure":"v051-EF-FS-06","row":"popo"}]
        with patch.object(coverage,"packet",return_value=({"popo":{}},claims)):
            doc = coverage.report(history,register,[("hw-roster",Path("rows.json"))],[])
        self.assertEqual(doc["november"][0]["historical_grade"], "PARTIAL")
        self.assertEqual(doc["november"][0]["mappings"][0]["catalog_procedure"], "v051-EF-FS-06")
        self.assertEqual(doc["counts"]["november"], {"procedures":1,"mapped":1,"all_linked_rows_passed":0})

    def native_fixture(self, root):
        packet = root / "packet"
        packet.mkdir()
        manifest = packet / "rows.json"
        effect = {"run": "rows.py:effect", "effect": True, "args": {"slot": 2}}
        row = {"id": "ran", "role": "test", "on": "offline", "start": "ready", "end": "done", "steps": [effect]}
        plan = {"rows": [row], "target": {"plugin": {"nro_sha256": "a" * 64}}}
        manifest.write_text(json.dumps(plan))
        manifest_sha = coverage.digest(manifest)
        (root / "manifests").mkdir()
        (root / "manifests" / (manifest_sha + ".json")).write_bytes(manifest.read_bytes())
        gate = {"manifest_sha256": manifest_sha, "plan_identity": coverage.runner.plan_identity(plan),
                "inputs_identity": coverage.runner.packet_gate.inputs_identity(packet, plan),
                "result": "OK", "errors": [], "target": plan["target"]}
        (root / "packet-gate.json").write_text(json.dumps(gate))
        instances = root / "instances.json"
        instances.write_text(json.dumps({"offline": {"socket": "/control.sock", "profile": "/owned/profile",
                                                     "game": "/game.nsp"}}))
        (root / "ran").mkdir()
        movie = root / "ran/short.mp4"
        movie.write_bytes(b"\x00\x00\x00\x14ftypisom-test")
        take = {"source": str(movie), "backend": "native", "capture_status": 0,
                "recorder": {"path": str(movie), "format": "mp4", "state": "finished", "returncode": 0},
                "film_probe": {"duration": 1.2, "frames": 72, "size": movie.stat().st_size, "width": 1920, "height": 1080},
                "cues_after_first_bytes": True}
        receipt = {k: row[k] for k in ("id", "start", "end", "role")}
        receipt.update({k: gate[k] for k in ("manifest_sha256", "inputs_identity", "plan_identity")})
        receipt.update(instances_sha256=coverage.digest(instances), started=10, ended=12, status="PASS",
                       gates_status="PASS", effects_passed=["run:rows.py:effect"],
                       results=[{"on": "offline", "run": effect["run"], "value": {"pass": True, "take": take}}])
        return manifest, row, receipt, movie

    def write_attempt(self, root, receipt, *, original=None):
        (root / "ran.json").write_text(json.dumps(receipt))
        (root / "attempts.jsonl").write_text(json.dumps(receipt if original is None else original) + "\n")

    def test_only_matching_executed_receipts_are_eligible(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manifest, row, receipt, _ = self.native_fixture(root)
            self.write_attempt(root, receipt)
            self.assertEqual(coverage.native_results(manifest, root)["ran"]["grade"], "PASS")
            self.assertEqual(coverage.native_results(manifest, root)["ran"]["row_calls"], row["steps"])
            for change in ({"not_executed": True}, {"manifest_sha256": "b" * 64},
                           {"instances_sha256": "b" * 64}, {"plan_identity": "b" * 64}, {"ended": 13}):
                with self.subTest(change=change):
                    self.write_attempt(root, receipt | change, original=receipt)
                    self.assertEqual(coverage.native_results(manifest, root), {})
            self.write_attempt(root, receipt)
            (root / "attempts.jsonl").write_text(json.dumps(receipt) + "\n" + json.dumps(receipt) + "\n")
            self.assertEqual(coverage.native_results(manifest, root), {})

    def test_control_socket_attests_actual_backend_even_without_manifest_marker(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manifest, _, receipt, _ = self.native_fixture(root)
            instances = root / "instances.json"
            data = coverage.load(instances)
            data["offline"]["socket"] = "switch://127.0.0.1"
            instances.write_text(json.dumps(data))
            self.write_attempt(root, receipt | {"instances_sha256": coverage.digest(instances)})
            self.assertEqual(coverage.native_results(manifest, root), {})

    def test_unverified_row_needs_its_registered_still_and_native_movie(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manifest, _, receipt, movie = self.native_fixture(root)
            still = root / "ran/frame.png"
            still.write_bytes(b"synthetic picture")
            image = {"name": "effect", "file": still.name, "sha256": coverage.digest(still),
                     "utc": "capture", "status": "ok", "fresh": "sample"}
            receipt["captures"] = [image]
            read = {"state": "read", "verdict": "PASS", "reader": "reviewer", "text": "effect visible",
                    "still": str(still), "still_sha256": image["sha256"], "utc": "sample"}
            receipt["visual_read"] = read
            receipt["cleared"] = [{"kind": "visual", "reader": "reviewer", "utc": "sample"}]
            original = receipt | {"status": "RAN-UNVERIFIED"}
            with patch.object(coverage.runner.still_fresh, "usable", return_value=True), \
                 patch.object(coverage.runner.judge_queue, "image_issue", return_value=None):
                for capture in (None, image | {"row": "different"}, image | {"row": "ran", "sha256": "absent"}):
                    read["capture"] = capture
                    self.write_attempt(root, receipt, original=original)
                    self.assertEqual(coverage.native_results(manifest, root)["ran"]["grade"], "RAN-UNVERIFIED")
                read["capture"] = image | {"row": "ran"}
                self.write_attempt(root, receipt, original=original)
                self.assertEqual(coverage.native_results(manifest, root)["ran"]["grade"], "PASS")
                with patch.object(coverage, "mp4_stream", return_value=None):
                    self.assertEqual(coverage.native_results(manifest, root)["ran"]["grade"], "RAN-UNVERIFIED")
                movie.unlink()
                self.assertEqual(coverage.native_results(manifest, root)["ran"]["grade"], "RAN-UNVERIFIED")

    def test_physical_sw_manifest_is_never_eden_evidence(self):
        with tempfile.TemporaryDirectory() as raw:
            d = Path(raw)
            packet = d / "packet"
            packet.mkdir()
            manifest = packet / "rows.json"
            plan = {"rows": [{"id": "ran", "on": "sw", "start": "ready", "end": "done"}],
                    "session_recording": {"on": "sw"},
                    "target": {"plugin": {"nro_sha256": "a" * 64}}}
            manifest.write_text(json.dumps(plan))
            receipt = {"id": "ran", "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
                       "inputs_identity": coverage.runner.packet_gate.inputs_identity(packet, plan),
                       "plan_identity": coverage.runner.plan_identity(plan), "instances_sha256": "b" * 64,
                       "start": "ready", "end": "done", "started": 10, "ended": 12, "status": "PASS"}
            (d / "ran.json").write_text(json.dumps(receipt))
            self.assertEqual(coverage.native_results(manifest, d), {})

    def test_original_unverified_log_does_not_promote_a_naked_pass_label(self):
        with tempfile.TemporaryDirectory() as raw:
            d = Path(raw)
            row = {"id": "ran", "status": "PASS", "manifest_sha256": "a"*64, "inputs_identity": "b"*64,
                   "plan_identity": "c"*64, "instances_sha256": "d"*64, "started": 10, "ended": 12}
            receipt = d / "ran.json"
            receipt.write_text(json.dumps(row))
            target = {"nro_sha256": "e"*64}
            gate = {"result": "OK", "errors": [], "target": {"plugin": target},
                    "inputs_identity": row["inputs_identity"], "plan_identity": row["plan_identity"],
                    "gate_sha256": "f"*64, "packet_sha256": "9"*64}
            printed = {"row": "ran", "status": "RAN-UNVERIFIED", "seconds": 2, "receipt": "/owned/out/ran.json"}
            log = d / "flight.log"
            log.write_text(json.dumps({"manifest": "/owned/rows.json", "manifest_sha256": row["manifest_sha256"],
                                       "packet_gate": gate}, indent=2) + "\n" + json.dumps(printed) + "\n")
            index = d / "index.json"
            index.write_text(json.dumps({"rows": [{**row, "family": "hw-btt", "row": "ran",
                "receipt": receipt.name, "receipt_sha256": hashlib.sha256(receipt.read_bytes()).hexdigest(),
                "matching_original_logs": [{"file": log.name, "sha256": hashlib.sha256(log.read_bytes()).hexdigest(),
                    "target": target, "gate_sha256": gate["gate_sha256"],
                    "packet_sha256": gate["packet_sha256"], "printed_row": printed}]}]}))
            self.assertFalse(any(effect["grade"] == "PASS" for _, _, effect in coverage.audited_results(index, d)))

    def test_certification_refuses_changed_clauses_for_the_same_attempt(self):
        with tempfile.TemporaryDirectory() as raw:
            d = Path(raw)
            row = {"id": "ran", "on": "sw", "start": "ready", "end": "done",
                   "clauses": [{"id": "actually-executed"}]}
            manifest = d / "rows.json"
            original = json.dumps({"rows": [row]}).encode()
            sha = hashlib.sha256(original).hexdigest()
            (d / "manifests").mkdir()
            (d / "manifests" / (sha + ".json")).write_bytes(original)
            manifest.write_text(json.dumps({"rows": [row | {"clauses": [{"id": "changed-claim"}]}]}))
            receipt = {"id": "ran", "manifest_sha256": sha, "start": "ready", "end": "done",
                       "started": 10, "ended": 12, "status": "PASS"}
            (d / "ran.json").write_text(json.dumps(receipt))
            (d / "attempts.jsonl").write_text(json.dumps(receipt) + "\n")
            with patch.object(console_rows.console_evidence, "certify_session") as certify:
                with self.assertRaisesRegex(ValueError, "executed manifest"):
                    console_rows.certify_packet({"manifest": manifest}, d)
                certify.assert_not_called()

    def test_legacy_log_attests_original_invocation_and_args(self):
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            manifest, _, row, _ = self.native_fixture(root)
            plan = coverage.load(manifest)
            packet_gate = coverage.load(root / "packet-gate.json")
            log = root / "flight.log"
            line = {"row": "ran", "status": "RAN-UNVERIFIED", "seconds": 2.0, "receipt": r"C:\owned\ran.json"}
            def write(printed):
                log.write_text("$ runner command\n" + json.dumps({"manifest_sha256": row["manifest_sha256"],
                               "errors": [], "packet_gate": packet_gate}, indent=2) + "\n" + json.dumps(printed) + "\n")
            write(line)
            self.assertTrue(coverage.original_log_attests(log, row, plan, "RAN-UNVERIFIED"))
            self.assertFalse(coverage.original_log_attests(log, row, plan, "PASS"))
            write(line | {"seconds": 4.1})
            self.assertFalse(coverage.original_log_attests(log, row, plan, "RAN-UNVERIFIED"))
            write(line)
            packet_gate["inputs_identity"] = "b" * 64
            write(line)
            self.assertFalse(coverage.original_log_attests(log, row, plan, "RAN-UNVERIFIED"))

    def test_separate_legacy_take_is_tied_to_a_unique_attempt_window(self):
        with tempfile.TemporaryDirectory() as raw:
            take = Path(raw) / "ran-take.json"
            take.touch()
            row = {"id": "ran", "started": 20.1, "ended": 22.15}
            prior = {"id": "ran", "started": 10.1, "ended": 15.2}
            os.utime(take, (21, 21))
            self.assertTrue(coverage.take_matches_attempt(take, [prior, row], row))
            self.assertFalse(coverage.take_matches_attempt(take, [prior | {"ended": 21.1}, row], row))
            os.utime(take, (14, 14))
            self.assertFalse(coverage.take_matches_attempt(take, [prior, row], row))

    def test_plain_match_cannot_grade_an_optional_guest_observation(self):
        history = {"rows": [{"row": "old-match", "grade": "PASS", "build": "0.5.1", "receipt": "r"}]}
        call = {"run": "paired.py:already_joined", "args": {"guest_speed": True}}
        catalog = [{"id": "old-match", "rows": ["match"], "requires_call": call}]
        plan = {"match": {"steps": [call]}}
        args = (history, "", [("hw-ldn", Path("rows.json"))], [])
        receipt = {"grade": "PASS", "row_calls": [{"run": call["run"]}]}
        with patch.object(coverage, "packet", return_value=(plan, catalog)):
            missed = coverage.report(*args, audited=[("hw-ldn", "match", receipt)])
            self.assertEqual(missed["priority"][0]["eden_pass_rows"], 0)
            receipt["row_calls"] = [call]
            met = coverage.report(*args, audited=[("hw-ldn", "match", receipt)])
            self.assertEqual(met["priority"][0]["eden_pass_rows"], 1)
