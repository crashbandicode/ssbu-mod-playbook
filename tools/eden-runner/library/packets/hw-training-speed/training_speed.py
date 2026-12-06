"""Measure native Training speed and collect the stopwatch readbacks."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from native import (
    SPEED_LABELS, SPEED_RATE_TOLERANCE, measure_speed, select_speed, speed_choice, taking,
)
from predicates import require

HUD_READS = (
    ("2/3", "hud-two-thirds"),
    ("1/2", "hud-half"),
    ("1/4", "hud-quarter"),
    ("1 Frame", "hud-one-frame"),
    ("x1.5", "hud-one-and-half"),
    ("x1", "hud-normal"),
)


def selection(ctx, target=None, *, boot=None):
    opened, selected, closed = select_speed(ctx, SPEED_LABELS, target, boot=boot)
    return {"opened": opened, "selected": selected, "closed": closed}


def check_rates(samples, sighted_game_fps):
    speeds = {"x1": 1, "1/2": .5, "2/3": 2 / 3}
    normal = samples["x1"]["fps"]
    require(abs(normal / 60 - 1) < SPEED_RATE_TOLERANCE,
            f"normal Training cadence is outside the existing speed gate: {normal:.3f} calls/s")
    require(isinstance(sighted_game_fps, (int, float)) and sighted_game_fps > 0
            and abs(normal / sighted_game_fps - 1) < SPEED_RATE_TOLERANCE,
            f"x1 CPU cadence {normal:.3f} calls/s does not agree with sighted game FPS {sighted_game_fps}")
    roles = [samples["x1"]["start"]["positions"][entry]["kind"] for entry in (0, 1)]
    ratios = {}
    for label, expected in speeds.items():
        sample = samples[label]
        for boundary in ("start", "end"):
            require([sample[boundary]["positions"][entry]["kind"] for entry in (0, 1)] == roles,
                    f"{label} lost the measured fighter roles")
        ratio = sample["fps"] / normal
        require(abs(ratio - expected) < SPEED_RATE_TOLERANCE,
                f"{label} observed {sample['fps']:.3f} calls/s against {normal:.3f} at x1")
        ratios[label] = ratio
    return ratios


def speed_rates(ctx):
    with taking(ctx, "training-speed-rates", 100) as (proof, mark):
        original = proof["original"] = selection(ctx)
        original_choice, boot = speed_choice(original["opened"]), original["opened"]["boot"]
        proof["selections"] = {}
        try:
            for label in ("x1", "2/3", "1/2"):
                proof["selections"][label] = selection(ctx, label, boot=boot)
                mark(f"Popup closed at {label}")
                proof["samples"][label] = measure_speed(ctx, boot)
            proof["ratios_to_measured_normal"] = check_rates(proof["samples"], proof["cues"][0].get("game_fps"))
        finally:
            proof["restored"] = selection(ctx, original_choice, boot=boot)
    return proof


def speed_stopwatch(ctx):
    with taking(ctx, "training-speed-stopwatch", 120) as (proof, mark):
        original = proof["original"] = selection(ctx)
        original_choice, boot = speed_choice(original["opened"]), original["opened"]["boot"]
        proof["selections"] = {}
        proof["stills"] = {}
        try:
            for label, still in HUD_READS:
                proof["selections"][label] = selection(ctx, label, boot=boot)
                mark(still)
                proof["stills"][still] = str(ctx.shot(still))
        finally:
            proof["restored"] = selection(ctx, original_choice, boot=boot)
    return proof
