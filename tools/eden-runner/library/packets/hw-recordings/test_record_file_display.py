"""Read the two native counts and linked start; retain the film-only indicators for review."""
import contextlib
import hashlib
import json
import tempfile
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_file_display as display


class FileDisplay(unittest.TestCase):
    def run_display(self, save_count="2", macro_count="4", start="Start One · On"):
        identifier = "macro-1"
        macro_path = "macros/macro-1.json"
        save_path = "saves/macro-1-start.json"
        files = {
            macro_path: json.dumps({"name":"Macro One", "start_save":"macro-1-start"}).encode(),
            save_path: json.dumps({"name":"Start One"}).encode(),
        }
        owned = {path: hashlib.sha256(raw).hexdigest() for path, raw in files.items()}
        baseline = {"saves/prior.json": "old", "macros/prior.json": "old", "macros/prior.pos": "track",
                    "saves/old.json.bak": "backup"}
        marks = Mock()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ctx = Mock(row_dir=Path(folder.name))
        capture = {"backend": "native", "capture_status": 0, "source": "original.mp4",
                   "film_probe": {"duration": "3.000", "size": "1024"}}
        (ctx.row_dir / "recording-file-indicators-take.json").write_text(json.dumps(capture))
        with (patch.object(display, "training", return_value={"recording.page.role": ""}),
              patch.object(display.batch, "load", return_value={"roles":{"player": identifier}}),
              patch.object(display.batch, "originals", return_value=baseline),
              patch.object(display.batch, "shared_owners", return_value=owned),
              patch.object(display, "file_bytes", side_effect=lambda _, path: files[path]),
              patch.object(display.routes, "tr_close"),
              patch.object(display, "section", return_value={"list.count":save_count}),
              patch.object(display, "focus_macro", return_value=contextlib.nullcontext({"list.count":macro_count})),
              patch.object(display, "macros", return_value={identifier: json.loads(files[macro_path])}),
              patch.object(display, "open_active_control") as identify,
              patch.object(display, "at", return_value={"list":"recording/file", "list.index":"0", "list.value":start}) as focus,
              patch.object(display, "take", return_value=contextlib.nullcontext(marks)),
              patch.object(display, "save", side_effect=lambda _, name, data: data)):
            data = display.file_display(ctx)
            identify.assert_called_once_with(ctx, identifier, "player", {identifier: json.loads(files[macro_path])})
            focus.assert_called_once_with(ctx, "recording/file", 0)
        return data, marks.call_args_list

    def test_full_counts_do_not_include_sidecars_backups_or_action_rows(self):
        data, cues = self.run_display()
        self.assertEqual(data["counts"], {"saves":2, "macros":2})
        self.assertEqual(data["start_save"], "Start One")
        self.assertEqual(data["macro_name"], "Macro One")
        self.assertEqual([(call.args[0], call.kwargs["still"]) for call in cues],
                         [("saves-count", True), ("macros-count-footer", True), ("file-start-footer", True)])
        self.assertNotIn("verdict", data)
        self.assertEqual(data["capture"]["source"], "original.mp4")
        self.assertEqual(data["capture"]["film_probe"], {"duration": "3.000", "size": "1024"})

    def test_verified_counts_and_link_still_need_a_picture_verdict(self):
        plan = json.loads((HERE / "rows.json").read_text())
        row = next(row for row in plan["rows"] if row["id"] == "recording-file-indicators")
        self.assertEqual(row["outcome"], "visual")
        # An explicit still-only clause would reject record-read --film --at.
        self.assertNotIn("visual_captures", row)

    def test_missing_save_or_missing_macro_action_row_fails(self):
        for counts in ({"save_count":"1"}, {"macro_count":"3"}):
            with self.subTest(**counts), self.assertRaisesRegex(RuntimeError, "count"):
                self.run_display(**counts)

    def test_start_name_must_match_entire_value_including_enabled_state(self):
        for wrong in ("Start One", "Start One extra · On", "Start One · Off", "Other · On"):
            with self.subTest(start=wrong), self.assertRaisesRegex(RuntimeError, "start"):
                self.run_display(start=wrong)


if __name__ == "__main__":
    unittest.main()
