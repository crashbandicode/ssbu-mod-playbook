"""Verify native P1 arrow geometry on both observed display palettes."""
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

    def test_neutral_and_rectangle_have_no_triangle(self):
        self.assertIsNone(self.scene())
        self.assertIsNone(self.scene([(40, 50, (254, 49, 49), False)]))

    def test_two_real_shapes_are_ambiguous(self):
        self.assertIsNone(self.scene([(40, 50, (254, 49, 49), True),
                                      (80, 50, (254, 51, 51), True)]))


if __name__ == "__main__":
    unittest.main()
