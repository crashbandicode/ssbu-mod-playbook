"""Use the measured Battlefield pad approaches and fresh position callbacks."""
import re
import struct
import subprocess
import time

from PIL import Image

import film
import routes
from eggs_menu import descend_platform, require, see, start, stop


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


def tag_triangles(raw, width, height):
    """Match the filled P1 down triangle, independent of the rendered green/blue channels."""
    solid = re.compile(rb"(?P<rgb>\xfe..)(?P=rgb){5,}", re.DOTALL)
    candidates = []
    for y in range(round(.16 * height), round(.90 * height)):
        line = raw[y * width * 3:(y + 1) * width * 3]
        for span in solid.finditer(line):
            rgb = span["rgb"]
            size = (span.end() - span.start()) // 3
            if span.start() % 3 or size % 2 == 0 or max(rgb[1:]) >= rgb[0]:
                continue
            x = span.start() // 3
            mid = x + size // 2
            previous = ((y - 1) * width + mid) * 3
            if raw[previous:previous+3] == rgb or y + size // 2 >= height:
                continue
            # Each successive row is one pixel shorter on both sides and ends in one tip.
            for dy in range(size // 2 + 1):
                left = ((y + dy) * width + x + dy) * 3
                end = left + (size - 2 * dy) * 3
                if (raw[left:end] != rgb * (size - 2 * dy)
                        or raw[left-3:left] == rgb or raw[end:end+3] == rgb):
                    break
            else:
                # Keep the original six-pixel-run locator's median occupied scanline.
                candidates.append((mid, y + ((size - 6) // 2 + 1) // 2, size))
    return candidates


def player_tag_center(raw, width, height):
    native = tag_triangles(raw, width, height)
    if native:
        return native[0] if len(native) == 1 else None

    # The same filled triangle can be rasterized on a two-pixel sampling grid.
    # Test all four grid origins, without blending RGB values. Different phases
    # of one marker meet the same solid source run at its top edge.
    source = Image.frombytes("RGB", (width, height), raw)
    markers = {}
    for dx, dy in ((0, 0), (0, 1), (1, 0), (1, 1)):
        size = ((width + 1 - dx) // 2, (height + 1 - dy) // 2)
        lattice = source.transform(size, Image.Transform.AFFINE, (2, 0, dx-1, 0, 2, dy-1),
                                   resample=Image.Resampling.NEAREST)
        for x, y, span in tag_triangles(lattice.tobytes(), *size):
            x, y = 2*x + dx, 2*y + dy
            rgb = source.getpixel((x, y))
            left, top = x, y
            while top and source.getpixel((x, top-1)) == rgb:
                top -= 1
            while left and source.getpixel((left-1, top)) == rgb:
                left -= 1
            markers.setdefault((left, top), (x, y, 2*span))
    return next(iter(markers.values())) if len(markers) == 1 else None


def floor_disc(shot, player):
    # Sampled orange and red artwork from both certified captures. Only used for aiming.
    with shot.open("rb") as src:
        width, height = struct.unpack(">II", src.read(24)[16:24])
    pixels = subprocess.check_output([film.ffmpeg_path(), "-v", "error", "-threads", "1", "-i", str(shot),
                                     "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo",
                                     "-threads", "1", "pipe:1"], timeout=12)
    require(len(pixels) == width*height*3, "Native aiming frame incomplete")
    def color(rgb):
        return color_center(pixels, width, height, rgb)
    tag = player_tag_center(pixels, width, height)
    ring, core = color((207,131,70)), color((213,160,131))
    if ring and core and tag:
        px = ring[2]/4.12
        if px >= 1 and (core[1]-tag[1])/px >= 8:
            return float(player["x"]) + (core[0]-tag[0])/px
    ring = color((214,40,48))
    if ring and tag:
        px = ring[2]/8
        if (ring[1]-tag[1])/px >= 8:
            return float(player["x"])+(ring[0]-tag[0])/px
    ring = color((205,73,78))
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
    descend_platform(ctx, p)
    side = -1 if float(c["x"]) >= 0 else 1
    walk(ctx, side * 36, side)
    return positions(ctx)


def disc(ctx, data, cue, weapon=False):
    for launch in range(14):
        start(ctx, "disc_target")
        initial = settle(ctx)["positions"][0]
        p = descend_platform(ctx, initial)
        data.setdefault("floor_setup", []).append({"spawn": launch, "before": initial, "after": p})
        if p["situation"] == "0" and abs(float(p["y"])) < 1:
            initial_capture = ctx.shot(f"spawn-{launch}")
            x = floor_disc(initial_capture, p)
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
                        data["first_capture"] = str(initial_capture)
                        data["scored_capture"] = str(ctx.shot("first-point"))
                        settle(ctx)
                        cue("settled successor at one point; read its assigned number")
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
        p = descend_platform(ctx, p)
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
