"""Focused release-log checks for the queued fighter-group row."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

packets = Path(__file__).parent / "library/packets"
sys.path[:0] = [str(packets / "hw-roster"), str(packets / "tr-smoke")]
import queued_group_b4 as row


START = "[GroupSwap] background build owner=0 group=4 kinds=[4b, 4c] special=Pair mii=None"
QUEUE = "[CharacterRoster] queued owner=0 entry=0x1234 epoch=1 selection=Cycle"
BUILT = "[GroupSwap] background built owner=0 group=4 ok=true reason=ready kinds=[4b, 4c]"
ATTACH = "[GroupSwap] attach owner=0 group=4 member=0 kinds=[4b, 4c] dispatch=[0, 0]"
SWAP = "[GroupSwap] swap owner=0 kind=0x4b request_to_ready_us=100000"


def signed(*events):
    return [f"{200 + i} #{100 + i} {event}" for i, event in enumerate(events)]


class QueuedGroupTests(unittest.TestCase):
    def test_group_swap_follows_the_other_default_rows(self):
        plan = json.loads((packets / "hw-roster/rows.json").read_bytes())
        defaults = [entry for entry in plan["rows"] if not entry.get("variant_of")]
        prior, last = defaults[-2:]
        self.assertEqual(last["id"], "fighters-queued-group-swap")
        self.assertEqual(last["start"], prior["end"])

    def test_one_causally_ordered_request_on_the_built_pair(self):
        events = signed(START, QUEUE, BUILT, ATTACH, SWAP)
        result = row.causal_swap(events)
        self.assertEqual(result["group"], 4)
        self.assertEqual(result["lines"], events)

    def test_controls_cannot_pass(self):
        invalid = (
            (QUEUE, START, BUILT, ATTACH, SWAP),
            (START, BUILT, QUEUE, ATTACH, SWAP),
            (START, QUEUE, QUEUE, BUILT, ATTACH, SWAP),
            (START, QUEUE, BUILT.replace("ok=true", "ok=false"), ATTACH, SWAP),
            (START, QUEUE, BUILT, ATTACH.replace("group=4", "group=5"), SWAP),
            (START, QUEUE, BUILT, ATTACH.replace("kinds=[4b, 4c]", "kinds=[4b]"), SWAP),
            (START, QUEUE.replace("owner=0", "owner=1"), BUILT, ATTACH, SWAP),
            (START, QUEUE, BUILT, ATTACH, SWAP.replace("kind=0x4b", "kind=0x4c")),
        )
        for events in invalid:
            with self.subTest(events=events), self.assertRaises(RuntimeError):
                row.causal_swap(signed(*events))

    def test_sequence_and_native_time_must_agree(self):
        events = signed(START, QUEUE, BUILT, ATTACH, SWAP)
        for replacement in ("203 #101", "201 #103"):
            modified = [*events]
            modified[3] = modified[3].replace("203 #103", replacement)
            with self.subTest(replacement=replacement), self.assertRaises(RuntimeError):
                row.causal_swap(modified)

    def test_same_file_and_checked_single_rotation(self):
        prefix = b"150 #10 prior line\n"
        appended = b"160 #11 later line\n"
        next_file = b"170 #12 newest line\n"
        self.assertEqual(row.fresh_lines(prefix, prefix + appended), ["160 #11 later line"])
        self.assertEqual(row.fresh_lines(prefix, next_file, prefix + appended),
                         ["160 #11 later line", "170 #12 newest line"])
        with self.assertRaises(RuntimeError):
            row.fresh_lines(prefix, next_file, appended)


class QueuedGroupCheckoutTests(unittest.TestCase):
    def test_restore_qualifies_boot_before_any_menu_writes(self):
        ctx = Mock()
        proof = {}
        with patch.object(row.routes, "tr_close") as tr_close, patch.object(
            row.roster, "state", side_effect=RuntimeError("boot changed")
        ) as state, patch.object(row.roster, "pick") as pick, patch.object(
            row.roster, "restore_lists"
        ) as restore_lists, patch.object(row.roster, "swapping") as swapping:
            with self.assertRaisesRegex(RuntimeError, "boot changed"):
                row.restore(ctx, "boot-a", b"", {}, [8, 2], proof)
            state.assert_called_once_with(ctx, "ssbu.ui", boot="boot-a", screen="training")
            tr_close.assert_not_called()
            pick.assert_not_called()
            restore_lists.assert_not_called()
            swapping.assert_not_called()
        ctx.call.assert_called_once_with("input.reset", {})

    def test_restore_reselects_pikachu_if_only_the_saved_selector_changed(self):
        ctx = Mock()
        original = {"player_character": [0, 1], "player_roster": [], "cpu_roster": [],
                    "trio_practice": [1, 0]}
        baseline = json.dumps({"menu": original}).encode()
        after_mario = json.dumps({"menu": {**original, "player_character": [1, 0]}}).encode()
        with (patch.object(row.roster, "state"), patch.object(row.routes, "tr_close"),
              patch.object(row, "qualify"), patch.object(row.routes, "fenced_positions"),
              patch.object(row.roster, "kinds", return_value=[8, 2]),
              patch.object(row.roster, "settings", side_effect=[after_mario, baseline]),
              patch.object(row.roster, "pick") as pick, patch.object(row.roster, "swapping"),
              patch.object(row.roster, "restore_lists") as lists,
              patch.object(row.roster, "evidence_end") as verify):
            proof = {}
            row.restore(ctx, "boot-a", baseline, original, [8, 2], proof)
            pick.assert_called_once_with(ctx, 0, row.P1)
            lists.assert_not_called()
            verify.assert_called_once_with(ctx, baseline, proof)

    def test_interruption_releases_pad_without_menu_actions(self):
        ctx = Mock()
        ctx.check_stop.side_effect = KeyboardInterrupt
        with patch.object(row.routes, "tr_close") as tr_close:
            with self.assertRaises(KeyboardInterrupt):
                row.restore(ctx, "boot-a", b"", {}, [8, 2], {})
        ctx.call.assert_called_once_with("input.reset", {})
        tr_close.assert_not_called()
