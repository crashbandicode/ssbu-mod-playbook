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
        return {"playback": indicator, "positions": {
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
