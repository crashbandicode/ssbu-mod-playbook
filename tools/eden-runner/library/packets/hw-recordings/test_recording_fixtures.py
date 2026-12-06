"""Exercise the two bundled native originals against the same pins used at Eden Up."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recording_fixtures as fixtures


class ComboInputs(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name) / "test-run"
        self.rows = self.run / "rows"
        shutil.copytree(HERE / "fixtures", self.rows / "fixtures")
        self.foreign = {"to":"user/example.txt","path":"original","sha256":"original"}
        self.plan = {"rows":[{"id":row, "on":"offline",
            "footprint":[{"path":path,"restore":"baseline"} for path in paths]}
            for row, paths in fixtures.ROW_INPUTS.items()]}
        self.config = {"label":"test-run", "state_dir":str(self.run / "state"),
            "instances":[{"key":"offline","files":[self.foreign]},
                         {"key":"peer","files":[]}]}
        self.write()

    def write(self):
        raw = json.dumps(self.plan).encode()
        p = self.rows / "rows.json"
        p.write_bytes(raw)
        self.config["rows"] = {"path":str(p),"sha256":hashlib.sha256(raw).hexdigest()}
        (self.run / "config.json").write_text(json.dumps(self.config))

    def test_checked_pins_match_originals_and_preserve_other_instance(self):
        summary = fixtures.bind(self.run, "offline")
        self.assertEqual([(s["name"],s["fighter"],s["directions"]) for s in summary],
                         [("combo-1","Mario",["neutral","neutral","neutral"]),
                          ("Kirby tilt up 2","Kirby",["neutral","forward_up","neutral"])])
        configured = json.loads((self.run / "config.json").read_bytes())
        pins = configured["instances"][0]["files"]
        self.assertEqual(pins[0],self.foreign)
        self.assertEqual(configured["instances"][1],self.config["instances"][1])
        for pin in pins[1:]:
            self.assertEqual(pin["sha256"],hashlib.sha256(Path(pin["path"]).read_bytes()).hexdigest())
            self.assertEqual(pin["to"],"user/sdmc/ultimate/TrainingRooms/combos/"+Path(pin["path"]).name)
        fixtures.bind(self.run, "offline")
        self.assertEqual(json.loads((self.run / "config.json").read_bytes()), configured)

    def test_shared_combo_subset_installs_only_its_genuine_donor(self):
        self.plan["rows"] = [row for row in self.plan["rows"] if row["id"].startswith("recording-shared-combo")]
        self.write()
        pins = fixtures.bind(self.run, "offline")
        self.assertEqual([p["sha256"] for p in pins], [fixtures.ORIGINALS[fixtures.KIRBY]])
        self.assertEqual(fixtures.verify_inventory({fixtures.KIRBY: pins[0]["sha256"]}, [fixtures.KIRBY]),
                         {fixtures.KIRBY: pins[0]["sha256"]})

    def test_wrong_original_or_undeclared_restoration_leaves_all_pins_untouched(self):
        for bad in ("hash", "footprint", "conflict", "alias", "live"):
            with self.subTest(bad=bad):
                name = "combos/kirby-tilt-up-2.json"
                file = self.rows / "fixtures" / name
                original = file.read_bytes()
                rows = json.loads(json.dumps(self.plan))
                if bad == "hash":
                    file.write_bytes(original+b" ")
                if bad == "footprint":
                    self.plan["rows"][-1]["footprint"] = []
                if bad == "conflict":
                    self.config["instances"][0]["files"].append({"to":"user/sdmc/ultimate/TrainingRooms/"+name,
                      "path":"foreign","sha256":"1"*64})
                if bad == "alias":
                    self.config["instances"][0]["files"].append(
                        {"to":"user/sdmc/ultimate/TrainingRooms/./"+name,"path":"foreign","sha256":"1"*64})
                if bad == "live":
                    (self.run / "state").mkdir()
                    (self.run / "state/lifecycle.json").write_text("{}")
                self.write()
                before = (self.run / "config.json").read_bytes()
                with self.assertRaises(ValueError):
                    fixtures.bind(self.run, "offline")
                self.assertEqual((self.run / "config.json").read_bytes(),before)
                self.config["instances"][0]["files"] = [self.foreign]
                self.plan = rows
                file.write_bytes(original)

    def test_terminal_checkout_restores_both_bundled_files_byte_for_byte(self):
        sys.path.insert(0, str(HERE.parents[2]))
        import console_fixtures
        from eden_checkout import ProfileFiles
        root = self.run / "private-sd-root"
        shutil.copytree(self.rows / "fixtures/combos", root / "combos")
        disk = ProfileFiles(root)
        checkout = self.run / "data"
        manifest = console_fixtures.checkout(disk, checkout)
        fixtures.verify_inventory({p:f["sha256"] for p,f in manifest["files"].items()})
        (root / fixtures.MARIO).write_bytes(b"changed")
        (root / fixtures.KIRBY).unlink()
        console_fixtures.restore(disk, checkout, declared=set(fixtures.ORIGINALS))
        self.assertEqual(console_fixtures.inventory(disk), manifest)
        journal = json.loads((checkout / "restore.json").read_bytes())
        self.assertEqual(journal[-1]["operation"], "verified")
        self.assertEqual({row["path"] for row in journal if row["operation"] == "restored"}, set(fixtures.ORIGINALS))

    def test_shipped_rows_declare_the_fixture_paths(self):
        rows = {row["id"]:row for row in json.loads((HERE / "rows.json").read_bytes())["rows"]}
        for row_id, paths in fixtures.ROW_INPUTS.items():
            self.assertTrue(set(paths) <= {f["path"] for f in rows[row_id]["footprint"] if f.get("restore") == "baseline"})

    def test_verified_closed_title_inventory_requires_both_originals(self):
        data = {p:sha for p,sha in fixtures.ORIGINALS.items()}
        self.assertEqual(fixtures.verify_inventory(data), data)
        for wrong in ({}, {**data,"combos/combo-1.json":"f"*64}):
            with self.assertRaises(ValueError):
                fixtures.verify_inventory(wrong)
