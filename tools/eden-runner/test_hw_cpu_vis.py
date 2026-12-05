"""Behavioral gates for the shared CPU and visualization rows."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import patch

PACKET = Path(__file__).resolve().parent / "library/packets/hw-cpu-vis"
sys.path.insert(0, str(PACKET))
import predicates


def actor(frame, status=0, x=0, y=.01, *, kind=0, facing=1, situation=0, damage=0):
    return dict(frame=frame, status=status, kind=kind, x=x, y=y,
                lr=facing, situation=situation, dmg=damage)


def sample(frame, p1=0, cpu=0, *, x=9, y=.01, airborne=False, damage=0, fighter=0):
    return [actor(frame, p1, kind=fighter), actor(frame, cpu, x, y, facing=-1,
                                                 situation=2 if airborne else 0, damage=damage)]


def smash(recovery, start=50, move=53, fighter=0, after_damage=67.64):
    return [sample(10, damage=start, fighter=fighter),
            sample(45, move, 73, damage=after_damage, fighter=fighter),
            sample(95, cpu=73, y=38, airborne=True, damage=after_damage, fighter=fighter),
            sample(133, cpu=79, y=9, airborne=True, damage=after_damage, fighter=fighter),
            *[sample(frame, cpu=status, x=x, y=y, airborne=air,
                     damage=after_damage, fighter=fighter) for frame, status, x, y, air in recovery]]


class NativeGateTests(unittest.TestCase):
    def test_floor_requires_landed_up_smash_order_and_crossing_roll(self):
        real = smash([(151, 104, 15, .01, False), (173, 104, -12, .01, False)])
        self.assertEqual(predicates.floor_recovery(real, "roll")["recovery_frames"], [151, 173])
        for invalid in [
            smash([(151, 104, 15, .01, False), (173, 104, 12, .01, False)]),
            smash([(151, 104, 15, .01, False), (173, 104, -12, .01, False)], move=43),
            smash([(151, 104, 15, .01, False), (173, 104, -12, .01, False)], after_damage=50),
            [real[0], real[1], real[-2], real[-1]],
            [*real[:-1], sample(173, cpu=104, x=-12, damage=67.64, fighter=2)],
            [*real[:-1], sample(45, cpu=104, x=-12, damage=67.64)],
        ]:
            with self.subTest(invalid=invalid[-1]), self.assertRaises(ValueError):
                predicates.floor_recovery(invalid, "roll")

    def test_mistech_requires_getup_attack_after_airborne_hit(self):
        good = smash([(151, 89, 23, .01, False)])
        self.assertEqual(predicates.floor_recovery(good, "getup")["recovery_frames"], [151])
        for status, airborne in [(88, False), (89, True), (104, False)]:
            with self.subTest(status=status, airborne=airborne), self.assertRaises(ValueError):
                predicates.floor_recovery(smash([(151, status, 23, .01, airborne)]), "getup")

    def test_autonomous_rolls_require_neutral_cycles_direction_and_duration(self):
        good = [sample(1, x=20), sample(24, cpu=32, x=20), sample(62, x=10),
                sample(85, cpu=32, x=10), sample(113, x=0), sample(469, x=0)]
        self.assertEqual(predicates.roll_cycles(good, True)["completed_roll_frames"], [24, 85])
        for bad in [good[:-1], [*good[:2], good[3], *good[4:]],
                    [*good[:4], sample(113, x=30), good[-1]]]:
            with self.assertRaises(ValueError):
                predicates.roll_cycles(bad, True)
        with self.assertRaises(ValueError):
            predicates.roll_cycles(good, False)

    def test_air_dodge_compares_same_native_move_neutral_and_up(self):
        neutral = smash([(155, 34, 19, 11.8, True), (189, 0, 19, .01, False)], start=40, after_damage=57.64)
        up = smash([(155, 34, 20, 61.8, True), (188, 34, 22, 66, True)], start=40, after_damage=57.64)
        self.assertEqual(predicates.air_dodge(neutral, up)["first_height_delta"], 50.0)
        for bad in [neutral, up[:-1], smash([(155, 34, 20, 61.8, True), (188, 34, 22, 66, True)],
                                           start=40, after_damage=62)]:
            with self.subTest(bad=bad[-1]), self.assertRaises(ValueError):
                predicates.air_dodge(neutral, bad)

    def test_di_single_launch_compares_same_horizontal_progress(self):
        def launch(height, x=190, damage=98.64548):
            return [sample(10, damage=80), sample(51, p1=47, damage=80),
                    sample(84, p1=47, cpu=73, x=133, y=height, airborne=True, damage=damage),
                    sample(115, cpu=73, x=x, y=height, airborne=True, damage=damage),
                    sample(152, cpu=79, x=202, y=8, airborne=True, damage=damage)]
        self.assertEqual(predicates.di_launch(launch(45), launch(91, 191))["height_delta"], 46)
        for bad in [launch(45), launch(91, 165), launch(91, damage=104)]:
            with self.subTest(bad=bad[3]), self.assertRaises(ValueError):
                predicates.di_launch(launch(45), bad)

    def test_link_mario_requires_real_hit_before_tilt(self):
        before = sample(10, fighter=2)
        jab = sample(45, 39, 71, damage=3.78, fighter=2)
        tilt = sample(88, 22, 42, damage=3.78, fighter=2)
        self.assertEqual(predicates.angle_attack([before, jab, tilt]), {"hit_frame": 45, "tilt_frame": 88})
        for wrong in [[before, tilt, jab], [before, tilt],
                      [before, sample(45, 39, 71, fighter=2), tilt],
                      [before, jab, sample(88, 22, 43, damage=3.78, fighter=2)]]:
            with self.subTest(wrong=wrong[-1]), self.assertRaises(ValueError):
                predicates.angle_attack(wrong)

    def test_ganondorf_requires_matched_whiffs(self):
        start = sample(10, fighter=24, x=54)
        start[0]["lr"] = -1
        tilt = sample(45, 43, fighter=24, x=54)
        settle = sample(150, fighter=24, x=54)
        self.assertEqual(predicates.wind_whiffs([start, tilt, settle], [start, tilt, settle]), [45, 45])
        for bad in [[start, settle], [start, sample(45, 43, fighter=24, x=54, damage=1), settle],
                    [sample(10, fighter=24, x=54), tilt, settle]]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                predicates.wind_whiffs([start, tilt, settle], bad)

    def test_followup_requires_air_attack_after_native_jump(self):
        trial = [sample(10), sample(16, 39, 71, damage=1.764),
                 sample(25, cpu=10, airborne=True, damage=1.764),
                 sample(31, cpu=54, airborne=True, damage=1.764)]
        self.assertEqual(predicates.jab_air(trial)["aerial_frame"], 31)
        with self.assertRaises(ValueError):
            predicates.jab_air([trial[0], trial[1], trial[-1]])

    def test_dodge_requires_time_stationary_actor_and_repeated_status(self):
        trial = [sample(frame, cpu=31, x=40) for frame in range(10, 371, 40)]
        self.assertEqual(predicates.repeated_dodge(trial)["dodge_samples"], 10)
        for bad in [trial[:-1], [*trial[:-1], sample(370, cpu=31, x=36)],
                    [sample(frame, cpu=0, x=40) for frame in range(10, 371, 40)]]:
            with self.assertRaises(ValueError):
                predicates.repeated_dodge(bad)

    def test_close_requires_far_control_and_clean_jump(self):
        far = [sample(frame, x=80, y=24.129) for frame in range(1, 155, 20)]
        far.append(sample(152, x=80, y=24.129))
        near = [sample(160, x=11, y=24.129), sample(185, cpu=10, x=11, y=57, airborne=True)]
        self.assertGreater(predicates.distance_jump(far, near)["height_gain"], 30)
        for bad in [[sample(160, x=80, y=24), sample(185, cpu=10, x=80, y=57, airborne=True)],
                    [near[0], sample(185, cpu=10, x=11, y=57, airborne=True, damage=2)]]:
            with self.assertRaises(ValueError):
                predicates.distance_jump(far, bad)

    def test_crouch_requires_on_off_stationary(self):
        poses = [sample(10, x=40), sample(20, cpu=18, x=40), sample(30, x=40)]
        self.assertEqual(predicates.crouch(poses)["status"], [0, 18, 0])
        with self.assertRaises(ValueError):
            predicates.crouch([*poses[:2], sample(30, x=42)])

    def test_matched_sdi_and_hidden_control_reject_contact_in_wrong_arm(self):
        visible = [sample(10), sample(22, 39, 71, damage=1.764), sample(90, x=20, damage=6)]
        hidden = [sample(100), sample(112, 39), sample(180)]
        restored = [sample(190), sample(202, 39, 71, damage=1.764), sample(270, x=20, damage=6)]
        self.assertEqual(predicates.hide_contact(visible, hidden, restored)["restored_hit"], 202)
        with self.assertRaises(ValueError):
            predicates.hide_contact(visible, visible, restored)
        high = [*restored[:2], sample(270, x=26, damage=4)]
        self.assertGreater(predicates.sdi_comparison(visible, high)["separation_gain"][1], 16)
        with self.assertRaises(ValueError):
            predicates.sdi_comparison(visible, hidden)

    def test_clatter_does_not_count_a_missed_grab_or_reversed_comparison(self):
        def grab(release):
            return [sample(10), sample(20, 55), sample(30, 56, 65), sample(release, 62, 68)]
        self.assertEqual(predicates.clatter(grab(121), grab(49))["captured_game_frames"], [91, 19])
        for bad in [grab(31)[:2], grab(102)]:
            with self.assertRaises(ValueError):
                predicates.clatter(grab(80), bad)

    def test_pummel_uses_capture_damage_not_later_ordinary_hit(self):
        a = sample(20, 39, 71, damage=1.764)
        hold = sample(30, 65, 56, damage=1.764)
        first = sample(52, 67, 61, damage=1.764)
        first[0]["dmg"] = 1.638
        second = sample(88, 67, 61, damage=1.764)
        second[0]["dmg"] = 3.058
        trial = [sample(10), a, hold, first, second]
        self.assertAlmostEqual(predicates.grab_response(trial, "pummel")["pummel_damage"][1], 3.058)
        second[0]["status"] = 71
        with self.assertRaises(ValueError):
            predicates.grab_response(trial, "pummel")

    def test_reset_requires_both_positions_and_zero_damage(self):
        before = sample(10, x=40)
        after_jab = sample(40, 39, 71, x=41.2, damage=1.764)
        after_reset = sample(75, x=40)
        self.assertEqual(predicates.reset_exchange(before, after_jab, after_reset)["prior_damage"], 1.764)
        after_reset[0]["x"] = 4
        with self.assertRaises(ValueError):
            predicates.reset_exchange(before, after_jab, after_reset)

    def test_catalog_exposes_clauses_and_does_not_award_physical_credit(self):
        catalog = json.loads((PACKET / "catalog.json").read_bytes())
        plan = json.loads((PACKET / "rows.json").read_bytes())
        rows = {row["id"]: row for row in plan["rows"]}
        self.assertEqual(len({p["procedure"] for p in catalog["procedures"]}), len(catalog["procedures"]))
        for item in catalog["procedures"]:
            with self.subTest(procedure=item["procedure"]):
                if item["physical"] in ("pass", "carried"):
                    self.assertRegex(item["physical_receipt"], r"^artifacts/phase23/hw-console/rows/[\w-]+/verdict\.json$")
                    self.assertTrue(item["row"] or item.get("dependency"))
                if item["coverage"] != "full":
                    self.assertTrue(item["remaining"])
                if item["row"] is not None:
                    self.assertTrue(item["review"])
                    self.assertEqual(rows[item["row"]]["outcome"], "visual")
                    self.assertTrue(rows[item["row"]]["reads"])


class PhysicalAdapterTests(unittest.TestCase):
    def test_approach_verifies_side_platform_before_qualifying_contact(self):
        import native
        p1_under = actor(10, x=31.467415, y=.010259508, kind=8)
        cpu = actor(10, x=40.71685, y=24.129, kind=2)
        p1_landed = dict(p1_under, y=cpu["y"], frame=66)
        states = iter(([p1_under, cpu], [p1_under, cpu], [p1_landed, dict(cpu, frame=66)]))
        with patch.object(native, "tap_action") as press, patch.object(native.time, "sleep"):
            self.assertEqual(native.approach(None, lambda: next(states))[0], p1_landed)
            press.assert_called_once_with(None, "jump", 145)

    def test_gameplay_binding_requires_current_boot_and_native_witness(self):
        import native
        with TemporaryDirectory() as directory:
            run = Path(directory)
            ctx = SimpleNamespace(instance={"hardware": True, "socket": "switch://owned", "bridge_log": str(run / "bridge.log")})
            (run / "journal.json").write_text(json.dumps({"physical_identity": {"boot": "current"}}))
            path = run / "control-mapping.json"
            receipt = {"boot": "current", "bindings": {"attack": "x"}, "buttons": {"x": {"action": "attack"}}}
            path.write_text(json.dumps(receipt))
            self.assertEqual(native.action_button(ctx, "attack"), "x")
            with self.assertRaisesRegex(RuntimeError, "no measured"):
                native.action_button(ctx, "special")
            receipt["boot"] = "former"
            path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(RuntimeError, "different physical boot"):
                native.action_button(ctx, "attack")
            receipt["boot"] = "current"
            receipt["buttons"]["x"]["action"] = "jump"
            path.write_text(json.dumps(receipt))
            with self.assertRaisesRegex(RuntimeError, "no measured"):
                native.action_button(ctx, "attack")

    def test_physical_take_uses_existing_row_without_eden_calls(self):
        import native
        with TemporaryDirectory() as directory:
            root = Path(directory)
            row = "cpu-crouch"
            marks = []
            runner = SimpleNamespace(session_checks=True, current_row={"id": row},
                                     session_file={"row": row, "path": "owned-crouch.mp4", "file_rec_ms": 100})

            def call(method, params):
                self.assertEqual(method, "recording.session_mark")
                marks.append(params["label"])
                return {"active": True, "rec_ms": 100 + len(marks)}

            ctx = SimpleNamespace(instance={"hardware": True}, row_dir=str(root), runner=runner, call=call)
            with patch.object(native.film.time, "sleep"):
                with native.taking(ctx, "crouch", 120) as (witness, mark):
                    mark("CPU crouches")
            self.assertEqual(marks, ["cpu-crouch:crouch:take-start", "cpu-crouch:crouch:CPU crouches",
                                     "cpu-crouch:crouch:take-end"])
            receipt = witness["capture"]
            self.assertTrue(receipt["pending_finalization"])
            self.assertEqual(receipt["source"], "owned-crouch.mp4")
            self.assertEqual(witness["cues"], [{"label": "CPU crouches"}])
            runner.session_file["path"] = "different-file.mp4"
            self.assertFalse(native.film.session_row_receipt(ctx, receipt))


if __name__ == "__main__":
    unittest.main()
