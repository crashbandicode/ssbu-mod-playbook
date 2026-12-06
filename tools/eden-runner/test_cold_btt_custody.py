"""Synthetic custody checks for the two cold BTT rows."""
from contextlib import ExitStack, contextmanager
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

ROOT = Path(__file__).resolve().parent
PACKETS = ROOT / "library" / "packets"
BTT = PACKETS / "hw-btt"
sys.path[:0] = [str(ROOT), str(PACKETS / "tr-smoke"), str(BTT)]

import cold_btt


def native_save(name="Save 1", x=4):
    return {"schema_version": 1, "name": name,
            "player": {"saved_stage": 0, "fighter_kind": 8, "x": x, "y": 0},
            "cpu": {"saved_stage": 0, "fighter_kind": 2, "x": -4, "y": 0}}


class ColdBttCustody(unittest.TestCase):
    def setUp(self):
        self.ctx = Mock()
        self.flow = cold_btt.ColdSaves.__new__(cold_btt.ColdSaves)
        self.flow.ctx, self.flow.boot = self.ctx, "current"
        self.flow.cloud, self.flow.io = Mock(), Mock()
        self.flow.bound = Mock(return_value=None)
        self.flow.records, self.flow.catalog, self.flow.claims = {}, {}, {}
        self.flow.accepted, self.flow.crumbs, self.flow.present = {}, {}, set()
        self.flow.original = self.flow.pending = None

    def test_setter_admits_numbered_slot_before_recording_or_binding(self):
        self.flow.cloud.numbered_target.side_effect = RuntimeError("Numbered Save slot 3 is occupied for cpu")
        menu = {cold_btt.KEY: [1, 0], "save_state_enable": [1, 0], "save_state_mirroring": [1, 0, 0],
                "save_state_save": [int(i in (6, 9)) for i in range(16)]}
        with (patch.object(cold_btt, "idle_training"), patch.object(cold_btt, "boot", return_value="current"),
              patch.object(cold_btt, "ColdSaves", return_value=self.flow),
              patch.object(cold_btt.routes, "_current_settings", return_value={"menu": menu}),
              patch.object(cold_btt, "first_choice") as choice, patch.object(self.flow, "switch") as switch):
            with self.assertRaisesRegex(RuntimeError, "occupied for cpu"):
                cold_btt.set_course(self.ctx, "layouts/layout-1-battlefield.json", "save-1", "save-2")
            choice.assert_not_called()
            switch.assert_not_called()
            self.flow.io.reserve.assert_not_called()

    def test_setter_refuses_a_numbered_companion_before_placement_choice_and_unbind(self):
        self.flow.cloud.numbered_target.return_value = ("current", 2, None)
        self.flow.io.reserve_numbered.side_effect = RuntimeError("inherited: save_states.json.tmp")
        menu = {cold_btt.KEY: [1, 0], "save_state_enable": [1, 0], "save_state_mirroring": [1, 0, 0],
                "save_state_save": [int(i in (6, 9)) for i in range(16)]}
        with (patch.object(cold_btt, "idle_training"), patch.object(cold_btt, "boot", return_value="current"),
              patch.object(cold_btt, "ColdSaves", return_value=self.flow),
              patch.object(cold_btt.routes, "_current_settings", return_value={"menu": menu}),
              patch.object(cold_btt.common, "place_editor") as place,
              patch.object(cold_btt, "first_choice") as choice, patch.object(self.flow, "switch") as switch,
              self.assertRaisesRegex(RuntimeError, r"inherited: save_states\.json\.tmp")):
            cold_btt.set_course(self.ctx, "layouts/layout-1-battlefield.json", "save-1", "save-2")
        self.flow.io.reserve_numbered.assert_called_once_with(self.ctx, boot="current")
        self.flow.io.reserve.assert_not_called()
        place.assert_not_called()
        choice.assert_not_called()
        switch.assert_not_called()

    def test_native_save_allocator_matches_native_names_and_backup_id_collisions(self):
        docs = {"custom": {"name": "Save 1"}, "lower": {"name": "save 2"}}
        occupied = {"saves/save-2.json", "saves/save-2-2.json.bak"}
        self.assertEqual(cold_btt.next_save(docs, occupied), ("save-2-3", "Save 2"))
        self.assertFalse(cold_btt.unique_title("Save 2", ["save 2", "Save 2"]))

    def test_capture_reserves_all_paths_and_claims_only_after_numbered_identity(self):
        data = native_save()
        raw = json.dumps(data).encode()
        path = cold_btt.save_path("save-1")
        digest = cold_btt.course_io.digest(raw)
        target = ("current", 2, None)
        proof = {"boot": "current", "slot": 2, "sha256": "b" * 64}
        positions = {0: {"kind": 8}, 1: {"kind": 2}}
        self.flow.bound.side_effect = [None, "save-1", "save-1"]
        self.flow.io.observed_file.side_effect = lambda _, name, **kw: raw if name == path else None
        self.flow.io.claim.return_value = digest
        ordered = Mock()
        ordered.attach_mock(self.flow.io.reserve, "reserve")
        ordered.attach_mock(self.flow.io.reserve_numbered, "reserve_numbered")
        ordered.attach_mock(self.flow.io.near_pose, "pose")
        ordered.attach_mock(self.flow.io.claim, "claim")
        ordered.attach_mock(self.flow.cloud.chord, "chord")
        ordered.attach_mock(self.flow.cloud.confirm_numbered_write, "confirm")
        self.flow.cloud.confirm_numbered_write.return_value = proof
        with (patch.object(cold_btt, "numbered_target", return_value=target),
              patch.object(cold_btt, "position", return_value=positions)):
            result = self.flow.capture("save-1", target)
        self.assertEqual(ordered.mock_calls, [
            call.reserve(self.ctx, path, transaction_files=True),
            call.reserve_numbered(self.ctx, boot="current"), call.chord(self.ctx, "down"),
            call.pose(positions[0], data["player"]), call.pose(positions[1], data["cpu"]),
            call.confirm(self.ctx, target, data), call.claim(self.ctx, path, raw),
        ])
        self.assertEqual(self.flow.io.observed_file.call_args_list, [
            call(self.ctx, path), call(self.ctx, path + ".tmp", allow_absent=True),
            call(self.ctx, path + ".bak", allow_absent=True),
        ])
        self.assertEqual(result["numbered"], proof)
        self.assertEqual(self.flow.accepted, {"save-1": digest})
        self.assertIsNone(self.flow.pending)

    def test_absent_slot_or_live_transaction_proof_lost_before_capture_withholds_chord(self):
        target = ("current", 2, None)
        with patch.object(cold_btt, "numbered_target", return_value=("current", 3, None)):
            with self.assertRaisesRegex(RuntimeError, "target changed"):
                self.flow.capture("save-1", target)
        self.flow.cloud.chord.assert_not_called()
        self.flow.io.reserve.reset_mock()
        self.flow.present.add("saves/SAVE-1.JSON.TMP")
        with self.assertRaisesRegex(RuntimeError, "transaction path is inherited"):
            self.flow.capture("save-1", target)
        self.flow.io.reserve.assert_not_called()
        self.flow.cloud.chord.assert_not_called()

    def test_partial_capture_does_not_unbind_a_file_that_lacks_both_native_receipts(self):
        target = ("current", 2, None)
        self.flow.bound.side_effect = [None, "save-1"]
        self.flow.io.observed_file.return_value = json.dumps(native_save()).encode()
        self.flow.cloud.confirm_numbered_write.side_effect = RuntimeError("unconfirmed numbered roles")
        with (patch.object(cold_btt, "numbered_target", return_value=target),
              patch.object(cold_btt, "position", return_value={0: {"kind": 8}, 1: {"kind": 2}})):
            with self.assertRaisesRegex(RuntimeError, "unconfirmed numbered roles"):
                self.flow.capture("save-1", target)
        self.flow.io.claim.assert_not_called()
        self.assertEqual(self.flow.accepted, {})
        self.assertEqual(self.flow.pending, "save-1")
        with self.assertRaisesRegex(RuntimeError, "may still change"):
            self.flow.restore()
        self.flow.cloud.binding.assert_not_called()

    def test_late_numbered_companion_withholds_the_cold_save_chord(self):
        target = ("current", 2, None)
        self.flow.io.reserve_numbered.side_effect = RuntimeError("occupied: save_states.json.tmp")
        with (patch.object(cold_btt, "numbered_target", return_value=target),
              patch.object(cold_btt, "position", return_value={0: {"kind": 8}, 1: {"kind": 2}})):
            with self.assertRaisesRegex(RuntimeError, r"occupied: save_states\.json\.tmp"):
                self.flow.capture("save-1", target)
        self.flow.io.reserve_numbered.assert_called_once_with(self.ctx, boot="current")
        self.flow.cloud.chord.assert_not_called()
        self.assertIsNone(self.flow.pending)

    def test_restore_requires_owned_current_save_and_original_native_title(self):
        flow = self.flow
        flow.original = "original"
        flow.records = {"original": native_save("Original"), "save-1": native_save()}
        flow.catalog = {"saves/original.json": "a" * 64, "saves/save-1.json": "b" * 64}
        flow.accepted = {"save-1": "b" * 64}
        flow.bound.return_value = "another"
        with self.assertRaisesRegex(RuntimeError, "outside the verified"):
            flow.restore()
        flow.cloud.binding.assert_not_called()
        flow.bound.return_value = "save-1"
        with self.assertRaisesRegex(RuntimeError, "qualified native Save title"):
            flow.restore()
        flow.cloud.binding.assert_not_called()
        flow.crumbs["original"] = [False, True]
        flow.bound.side_effect = ["save-1", "save-1", "original"]
        with patch.object(flow, "checked_file") as checked:
            flow.restore()
        self.assertEqual(checked.call_args_list, [call("saves/original.json", "a" * 64),
                                                  call("saves/save-1.json", "b" * 64)])
        self.assertEqual(flow.cloud.binding.call_args_list[0].args, (self.ctx, flow.records, "save-1", False))
        self.assertEqual(flow.cloud.binding.call_args_list[0].kwargs["boot"], "current")
        self.assertEqual(flow.cloud.binding.call_args_list[1],
                         call(self.ctx, flow.records, "original", True, boot="current", require_unbound=True,
                              crumb=[False, True]))

    def test_first_choice_withholds_record_input_for_inherited_native_selections(self):
        focus = SimpleNamespace(values={"list.count": "5", "action": "btt_record_trace"}, block={"boot": "current"})
        with (patch.object(cold_btt.menu_steps, "action"), patch.object(cold_btt.menu_steps, "go_menu", return_value=focus),
              patch.object(cold_btt.routes, "play") as play):
            with self.assertRaisesRegex(RuntimeError, "empty native Hitboxes draft"):
                cold_btt.first_choice(self.ctx, "current", {})
        play.assert_not_called()
        self.ctx.play.assert_not_called()

    def trace_setter(self, interruption, *, observe_boot="current", lose_journal=False, lose_capture=False):
        import runner

        self.flow.cloud.numbered_target.return_value = ("current", 2, None)
        menu = {cold_btt.KEY: [1, 0], "save_state_enable": [1, 0], "save_state_mirroring": [1, 0, 0],
                "save_state_save": [int(i in (6, 9)) for i in range(16)]}
        focus = SimpleNamespace(values={"list.count": "2", "action": "btt_record_trace"}, block={"boot": "current"})
        advanced = Mock(side_effect=RuntimeError("trace completed; stop before binding"))
        source_error = TimeoutError(f"Lost Cold BTT acknowledgement at {interruption}")
        attempted = []

        def press(stage, result=None):
            attempted.append(stage)
            if interruption == stage:
                raise source_error
            return result

        self.ctx.play.side_effect = press

        def play(_ctx, segment):
            self.assertEqual(segment, "tap-a1")
            press("arm-trace" if not attempted else "select-hitbox")

        def report(_ctx, provider, *args, **kwargs):
            self.assertEqual(provider, "tr.menu")
            return {"boot": observe_boot, "values": {"open": "0", "game": "", "notice.header": "Trace armed"}}

        @contextmanager
        def capture(*_args, **_kwargs):
            try:
                yield Mock()
            finally:
                if lose_capture:
                    raise RuntimeError("capture witness could not be written")

        spec = importlib.util.spec_from_file_location("cold_btt_trace_materialize", BTT / "materialize.py")
        packet = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packet)
        with TemporaryDirectory() as temp:
            directory = Path(temp) / "packet"
            plan = packet.materialize(directory, "sw", Path(temp), hardware=True, cold="set")
            row = next(row for row in plan["rows"] if row["id"] == "cold-btt-set")
            step = next(step for step in row["steps"] if step.get("run") == "cold_btt.py:set_course")
            implementation = runner.load_step(directory, step["run"])
            scope = implementation.__globals__
            common, trace, editor, routes, steps = (scope[key] for key in (
                "common", "trace", "editor", "routes", "menu_steps"))
            recovery = Mock()
            with ExitStack() as stack:
                stack.enter_context(patch.dict(scope, {
                    "idle_training": Mock(), "boot": Mock(return_value="current"),
                    "ColdSaves": Mock(return_value=self.flow), "cleanup": recovery,
                }))
                stack.enter_context(patch.object(routes, "_current_settings", return_value={"menu": menu}))
                stack.enter_context(patch.object(scope["course_io"], "predict_save", return_value=step["args"]["layout_path"]))
                stack.enter_context(patch.object(common, "take", side_effect=capture))
                stack.enter_context(patch.object(common, "place_editor"))
                stack.enter_context(patch.object(editor, "placement"))
                stop = stack.enter_context(patch.object(common, "stop"))
                journal_error = OSError("row directory unavailable") if lose_journal else None
                receipt = stack.enter_context(patch.object(common, "save", side_effect=journal_error))
                stack.enter_context(patch.object(steps, "action"))
                stack.enter_context(patch.object(steps, "go_menu", return_value=focus))
                stack.enter_context(patch.object(steps, "walk_menu", return_value=({}, focus)))
                stack.enter_context(patch.object(steps, "press", return_value=focus))
                stack.enter_context(patch.object(routes, "play", side_effect=play))
                owner = {"boot": "current", "menu": {"open": "0"}}
                stack.enter_context(patch.object(common, "native_owner", return_value=owner))
                stack.enter_context(patch.object(common, "attack_jab", side_effect=lambda _: press("jab")))
                stack.enter_context(patch.object(trace, "qualified_scan", side_effect=lambda _: press("scan-review", {"frame": 7})))
                stack.enter_context(patch.object(common, "still", side_effect=lambda *_: press("review-still", "selected.png")))
                stack.enter_context(patch.object(trace, "close_review", side_effect=lambda _: press("close-review", focus)))
                passive = stack.enter_context(patch.object(editor, "state", side_effect=report))
                same_boot = stack.enter_context(patch.object(self.flow, "same_boot"))
                stack.enter_context(patch.object(self.flow, "switch", advanced))
                with self.assertRaises((TimeoutError, RuntimeError)) as failed:
                    implementation(self.ctx, **step["args"])

        stop.assert_called_once_with(self.ctx)
        receipt.assert_called_once()
        self.assertEqual(receipt.call_args.args[1], "cold-btt-set")
        data = receipt.call_args.args[2]
        if interruption is None:
            advanced.assert_called_once_with(None, None)
            recovery.assert_called_once()
            self.assertFalse(recovery.call_args.kwargs["stop"])
            same_boot.assert_not_called()
            passive.assert_not_called()
            self.assertEqual(data["chosen_jab"]["trace"], {"frame": 7})
            self.assertTrue(data["trace_attempt"]["review_closed"])
            self.assertNotIn("terminal_checkout_required", data)
        else:
            self.assertIs(failed.exception, source_error)
            self.assertEqual(attempted[-1], interruption)
            advanced.assert_not_called()
            recovery.assert_not_called()
            same_boot.assert_called_once_with()
            passive.assert_called_once()
            self.assertTrue(any("terminal checkout" in note for note in failed.exception.__notes__))
            self.assertTrue(data["terminal_checkout_required"])
            self.assertEqual(data["trace_handback"]["status"], "terminal-checkout")
            self.assertEqual(data["trace_handback"]["boot"], "current")
            self.assertFalse(data["trace_attempt"].get("review_closed", False))
            if observe_boot == "current":
                self.assertEqual(data["trace_handback"]["same_boot_menu"]["open"], "0")
            else:
                self.assertIn("crossed its original boot", data["trace_handback"]["observation_error"])
                self.assertNotIn("same_boot_menu", data["trace_handback"])
            if lose_capture:
                self.assertTrue(any("capture witness could not be written" in note for note in failed.exception.__notes__))
            if lose_journal:
                self.assertIn("row directory unavailable", failed.exception.__notes__[-1])
        return data

    def test_registered_setter_hands_back_lost_record_start_without_recovery_input(self):
        data = self.trace_setter("record-start")
        self.assertEqual(data["trace_attempt"]["attempted_inputs"], ["arm-trace", "record-start"])
        self.assertEqual(data["trace_handback"]["last_attempted_input"], "record-start")

    def test_registered_setter_hands_back_each_uncertain_trace_phase(self):
        for stage, last_attempted_input in (("arm-trace", "arm-trace"), ("jab", "jab"), ("record-stop", "record-stop"),
                                     ("scan-review", "record-stop"), ("select-hitbox", "select-hitbox"),
                                     ("review-still", "select-hitbox"), ("close-review", "close-review")):
            with self.subTest(stage=stage):
                data = self.trace_setter(stage)
                self.assertEqual(data["trace_handback"]["last_attempted_input"], last_attempted_input)

    def test_registered_setter_preserves_original_error_during_failed_teardown(self):
        self.trace_setter("record-start", observe_boot="foreign", lose_journal=True, lose_capture=True)

    def test_registered_setter_continues_after_same_boot_review_close(self):
        self.trace_setter(None)

    def test_reader_needs_distinct_setter_boot_and_exact_preclose_receipts(self):
        with TemporaryDirectory() as temp:
            self.flow.checkout = Path(temp)
            layout = "layouts/layout-1-battlefield.json"
            named = {"save-1": "a" * 64, "save-2": "b" * 64}
            expected = {layout: "c" * 64, "save_states.json": "d" * 64,
                        **{cold_btt.save_path(name): digest for name, digest in named.items()}}
            setter = {"boot": "current", "binding_before": None, "binding_before_close": "save-2",
                      "save_digests": named, "owned_layout": {"sha256": expected[layout]},
                      "save_b": {"numbered": {"boot": "earlier", "sha256": expected["save_states.json"]}}}
            with self.assertRaisesRegex(RuntimeError, "distinct boot"):
                cold_btt.admit_cold_pair(self.ctx, self.flow, setter, layout, "save-1", "save-2")
            setter["boot"] = "earlier"
            setter["authored_geometry"] = {"boot": "earlier"}
            history = {path: {"boot": "earlier", "preclose_sha": digest} for path, digest in expected.items()}
            history["saves/save-2.json"]["boot"] = "different-unowned-boot"
            (Path(temp) / "row-hashes.json").write_text(json.dumps({"cold-btt-set": history}))
            with (patch.object(cold_btt, "check_layout"), patch.object(cold_btt.course_io, "file_bytes") as live):
                with self.assertRaisesRegex(RuntimeError, r"preclose receipt for saves/save-2\.json"):
                    cold_btt.admit_cold_pair(self.ctx, self.flow, setter, layout, "save-1", "save-2")
                live.assert_not_called()

    def test_reader_requires_both_owned_save_digests_and_the_original_title_proof(self):
        flow = self.flow
        flow.original = "original"
        flow.bound.return_value = "save-2"
        flow.records = {"original": native_save("Original"), "save-1": native_save(),
                        "save-2": native_save("Save 2", x=20)}
        layout = "layouts/layout-1-battlefield.json"
        files = {cold_btt.save_path(name): json.dumps(doc).encode() for name, doc in flow.records.items()}
        files.update({layout: b'{"name":"Layout 1"}', "save_states.json": b"cold numbered bytes"})
        digests = {path: cold_btt.course_io.digest(raw) for path, raw in files.items()}
        flow.catalog = {path: digest for path, digest in digests.items() if path.startswith("saves/")}
        flow.io.observed_file.side_effect = lambda _, name, **kw: files.get(name)
        setter = {"boot": "earlier", "binding_before": "original", "binding_before_close": "save-2",
                  "save_digests": {name: digests[cold_btt.save_path(name)] for name in ("save-1", "save-2")},
                  "authored_geometry": {"boot": "earlier"},
                  "owned_layout": {"path": layout, "layout": json.loads(files[layout]), "sha256": digests[layout]},
                  "save_b": {"numbered": {"boot": "earlier", "sha256": digests["save_states.json"]}}}
        with TemporaryDirectory() as temp:
            flow.checkout = Path(temp)
            history = {path: {"boot": "earlier", "preclose_sha": digest} for path, digest in digests.items()}
            (flow.checkout / "row-hashes.json").write_text(json.dumps({"cold-btt-set": history}))
            with (patch.object(cold_btt, "check_layout"),
                  patch.object(cold_btt.course_io, "ledger", return_value={layout: digests[layout]}),
                  patch.object(cold_btt.course_io, "file_bytes", return_value=files[layout])):
                with self.assertRaisesRegex(RuntimeError, "verified run-owned digest"):
                    cold_btt.admit_cold_pair(self.ctx, flow, setter, layout, "save-1", "save-2")
                flow.claims = {cold_btt.save_path(name): digest for name, digest in setter["save_digests"].items()}
                with self.assertRaisesRegex(RuntimeError, "lacks evidence to restore the original"):
                    cold_btt.admit_cold_pair(self.ctx, flow, setter, layout, "save-1", "save-2")
                setter["original_binding_crumb"] = [False, True]
                saves, numbered = cold_btt.admit_cold_pair(self.ctx, flow, setter, layout, "save-1", "save-2")
        self.assertEqual(saves["save-2"]["save"], flow.records["save-2"])
        self.assertEqual(numbered, files["save_states.json"])
        self.assertEqual(flow.crumbs, {"original": [False, True]})
        self.assertEqual(flow.accepted, setter["save_digests"])

    def test_both_cold_manifests_stage_the_existing_save_dependencies(self):
        spec = importlib.util.spec_from_file_location("cold_btt_materialize", BTT / "materialize.py")
        packet = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(packet)
        contributors = {BTT: ("cold_btt.py",),
                        PACKETS / "tr-smoke": ("menu_steps.py", "course_io.py", "c_predicates.py"),
                        PACKETS / "hw-saves": ("cloud.py", "save_support.py"),
                        PACKETS / "hw-cpu-vis": ("native.py", "predicates.py")}
        with TemporaryDirectory() as temp:
            for mode in ("set", "read"):
                out = Path(temp) / mode
                plan = packet.materialize(out, "sw", Path(temp), hardware=True, cold=mode)
                self.assertEqual(plan["rows"][-1]["id"], f"cold-btt-{mode}")
                for folder, names in contributors.items():
                    for name in names:
                        self.assertEqual((out / name).read_bytes(), (folder / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
