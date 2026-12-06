"""Exercise each speed row against a small native-popup test double."""
from contextlib import contextmanager
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "hw-cpu-vis"), str(HERE.parents[2])]

import native
import training_speed as rows


class Training:
    speeds = ["1 Frame", "1/4", "1/2", "2/3", "x1", "x1.5"]
    on = "offline"

    def __init__(self, speed):
        self.speed = speed
        self.boot = "original-boot"
        self.rev = 0
        self.runner = self
        self.popup = False
        self.holds = []
        self.presses = []
        self.stills = {}
        self.cues = []
        self.films = []
        self.fail_after_press = False
        self.proof = {"samples": {}, "cues": []}
        self.game_fps = 60.0

    def _state_block(self, on, provider, cap, accept, ask_every):
        self.rev += 1
        values = {"scene": "training", "open": "0"}
        # Use the GameCube glyphs even though the same release also uses Pro glyphs.
        if self.popup:
            values.update({"notice.header": "Game speed", "notice.body": f"\ue20b {self.speed} \ue20c"})
        observation = {"boot": self.boot, "rev": self.rev, "values": values, "filtered": False}
        if not accept(observation)[0]:
            raise RuntimeError(f"no matching {provider} observation")
        return observation, None

    def call(self, operation, args):
        if operation != "input.button":
            raise AssertionError(operation)
        if args["state"] == "press":
            self.holds.append(args["button"])
        else:
            self.holds.remove(args["button"])
        self.popup = set(self.holds) == {"r", "up"}

    def press(self, direction, duration):
        if not self.popup or duration != 108:
            raise AssertionError("step requires the native speed chord")
        next_index = self.speeds.index(self.speed) + (1 if direction == "right" else -1)
        if not 0 <= next_index < len(self.speeds):
            raise AssertionError("step walked past the end")
        self.speed = self.speeds[next_index]
        self.presses.append(self.speed)
        if self.fail_after_press:
            self.fail_after_press = False
            raise RuntimeError("transport lost the reply after the native step")

    def shot(self, name):
        if self.popup:
            raise AssertionError("HUD capture has the popup open")
        self.stills[name] = self.speed
        return Path(name + ".png")

    @contextmanager
    def take(self, ctx, name, cap):
        self.films.append(name)
        def mark(label):
            self.cues.append(label)
            self.proof["cues"].append({"label": label, "game_fps": self.game_fps})
        yield self.proof, mark


def sample(fps, *, cpu_kind="6"):
    positions = {0: {"kind": "8"}, 1: {"kind": cpu_kind}}
    endpoint = {"positions": positions}
    return {"fps": fps, "start": endpoint, "end": endpoint}


class TrainingSpeed(unittest.TestCase):
    def run_row(self, ctx, row, measure=None):
        chord = [int(index in (5, 8)) for index in range(16)]
        with (patch.object(native, "settings", return_value={"game_speed": chord}),
              patch.object(native.time, "sleep"),
              patch.object(rows, "taking", side_effect=ctx.take),
              patch.object(rows, "measure_speed", side_effect=measure)):
            return row(ctx)

    def test_rates_compare_to_the_measured_normal(self):
        ctx = Training("1/4")
        visited = []

        def measure(_, boot):
            self.assertEqual(boot, ctx.boot)
            self.assertFalse(ctx.popup)
            visited.append(ctx.speed)
            return sample({"x1": 58.5, "1/2": 29.25, "2/3": 39}[ctx.speed])

        proof = self.run_row(ctx, rows.speed_rates, measure)
        self.assertEqual(visited, ["x1", "2/3", "1/2"])
        self.assertEqual(proof["ratios_to_measured_normal"], {"x1": 1, "1/2": .5, "2/3": 2/3})
        self.assertEqual(ctx.films, ["training-speed-rates"])
        self.assertEqual(ctx.speed, "1/4")
        self.assertFalse(ctx.holds)

    def test_rates_refuse_wrong_cadence_or_fighters(self):
        normal = {"x1": sample(60), "1/2": sample(30), "2/3": sample(40)}
        for label, bad in (("1/2", sample(40)), ("2/3", sample(40, cpu_kind="3")),
                           ("x1", sample(35))):
            with self.subTest(label=label):
                with self.assertRaisesRegex(ValueError, label if label != "x1" else "normal"):
                    rows.check_rates({**normal, label: bad}, 60.0)

    def test_normal_rate_must_agree_with_its_own_sighted_game_fps(self):
        for observed in (55.0, None):
            with self.subTest(observed=observed):
                ctx = Training("1/4")
                ctx.game_fps = observed
                def measure(_, boot):
                    return sample({"x1": 60, "2/3": 40, "1/2": 30}[ctx.speed])
                with self.assertRaisesRegex(ValueError, "sighted game FPS"):
                    self.run_row(ctx, rows.speed_rates, measure)
                self.assertEqual(ctx.speed, "1/4")

    def test_speed_choice_accepts_the_game_labels_and_rejects_mismatched_arrows(self):
        def choice(body):
            return native.speed_choice({"values": {"notice.body": body}})
        for left, right in (("\ue07b", "\ue07c"), ("\ue20b", "\ue20c"), ("<", ">")):
            self.assertEqual(choice(f"{left} 2/3 {right}"), "2/3")
        for invalid in ("< 2/3 <", "\ue20b 2/3 \ue07c", "<< 2/3 >>"):
            self.assertNotIn(choice(invalid), native.SPEED_LABELS)

    def test_hud_checks_each_choice_and_restores_nondefault_original(self):
        ctx = Training("1/4")
        self.run_row(ctx, rows.speed_stopwatch)
        self.assertEqual(ctx.stills, {
            "hud-two-thirds": "2/3", "hud-half": "1/2", "hud-quarter": "1/4",
            "hud-one-frame": "1 Frame", "hud-one-and-half": "x1.5", "hud-normal": "x1",
        })
        self.assertEqual(ctx.cues, list(ctx.stills))
        self.assertEqual(ctx.films, ["training-speed-stopwatch"])
        self.assertEqual(ctx.speed, "1/4")
        self.assertFalse(ctx.holds)

    def test_restore_uses_the_actual_selection_after_a_failed_press(self):
        ctx = Training("x1")
        ctx.fail_after_press = True
        with self.assertRaisesRegex(RuntimeError, "lost the reply"):
            self.run_row(ctx, rows.speed_stopwatch)
        self.assertEqual(ctx.presses, ["2/3", "x1"])
        self.assertEqual(ctx.speed, "x1")
        self.assertFalse(ctx.holds)
        self.assertIn("restored", ctx.proof)

    def test_restore_withholds_input_on_boot_change(self):
        ctx = Training("1/2")

        def measure(*_):
            ctx.boot = "other-boot"
            raise RuntimeError("native boot changed")

        with self.assertRaisesRegex(RuntimeError, "no matching tr.menu observation"):
            self.run_row(ctx, rows.speed_rates, measure)
        self.assertEqual(ctx.presses, ["2/3", "x1"])
        self.assertFalse(ctx.holds)
        self.assertNotIn("restored", ctx.proof)

    def test_manifest_requires_each_registered_still(self):
        rate, hud = json.loads((HERE / "rows.json").read_bytes())["rows"][1:]
        self.assertTrue(rate["steps"][0]["effect"])
        self.assertEqual(hud["outcome"], "visual")
        self.assertEqual(hud["visual_captures"], [capture for _, capture in rows.HUD_READS])
        self.assertEqual(len(set(hud["visual_captures"])), 6)


if __name__ == "__main__":
    unittest.main()
