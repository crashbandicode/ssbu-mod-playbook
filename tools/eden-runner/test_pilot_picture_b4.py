"""Exact viewport and crop checks for the CPU Pilot page."""
import hashlib
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image


PACKET = Path(__file__).resolve().parent / "library" / "packets" / "hw-recordings"
sys.path.insert(0, str(PACKET))

import pilot_picture_b4 as page


class PilotPictureReferences(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.ctx = SimpleNamespace(row_dir=self.directory)
        self.registration = page.REFERENCES[(1280, 720)]
        self.offset = self.registration["panel"][:2]

    def fixture(self, state):
        name, _ = self.registration["states"][state]
        with Image.open(PACKET / "refs" / name) as reference:
            frame = Image.new("RGB", (1280, 720))
            frame.paste(reference, self.offset)
        return frame

    def view(self, image, *, native_page="cpu-pilot"):
        shot = self.directory / "pilot.png"
        image.save(shot)
        return SimpleNamespace(page=native_page, shot=shot,
                               still={"sha256": hashlib.sha256(shot.read_bytes()).hexdigest()})

    def test_both_registered_values_match_exactly(self):
        for value, other in (("Player", "CPU"), ("CPU", "Player")):
            with self.subTest(value=value):
                view = self.view(self.fixture(value))
                with patch.object(page, "save") as save:
                    self.assertEqual(page.require_page(self.ctx, value, view), view.still)
                    receipt = save.call_args.args[-1]
                    self.assertEqual(receipt["viewport"], (1280, 720))
                    self.assertEqual(receipt["observed"], value)
                    self.assertTrue(all(receipt["exact_crops"][value].values()))
                    self.assertFalse(receipt["exact_crops"][other]["value"])
                with self.assertRaisesRegex(RuntimeError, f"required {other}, read {value}"):
                    page.require_page(self.ctx, other, view)

    def test_a_single_changed_pixel_in_each_crop_refuses(self):
        for region, (left, top, _, _) in self.registration["regions"].items():
            with self.subTest(region=region):
                frame = self.fixture("Player")
                point = (left + self.offset[0], top + self.offset[1])
                red, green, blue = frame.getpixel(point)
                frame.putpixel(point, (red ^ 1, green, blue))
                with patch.object(page, "save") as save:
                    with self.assertRaisesRegex(RuntimeError, "required Player, read None"):
                        page.require_page(self.ctx, "Player", self.view(frame))
                    self.assertFalse(save.call_args.args[-1]["exact_crops"]["Player"][region])

    def test_no_resize_or_reference_fallback_for_unregistered_viewport(self):
        for size in ((1920, 1080), (1280, 674)):
            with self.subTest(size=size):
                frame = self.fixture("CPU").resize(size, Image.Resampling.NEAREST)
                with self.assertRaisesRegex(RuntimeError, f"viewport {size[0]}x{size[1]}"):
                    page.require_page(self.ctx, "CPU", self.view(frame))

    def test_fails_closed_for_wrong_page_or_still_digest(self):
        frame = self.fixture("CPU")
        with self.assertRaisesRegex(RuntimeError, "observed stages"):
            page.require_page(self.ctx, "CPU", self.view(frame, native_page="stages"))
        view = self.view(frame)
        view.still["sha256"] = "b" * 64
        with self.assertRaisesRegex(RuntimeError, "still changed"):
            page.require_page(self.ctx, "CPU", view)

    def test_changed_reference_digest_and_duplicate_values_are_rejected(self):
        states = self.registration["states"]
        cpu_name, _ = states["CPU"]
        with patch.dict(states, {"CPU": (cpu_name, "b" * 64)}):
            with self.assertRaisesRegex(RuntimeError, "reference digest changed"):
                page.require_page(self.ctx, "Player", self.view(self.fixture("Player")))
        with patch.dict(states, {"CPU": states["Player"]}):
            with self.assertRaisesRegex(RuntimeError, "do not distinguish"):
                page.require_page(self.ctx, "Player", self.view(self.fixture("Player")))


if __name__ == "__main__":
    unittest.main()
