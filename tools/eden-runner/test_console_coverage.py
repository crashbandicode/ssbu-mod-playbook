import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import console_coverage as coverage


class CoverageTests(unittest.TestCase):
    def test_different_builds_and_unflown_clauses_keep_their_own_denominator(self):
        row = {"row":"one", "build":"0.5.1 · release xyz","grade":"PASS","receipt":"r"}
        history = {"rows":[row, dict(row, row="two",grade="PARTIAL"), dict(row,row="old",build="0.5.0")]}
        claims = [{"procedure":"one","row":"action"}, {"procedure":"EF-CPU-07","rows":[], "uncovered":"setup open"}]
        with patch.object(coverage, "packet",return_value=({"action":{}},claims)):
            result = coverage.report(history, "| EF-CPU-07 | Demo | PENDING-SETUP | open |",
                                     [("hw-cpu-vis",Path("manifest"))], [])
        self.assertEqual(result["counts"]["priority"], {"procedures":1,"mapped":1,"all_linked_rows_passed":0})
        self.assertEqual(result["november"][0]["mappings"][0]["remaining"], "setup open")

    def test_only_matching_executed_receipts_are_eligible(self):
        with tempfile.TemporaryDirectory() as raw:
            d=Path(raw)
            packet=d/"packet"
            packet.mkdir()
            manifest=packet/"rows.json"
            plan={"rows":[{"id":i} for i in ("ran","setup","other","dry")],
                  "target":{"plugin":{"nro_sha256":"nro"}}}
            manifest.write_text(json.dumps(plan))
            valid={"manifest_sha256":hashlib.sha256(manifest.read_bytes()).hexdigest(),
                   "inputs_identity":coverage.runner.packet_gate.inputs_identity(packet,plan),"plan_identity":"plan","instances_sha256":"instance",
                   "started":1,"ended":2,"status":"PASS"}
            for row,changes in [("ran",{}),("setup",{"not_executed":True}),("other",{"manifest_sha256":"old"})]:
                (d/(row+".json")).write_text(json.dumps(dict(valid,id=row,**changes)))
            self.assertEqual(set(coverage.native_results(manifest,d)), {"ran"})
