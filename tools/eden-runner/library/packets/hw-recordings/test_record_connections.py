"""Keep native file, focused row and rendered Connections evidence separate."""
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]
import record_connections as subject


class Connections(unittest.TestCase):
    def test_fixture_requires_original_digest_and_actual_bytes(self):
        raw = b'{"links":[{}],"name":"Proof","recorded_on":"Mario"}'
        sha = hashlib.sha256(raw).hexdigest()
        key = "combos/one.json"
        ctx = Mock()
        with (patch.object(subject.batch, "shared_owners", return_value={}),
              patch.object(subject.batch, "originals", return_value={key: sha}),
              patch.object(subject, "file_bytes", return_value=raw) as read):
            self.assertEqual(subject.combo_fixture(ctx, "one", sha)["name"], "Proof")
            with self.assertRaises(RuntimeError):
                subject.combo_fixture(ctx, "one")
            with self.assertRaises(RuntimeError):
                subject.combo_fixture(ctx, "one", "a"*64)
            read.return_value += b" "
            with self.assertRaises(RuntimeError):
                subject.combo_fixture(ctx, "one", sha)

    def test_runtime_owned_combo_and_native_order_exclude_input_only_drills(self):
        ctx = Mock()
        records = {"aa": {"name":"Z"}, "bb":{"name":"A"}, "drill":{"name":"First","kind":"input_drill"}}
        files = {f"combos/{name}.json":json.dumps(value).encode() for name,value in records.items()}
        SHAs = {p:hashlib.sha256(data).hexdigest() for p,data in files.items()}
        page = {"list":subject.PAGE, "list.count":"4", "recording.page.role":"player"}
        with (patch.object(subject.batch, "shared_owners", return_value=SHAs),
              patch.object(subject.batch, "originals", return_value={}),
              patch.object(subject,"file_bytes",side_effect=lambda _,p,**kw:
                           b'{"hot":{"combo":["deleted","drill","aa"]}}' if kw.get("missing") else files[p]),
              patch.object(subject,"section",return_value=page),
              patch.object(subject,"at",return_value={**page, "list.index":"2"}) as focus):
            self.assertEqual(subject.combo_fixture(ctx,"bb"), records["bb"])
            self.assertEqual(subject.focus_combo(ctx,"bb")["list.index"],"2")
            focus.assert_called_once_with(ctx, "recording/page/9/1", 2)

    def test_fresh_native_list_has_no_hot_files_until_the_index_exists(self):
        digest = "a"*64
        page = {"list":subject.PAGE, "list.count":"3", "recording.page.role":"player"}
        with (patch.object(subject.batch, "shared_owners", return_value={}),
              patch.object(subject.batch, "originals", return_value={"combos/one.json":digest}),
              patch.object(subject, "combo_fixture", return_value={"name":"One"}),
              patch.object(subject, "file_bytes", return_value=None) as read,
              patch.object(subject, "section", return_value=page),
              patch.object(subject, "at", return_value={**page, "list.index":"1"}) as focus):
            ctx = Mock()
            subject.focus_combo(ctx, "one")
            read.assert_called_once_with(ctx, "recording-index.json", missing=True)
            focus.assert_called_once_with(ctx, subject.PAGE, 1)
            read.return_value = b"{}"
            with self.assertRaises(KeyError):
                subject.focus_combo(ctx, "one")

    def test_independent_label_tracks_the_outline_and_rejects_another_combo(self):
        refs = HERE / "refs"
        with tempfile.TemporaryDirectory() as tmp:
            candidate = Path(tmp) / "frame.png"
            frame = Image.new("RGB", (1280, 720), "#0d0d0d")
            draw = ImageDraw.Draw(frame)
            draw.rectangle((347, 460, 1226, 494), outline="white")
            draw.rectangle((347, 460, 350, 494), fill="white")
            with Image.open(refs / "combo-1-page.png") as label:
                frame.paste(label, (357, 462))
            frame.save(candidate)
            receipt = Mock(side_effect=lambda path: {"status":"fresh", "boot":"same", "frame":108,
                                                      "sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
            ctx = Mock(runner=SimpleNamespace(base=HERE, _still_record=receipt))
            ctx.shot.return_value = candidate
            before = SimpleNamespace(block={"boot":"same","frame":108}, connection=0, values={"ack":"12"})
            with (patch.object(subject, "save"),
                  patch.object(subject.routes, "_tr_current", return_value=before) as current):
                self.assertIs(subject.verify_combo_label(ctx, Mock(), before, "combo-1", "page"), before)
                with self.assertRaisesRegex(RuntimeError, "did not identify"):
                    subject.verify_combo_label(ctx, Mock(), before, subject.KIRBY_ID, "page")
                for variant in ("missing digit", "different digit", "appended dot"):
                    edited = frame.copy()
                    if variant == "appended dot":
                        ImageDraw.Draw(edited).point((429, 475), fill="white")
                    else:
                        ImageDraw.Draw(edited).rectangle((417, 463, 426, 478), fill="#0d0d0d")
                        if variant == "different digit":
                            with Image.open(refs / "kirby-tilt-up-2-page.png") as other:
                                edited.paste(other.crop((91, 0, 104, 18)), (417, 462))
                    edited.save(candidate)
                    with self.subTest(variant=variant), self.assertRaisesRegex(RuntimeError, "did not identify"):
                        subject.verify_combo_label(ctx, Mock(), before, "combo-1", "page")
                frame.save(candidate)
                current.return_value = SimpleNamespace(block={"boot":"same","frame":108}, connection=0, values={"ack":"13"})
                with self.assertRaisesRegex(RuntimeError, "focus changed"):
                    subject.verify_combo_label(ctx, Mock(), before, "combo-1", "page")
                receipt.side_effect = None
                receipt.return_value = {"status":"fresh", "boot":"same", "frame":107,
                                        "sha256":hashlib.sha256(candidate.read_bytes()).hexdigest()}
                with self.assertRaisesRegex(RuntimeError, "fresh same-boot"):
                    subject.verify_combo_label(ctx, Mock(), before, "combo-1", "page")
                receipt.return_value = {"status":"unverified", "boot":"same"}
                with self.assertRaisesRegex(RuntimeError, "fresh same-boot"):
                    subject.verify_combo_label(ctx, Mock(), before, "combo-1", "page")

    def test_kirby_title_is_exact_for_each_registered_capture_size(self):
        samples = HERE.parents[2] / "test-data"
        with tempfile.TemporaryDirectory() as tmp:
            still = Path(tmp) / "native.png"
            ctx = Mock()
            ctx.runner.base = HERE
            ctx.shot.return_value = still
            before = SimpleNamespace(block={"boot": "same", "frame": 108}, connection=0, values={"ack": "12"})
            ctx.runner._still_record.side_effect = lambda path: {
                "status": "fresh", "boot": "same", "frame": 108,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }

            def verify(frame):
                frame.save(still)
                return subject.verify_combo_label(ctx, Mock(), before, subject.KIRBY_ID, "page")

            with (patch.object(subject, "save") as save,
                  patch.object(subject.routes, "_tr_current", return_value=before)):
                for height in (720, 1080):
                    def scaled(*coordinates):
                        return tuple(x * height // 720 for x in coordinates)

                    native = Image.new("RGB", scaled(1280, 720))
                    with Image.open(samples / f"kirby-focused-card-{height}.png") as card:
                        native.paste(card, scaled(346, 386))
                    with self.subTest(height=height, label="genuine"):
                        self.assertIs(verify(native), before)
                        receipt = save.call_args.args[2]
                        self.assertEqual((receipt["viewport"], receipt["distance"]),
                                         (f"{native.width}x{native.height}", 0.0))
                    for variant in ("Mario", "blank", "missing digit", "appended digit"):
                        changed = native.copy()
                        if variant in ("Mario", "blank"):
                            changed.paste("#0d0d0d", scaled(357, 390, 500, 409))
                            if variant == "Mario":
                                with Image.open(HERE / "refs/combo-1-page.png") as mario:
                                    changed.paste(mario.crop((0, 0, 80, 19)).resize(scaled(80, 19)),
                                                  scaled(357, 390))
                        elif variant == "missing digit":
                            changed.paste("#0d0d0d", scaled(447, 390, 462, 409))
                        else:
                            changed.paste(native.crop(scaled(447, 390, 462, 409)), scaled(466, 390))
                        with self.subTest(height=height, label=variant), self.assertRaisesRegex(
                                RuntimeError, "did not identify"):
                            verify(changed)
                # Even an exact copy of the 1080p raster must fail in a 720p capture.
                with self.assertRaisesRegex(RuntimeError, "did not identify"):
                    verify(native.resize((1280, 720), Image.Resampling.BOX))
                with self.assertRaisesRegex(RuntimeError, "unregistered.*viewport"):
                    verify(native.resize((1600, 900)))

    def test_link_title_arrow_and_neutral_release_are_insufficient(self):
        def combo(events):
            return {"recorded_on":"Mario","name":"Example", "links":[{"from":"aerial","to":"aerial",
                    "verdict":{"kind":"true"},"events": events, "drift":"forward"}]}
        for events in ([], [{"kind":"release","button":"attack","dir":"forward"}],
                       [{"kind":"press","button":"attack","dir":"neutral"}]):
            with self.subTest(events=events), self.assertRaisesRegex(RuntimeError, "direction"):
                subject.review_links(combo(events))
        down = {"kind":"flick","flick":"fast_fall","dir":"down","offset":9}
        jab = {"kind":"press","button":"attack","dir":"neutral","offset":12}
        links = subject.review_links(combo([down,jab]))
        self.assertEqual(links[0]["events"], ["↓ flick", "A"])
        self.assertEqual(links[0]["drift"], "→")

    def test_every_link_needs_its_own_events(self):
        link = {"from":"jab", "to":"up_tilt", "verdict":{"kind":"true"},
                "events":[{"kind":"press","button":"attack","dir":"up"}]}
        with self.assertRaisesRegex(RuntimeError, "events"):
            subject.review_links({"links":[link,{**link,"events":[]}]})

    def test_shipped_original_declares_every_actual_link_event_and_drift(self):
        raw = (HERE / "fixtures/combos/kirby-tilt-up-2.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), subject.KIRBY_SHA)
        record = json.loads(raw)
        self.assertEqual((record["name"], record["recorded_on"]), ("Kirby tilt up 2", "Kirby"))
        self.assertEqual(subject.review_links(record), [{"link":1, "from":"jab", "to":"side_tilt",
                         "verdict":"FALSE", "events":["release", "↑→ A", "release"], "drift":"↑→"}])

    def perform(self, fn, *, flipped_role=False):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            ctx = Mock(row_dir=directory)
            name = "combo-connections" if fn == subject.connections else "combo-drill-footer"
            original = json.loads((HERE / "fixtures/combos/kirby-tilt-up-2.json").read_bytes())
            mario = json.loads((HERE / "fixtures/combos/combo-1.json").read_bytes())
            def record(_, key, digest):
                return original if key == subject.KIRBY_ID else mario
            def focused(_, key):
                return {"list":subject.PAGE, "list.index":"1" if key == "combo-1" else "2",
                        "recording.page.role":"player" if flipped_role else "cpu"}
            (directory / f"{name}-take.json").write_text('{"source":"original.mp4"}')
            cue = Mock()
            with (patch.object(subject, "training"), patch.object(subject, "combo_fixture", side_effect=record),
                  patch.object(subject, "section", return_value={"recording.page.role":"cpu"}),
                  patch.object(subject, "at", return_value={"list.index":"0"}),
                  patch.object(subject, "focus_combo", side_effect=focused),
                  patch.object(subject, "take", return_value=nullcontext(cue)),
                  patch.object(subject.routes, "tr_close") as close, patch.object(subject, "menu", return_value={"open":"0"}),
                  patch.object(subject, "save", side_effect=lambda _, key, value: value)):
                try:
                    witness = fn(ctx)
                finally:
                    close.assert_called_once_with(ctx)
            return witness, [call.args[0] for call in cue.call_args_list if call.kwargs.get("still")]

    def test_visual_rows_preserve_role_and_do_not_grade_from_an_index(self):
        links, cues = self.perform(subject.connections)
        self.assertEqual(cues, ["save-last-action", "focused-combo"])
        footer, cues = self.perform(subject.drill_footer)
        self.assertEqual(cues, ["save-last-action", "comparison-footer", "focused-combo"])
        self.assertEqual((footer["comparison"]["fighter"], footer["expected"]["fighter"]), ("Mario", "Kirby"))
        self.assertEqual(footer["comparison"]["links"], [{"link":1, "from":"jab", "to":"jab", "verdict":"TRUE",
                                                         "events":["release", "A", "release"], "drift":""}])
        for result in links, footer:
            self.assertEqual(result["capture"]["source"], "original.mp4")
            self.assertNotIn("verdict", result)
        with self.assertRaisesRegex(RuntimeError, "role"):
            self.perform(subject.connections, flipped_role=True)
