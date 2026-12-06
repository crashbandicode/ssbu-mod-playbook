"""Shared Random/reset evidence must follow the same scoring disc through the reset."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import eggs_contact
import hw_eggs
import eggs_menu


class RandomReset(unittest.TestCase):
    def test_clear_refuses_inherited_or_changed_keys_before_review_inputs(self):
        from tempfile import TemporaryDirectory
        ctx = Mock()
        keys = [{"number": 0, "key": {"kind": 8, "slot": 0}}]
        with (TemporaryDirectory() as temp,
              patch.object(eggs_menu.routes, "fixture_directory", return_value=Path(temp)),
              patch.object(eggs_menu.smoke_common.editor, "state", return_value={"boot": "current"}),
              patch.object(eggs_menu, "rules", return_value={"selections": keys}),
              patch.object(eggs_menu, "select") as open_review):
            for owner in (None, ("earlier", keys), ("current", [{"number": 1}])):
                if owner:
                    from physical_bridge import atomic_json
                    atomic_json(Path(temp) / "eggs-owned-selections.json", {"boot": owner[0], "selections": owner[1]})
                with self.subTest(owner=owner), self.assertRaisesRegex(RuntimeError, "owned"):
                    eggs_menu.clear(ctx)
            open_review.assert_not_called()
            ctx.press.assert_not_called()

    def test_setup_refuses_unowned_selections_before_stopping_or_editing(self):
        ctx = Mock()
        keys = [{"number": 0}]
        with (patch.object(eggs_menu, "rules", return_value={"selections": keys}),
              patch.object(eggs_menu, "require_owned_selections", side_effect=RuntimeError("unowned")) as owned,
              patch.object(eggs_menu, "stop") as stop, patch.object(eggs_menu, "scalar") as scalar):
            with self.assertRaisesRegex(RuntimeError, "unowned"):
                eggs_menu.setup(ctx)
        owned.assert_called_once_with(ctx, keys)
        stop.assert_not_called()
        scalar.assert_not_called()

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
