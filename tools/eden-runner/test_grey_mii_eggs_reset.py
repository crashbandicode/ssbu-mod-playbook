"""Native pad witnesses for the grey Mii tile and the live Eggs reset."""
import json
import sys
import unittest
from contextlib import ExitStack, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), *(str(HERE/"library/packets"/name) for name in ("hw-eggs", "hw-roster", "tr-smoke"))]
import hw_eggs
import roster
import routes


class GreyAndReset(unittest.TestCase):
    def test_mii_path_checks_every_actual_tile(self):
        for path, correct in (([82,83,85,86], True), ([82,83,84,85], False)):
            with self.subTest(path=path), ExitStack() as stack:
                ctx = Mock()
                reads = [{"editor.sel": str(n), "ack": str(i)} for i, n in enumerate(path)]
                def menu(ctx, **fields):
                    value = reads.pop(0)
                    if "editor.sel" in fields and int(value["editor.sel"]) != fields["editor.sel"]:
                        raise RuntimeError("wrong tile")
                    return value
                stack.enter_context(patch.object(roster, "menu", side_effect=menu))
                stack.enter_context(patch.object(roster, "touch"))
                stack.enter_context(patch.object(roster, "cell", return_value=reads.pop(0)))
                if correct:
                    self.assertEqual(roster.grey_visits(ctx), path)
                else:
                    with self.assertRaises(RuntimeError):
                        roster.grey_visits(ctx)

    def test_live_reset_requires_a_real_point_and_a_live_successor(self):
        data = {"game":"eggs","phase":"live","step":"disc_target","score":"1"}
        for score, phase, expected in (("0", "live", True),("1","live",False),("0","idle",False)):
            with self.subTest(score=score, phase=phase), ExitStack() as stack:
                ctx = Mock()
                samples = [data, {**data, "score":score, "phase":phase}]
                if expected:
                    samples.append(dict(samples[-1]))
                def read(ctx, **want):
                    current = samples.pop(0)
                    if any(str(w)!=current.get(k) for k,w in want.items()):
                        raise RuntimeError("live scoring condition differs")
                    return current
                stack.enter_context(patch.object(hw_eggs, "see", side_effect=read))
                owned = stack.enter_context(patch.object(hw_eggs, "require_owned_round"))
                stack.enter_context(patch.object(hw_eggs, "settle", return_value={"frame": 220}))
                stack.enter_context(patch.object(routes, "fenced_positions", side_effect=[{"frame": 100}, {"frame": 190}]))
                play = stack.enter_context(patch.object(routes, "play"))
                if expected:
                    after = hw_eggs.live_disc_reset(ctx, Mock())
                    self.assertEqual(after["after"]["score"], "0")
                else:
                    with self.assertRaises(RuntimeError):
                        hw_eggs.live_disc_reset(ctx, Mock())
                play.assert_called_once_with(ctx, "reset-lra")
                owned.assert_called_once_with(ctx, data)

    def test_original_reset_segment_identity(self):
        path, sha, _ = routes.macro_file("reset-lra")
        self.assertEqual(sha, "54e917aa28b0af97505e73a53fa991d3f79ed597b79ae8bc07f364c5fc6dbdd7")
        self.assertEqual([(e["frame"],e["buttons"]) for e in json.loads(path.read_bytes())["events"]],
                         [(0,64),(1,193),(5,0)])

    def test_no_reset_input_from_zero(self):
        ctx = Mock()
        with patch.object(hw_eggs, "see", side_effect=RuntimeError("Expected live score 1")), patch.object(routes, "play") as play:
            with self.assertRaisesRegex(RuntimeError, "score 1"):
                hw_eggs.live_disc_reset(ctx, Mock())
        play.assert_not_called()

    def test_reset_standalone_earns_the_point_and_live_continuation_preserves_it(self):
        for game, phase, independent in (("none","idle",True),("eggs","live",False)):
            with self.subTest(game=game), ExitStack() as stack:
                def stub(obj, name, **kw):
                    return stack.enter_context(patch.object(obj, name, **kw))
                ctx = Mock()
                data = {"sha256":"original", "file":{"menu":{"lra_reset":[1,0]}}}
                stub(hw_eggs, "settings", return_value=data)
                stub(hw_eggs, "see", side_effect=[{"game":game,"phase":phase},{"game":"none","phase":"idle"}])
                stub(hw_eggs, "rules", return_value={"options":{"random": True}, "selections":[
                     {"number":n,"key":{"kind":8,"slot":n,"part":0}} for n in (0,1)]})
                stub(hw_eggs.common.film, "fullscreen")
                stub(hw_eggs.common.film, "take", return_value=nullcontext(Mock()))
                for name in ("setup","choose_trace","options"): stub(hw_eggs, name)
                owned = stub(hw_eggs, "require_owned_selections")
                scorer=stub(hw_eggs,"disc")
                reset=stub(hw_eggs,"live_disc_reset")
                stop=stub(hw_eggs,"stop")
                stub(hw_eggs.common,"save",side_effect=lambda ctx,name,data:data)
                proof=hw_eggs.reset(ctx)
                owned.assert_called_once_with(ctx, hw_eggs.rules.return_value["selections"])
                self.assertEqual(scorer.call_count, int(independent))
                reset.assert_called_once()
                stop.assert_called_once_with(ctx)
                self.assertEqual(proof["before_reset_sha256"], proof["after_reset_sha256"])
