from pathlib import Path
import json
import sys
import unittest
from contextlib import ExitStack, contextmanager
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from hashlib import sha256

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_event_grade as grade


class EventGrade(unittest.TestCase):
    def donor(self, key, event):
        link = {"from": "jab", "to": "jab", "from_shown": {"variant": 1}, "to_shown": {"variant": 2},
                "verdict": {"kind": "true", "link": -5}, "events": [
                    {"kind": "release", "button": "attack", "dir": "neutral", "offset": -14},
                    event, {"kind": "press", "button": "attack", "dir": "neutral", "offset": -2}]}
        return {"name": key, "recorded_on": "Mario", "links": [link]}

    def test_each_saved_reference_must_carry_its_own_observed_event_and_button_edges(self):
        for name, event in (("cdown", {"kind": "cstick", "dir": "down", "offset": -2}),
                            ("dash", {"kind": "flick", "flick": "dash", "dir": "forward", "offset": -4})):
            record = self.donor(name, event)
            self.assertEqual(grade.verify_reference(name, record), record["links"][0])
            for replacement in ({**event, "dir": "back"}, {"kind": "press", "button": "attack", "offset": 0},
                                {**event, "offset": None}):
                with self.subTest(name=name, replacement=replacement), self.assertRaises(RuntimeError):
                    grade.verify_reference(name, self.donor(name, replacement))
            for i in (0, 2):
                edited = self.donor(name, event)
                edited["links"][0]["events"].pop(i)
                with self.assertRaises(RuntimeError):
                    grade.verify_reference(name, edited)
            for replacement in ({"name": "wrong"}, {"recorded_on": "Luigi"}, {"links": []}):
                with self.assertRaises(RuntimeError):
                    grade.verify_reference(name, dict(record, **replacement))
        with self.assertRaises(RuntimeError):
            grade.verify_reference("dash", self.donor("dash", {"kind": "flick", "flick": "tap_jump",
                                                               "dir": "forward", "offset": -1}))

    def test_non_true_needs_a_new_native_drop_with_timed_attack_edges(self):
        sample = self.donor("drop", {"kind": "press", "button": "attack", "dir": "neutral", "offset": -1})
        link = sample["links"][0]
        link["verdict"] = {"kind": "drop", "link": 5}
        self.assertIs(grade.verify_reference("drop", sample), link)
        for verdict in ({"kind": "true", "link": -5}, {"kind": "drop"}, {"kind": "drop", "link": True}):
            link["verdict"] = verdict
            with self.assertRaises(RuntimeError):
                grade.verify_reference("drop", sample)

    def test_foreign_drill_and_substituted_previous_reference_stop_before_input(self):
        ctx = Mock()
        with self.assertRaisesRegex(RuntimeError, "outside this session"):
            grade.admit_prior(ctx, "drop", {"drill": {"kind": "combo", "id": "foreign"}})
        record = self.donor("cdown", {"kind": "cstick", "dir": "down", "offset": -2})
        raw = json.dumps(record).encode()
        digest = sha256(raw).hexdigest()
        path = "combos/cdown.json"
        journal = {"files": {path: {"row": grade.ROWS["cdown"], "state": "created", "preclose_sha": digest}}}
        previous = {"drill": {"kind": "combo", "id": "cdown"}}
        with (patch.object(grade.batch, "load", return_value=journal),
              patch.object(grade.batch, "shared_owners", return_value={path: digest}),
              patch.object(grade, "file_bytes", return_value=raw) as read):
            grade.admit_prior(ctx, "dash", previous)
            read.return_value = raw + b" "
            with self.assertRaisesRegex(RuntimeError, "owner or digest"):
                grade.admit_prior(ctx, "dash", previous)
        ctx.play.assert_not_called()
        ctx.press.assert_not_called()

    def test_exact_active_drill_and_both_roles_must_still_agree(self):
        active = {"player": None, "cpu": "other"}
        previous = {"active": active}
        selected = {"active": active, "drill": {"kind": "combo", "id": "dash"}}
        with patch.object(grade, "read_selection", return_value=selected) as read:
            self.assertEqual(grade.require_selection(Mock(), previous, "dash"), selected)
            for change in ({"drill": {"kind": "combo", "id": "cdown"}},
                           {"active": {"player": None, "cpu": None}}):
                read.return_value = dict(selected, **change)
                with self.assertRaisesRegex(RuntimeError, "active recording roles"):
                    grade.require_selection(Mock(), previous, "dash")

    def test_save_last_combo_claims_only_its_native_index_transition(self):
        before = grade.index_doc(None)
        after = grade.index_doc(None)
        after["drill"] = {"kind": "combo", "id": "cdown"}
        after["hot"]["combo"] = ["cdown"]
        after["last_used"]["combo"]["cdown"] = 99
        self.assertEqual(grade.new_drill_index(before, json.dumps(after).encode(), "cdown"), after)
        for field, value in (("bound_save", "foreign"), ("active", {"player":"foreign", "cpu":None}),
                             ("hot", {"combo":[]}), ("last_used", {"combo": {"cdown": True}})):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                grade.new_drill_index(before, json.dumps(dict(after, **{field: value})).encode(), "cdown")

    def test_drop_row_returns_finalized_native_film_and_the_two_grade_cues(self):
        ctx = Mock()
        sample = self.donor("drop", {"kind": "press", "button": "attack", "offset": -3})
        sample["links"][0]["verdict"] = {"kind": "drop", "link": 5}
        raw = json.dumps(sample).encode()
        selected = {"active": {"player": None, "cpu": None}, "drill": {"kind": "combo", "id": "drop"}}
        initial = dict(selected, drill=None)
        saved = False
        def submit(*_, before_submit):
            nonlocal saved
            before_submit()
            saved = True
        def readback(_, paths, validate):
            files = {paths[0]: raw}
            validate(files)
            return files
        def exchange(_, name, attack, reach, qualify):
            qualify()
            return {"segment": "grade-" + name + "-" + attack}
        marks = []
        film = {"recorder": {"path": "grade-drop-1080p-capture.mp4"}, "capture_status": "finished"}
        @contextmanager
        def take(_, stem, cap):
            yield marks.append
            (Path(ctx.row_dir) / (stem + "-take.json")).write_text(json.dumps(film))

        with TemporaryDirectory() as ctx.row_dir, ExitStack() as stack:
            def stub(module, name, **kw):
                return stack.enter_context(patch.object(module, name, **kw))
            for name in ("training", "change", "save", "section", "restore_fighter", "keyboard_cursor"):
                stub(grade, name)
            stub(grade, "pair", return_value={"positions": {0: {"kind": 1}, 1: {"kind": 2}}})
            stub(grade.routes, "fighter_entry", side_effect=lambda name: {"kind": {"Pikachu":1,"Link":2,"Mario":3}[name]})
            stub(grade.routes, "tr_close")
            stub(grade, "controls", return_value={"attack":"x"})
            stub(grade, "calibrate_jab", return_value=7)
            stub(grade, "focus_option", side_effect=[{"list.value":"[ON]"}, {"list.value":"Keep playing"}])
            stub(grade, "at", return_value={"recording.page.role":"player", "list.count":"2"})
            stub(grade, "menu", return_value={"keyboard":"0","recording.popup.open":"0"})
            stub(grade, "take", new=take)
            stub(grade, "play_exchange", side_effect=exchange)
            stub(grade, "type_name", side_effect=submit)
            stub(grade, "read_selection", side_effect=lambda _: selected if saved else initial)
            initial_doc = grade.index_doc(None)
            final_doc = grade.index_doc(None)
            final_doc["drill"] = selected["drill"]
            final_doc["hot"]["combo"] = ["drop"]
            final_doc["last_used"]["combo"]["drop"] = 22
            stub(grade, "admitted_index", return_value=(None, initial_doc))
            stub(grade, "file_bytes", side_effect=lambda _, name, **kw: json.dumps(final_doc).encode()
                 if name == grade.batch.INDEX and saved else (raw if saved else None))
            stub(grade.batch, "originals", return_value={})
            stub(grade.batch, "shared_owners", return_value={})
            stub(grade.batch, "reserve")
            stub(grade.batch, "readback", side_effect=readback)
            stub(grade.batch, "index_receipt")
            result = grade.event_grade(ctx, "drop")
        self.assertEqual(result["capture"], film)
        self.assertEqual(marks, ["streak-before-drop", "drop"])
        self.assertEqual(result["sha256"], sha256(raw).hexdigest())
        self.assertEqual(result["attempts"], ["grade-drop-x"])

    def test_collision_at_keyboard_confirmation_never_adopts_another_writer(self):
        reserve = Mock(side_effect=RuntimeError("occupied"))
        confirm = Mock()
        with (patch.object(grade, "keyboard_cursor", return_value=(0, 0)),
              patch.object(grade, "type_name", side_effect=lambda *a, before_submit: before_submit()),
              patch.object(grade, "file_bytes", return_value=b"another writer") as probe):
            with self.assertRaisesRegex(RuntimeError, "occupied"):
                grade.submit_reference(Mock(), "drop", reserve, confirm)
        probe.assert_not_called()
        confirm.assert_not_called()

    def test_lost_keyboard_reply_reconciles_confirmed_write_and_preserves_the_original_exception(self):
        def submit(*args, before_submit):
            before_submit()
            raise ValueError("lost reply")
        for probe_error in (None, RuntimeError("transport")):
            with (patch.object(grade, "keyboard_cursor", return_value=(0, 0)),
                  patch.object(grade, "type_name", side_effect=submit),
                  patch.object(grade, "file_bytes", return_value=b"candidate", side_effect=probe_error)):
                confirm = Mock()
                with self.assertRaisesRegex(ValueError, "lost reply"):
                    grade.submit_reference(Mock(), "drop", Mock(), confirm)
                self.assertEqual(confirm.call_count, 0 if probe_error else 1)

    def test_last_keyboard_press_follows_reservation_on_both_native_paths(self):
        import recording_library as library
        for switch in (False, True):
            ctx = Mock()
            ctx.call.return_value = []
            with (patch.object(library.routes, "on_switch", return_value=switch),
                  patch.object(library.time, "sleep"), patch.object(library, "save")):
                before = Mock(side_effect=RuntimeError("occupied"))
                with self.assertRaisesRegex(RuntimeError, "occupied"):
                    library.type_name(ctx, (3, 0), "", before_submit=before)
                self.assertFalse(any(call.args[0] in ("a", "plus") for call in ctx.press.call_args_list))
                library.type_name(ctx, (3, 0), "", before_submit=lambda: ctx.press.reset_mock())
                ctx.press.assert_called_once_with("plus" if switch else "a", 100)

    def test_mapped_segments_preserve_the_controller_receipt_and_inter_event_drift(self):
        plan = json.loads((HERE / "rows.json").read_bytes())
        def inputs(segment, button):
            name = "grade-" + segment + "-" + button
            info = plan["segments"][name]
            raw = (HERE / info["file"]).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), info["sha256"])
            return json.loads(raw)
        for case in ("cdown", "cup", "drift", "dash", "no-dash", "drop"):
            primary = inputs(case, "a")
            self.assertEqual(primary["duration_frames"], 95 if case == "drop" else 85)
            for button, mask in (("x", 4), ("y", 8)):
                mapped = inputs(case, button)
                self.assertEqual(mapped["events"], [dict(event, buttons=mask if event["buttons"] else 0)
                                                    for event in primary["events"]])
        def sample(case):
            return [(x["frame"],x["buttons"],x["sticks"]) for x in inputs(case, "a")["events"]]
        self.assertEqual(sample("cdown")[3], (16, 0, [0, 0, 0, -1]))
        self.assertEqual(sample("cup")[3], (16, 0, [0, 0, 0, 1]))
        self.assertEqual(sample("drift")[3:6], [(5, 0, [40/127, 0, 0, 0]), (14, 0, [0, 0, 0, 0]),
                                                (16, 0, [0, 0, 0, -1])])
        self.assertEqual(sample("dash")[3:5], [(16, 0, [1, 0, 0, 0]), (18, 1, [1, 0, 0, 0])])
        self.assertEqual(sample("no-dash")[3], (18, 1, [0, 0, 0, 0]))
        self.assertEqual([(f, b) for f, b, _ in sample("drop")],
                         [(0, 0), (1, 1), (4, 0), (27, 1), (30, 0), (90, 0)])
