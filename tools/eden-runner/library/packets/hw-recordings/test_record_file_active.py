"""Check both role assignments and the physical active-file actions."""
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch
import hashlib
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-roster"), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_file as row


class ActiveFile(TestCase):
    def test_file_changes_only_player_and_restores_selection(self):
        from contextlib import ExitStack
        macro = b'{"start_save": "start"}'
        assigned = {"player": "owned", "cpu": "another"}
        actions = []
        focus = Mock(return_value=nullcontext({}))
        def press(key, ms):
            actions.append((key, ms))
            assigned["player"] = "owned" if key == "right" else None
        def read_menu(ctx, **fields):
            return {"open": "1", "list": "recording/file", "recording.page.role": "player", "list.index": "3", "list.count": "10",
                    "list.value": "On · Player 1" if assigned["player"] else "Off"}
        def focused(ctx, page, position):
            return {"list.value": "Start · On"} if position == 0 else read_menu(ctx)
        ctx = SimpleNamespace(press=press)
        with ExitStack() as mocks:
            for name, fn in {
                "training": lambda ctx: {"recording.page.role": ""},
                "index": lambda ctx: {"active": dict(assigned)},
                "macros": lambda ctx: {"owned": {"name": "Owned", "start_save": "start"}},
                "file_bytes": lambda ctx, path, **kwargs: macro if path.startswith("macros/") else b'{"name": "Start"}',
                "take": lambda *a: nullcontext(lambda label: None),
                "focus_macro": focus,
                "enter_macro": lambda ctx: {"list.count": "10"},
                "at": focused, "menu": read_menu, "save": lambda ctx, name, data: data,
            }.items():
                mocks.enter_context(patch.object(row, name, fn))
            for name, val in {
                "load": lambda ctx: {"roles": {"player": "owned"}},
                "shared_owners": lambda ctx: {"macros/owned.json": hashlib.sha256(macro).hexdigest()},
                "index_receipt": lambda *a: {"active": dict(assigned)},
            }.items():
                mocks.enter_context(patch.object(row.batch, name, val))
            result = row.file_active(ctx)
        self.assertEqual([call.args[1] for call in focus.call_args_list], ["owned", "owned"])
        self.assertEqual(actions, [(d, 88) for d in ("left", "right", "left", "right")])
        for state in ("right", "left"):
            self.assertEqual(result[state]["active"]["cpu"], "another")
        self.assertEqual(result["reopened"]["player"], None)
        self.assertEqual(result["right"]["active"]["player"], "owned")
        self.assertEqual(result["left"]["active"]["player"], None)
        self.assertEqual(result["restored"], result["before"])

    def test_focus_macro_preserves_the_actual_page_role_before_switching(self):
        ctx = Mock()
        with patch.object(row, "index", return_value={"hot": {"macro": ["owned"]}}), \
             patch.object(row, "section", return_value={"recording.page.role": "cpu", "list.count": "3"}), \
             patch.object(row, "menu", return_value={"list.count": "3"}), patch.object(row, "at", return_value={"list.index": "1"}), \
             patch.object(row, "close_file") as close:
            with row.focus_macro(ctx, "owned", "player", {"owned": {"name": "One"}}) as selection:
                self.assertEqual(selection["list.index"], "1")
        ctx.press.assert_called_once_with("zr", 100)
        self.assertEqual(selection, {"list.index": "1"})
        close.assert_called_once_with(ctx, "cpu")

    def test_failed_cursor_move_still_restores_observed_page_role(self):
        ctx = Mock()
        with patch.object(row, "index", return_value={"hot": {"macro": []}}), \
             patch.object(row, "section", return_value={"recording.page.role": "cpu", "list.count": "3"}), \
             patch.object(row, "menu", return_value={"list.count": "3"}), patch.object(row, "at", side_effect=RuntimeError("miss")), \
             patch.object(row, "close_file") as close, self.assertRaisesRegex(RuntimeError, "miss"):
            with row.focus_macro(ctx, "owned", library={"owned": {"name": "One"}}):
                self.fail("cursor did not reach the file")
        close.assert_called_once_with(ctx, "cpu")

    def test_a_change_to_cpu_cannot_pass_the_player_file_check(self):
        with patch.object(row, "index", return_value={"active": {"player": "owned", "cpu": None}}), \
             patch.object(row.time, "monotonic", side_effect=[0, 8]):
            with self.assertRaisesRegex(RuntimeError, "both active role IDs"):
                row.wait_active(None, {"player": "owned", "cpu": "other"})
