"""Use the measured Battlefield pad approaches and fresh position callbacks."""
import struct
import subprocess
import time

import film
import routes
from eggs_menu import require, see, start, stop


def positions(ctx):
    sample = routes.fenced_positions(ctx)
    p, c = (sample["positions"][i] for i in (0, 1))
    require((p["kind"], c["kind"]) == ("8", "2"), "Expected Pikachu facing a Link CPU")
    return sample


def settle(ctx):
    first = positions(ctx)
    end = time.monotonic() + 12
    while time.monotonic() < end:
        last = positions(ctx)
        elapsed = int(last["positions"][0]["frame"]) - int(first["positions"][0]["frame"])
        if elapsed >= 202:
            return last
        time.sleep(.2)
    raise RuntimeError("Pop up did not settle for 202 advancing player frames")


def color_center(raw, width, height, rgb):
    run = bytes(rgb) * 6
    spans = []
    for y in range(round(.16 * height), round(.90 * height)):
        line = raw[y*width*3:(y+1)*width*3]
        left, right = line.find(run), line.rfind(run)
        if left >= 0 and left % 3 == right % 3 == 0:
            spans.append((left//3, right//3+5, y))
    if spans:
        left, right, middle = spans[len(spans)//2]
        return (left+right)/2, middle, spans[-1][2]-spans[0][2]+1


def floor_disc(ctx, label, player):
    # Sampled orange and red artwork from both certified captures. Only used for aiming.
    shot = ctx.shot(label)
    with shot.open("rb") as src:
        width, height = struct.unpack(">II", src.read(24)[16:24])
    pixels = subprocess.check_output([film.ffmpeg_path(), "-v", "error", "-threads", "1", "-i", str(shot),
                                     "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo",
                                     "-threads", "1", "pipe:1"], timeout=12)
    require(len(pixels) == width*height*3, "Native aiming frame incomplete")
    def color(rgb):
        return color_center(pixels, width, height, rgb)
    ring, core, tag = color((207,131,70)), color((213,160,131)), color((254,51,51))
    if ring and core and tag:
        px = ring[2]/4.12
        if px >= 1 and (core[1]-tag[1])/px >= 8:
            return float(player["x"]) + (core[0]-tag[0])/px
    ring, tag = color((214,40,48)), color((254,51,51))
    if ring and tag:
        px = ring[2]/8
        if (ring[1]-tag[1])/px >= 8:
            return float(player["x"])+(ring[0]-tag[0])/px
    ring, tag = color((205,73,78)), color((254,51,50))
    if ring and tag and ring[1] > tag[1]+height/720*68:
        return float(player["x"]) + (ring[0]-tag[0])/(10.55*height/720)


def walk(ctx, target, side):
    for _ in range(12):
        p = positions(ctx)["positions"][0]
        delta = target - float(p["x"])
        require(p["situation"] == "0" and abs(float(p["y"])) < 1 and abs(target)<77,
                "No continuous main-floor approach to this point")
        if abs(delta) <= 1.25:
            if int(p["lr"]) == side and p["status"] == "0":
                return p
            ctx.stick(.42*side, 0, 48)
        else:
            speed = .74 if abs(delta)>7 else .51
            ms = int(max(38, min(440, abs(delta)/(.053 if speed==.74 else .024))))
            ctx.stick(speed if delta>0 else -speed, 0, ms)
        time.sleep(.38)
    raise RuntimeError("Could not qualify the grounded firing pose")


def prepare_jolt(ctx):
    # A fresh trace needs the Jolt to exist before it touches Link.
    state = positions(ctx)
    p, c = (state["positions"][i] for i in (0, 1))
    if p["situation"] == "0" and float(p["y"]) > 8:
        ctx.stick(0, -1, 260)
        time.sleep(1.3)
    side = -1 if float(c["x"]) >= 0 else 1
    walk(ctx, side * 36, side)
    return positions(ctx)


def disc(ctx, data, cue, weapon=False):
    for launch in range(14):
        start(ctx, "disc_target")
        p = settle(ctx)["positions"][0]
        if p["situation"] == "0" and abs(float(p["y"])) < 1:
            x = floor_disc(ctx, f"spawn-{launch}", p)
            if x is not None:
                side = 1 if x > float(p["x"]) else -1
                cue("settled floor egg before first attack; read the assigned number when Random is enabled")
                for gap in (23, 20.5, 17.3, 15.3, 13.4, 11.4, 9.4, 7.4, 6, 4.5, 3, 1.5, 0):
                    wanted = x-side*gap
                    if abs(wanted)>=77:
                        continue
                    pose = walk(ctx, wanted, side)
                    before = see(ctx, game="eggs", phase="live", step="disc_target", score=0)
                    cue(f"contact input at x {pose['x']}, estimated disc x {x:.2f}, facing {side}")
                    if weapon:
                        ctx.press("b", 90)
                    else:
                        ctx.press(routes.gameplay_button(ctx, "attack"), 133)
                    time.sleep(.45)
                    after = see(ctx, game="eggs", phase="live", step="disc_target")
                    data.setdefault("attacks", []).append({"launch": launch, "estimate": x,
                                                           "pose": pose, "before": before, "after": after})
                    if after["score"] == "1":
                        cue("one point; compare the surviving disc, impact and successor in the original")
                        data["scored_capture"] = str(ctx.shot("first-point"))
                        settle(ctx)
                        data["next_capture"] = str(ctx.shot("settled-successor"))
                        return
                    require(after["score"] == "0", f"Unexpected score: {after}")
        stop(ctx)
    raise RuntimeError("The bounded floor-disc survey produced no qualified scoring contact")


def cpu(ctx, data, cue, *, weapon=False, enabled=True, firing_gaps=(9.65,)):
    for launch in range(8):
        start(ctx, "cpu_target")
        sample = settle(ctx)
        p, c = (sample["positions"][i] for i in (0, 1))
        if p["situation"] == "0" and float(p["y"]) > 8:
            ctx.stick(0, -1, 260)
            time.sleep(1.3)
            p = positions(ctx)["positions"][0]
        if all(s["situation"] == "0" and abs(float(s["y"])) < 1 for s in (p,c)) and abs(float(c["x"])) < 70:
            break
        stop(ctx)
    else:
        raise RuntimeError("Eight normal starts did not put both fighters on Battlefield’s main floor")
    side = 1 if float(c["x"]) > float(p["x"]) else -1
    gaps = firing_gaps if weapon else (17, 15, 13, 11, 9.5, 8.2, 7, 6, 5, 4, 3, 2)
    for gap in gaps:
        c = positions(ctx)["positions"][1]
        target = float(c["x"])-side*gap
        if abs(target)>=77:
            continue
        walk(ctx, target, side)
        before = positions(ctx)
        p, c = (before["positions"][i] for i in (0, 1))
        require(all(s["situation"] == "0" and abs(float(s["y"])) < 1 for s in (p,c))
                and int(p["lr"]) == side and (float(c["x"])-float(p["x"]))*side>0,
                "Both fighters must occupy the main floor with Pikachu facing Link")
        see(ctx, game="eggs", phase="live", step="cpu_target", score=0)
        cue(f"{'projectile' if weapon else 'jab'} at P1 {p['x']} CPU {c['x']} before CPU damage {c['dmg']}")
        if weapon:
            ctx.press("b", 90)
        else:
            ctx.press(routes.gameplay_button(ctx, "attack"), 133)
        samples = []
        until = time.monotonic()+2
        while time.monotonic() < until:
            samples.append(positions(ctx))
        after = see(ctx, game="eggs", phase="live", step="cpu_target")
        damage = max(float(s["positions"][1]["dmg"]) for s in samples)-float(c["dmg"])
        data.setdefault("cpu_attacks", []).append({"before": before, "samples": samples,
                                                   "after": after, "damage_delta": damage})
        if not weapon and after["score"] == "1":
            cue("Selected Jab credited on the fenced CPU target; read Valid and Wrong")
            data["cpu_capture"] = str(ctx.shot("cpu-selected-hit"))
            return
        if weapon and int(after["score"]) == int(enabled):
            # The live CPU resets its percent on the same fighter pass. Preserve
            # the physical procedure's stock Damage/Combo panel for record-read.
            cue(f"Read fresh Jolt contact, stock Damage/Combo and Eggs result; sampled delta {damage:g}")
            data["cpu_capture"] = str(ctx.shot("projectile-on" if enabled else "projectile-off"))
            return
        require(after["score"] == "0", "Unclassified CPU score")
    raise RuntimeError("No qualified CPU damage/score pair at measured ground spacings")
