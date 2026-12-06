"""Release-frame evidence must include every consumer interval, even repeated neutral words."""
import unittest
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tr-smoke"), str(HERE.parents[2])]

from record_delivery import compare_consumers


class DeliveryEvidence(unittest.TestCase):
    def test_counts_game_polls_and_preserves_equal_frames(self):
        # Sequence is the instruction-event sequence. Multiple polls can share a video frame.
        self.assertEqual(compare_consumers([1, 5, 15, 25, 40, 50], [(7, 0), (17, 0), (36, 513)],
                                           [0, 0, 513]), [(5, 7, 15), (15, 17, 25), (25, 36, 40)])

    def test_equal_frame_in_the_wrong_consumer_is_a_failure(self):
        with self.assertRaisesRegex(ValueError, "consumer"):
            compare_consumers([1, 10, 20, 30, 40], [(3, 0), (4, 0), (28, 513)], [0, 0, 513])

    def test_a_gap_between_file_deliveries_is_a_failure(self):
        with self.assertRaisesRegex(ValueError, "consumer"):
            compare_consumers([1, 10, 20, 30, 40], [(3, 0), (28, 513)], [0, 513])

    def test_both_edges_must_be_witnessed(self):
        for ticks in ([10, 20], [1, 10]):
            with self.subTest(ticks=ticks), self.assertRaisesRegex(ValueError, "boundary"):
                compare_consumers(ticks, [(3, 0), (15, 1)], [0, 1])

    def test_refuses_a_changed_word_a_missing_endpoint_or_an_extra_delivery(self):
        for sent in ([(6, 0), (16, 3)], [(6, 0)], [(6, 0), (16, 1), (26, 0)]):
            with self.subTest(sent=sent), self.assertRaises(ValueError):
                compare_consumers([1, 10, 20, 30], sent, [0, 1])

    def test_refuses_missing_or_ambiguous_trace_order(self):
        for ticks, sent in (([], []), ([1, 10, 10], [(3, 0)]), ([1, 10], [(1, 0)]),
                            ([1, 10, 20], [(14, 1), (4, 0)])):
            with self.subTest(ticks=ticks, sent=sent), self.assertRaises(ValueError):
                compare_consumers(ticks, sent, [v for _, v in sent])

class PlaybackOutcomes(unittest.TestCase):
    def setUp(self):
        self.start = {role: {"fighter_kind": kind, "x": x, "y": 24.0, "percent": 0.0}
                      for role, kind, x in [("player", 8, 28.0), ("cpu", 2, 40.0)]}

    def sample(self, frame, status=(0, 0), damage=(0.0, 0.0), x=(28.0, 40.0), indicator="player"):
        return {"playback": indicator, "linked_load": status == (0, 0), "positions": {
            i: {"frame": frame, "kind": kind, "status": status[i], "dmg": damage[i], "x": x[i], "y": 24.0}
            for i, kind in enumerate((8, 2))}}

    def test_owned_player_warp_precedes_active_jab_and_cpu_impact(self):
        from record_delivery import check_outcome
        samples = [self.sample(100, x=(-40.0, 40.0)), self.sample(103),
                   self.sample(109, (39, 71), (0.0, 1.7)), self.sample(114, indicator="")]
        self.assertEqual(check_outcome("player", self.start, samples), {"warp": 103, "effect": 109, "ended": 114})

    def test_cpu_taunt_requires_the_cpu_actor_while_its_player_is_idle(self):
        from record_delivery import check_outcome
        samples = [self.sample(103, indicator="cpu"), self.sample(115, (0, 471), indicator="cpu"),
                   self.sample(140, indicator="")]
        self.assertEqual(check_outcome("cpu", self.start, samples)["effect"], 115)
        samples[1] = self.sample(115, (471, 0), indicator="cpu")
        with self.assertRaises(ValueError):
            check_outcome("cpu", self.start, samples)

    def test_wrong_role_stale_pair_or_impact_before_warp_are_refused(self):
        from record_delivery import check_outcome
        warp = self.sample(110)
        hit = self.sample(120, (39, 71), (0.0, 1.7))
        ended = self.sample(130, indicator="")
        stale = self.sample(120, (39, 71), (0.0, 1.7))
        stale["positions"][1]["frame"] = 119
        for samples in ([hit, warp, ended], [warp, stale, ended],
                        [warp, self.sample(120, (39, 71), (0.0, 1.7), indicator="cpu"), ended],
                        [warp, hit], [hit, ended]):
            with self.subTest(samples=samples), self.assertRaises(ValueError):
                check_outcome("player", self.start, samples)

class RetainedPlayback(unittest.TestCase):
    # Selected original lines 21644–22047 of the Yoga bridge log (b3e8b573…).
    lines = """[State] tr.menu fed p1=0 cpu=0 run.p1=1 run.cpu=0 preview=0 hides=0 ev=629 frame=9693 wall=1541455974
[Bridge] fighter entry=0 kind=8 x=28.084953 y=24.129 lr=1 dmg=0 status=0 situation=0 stock=0 dead=1 item=-1 eb=0 ab=0 cpu=0 ev=654 frame=9699 wall=1541456103
[Bridge] fighter entry=1 kind=2 x=40 y=24.129 lr=-1 dmg=0 status=0 situation=0 stock=0 dead=1 item=-1 eb=1 ab=1 cpu=1 ev=655 frame=9699 wall=1541456103
[TrainingRooms] save_state loaded ledge=false p1_pilot=false ev=662 frame=9699 wall=1541456109
[State] tr.menu fed p1=1 cpu=0 run.p1=1 run.cpu=0 preview=0 hides=0 ev=664 frame=9700 wall=1541456166
[TrainingRooms] state pos entry=0 kind=8 x=31.009357 y=24.129 lr=1 dmg=0 status=39 situation=0 ev=713 frame=9738 wall=1541456672
[TrainingRooms] state pos entry=1 kind=2 x=41.91886 y=24.129 lr=-1 dmg=1.7639999 status=71 situation=0 ev=714 frame=9738 wall=1541456673
[State] tr.menu fed p1=69 cpu=0 run.p1=1 run.cpu=0 preview=0 hides=0 ev=752 frame=9768 wall=1541457170""".splitlines()
    boot = "0x306076da628d49a3"
    start = {"player": {"fighter_kind": 8, "x": 28.084953, "y": 24.129, "percent": 0},
             "cpu": {"fighter_kind": 2, "x": 40, "y": 24.129, "percent": 0}}

    def grade(self, lines, role="player", ended=9769):
        from record_delivery import play_window, check_outcome
        samples = play_window(lines, self.boot, (0, 0), role, 9686, ended)
        return check_outcome(role, self.start, samples)

    def test_exact_pair_between_requests_with_real_idle_frame(self):
        self.assertEqual(self.grade(self.lines), {"warp": 9699, "effect": 9738, "ended": 9769})

    def test_rejects_other_epoch_role_or_play_generation(self):
        for data, role in ((self.lines[:2] + ["[Bridge] hello boot=0x987"] + self.lines[2:], "player"),
                           (self.lines, "cpu"),
                           ([x.replace("run.p1=1", "run.p1=2") for x in self.lines], "player"),
                           (self.lines[1:4] + self.lines[:1] + self.lines[4:], "player")):
            with self.subTest(data=data, role=role), self.assertRaises(ValueError):
                self.grade(data, role)

    def test_unequal_stale_unpaired_or_foreign_seat_never_qualifies(self):
        for index, old, new in ((1, "x=28.084953", "x=28.084951"),
                                (2, "frame=9699", "frame=9700"), (2, "entry=1", "entry=2"),
                                (2, "kind=2", "kind=9"), (2, "cpu=1", "cpu=0"),
                                (2, "[Bridge] fighter ", "[TrainingRooms] state pos ")):
            with self.subTest(old=old,new=new), self.assertRaises(ValueError):
                lines = self.lines.copy()
                lines[index] = lines[index].replace(old, new)
                self.grade(lines)

    def test_missing_load_effect_or_terminal_read_stays_incomplete(self):
        for omitted in (1, 3, 5, 6):
            with self.subTest(omitted=omitted), self.assertRaises(ValueError):
                self.grade(self.lines[:omitted] + self.lines[omitted+1:])
        with self.assertRaises(ValueError):
            self.grade(self.lines, ended=None)

    def test_cpu_run_after_an_earlier_player_take(self):
        from record_delivery import check_outcome, play_window
        # The previous Player run finished with 69 frames and never feeds again here.
        data = [line.replace("run.cpu=0", "run.cpu=2").replace("run.p1=1", "run.p1=4")
                    for line in self.lines]
        for i, count in ((0, 0), (4, 1), (7, 69)):
            data[i] = data[i].replace(f"fed p1={count} cpu=0", f"fed p1=69 cpu={count}")
        data[5] = data[5].replace("x=31.009357", "x=28.084953").replace("status=39", "status=0")
        data[6] = data[6].replace("status=71", "status=471")
        samples = play_window(data, self.boot, (4, 1), "cpu", 9686, 9769)
        self.assertEqual(check_outcome("cpu", self.start, samples)["effect"], 9738)
        data[4] = data[4].replace("fed p1=69", "fed p1=70")
        with self.assertRaises(ValueError):
            play_window(data, self.boot, (4, 1), "cpu", 9686, 9769)

    def test_single_real_play_is_bracketed_by_cursor_and_checked_idle(self):
        import tempfile
        from types import SimpleNamespace
        from unittest.mock import Mock, patch
        import routes
        from record_delivery import check_outcome, observe_play

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bridge.log"
            path.write_text("[Bridge] hello boot=" + self.boot + " event_latest=0\n")
            def append(lines):
                with path.open("a") as sink:
                    sink.write("\n".join(lines) + "\n")
            def position(ctx, entries, cap, after_arm=None):
                if after_arm:
                    after_arm()
                else:
                    append(self.lines[5:])
                return {"frame": 9686}
            io = Mock()
            io.read.side_effect = [SimpleNamespace(block={"boot": self.boot, "frame": f},
                                    values={"scene": "training", "playback.indicator": active})
                                   for f, active in ((9681, ""), (9716, "player"), (9769, ""))]
            ctx = Mock()
            ctx.play.side_effect = lambda *a, **kw: append(self.lines[:5])
            samples = []
            with patch.object(routes, "instance_path", return_value=path), patch.object(
                    routes, "BridgePickerIO", return_value=io), patch.object(routes, "fenced_positions", position):
                observe_play(ctx, "player", self.boot, samples)
            ctx.play.assert_called_once_with("play-player", among=("play-player", "play-cpu"))
            self.assertEqual(check_outcome("player", self.start, samples)["warp"], 9699)

    def test_run_baseline_is_from_the_current_boot(self):
        from record_delivery import prior_runs
        hello = "[Bridge] hello boot=" + self.boot + " event_latest=0"
        self.assertEqual(prior_runs(["[Bridge] hello boot=other", self.lines[0], hello], self.boot), (0, 0))
        self.assertEqual(prior_runs([hello, self.lines[0]], self.boot), (1, 0))
        for lines in (["[Bridge] hello boot=other", self.lines[0]],
                      [hello, self.lines[0], "[Bridge] since result=gap"],
                      [hello, self.lines[0], "[Bridge] hello boot=" + self.boot + " event_latest=14"]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                prior_runs(lines, self.boot)


class RegisterEvidence(unittest.TestCase):
    names = {
        "player": ("p1_native_poll", "p1_file", "p1_store", "p1_post"),
        "cpu": ("cpu_ai_poll", "cpu_file", "cpu_convert", "cpu_engine_post"),
    }

    def records(self, role):
        import struct
        frames = [{"buttons": 0x80000201, "lstick_x": -24, "lstick_y": 12,
                   "rstick_x": -128, "rstick_y": 127}] * 2
        packed = int.from_bytes(bytes.fromhex("01020080e80c807f"), "little")
        controller = 0x110008
        ai = 0x130100
        data = bytearray(72)
        struct.pack_into("<Iff", data, 12, 0x80000201, -.2, .1)
        struct.pack_into("<ff", data, 64, -.2, 0.0)
        records = []

        def add(index, seq, regs, raw=None):
            e = {"sequence": seq, "process_id": "77", "thread_id": "11",
                 "registers": {k: hex(v) for k, v in regs.items()}}
            if raw is not None:
                e["captures"] = [{"address": hex(controller), "error": "", "hex": raw.hex()}]
            records.append((self.names[role][index], e))

        for i in range(3):
            base = 10 * i
            if role == "player":
                add(0, base, {"x1": 0, "x2": controller})
                if i < 2:
                    add(1, base+1, {"x19": controller, "x20": 210+i, "x26": packed})
                    add(2, base+2, {"x19": controller, "x20": 1, "x26": packed})
                    add(3, base+3, {"x19": controller}, packed.to_bytes(8, "little"))
            else:
                add(0, base, {"x8": ai}, bytes(72))
                if i < 2:
                    add(1, base+1, {"x19": controller, "x20": packed, "x21": 318+i})
                    add(2, base+2, {"x19": controller, "x1": packed, "x2": 1})
                    add(3, base+3, {"x19": ai}, data)
        return frames, records

    def test_repeated_equal_raw_frames_and_physical_controller_bits_match(self):
        from record_delivery_trace import grade
        for role in self.names:
            frames, events = self.records(role)
            out = grade(role, events, self.names[role], frames)
            self.assertEqual([e["frame_index"] for e in out["frames"]], [0, 1])
            self.assertEqual(out["frames"][1]["next_consumer"], 20)

    def test_wrong_right_axis_duplicate_serial_and_changed_thread_are_detected(self):
        from record_delivery_trace import grade
        for role in self.names:
            for field in ("right_axis", "serial", "thread", "post"):
                frames, events = self.records(role)
                if field == "right_axis":
                    frames[0] = {**frames[0], "rstick_y": -1}
                if field == "serial":
                    reg = "x20" if role == "player" else "x21"
                    events[5][1]["registers"][reg] = events[1][1]["registers"][reg]
                if field == "thread":
                    events[3][1]["thread_id"] = "12"
                if field == "post":
                    events[3][1]["captures"][0]["hex"] = "00" * (8 if role == "player" else 72)
                with self.subTest(role=role, field=field), self.assertRaises(ValueError):
                    grade(role, events, self.names[role], frames)

    def test_cpu_wrong_controller_and_other_ai_epilogue_cannot_supply_a_post(self):
        from record_delivery_trace import grade
        for key in ("pointer", "ai"):
            frames, events = self.records("cpu")
            if key == "pointer":
                events[3][1]["captures"][0]["address"] = "0x1234"
            else:
                events[3][1]["registers"]["x19"] = "0x1234"
            with self.subTest(key=key), self.assertRaises(ValueError):
                grade("cpu", events, self.names["cpu"], frames)
