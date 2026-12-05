"""D03. Compare settled second-Plus handback in Ready and ordinary Training on the same boot."""
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import editor_hooks as editor
import routes
import smoke_c_battlefield as battlefield
import smoke_common as common

CASES = (("physical-88ms-both",88,88), ("eight-frame-then-88ms",133,88),
         ("eight-frame-both",133,133), ("one-frame-both",None,None))
NPAD = re.compile(r"input slot=0 src=npad buttons=0x([a-f0-9]+).*? frame=(\d+) wall=(\d+)")
BITS = {"a":1, "b":2, "plus":1 << 10}


def edges(lines, buttons):
    mask = sum(BITS[b] for b in buttons)
    polls = [(int(m[1],16),int(m[2]),int(m[3])) for line in lines if (m := NPAD.search(line))]
    active = [(i,poll) for i,poll in enumerate(polls) if poll[0]]
    if active:
        i, down = active[0]
        if down[0] == mask:
            for up in polls[i+1:]:
                if up[0] != mask:
                    if up[0] == 0 and up[1] > down[1]:
                        return {"down":down, "up":up, "guest_frame_delta":up[1]-down[1],
                                "guest_wall_delta":up[2]-down[2]}
                    break
    raise RuntimeError(f"No qualified guest P1 {buttons} press and neutral release: {polls}")


def interval(ctx, log, buttons, ms, data):
    start = log.stat().st_size
    data.update(buttons=buttons, requested_ms=ms, sent_ns=time.monotonic_ns(), receipts=[])
    if buttons == ("plus","a"):
        if ms is not None:
            raise ValueError("Combined Plus+A uses the pinned five-frame segment")
        data.pop("requested_ms")
        data["requested_game_frames"] = 5
        data["receipts"].append(ctx.play("ready-plus-a-five-frames"))
    elif ms is None:
        if len(buttons) != 1 or buttons[0] not in BITS:
            raise ValueError("A one-frame control requires a single known button")
        data["requested_game_frames"] = 1
        if buttons == ("plus",):
            receipt = ctx.play("d03-plus-one-frame")
        elif buttons == ("b",):
            receipt = ctx.play("d03-b-one-frame")
        else:
            receipt = ctx.play("d03-a-one-frame")
        data["receipts"].append(receipt)
    else:
        if len(buttons) != 1:
            raise ValueError("Timed input requires one button")
        data["receipts"].append(ctx.call("input.button", {"button":buttons[0], "state":"tap",
                                                         "duration_ms":ms, "lease_ms":ms+500}))
    data["command_return_ns"] = time.monotonic_ns()
    time.sleep(.28)
    data["raw_slot0"] = [line for line in battlefield.input_lines(log, start) if "input slot=0 " in line]
    data["edges"] = observed = edges(data["raw_slot0"], buttons)
    if buttons == ("plus","a") and observed["guest_frame_delta"] not in (5, 6):
        raise RuntimeError(f"Combined input did not last five or six guest frames: {observed}")
    if len(buttons) == 1 and ((ms is None and observed["guest_frame_delta"] != 1)
                             or (ms is not None and observed["guest_frame_delta"] < 2)):
        raise RuntimeError(f"Input duration did not distinguish tap from physical hold: {data}")


def state(ctx, active, expected=None):
    wanted = {"screen.context":"training", "observation.active":"yes"}
    if expected:
        wanted["screen"] = expected
    ui = editor.state(ctx,"ssbu.ui",wanted)
    if ui["values"]["screen"] not in ("pause","training"):
        raise RuntimeError(f"Unexpected stock Training screen: {ui}")
    return {"ui":ui, "menu":common.menu_state(ctx,open=0),
            "practice":common.ready_zero(ctx,1) if active else common.observe(ctx,game="none",phase="idle")}


def setup(ctx, log, active, data):
    common.stop(ctx)
    if active:
        common.empty_course(ctx)
        editor.steer(ctx, (-24,42))
        interval(ctx, log, ("a",), 88, data.setdefault("place_a",{}))
        editor.placement(ctx, 1)
        common.fresh_ready(ctx, 1)
    data["before"] = state(ctx, active, "training")


def outcome(ready, stopped):
    if stopped != "training":
        return "PENDING-SETUP"
    return "PASS" if ready == "training" else "PRODUCT-FAIL"


def matrix(ctx, log, cue, data):
    for case, first, second in CASES:
        runs = {}
        data["cases"][case] = record = {"runs":runs}
        for label in ("ready","stopped"):
            active = label == "ready"
            runs[label] = row = {}
            setup(ctx, log, active, row)
            cue(f"{case}, {label}: open native Training Pause")
            interval(ctx, log, ("plus",), first, row.setdefault("open",{}))
            row["opened"] = state(ctx, active, "pause")
            cue("After release, send fresh Plus to the stock menu")
            interval(ctx, log, ("plus",), second, row.setdefault("close",{}))
            row["first"] = state(ctx, active)
            time.sleep(.4)
            row["settled"] = state(ctx, active)
            row["outcome"] = row["settled"]["ui"]["values"]["screen"]
            if row["outcome"] == "pause":
                interval(ctx, log, ("b",), 88, row.setdefault("recover_b",{}))
                row["recovered"] = state(ctx, active, "training")
        record["verdict"] = outcome(runs["ready"]["outcome"], runs["stopped"]["outcome"])
        common.save(ctx,"d03-progress",data)


def run(ctx):
    if battlefield.snap_button(ctx) != "l":
        raise RuntimeError("Ready/Pause D03 needs admitted Pro P1")
    data = {"cases":{}, "fresh_b":{}, "overlap":{}, "gameplay_a":{}}
    log = routes.instance_path(ctx,"bridge_log")
    with battlefield.input_watch(ctx,log), common.take(ctx,"d03-ready-stock-pause",data,cap=270) as cue:
        matrix(ctx,log,cue,data)
        taps = data["one_frame_controls"] = {}
        setup(ctx, log, True, taps)
        cue("Fresh one-frame controls: Plus opens, B closes, then independent A starts play")
        interval(ctx,log,("plus",),None,taps.setdefault("open",{}))
        taps["opened"] = state(ctx,True,"pause")
        interval(ctx,log,("b",),None,taps.setdefault("back",{}))
        taps["closed"] = state(ctx,True,"training")
        interval(ctx,log,("a",),None,taps.setdefault("a",{}))
        taps["clock"] = common.playing(ctx,1)
        taps["ui"] = editor.state(ctx,"ssbu.ui",{"screen":"training","screen.context":"training"})
        taps["menu"] = common.menu_state(ctx,open=0)
        taps["retried"] = common.retry(ctx,1)
        b = data["fresh_b"]
        setup(ctx, log, True,b)
        cue("Open a fresh stock Pause with 88 ms Plus and close it with 88 ms B")
        interval(ctx,log,("plus",),88,b.setdefault("open",{}))
        b["opened"] = state(ctx,True,"pause")
        interval(ctx,log,("b",),88,b.setdefault("close",{}))
        b["closed"] = state(ctx,True,"training")
        combo = data["overlap"]
        combo["before"] = state(ctx,True,"training")
        cue("Five-frame simultaneous Plus and A at Ready; stock Pause owns A and the clock stays zero")
        interval(ctx,log,("plus","a"),None,combo.setdefault("input",{}))
        combo["opened"] = state(ctx,True,"pause")
        interval(ctx,log,("b",),88,combo.setdefault("close",{}))
        combo["closed"] = state(ctx,True,"training")
        a = data["gameplay_a"]
        a["before"] = state(ctx,True,"training")
        cue("Send independent 88 ms A in native Training; gameplay must start")
        interval(ctx,log,("a",),88,a.setdefault("input",{}))
        a["clock"] = common.playing(ctx,1)
        a["ui"] = editor.state(ctx,"ssbu.ui",{"screen":"training","screen.context":"training"})
        a["menu"] = common.menu_state(ctx,open=0)
        a["retried"] = common.retry(ctx,1)
        common.stop(ctx)
        data["idle"] = state(ctx,False,"training")
        if any(record["verdict"] != "PASS" for record in data["cases"].values()):
            raise RuntimeError(f"D03 matrix outcomes: {[(k,r['verdict']) for k,r in data['cases'].items()]}")
    return data
