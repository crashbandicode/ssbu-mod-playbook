"""Admission of picture reads to the allocated private X display."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from eden_private_display import admit, admit_fixture


class PrivateDisplayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / "state"
        self.seat = "offline"
        self.token = "a" * 32
        profile = str(self.root / "work/profiles/profile-offline")
        seatdir = self.state / "run-offline"
        seatdir.mkdir(parents=True)
        self.ledger = self.state / "lifecycle.json"
        self.ports = self.state / "port-allocation.json"
        self.instances = self.state / "instances.json"
        self.journal = seatdir / "run.json"
        self.write(self.ledger, dict(phase="up", token=self.token, owner="pilot", claimed=True, released=False,
                                     instances=[dict(key=self.seat, display=":299", profile=profile)]))
        self.write(self.ports, dict(token=self.token, claimed="now", released=False,
                                    instances={self.seat: {"display": ":299"}}))
        self.write(self.journal, dict(token=self.token, owner="pilot", profile=profile, state="running"))
        self.write(self.instances, {self.seat: dict(display=":299", profile=profile, socket=str(seatdir/"control.sock")),
                                    "alternate": {"other": "unchanged"}})

    def write(self, path, data):
        path.write_text(json.dumps(data))

    def read(self, path):
        return json.loads(path.read_bytes())

    def test_select_preserve_and_reenter(self):
        before = self.instances.read_bytes()
        r = admit(self.root, self.seat, self.token)
        self.assertEqual(r["before_sha256"], hashlib.sha256(before).hexdigest())
        self.assertEqual(r["after_sha256"], hashlib.sha256(self.instances.read_bytes()).hexdigest())
        self.assertIsNone(r["previous_target"])
        self.assertEqual(r["display"], ":299")
        self.assertEqual(self.read(self.instances)["alternate"], {"other":"unchanged"})
        self.assertEqual(self.read(self.instances)[self.seat]["screenshot_target"], "screen")
        self.assertEqual(self.read(self.state/"private-display-offline.json"), r)
        self.assertEqual(admit_fixture(self.instances, self.seat), r)

    def test_unowned_state_cannot_change_picture_source(self):
        for file, key, value in [(self.ledger, "phase", "down"), (self.ports, "released", True),
                                 (self.journal, "owner", "other"), (self.journal, "token", "b"*32),
                                 (self.ports, "instances", {self.seat: {"display": ":1"}}),
                                 (self.ledger, "instances", []), (self.journal, "state", "stopped")]:
            with self.subTest(file=file.name, key=key):
                orig = file.read_bytes()
                self.write(file, {**self.read(file), key:value})
                before = self.instances.read_bytes()
                with self.assertRaises(ValueError):
                    admit(self.root, self.seat, self.token)
                self.assertEqual(before, self.instances.read_bytes())
                file.write_bytes(orig)

    def test_wrong_token_missing_seat_and_unbound_fixture(self):
        for seat, token in [(self.seat, "b"*32), ("../offline", self.token), ("missing", self.token)]:
            with self.subTest(seat=seat), self.assertRaises(ValueError):
                admit(self.root, seat, token)
        other = self.root / "instances.json"
        self.write(other, {"sw": {"hardware":True, "socket":"switch://console"}})
        self.assertIsNone(admit_fixture(other, "sw"))

    def test_existing_choice_is_recorded(self):
        data = self.read(self.instances)
        data[self.seat]["screenshot_target"] = "screen"
        self.write(self.instances, data)
        r = admit(self.root, self.seat, self.token)
        self.assertEqual(r["before_sha256"], r["after_sha256"])
        self.assertEqual(r["previous_target"], "screen")

    def test_duplicate_display_and_changed_source(self):
        allocation = self.read(self.ports)
        allocation["instances"]["other"] = {"display": ":299"}
        self.write(self.ports, allocation)
        with self.assertRaises(ValueError):
            admit(self.root, self.seat, self.token)
        del allocation["instances"]["other"]
        self.write(self.ports, allocation)
        admit(self.root, self.seat, self.token)
        entries = self.read(self.instances)
        entries[self.seat]["screenshot_target"] = "window"
        self.write(self.instances, entries)
        with self.assertRaises(ValueError):
            admit(self.root, self.seat, self.token)

    def test_admission_precedes_instance_hash_for_normal_and_stock_main_runs(self):
        import runner
        manifest = self.root / "rows.json"
        self.write(manifest, {"rows":[]})
        self.write(self.journal, {**self.read(self.journal), "state":"frontend-ready"})
        for fixture in ([], ["--fixture-session", str(self.root / "checkout")]):
            with self.subTest(fixture=bool(fixture)), patch.object(runner, "up_check", return_value={"errors":[]}), \
                    patch.object(runner, "Runner") as backend, patch("eden_checkout.bind") as bind:
                code = runner.main(["run", str(manifest), "--out", str(self.root / "out"),
                                    "--instances", str(self.instances), "--on", self.seat, *fixture])
                self.assertEqual(code, 0)
                args, kwargs = backend.call_args
                self.assertEqual(args[1][self.seat]["screenshot_target"], "screen")
                self.assertEqual(kwargs["instances_sha256"], hashlib.sha256(self.instances.read_bytes()).hexdigest())
                self.assertEqual(bool(bind.call_count), bool(fixture))
                backend.return_value.run.assert_called_once()
