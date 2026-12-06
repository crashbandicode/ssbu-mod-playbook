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
STOCK_TREE = [{"id": "main", "class": "MainWindow", "window": "main", "visible": True},
              {"id": "guest", "class": "GRenderWindow", "window": "main", "visible": True}]
KEYBOARD = {"id": "keyboard", "class": "QtSoftwareKeyboardDialog", "visible": True}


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
                status = next(statuses)
                if isinstance(status, Exception):
                    raise status
                return status
            if method == "ui.tree":
                if "target" in params:
                    # The named lookup on stock Main returned this RPC error.
                    raise RuntimeError({"code": "unknown_target", "message": "Target is absent or ambiguous"})
                self.assertEqual(params, {"visible_only": True})
                tree = next(dialogs)
                if isinstance(tree, Exception):
                    raise tree
                return tree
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

    def test_stock_main_allows_recorder_after_one_whole_visible_tree_read(self):
        action = {"id": "action", "class": "QAction", "associated": [], "visible": True}
        shortcut = {"id": "shortcut", "class": "QShortcut", "window": "", "autorepeat": True, "visible": False}
        self.eden_recorder([{"modal": False}], [[*STOCK_TREE, action, shortcut]])
        gate.StockRecorder(self.ctx).call("recording.start", {})
        self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list],
                         ["status", "ui.tree", "recording.start"])

    def test_multiple_visible_keyboards_withhold_recorder(self):
        self.eden_recorder([{"modal": False}], [[*STOCK_TREE, KEYBOARD, {**KEYBOARD, "id": "second"}]])
        with self.assertRaisesRegex(gate.RecorderWithheld, "recording.stop"):
            gate.StockRecorder(self.ctx).call("recording.stop", {})
        self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list], ["status", "ui.tree"])

    def test_unreadable_visible_tree_withholds_recorder(self):
        for tree in (RuntimeError("ui.tree read failed"), None, [{}], [None]):
            with self.subTest(tree=tree):
                self.ctx.call.reset_mock()
                self.eden_recorder([{"modal": False}], [tree])
                with self.assertRaisesRegex(gate.RecorderWithheld, "recording.start"):
                    gate.StockRecorder(self.ctx).call("recording.start", {})
                self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list], ["status", "ui.tree"])

    def test_partial_visible_tree_withholds_recorder(self):
        for tree in ([], STOCK_TREE[:1], STOCK_TREE[1:],
                     [*STOCK_TREE, {"id": "edit", "class": "QLineEdit", "window": "absent", "visible": True}],
                     [*STOCK_TREE, {"id": "other", "class": "QWidget", "visible": True}],
                     [*STOCK_TREE, {"id": "other", "class": "QWidget", "window": "main", "visible": False}],
                     [*STOCK_TREE, {"id": "other", "class": "QWidget"}],
                     [*STOCK_TREE, {"id": "other", "class": "QWidget", "visible": 1}],
                     [*STOCK_TREE, {"id": "other", "class": "", "visible": True}],
                     [*STOCK_TREE, {**KEYBOARD, "visible": False}]):
            with self.subTest(tree=tree):
                self.ctx.call.reset_mock()
                self.eden_recorder([{"modal": False}], [tree])
                with self.assertRaisesRegex(gate.RecorderWithheld, "recording.start"):
                    gate.StockRecorder(self.ctx).call("recording.start", {})
                self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list], ["status", "ui.tree"])

    def test_failed_status_during_unwind_preserves_bout_failure(self):
        self.eden_recorder([{"modal": False}, OSError("status read failed")], [STOCK_TREE])
        original = RuntimeError("bout interrupted")
        with self.assertRaises(RuntimeError) as caught:
            self.drive_to_film(original)
        self.assertIs(caught.exception, original)
        record = json.loads((self.ctx.row_dir / "ordinary-smash-bout-1-recorder-withheld.json").read_bytes())
        self.assertIn("recording.stop", record["reason"])
        self.assertEqual(record["original_failure"], repr(original))
        self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list],
                         ["status", "ui.tree", "recording.start", "status"])

    def test_visible_keyboard_withholds_recording_start_before_first_bout(self):
        self.eden_recorder([{"modal": False}], [[*STOCK_TREE, KEYBOARD]])
        with self.assertRaisesRegex(gate.RecorderWithheld, "recording.start"):
            self.drive_to_film(AssertionError("bout entered behind keyboard"))
        self.enter.assert_not_called()
        self.assertEqual([c.args[0] for c in self.ctx.call.call_args_list], ["status", "ui.tree"])

    def test_modal_during_unwind_preserves_bout_failure_and_withholds_stop(self):
        self.eden_recorder([{"modal": False}, {"modal": True}], [STOCK_TREE, STOCK_TREE])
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
        # the native roster walks, their pad acknowledgements and the custody files real.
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
        self.assertEqual(self.presses, (["down"] * 3 + ["up"] * 3) * 3 + ["x"])
        qualify.assert_not_called()
        inventory.assert_not_called()

    def refuse_foreign_identity(self, change):
        nav = self.baseline()
        change(self.cards)
        edit = self.restoration()
        qualify = Mock()
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "ruleset NOT restored"):
                gate.run(self.ctx, qualify_main=qualify)
        observed = json.loads((self.ctx.row_dir / "ruleset-observed-roster-before-restore.json").read_bytes())
        self.assertEqual([(c["focus"], c["label"]) for c in observed["cards"]], self.cards)
        self.assertTrue(nav.refusal_path.is_file())
        self.assertEqual(json.loads(nav.ruleset_path.read_bytes())["status"], "not_restored")
        self.assertNotIn("x", self.presses)
        edit.assert_not_called()
        qualify.assert_not_called()

    def test_duplicate_owned_card_stops_before_any_restore_edit(self):
        self.refuse_foreign_identity(lambda cards: cards.__setitem__(-1, ("ruleset_home", "Home")))

    def test_moved_owned_card_keeps_both_inventories_without_edit(self):
        self.refuse_foreign_identity(lambda cards: cards.reverse())

    def test_renamed_owned_card_keeps_both_inventories_without_edit(self):
        self.refuse_foreign_identity(lambda cards: cards.__setitem__(0, ("ruleset_renamed", "Renamed")))

    def test_foreign_fourth_card_is_reported_and_only_owned_card_can_be_restored(self):
        nav = self.baseline()
        self.cards[-1] = ("ruleset_changed", "Hidden")
        self.cursor = 2
        edit = self.restoration()
        def restore_owned(route, first, *, recovery):
            self.assertTrue(recovery)
            self.assertFalse(first)
            self.assertEqual(self.ui().values["focus.id"], PRESET["id"])
            proof = json.loads((self.ctx.row_dir / "ruleset-full-roster-before-restore.json").read_bytes())
            self.assertEqual(proof["cards"][-1]["focus"], "ruleset_changed")
        edit.side_effect = restore_owned
        with self.assertRaisesRegex(RuntimeError, "other Rules cards changed"):
            gate.run(self.ctx, qualify_main=Mock())
        with self.assertRaisesRegex(RuntimeError, "retain original native roster refusal"):
            gate.run(self.ctx, qualify_main=Mock())
        edit.assert_called_once()
        diff = json.loads((self.ctx.row_dir / "ruleset-roster-differences-after.json").read_bytes())
        self.assertEqual([(d["index"], d["before"]["focus"], d["live"]["focus"]) for d in diff],
                         [(4, "ruleset_last", "ruleset_changed")])
        self.assertEqual(self.cards[-1], ("ruleset_changed", "Hidden"))
        self.assertTrue(nav.refusal_path.is_file())

    def refuse_wrong_setting(self, checkpoint, field, value, expected_edit_openings):
        nav = self.baseline()
        self.enterContext(patch.object(gate.ReviewedRoute, "_read", side_effect=self.ui))
        def changed_picture(ctx, name, data):
            result = self.attended(ctx, name, data)
            if name.startswith("stock-observation-") and data["witness"] == checkpoint:
                path = ctx.row_dir / (name.replace("stock-observation-", "stock-response-") + ".json")
                response = json.loads(path.read_bytes())
                response["facts"][field] = value
                path.write_text(json.dumps(response))
            return result
        self.enterContext(patch.object(gate.stock.routes, "_save", side_effect=changed_picture))
        for _ in range(2):
            with self.assertRaisesRegex(RuntimeError, "ruleset NOT restored"):
                gate.run(self.ctx, qualify_main=Mock())
        self.assertEqual(self.presses.count("x"), expected_edit_openings)
        self.assertFalse(set(self.presses) - {"up", "down", "x"})
        self.assertTrue(nav.refusal_path.is_file())
        self.assertFalse((self.ctx.row_dir / "ruleset-restoration.json").exists())

    def test_written_settings_are_witnessed_before_one_owned_save(self):
        nav = self.baseline()
        real_rules = gate.stock.LocalSmashRoute._rules
        edit = self.restoration()
        edit.side_effect = real_rules
        self.enterContext(patch.object(gate.ReviewedRoute, "_keyboard"))
        with self.assertRaisesRegex(RuntimeError, "interrupted row remains failed"):
            gate.run(self.ctx, qualify_main=Mock())
        observations = [json.loads(path.read_bytes()) for path in self.ctx.row_dir.glob("stock-observation-*.json")]
        observations.sort(key=lambda entry: entry["index"])
        names = [entry["witness"] for entry in observations]
        self.assertLess(names.index("ruleset-roster-before-restore-04"), names.index("restore-preset"))
        self.assertLess(names.index("restore-preset"), names.index("inspect-written-hazards"))
        self.assertLess(names.index("inspect-written-hazards"), names.index("restore-hazards"))
        self.assertLess(names.index("restore-save"), names.index("ruleset-roster-after-01"))
        self.assertEqual(names.count("restore-save"), 1)
        self.assertEqual(json.loads(nav.ruleset_path.read_bytes())["status"], "restored")

    def test_wrong_saved_count_withholds_even_opening_the_editor(self):
        self.refuse_wrong_setting("restore-preset", "stocks", 2, 0)

    def test_wrong_written_hazards_withhold_changes_and_save(self):
        self.refuse_wrong_setting("inspect-written-hazards", "hazards", "Off", 1)

    def test_inspection_cannot_activate_save_or_a_setting(self):
        req = {"id": "request", "sha256": "hash"}
        answer = {**req, "press": "a", "description": "Current Rules editor",
                  "witness": None, "facts": {"screen": "Rules editor"}}
        for focus in ("Save", "Stage Hazards", None, "Advanced Rules", "Edit"):
            reply = {**answer, "facts": {**answer["facts"], "focus": focus}}
            if focus in ("Advanced Rules", "Edit"):
                gate.ReviewedRoute._confirm_inspection(req, reply, ("a",), None, answer["facts"])
            else:
                with self.assertRaisesRegex(RuntimeError, "only Edit or Advanced Rules"):
                    gate.ReviewedRoute._confirm_inspection(req, reply, ("a",), None, answer["facts"])

    def test_changed_roster_after_the_restore_edit_blocks_the_restored_marker(self):
        nav = self.baseline()
        edit = self.restoration()
        def replace_tail(*args, **kwargs):
            self.cards[-1] = ("ruleset_other", "Hidden")
        edit.side_effect = replace_tail
        with self.assertRaisesRegex(RuntimeError, "ruleset NOT restored"):
            nav._restore_rules(self.ui())
        edit.assert_called_once_with(nav, False)
        before = json.loads((self.ctx.row_dir / "ruleset-full-roster-before-restore.json").read_bytes())
        after = json.loads((self.ctx.row_dir / "ruleset-observed-roster-after.json").read_bytes())
        self.assertEqual(before["cards"][-1]["focus"], "ruleset_last")
        self.assertEqual(after["cards"][-1]["focus"], "ruleset_other")
        self.assertTrue(nav.refusal_path.is_file())
        self.assertNotEqual(json.loads(nav.ruleset_path.read_bytes())["status"], "restored")
