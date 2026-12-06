"""First-visit proof must start fresh and observe the actual six live notices."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]
import record_intro as intro


class FirstTraining(unittest.TestCase):
    def test_preexisting_settings_or_recovery_image_refuses_before_title(self):
        intro.require_absent({"saves/save-1.json": "existing"})
        for name in ("settings.json", "settings.json.bak", "settings.json.tmp"):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                intro.require_absent({name: "digest"})

    def test_real_order_is_required_even_for_plausible_notice_text(self):
        train = intro.INTRO
        good = []
        self.assertFalse(intro.accept(good, ("Loading Characters", "Ready")))
        for pair in train:
            self.assertTrue(intro.accept(good, pair))
            self.assertFalse(intro.accept(good, pair))
        self.assertEqual(tuple(good), train)
        for seen, pair in [([], train[1]), ([train[0]], train[2]),
                           ([train[0]], (train[1][0], "B")), (list(train), train[0])]:
            with self.subTest(pair=pair), self.assertRaises(RuntimeError):
                intro.accept(seen, pair)

    def test_native_marker_must_be_boolean_and_saved(self):
        for blob in (b'{}', b'{"intro_seen":1}', b'{"intro_seen":false}'):
            with self.assertRaises(RuntimeError):
                intro.marker(blob)
        self.assertEqual(len(intro.marker(b'{"intro_seen":true}')), 64)

    def test_same_boot_reentry_rejects_repeated_tutorial_even_if_other_notice_intervenes(self):
        intro.check_quiet(("Other", "status"))
        for header, body in intro.INTRO:
            with self.subTest(header=header), self.assertRaises(RuntimeError):
                intro.check_quiet((header, body))

    def test_observer_receives_the_first_plate_before_roster_verification_finishes(self):
        stamps = [("css", ("", ""))] + [("training", n) for n in intro.INTRO] + [("training", ("", ""))]
        io, cue = Mock(), Mock()
        io.read.side_effect = [SimpleNamespace(block={"boot":"live", "frame":f, "rev":f},
                                values={"scene":scene, "notice.header":n[0], "notice.body":n[1]})
                               for f, (scene,n) in enumerate(stamps)]
        def enter(ctx, *, stage_ids, fighters, observe_entry):
            observe_entry(io, "live", intro.time.monotonic() + 5)
            self.assertEqual(io.read.call_count, 2)
            return {"verified": {"stage_id":0}}
        with patch.object(intro.routes, "enter_training", side_effect=enter), \
                patch.object(intro.routes, "BridgePickerIO", return_value=io), patch.object(intro, "save"):
            result = intro.visit(Mock(), cue, "live", first=True)
        self.assertEqual(result["observed"], list(intro.INTRO))
        self.assertEqual([args.args[0] for args in cue.call_args_list if args.args[0].startswith("notice-")],
                         [f"notice-{i}" for i in range(1,7)])

    def test_reused_receipt_cannot_start_a_new_boot_or_replay_the_original_admission(self):
        import json
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as out:
            path = Path(out)/"first-training-welcome"
            path.mkdir()
            (path/"first-training-proof.json").write_text(json.dumps({"boot":"old"}))
            ctx = Mock()
            ctx.runner.out = out
            ctx.runner.plan = {"rows":[{"id":"first-training-welcome"}]}
            io = Mock()
            io.read.return_value = SimpleNamespace(block={"boot":"new"}, values={"screen":"training"})
            with patch.object(intro.routes, "BridgePickerIO", return_value=io), \
                    patch.object(intro.routes, "parity_training") as boot, \
                    patch.object(intro.routes, "reach_training") as pick, self.assertRaises(RuntimeError):
                intro.recording_admission(ctx)
            boot.assert_not_called()
            pick.assert_not_called()
