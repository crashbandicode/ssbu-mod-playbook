"""Regression controls for retiring a native take without publishing it."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from contextlib import ExitStack, nullcontext
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import hashlib
import json

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_library as library
import session_discard as row



class FirstUseTests(unittest.TestCase):
    def test_before_measuring_discard_the_native_chord_exposes_the_first_use_and_preserves_the_library(self):
        ctx = Mock()
        before = {"active": {"player": None, "cpu": "inherited"}, "bound_save": "home"}
        original = json.dumps(before).encode()
        ready = row.MenuSample({"scene": "training", **row.IDLE}, ("boot", 2, 1))
        seen = row.MenuSample({**ready.values, "notice.body": "reminder"}, ("boot", 2, 2))
        quiet = row.MenuSample({**ready.values, "notice.body": ""}, ("boot", 2, 3))
        others = {"saves/home.json": "9" * 64}
        for wrong in (None, "index", "file"):
            with self.subTest(wrong=wrong):
                after = {**before, "chord_notice_seen": True}
                if wrong == "index":
                    after["bound_save"] = "different"
                raw = json.dumps(after).encode()
                latest = {**others, "recording-index.json": hashlib.sha256(raw).hexdigest()}
                if wrong == "file":
                    latest["macros/stray.json"] = "a" * 64
                census = Mock(side_effect=[{**others, "recording-index.json": hashlib.sha256(original).hexdigest()}, latest])
                with (patch.object(row, "file_bytes", side_effect=[original, raw]),
                      patch.object(row.batch, "originals", return_value={row.batch.INDEX: hashlib.sha256(original).hexdigest()}),
                      patch.object(row, "take", return_value=nullcontext(Mock())),
                      patch.object(row, "observe", side_effect=[seen, quiet]) as observe,
                      patch.object(row, "save") as receipt):
                    ctx.reset_mock()
                    if wrong:
                        with self.assertRaises(RuntimeError):
                            row.prepare_notice(ctx, ready, Mock(), census)
                    else:
                        row.prepare_notice(ctx, ready, Mock(), census)
                        self.assertEqual(observe.call_args_list[0].args[2]["notice.body"], row.REMINDER)
                        self.assertEqual(observe.call_args_list[1].args[2]["notice.body"], "")
                        self.assertEqual(receipt.call_args.args[2]["inventory_after"], latest)
                    ctx.play.assert_called_once_with("play-player", among=("play-player", "play-cpu"))

    def test_unseen_bound_player_uses_empty_cpu_or_a_neutral_take_reset(self):
        ready_fields = {"scene": "training", "open": "0", "recording.popup.open": "0",
                        "recording.popup.role": "", **row.IDLE}
        for cpu, game, neutral in ((None, "none", False), (None, "parry", True), ("bound", None, True)):
            with self.subTest(cpu=cpu, game=game):
                ctx = Mock()
                before = {"active": {"player": "user-take", "cpu": cpu}}
                raw = json.dumps(before).encode()
                after = json.dumps({**before, "chord_notice_seen": True}).encode()
                census = Mock(side_effect=[{"recording-index.json": hashlib.sha256(data).hexdigest()}
                                           for data in (raw, after)])
                current = dict(ready_fields)
                def play(chord, **kwargs):
                    if chord == "record-popup":
                        current.update({"recording.popup.open": "1", "recording.popup.role": "cpu"})
                    elif chord == "record-cpu":
                        current["recording.capture.role"] = "cpu"
                    elif chord == "quick-reset":
                        current.update(row.IDLE)
                ctx.play.side_effect = play
                ctx.press.side_effect = lambda *_: current.update({"recording.popup.open": "0", "recording.popup.role": ""})
                def read(_, provider, expected, *args, **kw):
                    values = {"game": game} if provider == "tr.practice" else {**current}
                    for key in expected.keys() - {"notice.header", "notice.body"}:
                        self.assertEqual(values[key], expected[key])
                    return row.MenuSample({**values, **expected}, ("boot", 2, 5))
                with (patch.object(row, "file_bytes", side_effect=[raw, after]),
                      patch.object(row.batch, "originals", return_value={row.batch.INDEX: hashlib.sha256(raw).hexdigest()}),
                      patch.object(row, "confirm_notice_pose"), patch.object(row, "notice_reset_landing"),
                      patch.object(row, "observe", side_effect=read), patch.object(row, "save"),
                      patch.object(row, "take", return_value=nullcontext(Mock()))):
                    row.prepare_notice(ctx, row.MenuSample(ready_fields, ("boot", 2, 1)), Mock(), census)
                self.assertEqual([c.args[0] for c in ctx.play.call_args_list],
                                 ["record-popup", "record-cpu", "quick-reset"] if neutral else ["play-cpu"])

    def test_occupied_seats_refuse_before_input_without_matching_reset_landing(self):
        raw = b'{"active":{"player":"a","cpu":"b"}}'
        ready = row.MenuSample({"recording.popup.role": "player", **row.IDLE}, ("boot", 2, 1))
        body = {"kind": 2, "situation": 0, "frame": 9, "x": 2., "y": 1., "lr": 1., "dmg": 0.}
        landing = {"0": body, "1": {**body, "kind": 3}}
        proof = {"event": "reset", "active_clock": ["boot"], "idle_clock": ["boot"],
                 "transition": {"chord": "quick-reset", "landing": {"positions": landing}}}
        with TemporaryDirectory() as out:
            ctx = Mock()
            ctx.runner.out = out
            path = Path(out) / "recording-discard-reset" / "recording-discard-reset.json"
            path.parent.mkdir()
            census = Mock(return_value={"recording-index.json": hashlib.sha256(raw).hexdigest()})
            actual = {int(s): {**b, "frame": 11} for s, b in landing.items()}
            for condition in ("missing", "other-boot", "moved", "swapped"):
                with self.subTest(condition=condition):
                    if condition != "missing":
                        data = {**proof, "active_clock": ["other" if condition == "other-boot" else "boot"]}
                        path.write_text(json.dumps(data))
                    bodies = {s: dict(b) for s, b in actual.items()}
                    if condition == "moved":
                        bodies[1]["x"] += 1.
                    if condition == "swapped":
                        bodies[0]["kind"] = 3
                    with (patch.object(row, "file_bytes", return_value=raw),
                          patch.object(row.batch, "originals", return_value={row.batch.INDEX: hashlib.sha256(raw).hexdigest()}),
                          patch.object(row, "settled_pose", return_value=bodies),
                          patch.object(row, "take", return_value=nullcontext(Mock()))):
                        with self.assertRaisesRegex(RuntimeError, "witness|landing"):
                            row.prepare_notice(ctx, ready, Mock(), census)
                    ctx.play.assert_not_called()
            self.assertEqual(row.notice_reset_landing(ctx, "boot"), landing)
            with patch.object(row, "settled_pose", return_value=actual):
                self.assertEqual(row.confirm_notice_pose(ctx, landing), actual)

    def test_lost_record_receipt_discards_only_a_witnessed_setup_take(self):
        fields = {"scene": "training", "open": "0", "recording.popup.open": "0",
                  "recording.popup.role": "player", **row.IDLE}
        ready = row.MenuSample(fields, ("boot", 2, 1))
        raw = b'{"active":{"player":"first","cpu":"second"}}'
        for active, expected in (("player", ["record-cpu", "quick-reset"]),
                                 ("cpu", ["record-cpu"]), ("", ["record-cpu"])):
            with self.subTest(active=active):
                ctx = Mock()
                current = row.MenuSample({**fields, "recording.capture.role": active}, ("boot", 2, 2))
                opened = row.MenuSample({**fields, "recording.popup.open": "1"}, ("boot", 2, 2))
                ctx.play.side_effect = [None, RuntimeError("pad receipt lost"), None]
                census = Mock(return_value={"recording-index.json": hashlib.sha256(raw).hexdigest()})
                with (patch.object(row, "file_bytes", return_value=raw),
                      patch.object(row.batch, "originals", return_value={row.batch.INDEX: hashlib.sha256(raw).hexdigest()}),
                      patch.object(row, "confirm_notice_pose"), patch.object(row, "notice_reset_landing"),
                      patch.object(row, "observe", side_effect=[opened, opened, ready, current, ready]),
                      patch.object(row, "take", return_value=nullcontext(Mock()))):
                    with self.assertRaisesRegex(RuntimeError, "pad receipt lost"):
                        row.prepare_notice(ctx, ready, Mock(), census)
                self.assertEqual([call.args[0] for call in ctx.play.call_args_list], ["record-popup", *expected])

    def test_first_chord_saves_native_defaults_in_an_initially_absent_index(self):
        native = b'{"schema_version":1,"migrated":false,"last_used":{"macro":{},"save":{},"sequence":{},"combo":{}},"hot":{"macro":[],"save":[],"sequence":[],"combo":[]},"loop":{"player":1,"cpu":1},"active":{"player":null,"cpu":null},"chord_notice_seen":true}'
        ctx = Mock()
        ready = row.MenuSample({}, ("boot", 2, 1))
        inventory = Mock(side_effect=[{}, {"recording-index.json": hashlib.sha256(native).hexdigest()}])
        with (patch.object(row, "file_bytes", side_effect=[None, None, None, native]), patch.object(row, "save"),
              patch.object(row.batch, "originals", return_value={}),
              patch.object(row.batch, "load", return_value={"files": {}}),
              patch.object(row.batch, "admitted_index", return_value=(None, None, None, None, [])),
              patch.object(row.batch, "index_receipt") as retain,
              patch.object(row, "observe", return_value=ready), patch.object(row, "take", return_value=nullcontext(Mock()))):
            self.assertIs(row.prepare_notice(ctx, ready, Mock(), inventory), ready)
        self.assertEqual(retain.call_args.kwargs["expected"], native)
        ctx.play.assert_called_once_with("play-player", among=("play-player", "play-cpu"))

    def test_first_use_accepts_the_original_native_reset_without_a_previous_recording(self):
        with TemporaryDirectory() as directory:
            out = Path(directory)
            row_dir = out / "setup-training-reset"
            row_dir.mkdir()
            ctx = SimpleNamespace(runner=SimpleNamespace(out=out), row_dir=row_dir, on="offline")
            def bodies(frame):
                return {str(i): {"frame": frame, "kind": i, "situation": 0, "x": i, "y": 0, "lr": 1, "dmg": 0}
                        for i in (0, 1)}
            receipt = {"boot": "boot", "instance": "offline", "chord": "quick-reset",
                       "segment_sha256": "a"*64, "before": bodies(7), "landing": bodies(18)}
            ctx.runner.plan = {"segments":{"quick-reset":{"sha256":"a"*64}}}
            row.publish_reset_landing(ctx, receipt)
            self.assertEqual(row.notice_reset_landing(ctx, "boot"), bodies(18))
            with self.assertRaises(RuntimeError):
                row.notice_reset_landing(ctx, "other")
            file = row_dir / "native-reset-landing.json"
            file.write_text(file.read_text().replace('"frame": 18', '"frame": 7'))
            with self.assertRaises(RuntimeError):
                row.notice_reset_landing(ctx, "boot")

    def test_preliminary_reset_requires_the_original_pair_or_a_prior_landing_before_input(self):
        ready = row.MenuSample({}, ("boot", 1, 10))
        native = row.MenuSample({}, ("boot", 1, 11))
        ctx = Mock(on="offline")
        ctx.runner.plan = {"segments": {"quick-reset": {"sha256": "e" * 64}}}
        def bodies(frame):
            return {i: {"frame": frame, "kind": i, "situation": 0, "x": 1.0 * i, "y": 0, "lr": 1, "dmg": 0} for i in (0, 1)}
        with TemporaryDirectory() as out:
            ctx.runner.out = out
            setup = {"id": "session-training", "status": "PASS", "results": [{"on":"offline", "run":"routes:parity_training",
                     "value":{"main":{"boot":"boot"}, "route":{"bridge_boot":"boot"}, "stage":0, "fighters":bodies(1)}}]}
            (Path(out) / "session-training.json").write_text(json.dumps(setup))
            for condition in ("owned", "moved", "stale", "foreign-boot"):
                with self.subTest(condition=condition):
                    ctx.reset_mock()
                    before, after = bodies(2), bodies(3)
                    if condition == "moved":
                        before[1]["x"] += 4
                    if condition == "stale":
                        after[1]["frame"] = before[1]["frame"]
                    screen = native if condition != "foreign-boot" else row.MenuSample({}, ("other", 1, 11))
                    with (patch.object(row,"index_state",return_value={"active":{"player":"a","cpu":"b"}}),
                          patch.object(row,"settled_pose",side_effect=[before, after]),
                          patch.object(row,"observe",return_value=screen), patch.object(row,"publish_reset_landing") as write):
                        if condition == "owned":
                            self.assertEqual(row.preparatory_reset(ctx,ready,None),row.coordinates(after))
                            self.assertEqual(write.call_args.args[1]["before"],before)
                            self.assertEqual(write.call_args.args[1]["landing"],after)
                        else:
                            with self.assertRaises(RuntimeError):
                                row.preparatory_reset(ctx,ready,None)
                            write.assert_not_called()
                    if condition in ("owned","stale"):
                        ctx.play.assert_called_once_with("quick-reset")
                    else:
                        ctx.play.assert_not_called()

    def test_an_acknowledged_profile_performs_no_setup_input(self):
        ctx = Mock()
        with patch.object(row, "file_bytes", return_value=b'{"chord_notice_seen":true}'):
            row.prepare_notice(ctx, Mock(), Mock(), None)
        ctx.play.assert_not_called()

class EmptySavesTests(unittest.TestCase):
    def test_read_only_heading_requires_the_zero_glyph_in_a_bounded_viewport(self):
        left, top, _, _ = library.XPS_GAME_VIEWPORT
        image = Image.new("L", (1920, 1080), 20)
        image.paste(64, (418, 302, 1514, 303))  # Recording page divider in the windowed original.
        for box, rows in library.EMPTY_SAVES_INK.values():
            for y, bits in enumerate(rows):
                for x, bit in enumerate(f"{int(bits, 16):0{box[2] - box[0]}b}"):
                    if bit == "1":
                        image.putpixel((left + box[0] + x, top + box[1] + y), 230)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "column.png"
            image.save(path)
            self.assertEqual(library.empty_saves_heading(path)["viewport"], library.XPS_GAME_VIEWPORT)
            image.crop((0, 0, 1600, 960)).save(path)
            with self.assertRaisesRegex(RuntimeError, "uniquely qualified"):
                library.empty_saves_heading(path)
            box, _ = library.EMPTY_SAVES_INK["zero"]
            left, top = left + box[0], top + box[1]
            width, height = box[2] - box[0], box[3] - box[1]
            image.paste(20, (left, top, left + width, top + height))
            image.save(path)
            with self.assertRaisesRegex(RuntimeError, "uniquely qualified"):
                library.empty_saves_heading(path)
            # The native "1" on the same still, from the neighboring Macros repeat caption.
            one = (0x0, 0xc, 0x3c, 0xc, 0x4, 0x4, 0x4, 0x4, 0x4, 0x4, 0x4, 0x4)
            for y, bits in enumerate(one, start=1):
                for x, bit in enumerate(f"{bits:08b}", start=1):
                    if bit == "1":
                        image.putpixel((left + x, top + y), 230)
            image.save(path)
            with self.assertRaisesRegex(RuntimeError, "uniquely qualified"):
                library.empty_saves_heading(path)

    def test_fullscreen_original_and_false_page_controls(self):
        # This lossless region includes the original title and count before capture normalization.
        with Image.open(Path(__file__).parent / "refs" / "empty-saves-fullscreen-detail.png") as detail:
            frame = Image.new("RGB", (1920, 1080), "#0d0d0d")
            frame.paste(detail, (530, 210))
        frame.paste("#3d434e", (80, 151, 1840, 153))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "recording.png"
            frame.save(path)
            proof = library.empty_saves_heading(path)
            self.assertEqual(proof["viewport"], (0, 0, 1920, 1080))
            self.assertEqual(proof["reference_sha256"],
                             "5f53518df3fbac70b13ea16f0762ea009443056ca30f792513b91ac98a2f2fb2")
            for change in ("wrong-count", "eight", "blank", "wrong-viewport", "ambiguous-viewport"):
                with self.subTest(change=change):
                    negative = frame.copy()
                    if change == "wrong-count":
                        negative.paste("#0d0d0d", (711, 217, 729, 241))
                        negative.paste("white", (718, 220, 721, 237))  # A one in the number cell.
                    elif change == "eight":
                        # A crossbar in the original zero still has ink distance 0.286.
                        negative.paste((183, 186, 193), (714, 229, 725, 231))
                    elif change == "blank":
                        negative.paste("#0d0d0d", (530, 210, 744, 250))
                    elif change == "wrong-viewport":
                        # Heading and zero still present. The captured viewport has a different width.
                        negative.paste("#0d0d0d", (80, 151, 100, 153))
                    else:
                        negative.paste("#3d434e", (418, 302, 1514, 303))
                    negative.save(path)
                    with self.assertRaisesRegex(RuntimeError, "uniquely qualified"):
                        library.empty_saves_heading(path)

    def test_empty_snapshot_proves_native_transition_still_and_inventory_once(self):
        raw_index = b'{"active":{},"bound_save":null}'
        census = {"recording-index.json": hashlib.sha256(raw_index).hexdigest()}
        expected_macros = {**row.RECORDING_MENU, "list": "recording/page/8/1", "list.count": "2",
                           "list.index": "1", "list.value": "Repeat", "ack": "14", "recording.page.role": "player"}
        expected_saves = {**row.EMPTY_SAVES_PAGE, "ack": "15", "recording.page.role": "player"}

        def reply(fields, rev, frame):
            return SimpleNamespace(values=fields, block={"boot": "boot", "rev": rev, "frame": frame}, connection=7)

        with TemporaryDirectory() as directory:
            path = Path(directory) / "complete.png"
            path.write_bytes(b"captured")
            for stop in (None, "other-page", "stale-ack", "stale-still", "before-menu", "inventory"):
                with (self.subTest(stop=stop), patch.object(row, "file_bytes", side_effect=[raw_index, None]),
                      patch.object(row, "section") as section, patch.object(row.routes, "BridgePickerIO") as bridge,
                      patch.object(row, "empty_saves_heading", return_value={"viewport": [0, 0, 1280, 720]}) as heading,
                      patch.object(row.routes, "tr_close") as close, patch.object(row, "save") as save):
                    ctx = Mock()
                    ctx.shot.return_value = path
                    ctx.runner._still_record.return_value = {
                        "status": "refused" if stop == "stale-still" else "fresh",
                        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "boot": "boot",
                        "frame": 42865 if stop == "before-menu" else 42885,
                    }
                    observed_saves = dict(expected_saves)
                    if stop == "other-page":
                        observed_saves["list"] = "recording/page/8/0"
                    if stop == "stale-ack":
                        observed_saves["ack"] = "14"
                    io = bridge.return_value
                    io.read.side_effect = [
                        reply(expected_macros, 26, 42856),
                        reply(observed_saves, 27, 42876),
                        RuntimeError("no qualified destination") if stop in ("other-page", "stale-ack")
                        else reply(expected_saves, 27, 42886),
                    ]
                    inventory = Mock(return_value={} if stop == "inventory" else census)
                    if stop:
                        with self.assertRaisesRegex(RuntimeError, "full file inventory|fresh still|qualified destination"):
                            row.library_snapshot(ctx, ["saves/unused.json"], inventory=inventory, label="witness")
                        close.assert_not_called()
                        heading.assert_not_called()
                    else:
                        result = row.library_snapshot(ctx, ["saves/unused.json"], inventory=inventory, label="witness")
                        self.assertEqual(result["counts"], [0, 2])
                        self.assertEqual(result["empty_inventory"], census)
                        heading.assert_called_once_with(path)
                        close.assert_called_once_with(ctx)
                        receipt = save.call_args.args[2]
                        self.assertEqual(receipt["saves"]["values"]["list"], "page")
                        self.assertEqual(receipt["index"], json.loads(raw_index))
                        self.assertEqual(receipt["inventory"], census)
                    if stop in ("other-page", "stale-ack", "inventory"):
                        ctx.shot.assert_not_called()
                    if stop == "inventory":
                        section.assert_not_called()
                        ctx.press.assert_not_called()
                    else:
                        section.assert_called_once_with(ctx, 8, 1)
                        ctx.press.assert_called_once_with("left", 88)
                        io.cursor.close.assert_called_once()

    def test_occupied_snapshot_keeps_the_specialized_saves_then_macros_navigation(self):
        ctx = Mock()
        raw_index = b'{"bound_save":"existing"}'
        census = {"recording-index.json": hashlib.sha256(raw_index).hexdigest(),
                  "saves/existing.json": hashlib.sha256(b"save").hexdigest()}
        inventory = Mock(return_value=census)
        with (patch.object(row, "file_bytes", side_effect=[raw_index, b"save"]),
              patch.object(row, "section", side_effect=[{"list.count": "1"}, {"list.count": "3"}]) as section,
              patch.object(row.routes, "tr_close") as close):
            result = row.library_snapshot(ctx, ["saves/existing.json"], inventory=inventory)
        self.assertEqual(result["counts"], [1, 3])
        self.assertEqual(section.call_args_list[0].args, (ctx, 8, 0))
        self.assertEqual(section.call_args_list[1].args, (ctx, 8, 1))
        close.assert_called_once_with(ctx)
        inventory.assert_called_once_with(ctx)
        self.assertEqual(result["inventory"], census)
        ctx.shot.assert_not_called()

    def test_default_census_reads_all_recording_files_only_from_a_claimed_profile(self):
        with TemporaryDirectory() as directory:
            run = Path(directory)
            claim = run / "state/lifecycle.json"
            claim.parent.mkdir()
            claim.write_text('{"claimed":true,"token":"owned","released":false}')
            profile = run / "work/profile"
            root = profile / "user/sdmc/ultimate/TrainingRooms"
            (root / "macros/nested").mkdir(parents=True)
            data = {"recording-index.json": b"{}", "save_states.json": b"[]", "macros/nested/other.pos": b"raw"}
            for name, raw in data.items():
                (root / name).write_bytes(raw)
            (root / "settings.json").write_bytes(b"not library data")
            ctx = SimpleNamespace(runner=SimpleNamespace(boot_directory=run), instance={"profile": str(profile)})
            self.assertEqual(row.live_recording_inventory(ctx),
                             {name: hashlib.sha256(raw).hexdigest() for name, raw in data.items()})
            ctx.instance["profile"] = str(run / "other-profile")
            with self.assertRaisesRegex(RuntimeError, "claimed private Eden profile"):
                row.live_recording_inventory(ctx)
            ctx.instance["profile"] = str(profile)
            claim.write_text('{"claimed":true,"token":"owned","released":true}')
            with self.assertRaisesRegex(RuntimeError, "claimed private Eden profile"):
                row.live_recording_inventory(ctx)


class DiscardTests(unittest.TestCase):
    def setUp(self):
        self.baseline = {"active": {"player": "untouched", "cpu": None}, "bound_save": "home",
                         "files": {"macros/untouched.json": "abc", "macros/next.json": None},
                         "counts": [1, 3], "inventory": {"macros/original.json": "e" * 64}}
        self.empty = {"recording.capture.role": "", "playback.indicator": ""}
        self.active = Mock(clock=("boot", 17, 1), values={"recording.capture.role": "cpu"})
        self.after = Mock(clock=("boot", 17, 2), values=self.empty)

    def test_release_training_pair_uses_the_current_complete_native_fighters(self):
        state = {"scene": {"class":"training"}, "fighters": {0:{"frame":20}, 1:{"frame":21}}}
        with patch.object(row, "battle_state", return_value=state):
            self.assertEqual(row.pair(Mock()), {"frame":20, "positions":state["fighters"]})
            state["fighters"].pop(1)
            with self.assertRaises(RuntimeError):
                row.pair(Mock())

    def test_only_a_discard_in_the_same_boot_succeeds(self):
        row.prove_discard(self.active, self.after, "cpu", self.baseline, self.baseline)
        for clock, state in [(("other", 17, 2), self.empty), (("boot", 19, 2), self.empty), (self.active.clock, self.empty),
                             (self.after.clock, {**self.empty, "recording.capture.role": "cpu"}),
                             (self.after.clock, {**self.empty, "playback.indicator": "cpu"})]:
            with self.subTest(clock=clock, state=state), self.assertRaises(RuntimeError):
                row.prove_discard(self.active, Mock(clock=clock, values=state), "cpu", self.baseline, self.baseline)

    def test_changed_files_counts_binding_or_active_role_are_failures(self):
        for key, value in [("files", {"macros/next.json": "unexpected"}), ("counts", [2, 4]),
                           ("active", {"player": None, "cpu": None}), ("bound_save", None)]:
            with self.subTest(key=key), self.assertRaises(RuntimeError):
                row.prove_discard(self.active, self.after, "cpu", self.baseline, {**self.baseline, key: value})

    def test_old_build_cannot_pass_on_an_already_idle_capture(self):
        self.active.values["recording.capture.role"] = ""
        with self.assertRaises(RuntimeError):
            row.prove_discard(self.active, self.after, "cpu", self.baseline, self.baseline)

    def test_tr_menu_uses_only_the_crc_checked_provider_clock(self):
        sample = SimpleNamespace(block={"boot":"one", "rev":7},connection=3,values=self.empty)
        io = Mock()
        io.read.return_value = sample
        ctx = Mock()
        self.assertEqual(row.observe(ctx,"tr.menu",self.empty,io=io).clock, ("one",3,7))
        with self.assertRaisesRegex(RuntimeError, "discontinuity"):
            row.observe(ctx,"tr.menu",self.empty, row.MenuSample({},("two",3,1)),io=io)

    def test_grounded_settling_uses_string_wire_fields(self):
        bodies = {k:{"x":str(k),"y":"0.01","status":"0","situation":"0","frame":"100"} for k in (0,1)}
        later = {k:{**v,"frame":"101"} for k,v in bodies.items()}
        with patch.object(row,"pair",side_effect=[{"positions":bodies},{"positions":later}]):
            self.assertEqual(row.coordinates(row.settled_pose(Mock())), [(0.0,.01),(1.0,.01)])

    def test_load_requires_this_boot_and_the_actual_bytes_of_both_saved_fighters(self):
        actors = {n:{"fighter_kind":i,"x":float(i),"y":.01,"lr":1,"situation_kind":0}
                  for i,n in enumerate(("player","cpu"))}
        raw = json.dumps(actors).encode()
        pin = hashlib.sha256(raw).hexdigest()
        bound = {"id":"home","path":"saves/home.json","sha256":pin,**actors}
        proof = {"boot":"one","bound":bound}
        with patch.object(row,"file_bytes",return_value=raw):
            self.assertEqual(row.bound_pair(Mock(),"one","home",{"saves/home.json":pin},proof), actors)
            for bad in ({**proof,"boot":"other"}, {**proof,"bound":{**bound,"id":"elsewhere"}},
                        {**proof,"bound":{**bound,"sha256":"0"*64}}):
                with self.subTest(bad=bad), self.assertRaises(RuntimeError):
                    row.bound_pair(Mock(),"one","home",{"saves/home.json":pin},bad)

    def test_full_inventory_catches_an_unpredicted_output(self):
        before={"macros/old.json":"1"*64}
        with self.assertRaisesRegex(RuntimeError,"unexpected"):
            row.same_inventory(before,{**before,"macros/unexpected.json":"2"*64})

    def test_restore_does_not_finalize_an_active_take_or_mask_the_boundary_failure(self):
        with (patch.object(row,"observe") as read, patch.object(row,"set_popup_role") as change):
            read.return_value = row.MenuSample({"scene":"training","recording.capture.role":"cpu"},("boot",0,5))
            row.restore_role(Mock(),"player","boot")
            change.assert_not_called()
            read.return_value = row.MenuSample({"scene":"training","recording.capture.role":""},("boot",0,6))
            change.side_effect=RuntimeError("unreachable popup")
            with self.assertRaisesRegex(RuntimeError, "original boundary failed") as seen:
                with row.role_cleanup(Mock(),"player","boot"):
                    raise RuntimeError("original boundary failed")
            self.assertIn("unreachable popup",str(seen.exception.__notes__))

    def test_previously_live_old_capture_times_out_before_reporting_idle(self):
        io = Mock()
        io.read.return_value = SimpleNamespace(block={"boot":"old","rev":9},connection=0,
                                             values={"recording.capture.role":"cpu","playback.indicator":""})
        with patch.object(row.time,"monotonic",side_effect=[0,0,.1,2]), self.assertRaisesRegex(RuntimeError, "did not reach"):
            row.observe(Mock(),"tr.menu",self.empty,cap=1,io=io)

    def test_release_load_requires_both_displaced_then_both_newer_native_landings(self):
        saved = {name: {"fighter_kind":i+8,"x":i,"y":0,"lr":1}
                 for i,name in enumerate(("player","cpu"))}

        def report(frame, xs, *, frames=None, facing=(1,1), ground=(0,0)):
            return {"frame":frame,"positions":{i:{
                "kind":str(i+8),"x":str(xs[i]),"y":"0","lr":str(facing[i]),
                "situation":str(ground[i]),"frame":str((frames or (frame,frame))[i])} for i in (0,1)}}

        before = report(11,(-5,7))
        landed = report(16,(0,1))
        trace = Mock(return_value={"external":1})
        point = {"id":"1","address":"0x1200","process_id":"2","target":"native-load",
                 "state":"armed","mode":"counters","hits":"4"}
        order = []
        def anchor(ctx, boot, pair):
            order.append("anchor")
            return {"p1_trace_frame": 41}
        counter = Mock(side_effect=[point, {**point, "hits":"5"}])
        with (patch.object(row, "pair", side_effect=[before,report(12,(0,7)),landed]),
              patch.object(row,"observe",return_value=row.MenuSample({},("one",0,3))),
              patch.object(row.routes,"play",side_effect=lambda *args: order.append("press") or "real-chord") as play):
            result = row.accepted_placement(Mock(), saved, boot="one", trace_witness=trace, load_counter=counter, before_chord=anchor)
        self.assertEqual(order, ["anchor", "press"])
        self.assertEqual(result["before_chord"], {"p1_trace_frame":41})
        self.assertEqual(result["release_load"]["after"]["hits"] - result["release_load"]["before"]["hits"], 1)
        self.assertEqual(result["before_load"],before)
        self.assertEqual(result["landing"],landed)
        self.assertEqual(result["restored_poses"],[(0.,0.),(1.,0.)])
        self.assertEqual([sample["frame"] for sample in result["pose_sequence"]],[11,12,16])
        self.assertEqual(result["trace"],{"external":1})
        self.assertEqual(trace.call_args.args[1:],("one",before,landed))
        play.assert_called_once()

        for incumbent in (report(11,(0,7)),report(11,(-5,1)),landed):
            with (self.subTest(incumbent=incumbent),
                patch.object(row,"pair",return_value=incumbent),
                patch.object(row,"observe",return_value=row.MenuSample({},("one",0,3))),
                patch.object(row.routes,"play") as play, self.assertRaisesRegex(RuntimeError,"displaced")):
                row.accepted_placement(Mock(),saved,boot="one")
            play.assert_not_called()

        for bad in (report(12,(0,1),frames=(12,11)),report(12,(0,1),facing=(1,-1)),
                    report(12,(0,1),ground=(0,1)),report(12,(0,7))):
            with (self.subTest(bad=bad),
                patch.object(row,"pair",side_effect=[before,bad]),
                patch.object(row,"observe",return_value=row.MenuSample({},("one",0,3))),
                patch.object(row.routes,"play"),patch.object(row.time,"monotonic",side_effect=[0,0,30]),
                self.assertRaisesRegex(RuntimeError,"landing")):
                row.accepted_placement(Mock(),saved,boot="one")

    def test_new_boot_cannot_supply_the_landing(self):
        before = {"frame":7,"positions":{i:{"kind":"8","x":"2","y":"0","lr":"1","situation":"0","frame":"7"}
                                         for i in (0,1)}}
        landing = {"frame":9,"positions":{i:{**v,"x":"0","frame":"9"} for i,v in before["positions"].items()}}
        saved = {name:{"fighter_kind":8,"x":0,"y":0,"lr":1} for name in ("player","cpu")}
        with (patch.object(row,"pair",side_effect=[before,landing]),
              patch.object(row,"observe",side_effect=[row.MenuSample({},("one",0,1)),row.MenuSample({},("two",0,2))]),
              patch.object(row.routes,"play"),self.assertRaisesRegex(RuntimeError,"boot")):
            row.accepted_placement(Mock(),saved,boot="one")

    def test_all_three_entries_use_a_moving_cpu_and_recheck_the_same_full_inventory(self):
        here=Path(__file__).resolve().parent
        actors={name:{"x":i,"y":0,"lr":1,"fighter_kind":i,"situation_kind":0} for i,name in enumerate(("player","cpu"))}
        bodies={i:{"x":str(i),"y":"0","lr":"1","kind":str(i)} for i in (0,1)}
        ready={"scene":"training","open":"0","recording.popup.open":"0","recording.popup.role":"cpu",**self.empty}
        moved=[(0.,0.),(8.,0.)]
        for event in ("reset","quit","load"):
            with self.subTest(event=event), ExitStack() as stack:
                ctx=Mock()
                ctx.runner.base=str(here)
                counter=0
                def observe(_,provider,fields,*args,**kwargs):
                    nonlocal counter
                    counter+=1
                    return row.MenuSample({**ready,**fields},("one",0,counter))
                def mock(owner,name,**kwargs):
                    return stack.enter_context(patch.object(owner,name,**kwargs))
                mock(row,"observe",side_effect=observe)
                mock(row,"file_bytes",return_value=b'{"chord_notice_seen":true}')
                mock(row,"index_state",return_value={"bound_save":"home"})
                prime = mock(row, "preparatory_reset", side_effect=lambda c, *_: (c.play("quick-reset"), row.coordinates(bodies))[1])
                mock(row,"take_paths",return_value=[])
                mock(row,"library_snapshot",return_value=self.baseline)
                mock(row,"set_popup_role",return_value="player")
                mock(row,"settled_pose",return_value=bodies)
                def sample(frame, p1, cpu):
                    return {"frame":frame, "positions":{i:{"frame":str(frame),"x":x,"y":0}
                                                         for i,x in enumerate((p1,cpu))}}
                samples = ([sample(11,-1,1)] if event == "load" else []) + [sample(12,0,1),sample(13,0,8)]
                positions=mock(row,"pair",side_effect=samples)
                mock(row,"await_pose",return_value=sample(22,0,1))
                mock(row,"save",side_effect=lambda _,label,data:data)
                mock(row,"take",return_value=nullcontext(Mock()))
                mock(row,"accepted_placement",return_value={"line":"accepted"})
                mock(row,"bound_pair",return_value=actors)
                mock(row.batch,"shared_owners",return_value={})
                mock(row.routes,"_fetch_settings",return_value=(here/"recording-bindings.json").read_bytes())
                mock(row.routes,"BridgePickerIO")
                mock(row.routes,"quit_training",return_value={"boot":"one","screen":"css.training"})
                reenter=mock(row.routes,"reach_training")
                mock(row.routes,"fighter_entry",side_effect=lambda who:{"kind":["Mario","Kazuya"].index(who)})
                ctx.instance = {"profile": "/unused-test-profile"}
                mock(row.batch, "originals", return_value={})
                census = mock(row, "live_recording_inventory", return_value=self.baseline["inventory"])
                result = row.discard(ctx, event, reentry_fighters=("Mario", "Kazuya"), load_proof={"test": True})
                self.assertEqual(result["inventory_before"], result["inventory_after"])
                self.assertEqual(result["inventory_before"], self.baseline["inventory"])
                self.assertEqual([entry.kwargs["inventory"] for entry in row.library_snapshot.call_args_list],
                                 [census, census])
                census.assert_called_once_with(ctx)
                self.assertEqual(result["role"],"cpu")
                self.assertEqual(result["moved"],moved)
                self.assertEqual(positions.call_count,len(samples))
                self.assertEqual(reenter.call_count,int(event=="quit"))
                inputs=[c.args[0] for c in ctx.play.call_args_list]
                self.assertEqual(inputs.count("record-cpu"),1)
                self.assertEqual(inputs.count("quick-reset"),2 if event=="reset" else 0)
                self.assertEqual([c.args for c in ctx.stick.call_args_list],
                                 ([(-.75,0)] if event == "load" else []) + [(.75,0)])
                self.assertTrue(all(c.kwargs == {"ms":270} for c in ctx.stick.call_args_list))


class OccupiedCensusTests(unittest.TestCase):
    def test_occupied_snapshot_protects_each_unrelated_declared_asset_and_exact_index(self):
        sha = lambda data: hashlib.sha256(data).hexdigest()
        records = {
            "recording-index.json": b'{"bound_save":"home","active":{"player":null,"cpu":null}}',
            "saves/home.json": b"bound native save",
            "saves/other.json": b"unrelated save",
            "combos/other.json": b"unrelated combo",
            "sequences/other.json": b"unrelated sequence",
        }
        active = row.MenuSample({"recording.capture.role": "cpu"}, ("boot", 0, 5))
        idle = row.MenuSample(row.IDLE, ("boot", 0, 6))
        selected = ["saves/home.json", "macros/predicted.json"]

        with TemporaryDirectory() as directory:
            run = Path(directory)
            claim = run / "state/lifecycle.json"
            claim.parent.mkdir()
            claim.write_text('{"claimed":true,"token":"owned","released":false}')
            profile = run / "work/profile"
            root = profile / "user/sdmc/ultimate/TrainingRooms"
            for name, data in records.items():
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_bytes(data)
            ctx = SimpleNamespace(runner=SimpleNamespace(boot_directory=run), instance={"profile": str(profile)})

            def read(_ctx, name, *, missing):
                path = root / name
                return path.read_bytes() if path.exists() else None

            with (patch.object(row, "file_bytes", side_effect=read),
                  patch.object(row, "section", return_value={"list.count": "2"}),
                  patch.object(row.routes, "tr_close")):
                before = row.library_snapshot(ctx, selected, inventory=row.live_recording_inventory)
                self.assertEqual(before["inventory"], {name: sha(data) for name, data in records.items()})
                row.prove_discard(active, idle, "cpu", before,
                                  row.library_snapshot(ctx, selected, inventory=row.live_recording_inventory))
                for name in ("combos/other.json", "sequences/other.json", "saves/other.json", "recording-index.json"):
                    with self.subTest(name=name):
                        # Even a semantically unchanged index must keep its exact bytes.
                        (root / name).write_bytes(records[name] + b" ")
                        after = row.library_snapshot(ctx, selected, inventory=row.live_recording_inventory)
                        self.assertEqual(after["files"], before["files"])
                        self.assertEqual(after["counts"], before["counts"])
                        self.assertEqual(after["inventory"][name], sha(records[name] + b" "))
                        with self.assertRaisesRegex(RuntimeError, name):
                            row.prove_discard(active, idle, "cpu", before, after)
                        (root / name).write_bytes(records[name])

    def test_physical_census_uses_declared_digests_and_checks_stable_take_paths(self):
        active = row.MenuSample({}, ("boot", 0, 5))
        ctx = Mock()
        originals = {"macros/original.json": "1" * 64, "combos/inherited.json": "2" * 64}
        owned = {"sequences/owned.json": "3" * 64}
        observed = {**originals, **owned, "saves/bound.json": "4" * 64,
                    "recording-index.json": "5" * 64, "save_states.json": "6" * 64}
        bridge = Path("/fixture/live/bridge.log")
        with (patch.object(row.batch, "originals", return_value=originals),
              patch.object(row.batch, "shared_owners", return_value=owned),
              patch.object(row, "output_ids", return_value=("macro-1", "save-1")) as predict,
              patch.object(row.routes, "instance_path", return_value=bridge),
              patch("console_observe.Observations") as observations):
            census = observations.return_value
            census.file_digest.side_effect = lambda name, *, allow_absent: observed.get(name)
            self.assertEqual(row.notice_census(ctx, active), {k: v for k, v in observed.items() if k != "saves/bound.json"})
            predict.assert_called_once_with(ctx, originals)
            self.assertIn((("macros/macro-1.pos",), {"allow_absent": True}), census.file_digest.call_args_list)
            census.file_digest.reset_mock()
            result = row.notice_census(ctx, active, take_files=("saves/bound.json", "macros/next.pos"))
            self.assertEqual(result, observed)
            self.assertEqual(predict.call_count, 1)
            self.assertIn((("macros/next.pos",), {"allow_absent": True}), census.file_digest.call_args_list)
            self.assertEqual(observations.call_args.args, (bridge.parent, "boot"))


if __name__ == "__main__":
    unittest.main()
