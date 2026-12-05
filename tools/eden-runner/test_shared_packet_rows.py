"""Shared packet dependency and fresh fighter callback regressions, entirely offline."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
PACKETS = HERE / "library/packets"
sys.path.insert(0, str(PACKETS / "tr-smoke"))
import materialize
import routes


class PositionFence(unittest.TestCase):
    def reply(self, lines):
        cursor = Mock(rotations=0)
        cursor.read.side_effect = [lines]
        ctx = Mock()
        with (patch.object(routes, "instance_path", return_value=Path("bridge.log")),
              patch.object(routes, "LogCursor", return_value=cursor),
              patch.object(routes, "_spool_file") as send):
            try:
                return routes.fenced_positions(ctx)
            finally:
                send.assert_called_once_with(ctx, "diag-pos.req", b"")
                cursor.close.assert_called_once()

    def test_ignores_prior_and_older_callbacks(self):
        reply = self.reply(["[TrainingRooms] state pos entry=0 frame=50 kind=0",
                            "[Bridge] req pos result=ok entries=0x3 frame=51",
                            "[TrainingRooms] state pos entry=1 frame=49 kind=0",
                            "[TrainingRooms] state pos entry=1 frame=51 kind=2",
                            "[TrainingRooms] state pos entry=0 frame=52 kind=8"])
        self.assertEqual(reply["frame"], 51)
        self.assertEqual([reply["positions"][i]["kind"] for i in (0, 1)], ["8", "2"])

    def test_missing_seat_or_overlapping_request_cannot_satisfy_a_step(self):
        for lines in (["[Bridge] req pos result=ok entries=0x1 frame=51"],
                      ["[Bridge] req pos result=ok entries=0x3 frame=51",
                       "[TrainingRooms] state pos entry=0 frame=51 kind=8",
                       "[Bridge] req pos result=ok entries=0x3 frame=52"]):
            with self.subTest(lines=lines), self.assertRaises(RuntimeError):
                self.reply(lines)


class FamilyBinding(unittest.TestCase):
    def test_same_steps_and_dependencies_on_both_backends(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            family = PACKETS / "hw-roster"
            pins = PACKETS / "tr-smoke/card-pins.json"
            sha = json.loads(pins.read_bytes())["plugins"]["libtraining_rooms.nro"]
            plans = []
            for instance in ("offline", "sw"):
                out = root / instance
                plans.append(materialize.materialize(out, instance, root, "1" * 40, sha,
                                                     packet=family, pins=pins, hardware=instance == "sw"))
                for rel in json.loads((family / "dependencies.json").read_bytes())["tr-smoke"]:
                    self.assertEqual((out / rel).read_bytes(), (PACKETS / "tr-smoke" / rel).read_bytes())
            self.assertEqual([r["steps"] for r in plans[0]["rows"]], [r["steps"] for r in plans[1]["rows"]])

    def test_rejects_dependency_outside_packet(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            family = root / "source"
            family.mkdir()
            (family / "rows.json").write_bytes((PACKETS / "hw-roster/rows.json").read_bytes())
            (family / "dependencies.json").write_text('{"tr-smoke":["../hw-roster/roster.py"]}')
            pins = PACKETS / "tr-smoke/card-pins.json"
            sha = json.loads(pins.read_bytes())["plugins"]["libtraining_rooms.nro"]
            with self.assertRaisesRegex(ValueError, "dependency"):
                materialize.materialize(root/"bound", "offline", root, "1"*40, sha, packet=family, pins=pins)
