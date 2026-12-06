"""The negative window needs a real offline loss and win, plus silent practice outputs."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import offline_session as row
import film


def frame(n, stocks=(1, 1), *, netplay=False, kinds=(0, 60)):
    return {"scene": {"class":"local_vs", "ldn":"none", "netplay":netplay, "battle":True, "init": True,
                      "frame":n, "mode":1, "melee":2, "stage":3},
            "fighters": {i: {"kind":kind, "stock":stocks[i], "dead":int(stocks[i] == 0), "frame":n}
                         for i, kind in enumerate(kinds)}}


class StockTests(unittest.TestCase):
    def test_both_stock_directions_must_be_witnessed_from_one_each(self):
        row.prove_ko(frame(5), frame(8,(0,1)), 0)
        row.prove_ko(frame(10), frame(13,(1,0)), 1)
        for old, new, who in [(frame(5),frame(8,(0,1)),1), (frame(5),frame(5,(0,1)),0),
                              (frame(5,(2,1)),frame(8,(1,1)),0),
                              (frame(5),frame(8,(0,1),netplay=True),0),
                              (frame(5),frame(8,(0,0)),0),
                              (frame(5),frame(8,(0,1),kinds=(0,8)),0)]:
            with self.subTest(old=old,new=new,who=who), self.assertRaises(RuntimeError):
                row.prove_ko(old,new,who)

    def test_every_menu_record_and_notice_field_is_observed_and_idle(self):
        row.require_quiet(dict(row.QUIET))
        for key in row.QUIET:
            with self.subTest(key=key):
                missing = dict(row.QUIET)
                del missing[key]
                with self.assertRaises(RuntimeError):
                    row.require_quiet(missing)
                with self.assertRaises(RuntimeError):
                    row.require_quiet({**row.QUIET,key:"unexpected"})

    def test_post_ko_positions_must_follow_the_transition_and_differ_from_load(self):
        expected = [(1.0, 2.0), (3.0, 4.0)]
        finish = frame(8, (0, 1))
        bodies = {i: {"frame": "9", "kind": str(kind), "x": str(x), "y": str(y)}
                  for i, (kind, (x, y)) in enumerate(zip((0, 60), expected))}
        ctx = Mock()
        post = {**frame(9, (0, 1)), "fighters": bodies}
        with patch.object(row, "battle_state", return_value=post):
            with self.assertRaisesRegex(RuntimeError, "returned"):
                row.post_ko_landing(ctx, finish, expected)
            bodies[0]["x"] = "-120"
            row.post_ko_landing(ctx, finish, expected)
            for field, value in (("netplay", True), ("stage", 99), ("melee", 999), ("frame", 8)):
                with self.subTest(field=field), patch.dict(post["scene"], {field: value}):
                    with self.assertRaisesRegex(RuntimeError, "match"):
                        row.post_ko_landing(ctx, finish, expected)
            for field, value in (("frame", "7"), ("frame", "8"), ("kind", "99")):
                with self.subTest(field=field), patch.dict(bodies[0], {field: value}):
                    with self.assertRaisesRegex(RuntimeError, "fresh position"):
                        row.post_ko_landing(ctx, finish, expected)

    def test_both_bouts_and_custody_share_the_positive_landing(self):
        baseline = {"index": {"bound_save": "practice"}, "files": {"saves/practice.json": "original"}}
        point = {"target":"libtraining_rooms.nro!on_load_request", "id":"3", "address":"0x1000",
                 "process_id":"55", "hits":"4", "mode":"counters", "state":"armed"}
        attested = row.release_load.sample(point)
        proof = {"idle_clock": ["boot", 0, 7], "before": {"bound_save": "practice", "files": baseline["files"]},
                 "transition": {"release_load":{"before":{**attested,"hits":3}, "after":attested}, "restored_poses": [(1, 2), (3, 4)]}}
        with tempfile.TemporaryDirectory() as work, ExitStack() as scope:
            ctx = Mock()
            ctx.runner.out = work
            def replace(target, **options):
                return scope.enter_context(patch.object(row, target, **options))
            def route_method(name, **options):
                return scope.enter_context(patch.object(row.routes, name, **options))
            route_method("on_switch", return_value=False)
            route_method("play")
            route_method("gameplay_button", return_value="x")
            replace("take_paths", return_value=["saves/practice.json"])
            replace("index_state", return_value=baseline["index"])
            armed = replace("armed_library", return_value=baseline)
            replace("observe", return_value=Mock(values=dict(row.QUIET), clock=("boot", 0, 7)))
            films = replace("take", side_effect=lambda *args: nullcontext(Mock()))
            route = replace("LocalSmashRoute").return_value
            route.recover_ruleset.return_value = False
            route.enter.side_effect = [frame(10), frame(51)]
            route.results.side_effect = ["cpu won", "p1 won"]
            route.restore.return_value = "main"
            shield = replace("first_guard")
            attack = replace("fight", side_effect=[frame(25, (0, 1)), frame(67, (1, 0))])
            fence = replace("post_ko_landing", return_value="native positions")
            replace("save", side_effect=lambda ctx, name, result: result)
            ctx.call.return_value = {"points":[point], "boot_error":""}
            attended_retry = Mock()
            result = row.run(ctx, load_proof=proof, on_ready_timeout=attended_retry)
            self.assertEqual([c.kwargs["on_ready_timeout"] for c in route.enter.call_args_list],
                             [attended_retry, attended_retry])
            self.assertEqual([b["results"] for b in result["bouts"]], ["cpu won", "p1 won"])
            self.assertEqual([call.args[2] for call in attack.call_args_list], [0, 1])
            self.assertEqual([call.args[0] for call in route.results.call_args_list], [1, 0])
            self.assertEqual([c.args[2] for c in fence.call_args_list], [proof["transition"]["restored_poses"]] * 2)
            self.assertEqual([[s["match_frame"] for s in b["match_samples"]] for b in result["bouts"]],
                             [[10, 25], [51, 67]])
            self.assertEqual(armed.call_count, 3)
            shield.assert_called_once()
            route.restore.assert_called_once()
            self.assertEqual(result["restored"], "main")
            self.assertEqual(len(films.call_args_list), 5)
            self.assertEqual(result["visual_film_takes"], {"p1-lost-stock": "ordinary-smash-bout-1",
                                                          "cpu-lost-stock": "ordinary-smash-bout-2"})
            self.assertTrue(all(c.args[2] <= film.NATIVE_MP4_MAX_SECONDS for c in films.call_args_list))
            route.enter.side_effect = [frame(10), frame(51)]
            route.results.side_effect = ["cpu won", "p1 won"]
            attack.side_effect = [frame(25, (0, 1)), frame(67, (1, 0))]
            with patch.object(row, "guard_trials", side_effect=lambda *args: args[-1]()):
                extended = row.run(ctx, load_proof=proof)
            self.assertEqual(extended["visual_film_takes"], {"p1-lost-stock": "ordinary-smash-guard-2-and-ko",
                                                            "cpu-lost-stock": "ordinary-smash-bout-2"})
            proof["before"]["bound_save"] = "other"
            with self.assertRaisesRegex(RuntimeError, "same bound save"):
                row.run(ctx, load_proof=proof)

    def test_guard_lease_ends_at_the_eight_second_boundary_even_if_reads_finish_late(self):
        ctx = Mock()
        now = [0.]
        arrivals = iter([(7.95, frame(13)), (8.20, frame(18))])
        def read(ctx, cap):
            now[0], state = next(arrivals)
            return state
        with (patch.object(row.routes, "gameplay_button", return_value="zr"),
              patch.object(row.time, "monotonic", side_effect=lambda: now[0]),
              patch.object(row, "battle_state", side_effect=read)):
            observer = Mock()
            finish = row.first_guard(ctx, frame(10), Mock(), observer)
            self.assertEqual(finish["scene"]["frame"], 13)
            self.assertEqual([call.args[2]["scene"]["frame"] for call in observer.call_args_list], [13])
        pressed, released = [x.args[1] for x in ctx.call.call_args_list]
        self.assertEqual((pressed["duration_ms"], pressed["lease_ms"]), (8000, 8000))
        self.assertEqual(released["state"], "release")

    def test_guard_extension_is_fresh_same_bout_separately_filmed_and_once_only(self):
        def match(n):
            return {**frame(n), "stage": 3}
        def sample(broken=False, **fields):
            return {"boot":"b", "actor_ids":[123,456], "cpu_hit":True, "shield_damage":True,
                    "native_break":broken, **fields}
        for case in ("first", "second", "no-break", "changed-actor", "lost-stock", "stale"):
            with self.subTest(case=case):
                end = match(12)
                if case == "lost-stock":
                    end["fighters"][1]["stock"] = 0
                fresh = match(12 if case == "stale" else 15)
                predicate = Mock(side_effect=[sample(), sample(case == "first"),
                                 sample(actor_ids=[123,999] if case=="changed-actor" else [123,456]),
                                 sample(case=="second")])
                rotate = Mock()
                with (patch.object(row, "first_guard", side_effect=[end,match(22)]) as guards,
                      patch.object(row, "save") as saved, patch.object(row,"battle_state",return_value=fresh)):
                    args = (Mock(),match(8),Mock(),Mock(),predicate,"b",rotate)
                    if case in ("first","second"):
                        row.guard_trials(*args)
                    else:
                        with self.assertRaises(RuntimeError):
                            row.guard_trials(*args)
                    second = case in ("second","no-break")
                    self.assertEqual(guards.call_count, 2 if second else 1)
                    self.assertEqual([call.args[1] for call in saved.call_args_list],
                                     ["ordinary-smash-guard-1"]+(["ordinary-smash-guard-2"] if second else []))
                    self.assertEqual(rotate.call_count, int(case not in ("first","lost-stock")))
                    if second:
                        self.assertIs(guards.call_args.args[2], rotate.return_value)

    def test_release_point_is_unique_live_and_counts_across_the_whole_window(self):
        point = {"id": "7", "address": "0x1200", "process_id":"3", "target":"libtraining_rooms.nro!on_load_request",
                 "mode":"counters", "state":"armed", "hits":"2"}
        ctx = Mock()
        ctx.call.return_value = {"points": [point], "boot_error": ""}
        first = row.release_load.sample(row.release_load.read(ctx))
        self.assertEqual(row.release_load.delta(first, row.release_load.sample({**point,"hits":"5"})), 3)
        for changes in [{"target":"foreign!on_load_request"}, {"process_id":"42"}, {"hits":"1"}, {"address":"0x34"}]:
            with self.subTest(changes=changes), self.assertRaises(RuntimeError):
                row.release_load.delta(first, row.release_load.sample({**point, **changes}))
        for reply in ({"points":[point,point]}, {"points":[]}, {"points":[point],"boot_error":"no point"}):
            ctx.call.return_value = reply
            with self.assertRaises(RuntimeError):
                row.release_load.read(ctx)
        with self.assertRaises(RuntimeError):
            row.release_load.sample({**point, "state":"disarmed"})


if __name__ == "__main__":
    unittest.main()
