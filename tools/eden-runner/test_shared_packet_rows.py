"""Shared packet dependency and fresh fighter callback regressions, entirely offline."""
import json
from pathlib import Path
import sys
import threading
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
PACKETS = HERE / "library/packets"
sys.path.insert(0, str(PACKETS / "tr-smoke"))
import course_io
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


class MirroredFile(unittest.TestCase):
    def test_514_only_establishes_absence_before_file_data(self):
        name = "layouts/layout-1-battlefield.json"
        missing = f"[Bridge] req file result=error reason=read name={name} error=Result code: 514 frame=12 wall=13"
        chunk = f"[Bridge] file_data name={name} seq=0 b64=YQ=="
        for lines in ([missing], [chunk, missing], [missing.replace("514", "5140")]):
            ctx = Mock()
            cursor = Mock(rotations=0)
            cursor.read.side_effect = [lines]
            with (self.subTest(lines=lines), patch.object(routes, "LogCursor", return_value=cursor),
                  patch.object(routes, "instance_path", return_value=Path("bridge.log")),
                  patch.object(routes, "_spool_file")):
                if lines == [missing]:
                    self.assertIsNone(course_io.file_bytes(ctx, name, missing_ok=True))
                else:
                    with self.assertRaises(RuntimeError):
                        course_io.file_bytes(ctx, name, missing_ok=True)
                cursor.close.assert_called_once()


class PreloadObservation(unittest.TestCase):
    def test_warm_change_is_sampled_while_pad_waits_for_release(self):
        sys.path.insert(0, str(PACKETS / "hw-roster"))
        self.addCleanup(sys.path.pop, 0)
        import preload
        started, observed = threading.Event(), threading.Event()
        ctx = Mock()

        def press(segment):
            self.assertEqual(segment, "cycle-cpu-100")
            started.set()
            if not observed.wait(2):
                raise AssertionError("polling began only after pad completion")

        frame = 10

        def positions(ctx, cap):
            nonlocal frame
            self.assertTrue(started.wait(2))
            frame += 1
            observed.set()
            return {"frame": frame, "positions": {0: {"kind": "8", "frame": str(frame)},
                                                  1: {"kind": "4", "frame": str(frame)}}}

        ctx.play.side_effect = press
        with patch.object(routes, "fenced_positions", side_effect=positions):
            trial = preload.measured(ctx, 3, 4, lambda cue: None)
        self.assertEqual([x["sample"]["frame"] for x in trial["observations"]], [11, 12])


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

    def test_default_roster_and_named_variants_keep_their_native_steps(self):
        family = PACKETS / "hw-roster"
        source = json.loads((family / "rows.json").read_bytes())
        original = {r["id"]: r for r in source["rows"]}
        optional = {key for key, row in original.items() if row.get("variant_of")}
        self.assertEqual(len(optional), 12)
        pins = PACKETS / "tr-smoke/card-pins.json"
        sha = json.loads(pins.read_bytes())["plugins"]["libtraining_rooms.nro"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, extra in enumerate((set(), {"form-olimar-cpu"}, optional)):
                plan = materialize.materialize(root / str(i), "sw", root, "1" * 40, sha,
                                               packet=family, pins=pins, variants=extra, hardware=True)
                expected = [key for key in original if key not in optional or key in extra]
                rows = plan["rows"]
                self.assertEqual([r["id"] for r in rows], expected)
                self.assertEqual([r["start"] for r in rows], [plan["start"], *(r["end"] for r in rows[:-1])])
                for row in rows:
                    self.assertEqual(row["steps"], original[row["id"]]["steps"])
                for key in optional:
                    self.assertTrue(set(original[key]["variant_of"]) <= set(expected))
            with self.assertRaisesRegex(ValueError, "Unknown variant"):
                materialize.materialize(root / "bad", "sw", root, "1" * 40, sha, packet=family,
                                        pins=pins, variants=["misspelled"])

    def test_eggs_reset_starts_after_idle_any_or_explicit_random(self):
        pins = PACKETS / "tr-smoke/card-pins.json"
        sha = json.loads(pins.read_bytes())["plugins"]["libtraining_rooms.nro"]
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for instance in ("sw", "offline"):
                for extra in ((), ("eggs-random",)):
                    plan = materialize.materialize(root / f"{instance}-{len(extra)}", instance, root,
                                                   "1" * 40, sha, packet=PACKETS / "hw-eggs", pins=pins,
                                                   variants=extra, hardware=instance == "sw")
                    rows = {r["id"]: r for r in plan["rows"]}
                    self.assertEqual("eggs-random" in rows, bool(extra))
                    prior = "eggs-random" if extra else "eggs-any"
                    self.assertEqual(rows["eggs-reset"]["start"], rows[prior]["end"])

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
