"""Contradictory native/attended gates for the two ordinary local Smash matches."""
from pathlib import Path
import json
import tempfile
import sys
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2])]
import local_smash_route as route


class LocalSmashTests(unittest.TestCase):
    def test_one_stock_requires_both_live_fighters_and_same_picks(self):
        scene = {"class":"local_vs", "ldn":"none", "netplay":False, "battle":True, "init":True}
        fighters = {i:{"stock":1, "dead":0, "kind":k} for i,k in enumerate((0,2))}
        self.assertTrue(route.one_stock({"scene":scene, "fighters":fighters, "stage":9}, 9, (0,2)))
        self.assertFalse(route.one_stock({"stage": 0, "scene":{**scene,"stage":9}, "fighters":fighters}, 9, (0,2)))
        for altered in ({**scene,"netplay":True}, {**scene,"ldn":"connected"}):
            self.assertFalse(route.one_stock({"scene":altered, "fighters":fighters, "stage":9}, 9, (0,2)))
        for field, value in (("stock", 2), ("dead", 1), ("kind", 9)):
            changed = {**fighters, 1: {**fighters[1],field:value}}
            self.assertFalse(route.one_stock({"scene":scene, "fighters":changed, "stage":9}, 9, (0,2)))

    def test_exact_visual_reply_fails_for_an_old_image_or_wrong_grade(self):
        challenge = {"id":"this", "sha256":"a" * 64}
        answer = {**challenge,"press":"a","description":"P1 got the KO and CPU has one fall",
                  "witness":"ko-falls", "facts":{"winner":0,"ko":1,"falls":1,"loser":1}}
        route.confirm_answer(challenge, answer, ("a",), "ko-falls", answer["facts"])
        for patch in ({"id":"previous"}, {"sha256":"b" * 64}, {"press":"plus"},
                      {"facts":{**answer["facts"],"winner":1}}, {"facts":{**answer["facts"],"ko":True}}):
            with self.subTest(patch=patch), self.assertRaises(RuntimeError):
                route.confirm_answer(challenge, {**answer, **patch}, ("a",), "ko-falls", answer["facts"])

    def test_stage_or_ready_witness_cannot_override_native_picker(self):
        route.check_tile({"name":"Smashville","form":"normal","settled":"1"}, "stage", {"stage":"Smashville","form":"normal"})
        for tile in ({"name":"Battlefield"}, {"form":"omega"}, {"settled":"0"}):
            with self.assertRaises(RuntimeError):
                route.check_tile(tile, "stage", {"stage":"Smashville","form":"normal"})
        with self.assertRaises(RuntimeError):
            route.check_tile({"cpu.token":"carried"}, "css", {})

    def test_result_checks_ko_credit_for_the_requested_winner_then_stage_select(self):
        ctx = Mock()
        ctx.row_dir = Path("out/offline")
        nav = route.LocalSmashRoute(ctx, Mock())
        nav.pair = (0, 2)
        obs = Mock(clock=("0x123", 12, 10), values={"screen":"stage_select"})
        with patch.object(nav, "_challenge") as challenge, patch.object(nav, "_read", return_value=obs) as read, \
                patch.object(route.routes, "_save", side_effect=lambda ctx, key, value: value):
            for wrong in (0, "cpu"):
                with self.assertRaises(RuntimeError):
                    nav.results(wrong)
            self.assertEqual(nav.results(1)["winner"], 1)
            credit = next(c for c in challenge.call_args_list if c.args[0] == "ko-falls")
            self.assertEqual(credit.args[3], {"winner":1,"ko":1,"loser":0,"falls":1})
            self.assertEqual(challenge.call_count, 4)
            read.assert_called_with("stage_select")
            self.assertEqual(nav.results(0)["winner"], 0)

    def test_restore_requires_both_results_and_verifies_persisted_rules_banner_and_main(self):
        ctx = Mock()
        ctx.row_dir = Path("out/offline")
        nav = route.LocalSmashRoute(ctx, Mock())
        with self.assertRaises(RuntimeError):
            nav.restore()
        nav.winners = [1,0]
        nav.original = {"preset":"Stock rules","clock":"7:00","hazards":"Off","stage":"Battlefield","form":"normal"}
        top = Mock(values={"screen.layer":"top"}, clock=("0x123", 80, 90))
        stage = Mock(values={"screen":"stage_select"})
        with patch.object(nav, "_challenge") as challenge, patch.object(nav, "_rules") as rules, \
                patch.object(nav, "_mark_ruleset_restored"), \
                patch.object(nav, "_read", side_effect=[stage,top]), patch.object(nav, "_ui", return_value=top), \
                patch.object(route.routes, "_main_top", return_value=True), patch.object(route.routes, "BridgePickerIO"), \
                patch.object(route.routes, "_save", side_effect=lambda ctx, key, value: value):
            result = nav.restore()
            self.assertEqual(result["main"]["values"], top.values)
            rules.assert_called_once_with(False)
            wanted = {c.args[0]: c.args[3] for c in challenge.call_args_list}
            self.assertEqual(wanted["restored-three-stock-banner"], {"stocks":3,"clock":"7:00","stage":"Battlefield","form":"normal"})
            self.assertEqual(wanted["restored-persisted-hazards"], {"hazards":"Off"})

    def test_passive_read_deadline_is_distinct_from_an_ambiguous_reply(self):
        for message, eligible in [
            ("no fenced bridge reply for state ssbu.ui: taken from the spool; no bridge log lines observed in 2.0 s", True),
            ("no fenced bridge reply for state ssbu.ui: 9 bridge log lines arrived, none a providers fence", True),
            ("no fenced bridge reply for state ssbu.ui: answered (1 fenced reply), but no usable state", False),
            ("bridge boot changed", False)]:
            with self.subTest(message=message):
                io = Mock()
                io.read.side_effect = RuntimeError(message)
                with self.assertRaises(RuntimeError) as failure:
                    route.provider_read(io, "ssbu.ui", 2, ready=True)
                self.assertEqual(isinstance(failure.exception, route.ReadyReadTimeout), eligible)

    def test_only_one_attended_retry_on_the_same_named_seats_with_full_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            ctx = Mock(row_dir=Path(directory))
            ctx.runner.boot_directory = Path(directory)
            ctx.runner.session_checks = None
            nav = route.LocalSmashRoute(ctx, Mock())
            nav.boot = "0x31"
            nav.original = {"cpu":"Link","p1":"Pikachu","cpu_level":"3"}
            callback = Mock(return_value=True)
            with patch.object(nav, "_challenge", side_effect=[
                    route.ReadyReadTimeout("no tile"), {"p1":"Pikachu","cpu":"Link","cpu_level":"3"}]) as challenge:
                nav._ready(None,callback)
                request = challenge.call_args
                self.assertEqual(request.args[3],{**nav.original,"stocks":1,"hazards":"On"})
                self.assertEqual(request.kwargs["navigation"],())
                self.assertEqual(request.kwargs["tile_use"],"ready-retry")
                self.assertTrue(list(Path(directory).glob("stock-ready-failure-*.json")))
            with patch.object(nav,"_challenge",side_effect=RuntimeError("ownership denied")):
                with self.assertRaisesRegex(RuntimeError,"ownership denied"):
                    nav._ready(None,callback)
            self.assertEqual(callback.call_count,1)

    def test_retry_refuses_missing_cpu_or_unconfirmed_seat(self):
        for body in ({"local.token":"placed"}, {"local.token":"placed","cpu.token":"carried"}):
            with self.subTest(body=body), self.assertRaises(RuntimeError):
                route.check_tile(body,"ready-retry",{})
        with tempfile.TemporaryDirectory() as directory:
            ctx=Mock(row_dir=Path(directory)); ctx.runner.boot_directory=Path(directory); ctx.runner.session_checks=None
            nav=route.LocalSmashRoute(ctx, Mock()); nav.boot="0x100"; nav.original={"cpu_level":"3"}
            callback=Mock(return_value=True)
            with patch.object(nav,"_challenge",side_effect=route.ReadyReadTimeout("no native Ready")) as probe:
                with self.assertRaises(RuntimeError):
                    nav._ready(None,callback)
                self.assertEqual(probe.call_count,1)
                callback.assert_not_called()

    def test_pre_start_observer_gets_rechecked_css_before_plus_and_can_stop_input(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            ctx = Mock(row_dir=folder)
            ctx.runner.boot_directory = folder
            ctx.runner.session_checks = None
            still = folder / "ready.png"
            still.write_bytes(b"synthetic foreground")
            ctx.shot.return_value = still
            ctx.runner.still_records = {str(still): {"status":"fresh"}}
            route_instance = route.LocalSmashRoute(ctx, Mock())
            seen = []
            def interrupted_plus(button, ms):
                seen.append(button)
                intent = json.loads(next(folder.glob("stock-*-start.json")).read_text())
                reply = json.loads((folder / f"stock-response-{intent['request']['index']:02d}.json").read_text())
                self.assertEqual(intent["id"], reply["id"])
                self.assertEqual((intent["boot"], intent["bout"], intent["milliseconds"]), ("0x123", 1, ms))
                raise OSError("lost input acknowledgement")
            ctx.press.side_effect = interrupted_plus
            def respond(ctx, name, request):
                if name.startswith("stock-observation-"):
                    reply = {k: request[k] for k in ("id","sha256")}
                    reply.update(witness="ready-local-seats", press="plus", description="P1 and CPU Ready")
                    (folder / f"stock-response-{request['index']:02d}.json").write_text(json.dumps(reply))
            def observe(sample):
                self.assertIs(sample, rechecked)
                seen.append("sample")
            first = Mock(values={"screen":"css.smash"}, clock=("0x123", 2, 2))
            rechecked = Mock(values=first.values, clock=("0x123", 3, 3))
            with patch.object(route.routes, "BridgePickerIO"), patch.object(route.routes, "_save", side_effect=respond), \
                    patch.object(route_instance, "_ui", side_effect=[first,rechecked]*3), \
                    patch.object(route_instance, "_tile", return_value={"cpu.token":"placed","local.token":"placed"}):
                route_instance._begin()
                args = ("ready-local-seats", ("css.smash",), ("plus",), {})
                with self.assertRaisesRegex(RuntimeError, "stop before start"):
                    route_instance._challenge(*args, tile_use="css", on_pre_start=Mock(side_effect=RuntimeError("stop before start")))
                self.assertEqual(seen, [])
                self.assertFalse(list(folder.glob("stock-*-start.json")))
                with self.assertRaisesRegex(OSError, "lost input acknowledgement"):
                    route_instance._challenge(*args, tile_use="css", on_pre_start=observe)
                with self.assertRaisesRegex(RuntimeError, "already reserved"):
                    route_instance._challenge(*args, tile_use="css")
                self.assertEqual(seen, ["sample", "plus"])
                sibling = folder / "other-output"
                sibling.mkdir()
                other = Mock(row_dir=sibling)
                other.runner.session_checks = None
                other.runner.boot_directory = folder
                reopened = route.LocalSmashRoute(other, Mock())
                reopened.boot = "0x123"
                with patch.object(reopened, "_challenge") as prompt:
                    with self.assertRaisesRegex(RuntimeError, "already reserved"):
                        reopened._ready(None, Mock(return_value=True))
                    prompt.assert_not_called()
