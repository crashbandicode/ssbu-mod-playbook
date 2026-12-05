"""The physical Juggler witnesses separate neutral landings from player hits."""
from pathlib import Path
import sys
import unittest

packet = Path(__file__).resolve().parent
sys.path[:0] = [str(packet), str(packet.parent / "tr-smoke"), str(packet.parents[2])]
from hw_juggler import landed, positive_contact


class JugglerWitnesses(unittest.TestCase):
    def test_idle_landing_requires_zero_hits_and_measured_airtime(self):
        state = dict(phase="result", attempts="1", hits="0", best="19",
                     **{"last.outcome":"landed", "attempt.frames":"19"})
        self.assertTrue(landed(state))
        for key, value in (("phase","live"), ("attempts","0"), ("hits","2"), ("last.outcome","ko"),
                           ("attempt.frames","0"), ("best","0")):
            self.assertFalse(landed({**state, key:value}))

    def test_hit_and_damage_must_share_the_launched_attempt(self):
        live = {"phase":"live", "attempts":"2", "hits":"0"}
        after = {**live, "hits":"2"}
        pair = {"positions":{0:{"kind":"8"}, 1:{"kind":"2", "dmg":"64.536"}}}
        self.assertTrue(positive_contact(live, after, pair))
        self.assertFalse(positive_contact(live, {**after,"attempts":"3"}, pair))
        self.assertFalse(positive_contact(live, {**after,"hits":"0"}, pair))
        pair["positions"][1]["dmg"] = "60"
        self.assertFalse(positive_contact(live, after, pair))
