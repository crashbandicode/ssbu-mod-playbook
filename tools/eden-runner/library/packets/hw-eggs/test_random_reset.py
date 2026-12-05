"""Shared Random/reset evidence must follow the same scoring disc through the reset."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import eggs_contact
import hw_eggs


class RandomReset(unittest.TestCase):
    def test_first_evidence_comes_from_the_spawn_that_scored(self):
        ctx = Mock()
        ctx.shot.side_effect = lambda name: Path(name + ".png")
        player = {"x": "0", "y": "0", "situation": "0"}
        score = [{"score": "0"}, {"score": "1"}, {"score": "1"}]
        with (patch.object(eggs_contact, "start"), patch.object(eggs_contact, "stop"),
              patch.object(eggs_contact, "settle", return_value={"positions": {0: player}}),
              patch.object(eggs_contact, "descend_platform", return_value=player),
              patch.object(eggs_contact, "floor_disc", side_effect=[None, 20]),
              patch.object(eggs_contact, "walk", return_value=player),
              patch.object(eggs_contact, "see", side_effect=score),
              patch.object(eggs_contact.routes, "gameplay_button", return_value="a"),
              patch.object(eggs_contact.time, "sleep")):
            data = {}
            eggs_contact.disc(ctx, data, Mock())
        self.assertEqual(data["first_capture"], "spawn-1.png")
        self.assertEqual(data["next_capture"], "settled-successor.png")

    def test_zero_point_picture_uses_the_settled_live_game(self):
        calls = []
        ctx = Mock()
        ctx.shot.side_effect = lambda name: calls.append(("shot", name)) or Path(name + ".png")
        def state(_ctx, **expected):
            calls.append(("read", expected))
            return expected
        def settled(_ctx):
            calls.append(("settle", None))
            return {"frame": 401}
        with (patch.object(hw_eggs, "see", side_effect=state),
              patch.object(hw_eggs, "settle", create=True, side_effect=settled),
              patch.object(hw_eggs.routes, "fenced_positions", side_effect=[{"frame": 100}, {"frame": 170}]),
              patch.object(hw_eggs.routes, "play", side_effect=lambda *_: calls.append(("reset", None)))):
            data = hw_eggs.live_disc_reset(ctx, Mock())
        self.assertEqual([name for name, _ in calls], ["read", "reset", "read", "settle", "read", "shot"])
        self.assertEqual(calls[-2][1], {"game":"eggs", "phase":"live", "step":"disc_target", "score":0})
        self.assertEqual(data["settled_positions"]["frame"], 401)


if __name__ == "__main__":
    unittest.main()
