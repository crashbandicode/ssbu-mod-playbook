"""Verify native P1 arrow geometry on both observed display palettes."""
from PIL import Image
from pathlib import Path
import sys
import unittest

packet = Path(__file__).resolve().parent
sys.path[:0] = [str(packet), str(packet.parent / "tr-smoke"), str(packet.parents[2])]
from eggs_contact import player_tag_center


class PlayerTagTest(unittest.TestCase):
    width = 160
    height = 120

    def scene(self, shapes=()):
        pixels = bytearray(self.width * self.height * 3)
        for left, top, color, triangle in shapes:
            for y in range(10):
                inset = y if triangle else 0
                start = ((top + y) * self.width + left + inset) * 3
                row = bytes(color) * (19 - 2 * inset)
                pixels[start:start + len(row)] = row
        return player_tag_center(bytes(pixels), self.width, self.height)

    def test_both_native_palettes_have_the_same_center(self):
        for color in ((254, 49, 49), (254, 51, 51)):
            with self.subTest(color=color):
                self.assertEqual(self.scene([(40, 50, color, True)]), (49, 53, 19))

    def test_observed_raster_crops_and_empty_control(self):
        # Source RGB crops with noncandidate colors blacked out. Each 64 px cell is one
        # of the 14 observed spawns, followed by the earlier scored donor and an empty control.
        with Image.open(packet / "test_p1_tag_rasters.png") as sheet:
            for i in range(16):
                with self.subTest(cell=i):
                    x, y = i % 4 * 64, i // 4 * 64
                    cell = sheet.crop((x, y, x+64, y+64))
                    found = player_tag_center(cell.tobytes(), 64, 64)
                    if i == 15:
                        self.assertIsNone(found)
                    else:
                        self.assertEqual(found[0] if found else None, 33 if i in (4, 6) else 32)
            two = Image.new("RGB", (128,64))
            doubled = sheet.crop((128,0,192,64))
            two.paste(doubled, (0,0))
            two.paste(doubled, (64,0))
            self.assertIsNone(player_tag_center(two.tobytes(), *two.size))

    def test_neutral_and_rectangle_have_no_triangle(self):
        self.assertIsNone(self.scene())
        self.assertIsNone(self.scene([(40, 50, (254, 49, 49), False)]))

    def test_two_real_shapes_are_ambiguous(self):
        self.assertIsNone(self.scene([(40, 50, (254, 49, 49), True),
                                      (80, 50, (254, 51, 51), True)]))


if __name__ == "__main__":
    unittest.main()
