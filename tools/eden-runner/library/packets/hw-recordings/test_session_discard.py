"""Regression controls for retiring a native take without publishing it."""
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from contextlib import ExitStack, nullcontext
from types import SimpleNamespace
import hashlib
import json

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import session_discard as row


class DiscardTests(unittest.TestCase):
    def setUp(self):
        self.baseline = {"active": {"player": "untouched", "cpu": None}, "bound_save": "home",
                         "files": {"macros/untouched.json": "abc", "macros/next.json": None},
                         "counts": [1, 3]}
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
                mock(row,"index_state",return_value={"bound_save":"home"})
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
                inventory=Mock(return_value={"macros/original.json":"e"*64})
                result=row.discard(ctx,event,reentry_fighters=("Mario","Kazuya"),inventory=inventory,load_proof={"test":True})
                self.assertEqual(result["inventory_before"],result["inventory_after"])
                self.assertEqual(inventory.call_count,2)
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


if __name__ == "__main__":
    unittest.main()
