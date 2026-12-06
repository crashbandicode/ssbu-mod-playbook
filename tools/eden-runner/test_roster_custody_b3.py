"""Character Cycles rollback is admitted from exact live defaults or this seat's terminal checkout."""

import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "library/packets/hw-roster"), str(HERE)]
import roster_custody as custody


BOOT = "0x123"
PLAYER = [0, 1, 2, 2, 0]
CPU = [0, 1, 2, 0, 3]
FACTORY = [1, 0, 0, 0, 0]


def entry(cpu_default=FACTORY):
    return json.dumps({"menu": dict(zip(custody.ROSTERS, (PLAYER, CPU))),
                       "defaults_menu": dict(zip(custody.ROSTERS, (PLAYER, cpu_default)))}).encode()


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class RosterCustodyTests(unittest.TestCase):
    def setUp(self):
        tables = patch.object(custody.routes, "tables", return_value={"roster_catalog": [{}, {}]})
        tables.start()
        self.addCleanup(tables.stop)

    def context(self, on, socket, **instance):
        row = {"id": "roster-row", "footprint": [{"path": "settings.json", "restore": "baseline"}]}
        return SimpleNamespace(on=on, instance={"socket": socket, **instance},
                               runner=SimpleNamespace(current_row=row))

    def inventory(self, data, raw):
        archive = data / "contents/settings.json"
        archive.parent.mkdir(parents=True)
        archive.write_bytes(raw)
        write(data / "baseline.json", {"files": {"settings.json": {
            "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}}})
        write(data / "fixture-footprint.json", {"roster-row": ["settings.json"]})
        return archive

    def test_native_defaults_require_both_exact_mixed_form_arrays(self):
        ctx = self.context("offline", "/socket")
        self.assertEqual(custody.admit(ctx, entry(CPU), BOOT)["mode"], "native-defaults")
        with self.assertRaisesRegex(RuntimeError, "active Eden fixture checkout"):
            custody.admit(ctx, entry([0, 1, 2, 0, 2]), BOOT)

    def test_eden_backup_requires_exact_bytes_of_same_active_lifecycle_seat(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            data = root / "checkout/data"
            run = root / "run"
            profile = str(run / "work/tt/nightly")
            raw = entry()
            archive = self.inventory(data, raw)
            ctx = self.context("offline", "/socket", profile=profile)
            ctx.runner.boot_directory = run
            ctx.runner.session_checks = custody.eden_checkout.EdenRowChecks(ctx.runner, data.parent, ctx.on)
            marker = {"instance": ctx.on, "session": str(data.parent), "token": "our-token"}
            write(run / "state/fixture-checkout.json", marker)
            lifecycle = {"instances": [{"key": ctx.on, "profile": profile}], "token": marker["token"],
                         "phase": "up", "claimed": True}
            write(run / "state/lifecycle.json", lifecycle)
            write(data / "eden.json", {"instance": ctx.on, "profile": profile, "owned_pids": [{"pid": 37}],
                                       "instances_path": str(run / "state/instances.json")})
            write(data / "startup-boot.json", {"boot": BOOT})
            self.assertEqual(custody.admit(ctx, raw, BOOT)["backend"], "eden")
            with self.assertRaisesRegex(RuntimeError, "another Eden seat or lifecycle"):
                custody.admit(ctx, raw, "0x456")
            for rejected in ({"token": "foreign"}, {"phase": "down"}, {"claimed": False}, {"release_pending": True},
                             {"instances": [{"key": ctx.on, "profile": "/foreign"}]}):
                with self.subTest(rejected=rejected):
                    write(run / "state/lifecycle.json", {**lifecycle, **rejected})
                    with self.assertRaisesRegex(RuntimeError, "another Eden seat or lifecycle"):
                        custody.admit(ctx, raw, BOOT)
            write(run / "state/lifecycle.json", lifecycle)
            archive.write_bytes(raw + b" ")
            with self.assertRaisesRegex(RuntimeError, "does not match the row entry bytes"):
                custody.admit(ctx, raw, BOOT)

    def test_switch_backup_requires_owned_pre_title_session_and_active_observer(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            run = root / "rig" / "boot-2"
            data = root / "data"
            raw = entry()
            self.inventory(data, raw)
            ctx = self.context("sw", "switch://seat")
            ctx.runner.boot_directory = run
            observer = SimpleNamespace(run=run, boot=BOOT)
            ctx.runner.session_checks = custody.console_rows.RowChecks(data, run, observer)
            journal = {"physical_identity": {"boot": BOOT}, "session_root": str(run.parent)}
            write(run / "journal.json", journal)
            stages = ["sd-only", "baseline", "launched", "ready-for-rows"]
            with patch.object(custody.switch_hw, "require_claim") as claim:
                write(root / "session-journal.json",
                      [{"stage": stage, "state": "verified"} for stage in stages])
                self.assertEqual(custody.admit(ctx, raw, BOOT)["backend"], "switch")
                claim.assert_called_once_with(run, journal)
                with self.assertRaisesRegex(RuntimeError, "another Switch boot or session"):
                    custody.admit(ctx, raw, "0x456")
                write(root / "session-journal.json",
                      [{"stage": stage, "state": "verified"} for stage in reversed(stages)])
                with self.assertRaisesRegex(RuntimeError, "pre-title physical backup"):
                    custody.admit(ctx, raw, BOOT)
                claim.side_effect = RuntimeError("foreign claim")
                with self.assertRaisesRegex(RuntimeError, "foreign claim"):
                    custody.admit(ctx, raw, BOOT)

    def test_terminal_checkout_requires_row_settings_footprint(self):
        ctx = self.context("offline", "/socket")
        ctx.runner.current_row["footprint"] = []
        with self.assertRaisesRegex(RuntimeError, "baseline footprint"):
            custody.admit(ctx, entry(), BOOT)
