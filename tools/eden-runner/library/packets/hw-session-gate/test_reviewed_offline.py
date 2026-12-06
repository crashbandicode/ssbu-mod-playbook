"""Offline boundary probes for the public ordinary-Smash row."""
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-recordings"), str(HERE.parent / "tr-smoke"),
                str(HERE.parent / "hw-roster"), str(HERE.parents[2])]
import film
import reviewed_offline as gate

PRESET = {"id": "ruleset_home", "index": "1", "label": "Home"}
ORIGINAL = {"preset": "Home", "style": "Stock", "stocks": 3, "clock": "7:00",
            "hazards": "Off", "stage": "Battlefield", "form": "normal"}
CARDS = [("ruleset_home", "Home"), ("ruleset_eu", "Europe"), ("ruleset_three", "First to 3"),
         ("ruleset_last", "Hidden")]


class StockControls(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.ctx = SimpleNamespace(row_dir=root / "row", on="offline", check_stop=Mock(), instance={},
                                   runner=SimpleNamespace(out=root, boot_directory=root, still_records={}))
        self.ctx.row_dir.mkdir()
        self.cards = list(CARDS)
        self.cursor = 0
        self.frame = 0
        self.presses = []
        self.ctx.shot = self.shot
        self.ctx.press = self.press
        self.ctx.call = Mock()

    def shot(self, name):
        path = self.ctx.row_dir / (name + ".png")
        path.write_bytes(b"test still")
        self.ctx.runner.still_records[str(path)] = {"status": "fresh"}
        return path

    def press(self, key, ms):
        self.presses.append(key)
        self.cursor += {"down": 1, "up": -1}.get(key, 0)
        self.assertIn(self.cursor, range(len(self.cards)))

    def ui(self, *args, **kwargs):
        focus, label = self.cards[self.cursor]
        self.frame += 1
        return SimpleNamespace(clock=("boot", self.frame, self.frame), values={
            "screen": "rules", "screen.context": "smash", "focus.source": "native", "input.owner": "native",
            "input.ready": "yes", "dialog": "none", "focus.id": focus, "focus.label": label,
            "focus.index": str(self.cursor + 1)})

    def attended(self, ctx, name, data):
        if name.startswith("stock-observation-"):
            facts = dict(data["required_facts"])
            action = data["witness_actions"][0]
            if data["witness"].startswith("ruleset-roster-"):
                edge = "top" if self.cursor == 0 else "bottom" if self.cursor == len(self.cards) - 1 else "card"
                facts.update(preset=self.cards[self.cursor][1], edge=edge)
                action = "observe" if edge == "bottom" else "down"
            reply = {"id": data["id"], "sha256": data["sha256"], "witness": data["witness"],
                     "facts": facts, "description": "Test observation", "press": action}
            response = name.replace("stock-observation-", "stock-response-") + ".json"
            (ctx.row_dir / response).write_text(json.dumps(reply))
        (ctx.row_dir / (name + ".json")).write_text(json.dumps(data))
        return data

    def drive_to_film(self, failure):
        """Supply the preceding accepted Load and stop on entry to the first bout."""
        shared = gate.shared
        for name, value in (("index_state", {}), ("take_paths", []), ("observe", self.ui()),
                            ("armed_library", {"index": {"bound_save": "ours"}, "files": {"saves/ours.json": "sha"}})):
            self.enterContext(patch.object(shared, name, return_value=value))
        counter = {"id": "load", "process_id": 1, "address": 123, "target": "on_load_request", "hits": 1}
        proof = {"transition": {"restored_poses": [[0, 0], [1, 0]],
                                "release_load": {"before": {**counter, "hits": 0}, "after": counter}},
                 "idle_clock": ["boot"], "before": {"bound_save": "ours", "files": {"saves/ours.json": "sha"}}}
        self.enter = self.enterContext(patch.object(gate.ReviewedRoute, "enter", autospec=True, side_effect=failure))
        qualify = Mock()
        try:
            gate.run(self.ctx, qualify_main=qualify, inventory={}, load_proof=proof,
                     load_counter=lambda ctx: {**counter, "state": "armed", "mode": "counters"})
        finally:
            qualify.assert_called_once_with()
            if self.enter.called:
                self.assertIsInstance(self.enter.call_args.args[0], gate.ReviewedRoute)
                self.assertIs(self.enter.call_args.args[0].ctx, self.ctx)

    def eden_recorder(self, statuses, dialogs):
        statuses, dialogs = iter(statuses), iter(dialogs)
        def reply(method, params):
            if method == "status":
                return next(statuses)
            if method == "ui.tree":
                self.assertEqual(params["target"], "QtSoftwareKeyboardDialog")
                return next(dialogs)
            return {}
        self.ctx.call.side_effect = reply
        @contextmanager
        def recorder(ctx, name, *, backend, **options):
            self.assertEqual((name, backend), ("ordinary-smash-bout-1", "native"))
            ctx.call("recording.start", {})
            try:
                yield Mock()
            finally:
                ctx.call("recording.stop", {})
        self.enterContext(patch.object(film, "fullscreen"))
        self.enterContext(patch.object(film, "take", recorder))

    def test_visible_keyboard_withholds_recording_start_before_first_bout(self):
        self.eden_recorder([{"modal": False}], [[{"class":"QtSoftwareKeyboardDialog", "visible":True}]])
        with self.assertRaisesRegex(gate.RecorderWithheld, "recording.start"):
            self.drive_to_film(AssertionError("bout entered behind keyboard"))
        self.enter.assert_not_called()
        self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list], ["status", "ui.tree"])

    def test_modal_during_unwind_preserves_bout_failure_and_withholds_stop(self):
        self.eden_recorder([{"modal": False}, {"modal": True}], [[], []])
        original = RuntimeError("bout interrupted")
        with self.assertRaises(RuntimeError) as caught:
            self.drive_to_film(original)
        self.assertIs(caught.exception, original)
        self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list],
                         ["status", "ui.tree", "recording.start", "status", "ui.tree"])
        record = json.loads((self.ctx.row_dir / "ordinary-smash-bout-1-recorder-withheld.json").read_bytes())
        self.assertIn("recording.stop", record["reason"])
        self.assertEqual(record["original_failure"], repr(original))

    def test_switch_starts_its_film_without_any_eden_requests(self):
        self.ctx.instance = {"socket": "switch://test", "hardware": True}
        self.ctx.call.side_effect = AssertionError("Eden call on Switch")
        self.enterContext(patch.object(film, "obs_stats", return_value={"source": "test capture"}))
        capture = self.enterContext(patch.object(film, "obs_take", return_value=nullcontext(Mock())))
        original = RuntimeError("stop before match")
        with self.assertRaises(RuntimeError) as caught:
            self.drive_to_film(original)
        self.assertIs(caught.exception, original)
        self.assertIs(capture.call_args.args[0], self.ctx)
        self.assertEqual(capture.call_args.args[1], "ordinary-smash-bout-1")
        self.ctx.call.assert_not_called()

    def test_single_context_entry_qualifies_main_before_a_new_match(self):
        refusal = RuntimeError("native Main not reached")
        with patch.object(gate, "leave_training", side_effect=refusal) as leave:
            with self.assertRaises(RuntimeError) as caught:
                gate.run(self.ctx)
        self.assertIs(caught.exception, refusal)
        leave.assert_called_once_with(self.ctx)
        self.assertEqual(self.presses, [])
        self.ctx.call.assert_not_called()

    def test_edit_requires_the_complete_pre_edit_roster(self):
        nav = gate.ReviewedRoute(self.ctx, Mock())
        with self.assertRaisesRegex(RuntimeError, "complete pre-edit native roster"):
            nav._reserve_ruleset()
        self.assertFalse(nav.baseline_path.exists())
        self.assertFalse(nav.ruleset_path.exists())
        self.assertEqual(self.presses, [])

    def baseline(self):
        nav = gate.ReviewedRoute(self.ctx, Mock())
        nav.boot, nav.rules_focus = "boot", PRESET.copy()
        nav.original.update(ORIGINAL)
        nav._begin()
        self.enterContext(patch.object(gate.stock.LocalSmashRoute, "_ui", side_effect=self.ui))
        self.enterContext(patch.object(gate.stock.routes, "BridgePickerIO"))
        self.enterContext(patch.object(gate.stock.routes, "_save", side_effect=self.attended))
        nav._challenge("original-preset-for-stage", ("rules",), ("observe",), {"preset": "Home"})
        nav._reserve_ruleset()
        self.assertEqual(self.presses, ["down"] * 3 + ["up"] * 3)
        saved = json.loads(nav.baseline_path.read_bytes())
        self.assertEqual([(c["focus"], c["label"]) for c in saved["roster"]["cards"]], CARDS)
        return nav

    def restoration(self):
        # The banner and hazards belong to separate attended checkpoints. Keep
        # both roster walks, their pad acknowledgements and the custody files real.
        base = gate.ReviewedRoute._challenge
        def checkpoint(nav, name, screens, actions, expected, **options):
            if name in ("restored-three-stock-banner", "restored-persisted-hazards"):
                return expected.copy()
            return base(nav, name, screens, actions, expected, **options)
        self.enterContext(patch.object(gate.ReviewedRoute, "_challenge", checkpoint))
        self.enterContext(patch.object(gate.ReviewedRoute, "_read", side_effect=self.ui))
        return self.enterContext(patch.object(gate.stock.LocalSmashRoute, "_rules", autospec=True))

    def test_normal_restore_returns_through_complete_native_roster(self):
        nav = self.baseline()
        edit = self.restoration()
        nav._restore_rules(self.ui())
        self.assertEqual(nav.roster_after["cards"], nav.roster_before["cards"])
        self.assertEqual(nav.roster_after["returned"]["values"]["focus.id"], PRESET["id"])
        edit.assert_called_once_with(nav, False)

    def test_pending_receipt_recovers_before_admission_or_match(self):
        nav = self.baseline()
        edit = self.restoration()
        qualify, inventory = Mock(), Mock()
        with self.assertRaisesRegex(RuntimeError, "interrupted row remains failed"):
            gate.run(self.ctx, qualify_main=qualify, inventory=inventory)
        self.assertEqual(edit.call_count, 1)
        self.assertEqual(edit.call_args.args[1:], (False,))
        self.assertEqual(edit.call_args.kwargs, {"recovery": True})
        restored = json.loads(nav.ruleset_path.read_bytes())
        self.assertEqual(restored["status"], "restored")
        self.assertEqual(self.presses, (["down"] * 3 + ["up"] * 3) * 2 + ["x"])
        qualify.assert_not_called()
        inventory.assert_not_called()

    def refuse_tail(self, replacement):
        nav = self.baseline()
        self.cards[-1] = replacement
        edit = self.restoration()
        qualify = Mock()
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "ruleset NOT restored"):
                gate.run(self.ctx, qualify_main=qualify)
        observed = json.loads((self.ctx.row_dir / "ruleset-observed-roster-after.json").read_bytes())
        self.assertEqual(observed["cards"][-1], {"index": 4, "focus": replacement[0], "label": replacement[1]})
        self.assertTrue(nav.refusal_path.is_file())
        self.assertEqual(json.loads(nav.ruleset_path.read_bytes())["status"], "not_restored")
        self.assertEqual(self.presses, ["down"] * 3 + ["up"] * 3 + ["down"] * 3)
        self.assertEqual(edit.call_count, 1)
        qualify.assert_not_called()

    def test_hidden_duplicate_stops_without_reopening_or_retrying_edit(self):
        self.refuse_tail(("ruleset_home", "Home"))

    def test_same_visible_title_with_changed_native_id_stops_without_another_edit(self):
        self.refuse_tail(("ruleset_changed", "Hidden"))
