
"""Recording library rows performed with native controller input on either backend."""
import contextlib
import hashlib
import json
import re
import time
from pathlib import Path

import film
import physical_bridge
import routes


def save(ctx, name, value):
    return routes._save(ctx, name, value)


def read(ctx, provider, expected=None, cap=8):
    io = routes.BridgePickerIO(ctx)
    end = time.monotonic() + cap
    try:
        while time.monotonic() < end:
            actual = io.read(provider, end - time.monotonic()).values
            if all(actual.get(k) == v for k, v in (expected or {}).items()):
                return actual
            ctx.check_stop()
        raise RuntimeError(f"{provider} expected {expected}, observed {actual}")
    finally:
        io.cursor.close()


def menu(ctx, **values):
    return read(ctx, "tr.menu", {"scene": "training", **values})


def training(ctx):
    read(ctx, "ssbu.ui", {"screen": "training", "input.owner": "native", "pause.open": "no"})
    keys = json.loads((Path(ctx.runner.base) / "recording-bindings.json").read_bytes())["menu"]
    settings = json.loads(routes._fetch_settings(ctx))["menu"]
    if any(settings.get(k) != v for k, v in keys.items()):
        raise RuntimeError("Live recording chords differ from the physical packet binding")
    read(ctx, "tr.practice", {"game": "none"})
    return menu(ctx, open="0", **{"recording.popup.open": "0", "recording.capture.role": "",
                                  "playback.indicator": ""})


def pair(ctx):
    return routes.fenced_positions(ctx, entries=(0, 1), cap=8)


@contextlib.contextmanager
def take(ctx, name, cap):
    samples = []
    try:
        film.fullscreen(ctx)
        with film.take(ctx, name, cap=cap, stop_after_body=True, backend="native") as mark:
            def cue(label, *, still=False):
                mark(label)
                if not routes.on_switch(ctx):
                    status = ctx.call("status", {})
                    samples.append({"cue": label, "utc_ns": time.time_ns(),
                                    "game_fps": status["game_fps"], "stats_age_ms": status.get("stats_age_ms"),
                                    "emulation_speed":status.get("emulation_speed"),"frame_time_ms":status.get("frame_time_ms")})
                if still:
                    ctx.shot(name + "-" + label)
            yield cue
    finally:
        if samples:
            save(ctx, name + "-fps", samples)


def set_role(ctx, role):
    current = menu(ctx, **{"recording.popup.open": "1"})
    if current["recording.popup.role"] != role:
        ctx.press("zr", 100)
        current = menu(ctx, **{"recording.popup.open": "1", "recording.popup.role": role})
    return current


def popup_tab(state):
    match = re.fullmatch(r"recording/popup/(8|9)/[01]", state["list"])
    if not match:
        raise RuntimeError(f"Expected a plain Recording pop-up list: {state['list']}")
    return int(match[1])


def set_popup_tab(ctx, group, role):
    required = {"recording.popup.open":"1", "recording.popup.role":role}
    state = menu(ctx, **required)
    if popup_tab(state) == group:
        return state
    ctx.press("r", 88)
    end = time.monotonic() + 8
    while time.monotonic() < end:
        observed = menu(ctx, **required)
        if popup_tab(observed) == group:
            return observed
    raise RuntimeError(f"R did not reach Recording pop-up tab {group} for {role}")


def popup(ctx):
    initial = training(ctx)
    with take(ctx, "recording-popup-roles", 45) as cue:
        ctx.play("record-popup")
        first = menu(ctx, **{"recording.popup.open":"1"})
        role = first["recording.popup.role"]
        if initial["recording.popup.role"] and initial["recording.popup.role"] != role:
            raise RuntimeError("Opening the popup changed its selected role")
        opposite = {"player":"cpu","cpu":"player"}[role]
        initial_tab = popup_tab(first)
        cue("initial-role")
        try:
            alternate = set_popup_tab(ctx, 9 if initial_tab == 8 else 8, role)
            cue("alternate-tab")
            set_popup_tab(ctx, initial_tab, role)
            other = set_role(ctx, opposite)
            if popup_tab(other) != initial_tab:
                raise RuntimeError("Changing the popup role also changed the library tab")
            cue("other-role", still=True)
        finally:
            set_role(ctx, role)
            set_popup_tab(ctx, initial_tab, role)
            ctx.press("b", 88)
            restored = menu(ctx, open="0", **{"recording.popup.open": "0", "recording.popup.role": role})
        cue("restored-closed")
    save(ctx, "popup-settings-footprint", {"path":"settings.json","restore":"baseline",
              "preclose_sha":hashlib.sha256(routes._fetch_settings(ctx)).hexdigest()})
    return save(ctx, "popup-role-receipts", {"before": first, "alternate_tab": alternate, "switched": other, "restored": restored})


def file_bytes(ctx, name, missing=False):
    # Every allowed path comes from the recording library, never the general SD tree.
    if not re.fullmatch(r"(recording-index\.json|(macros|saves|combos|sequences)/[a-z0-9_-]+\.(json|pos)|saves/[a-z0-9_-]+\.json\.(?:bak|tmp))", name):
        raise ValueError(f"unsupported recording file {name!r}")
    log = routes.instance_path(ctx, "bridge_log")
    reply = re.compile(rf"\[Bridge\] file_end name={re.escape(name)} bytes=(\d+) sha256=([0-9a-f]{{64}}) result=ok.*\bmirrored=true\b")
    failure = f"[Bridge] req file result=error reason=read name={name} "
    received_data = False
    def match(line):
        nonlocal received_data
        if line.startswith(f"[Bridge] file_data name={name} "):
            received_data = True
        if failure in line:
            if missing and not received_data and physical_bridge.absent_file_reply(line, name):
                return "absent"
            raise RuntimeError(line)
        return reply.search(line)
    cursor = routes.LogCursor(log, hold=False)
    try:
        routes._spool_file(ctx, "bridge-file.req", (name + "\n").encode())
        hit = routes._wait_bridge_lines(ctx, cursor, time.monotonic() + 12, match, name)
    finally:
        cursor.close()
    if hit == "absent":
        return None
    data = (log.parent / "bridge" / "files" / name).read_bytes()
    if (len(data), hashlib.sha256(data).hexdigest()) != (int(hit[1]), hit[2]):
        raise RuntimeError(f"{name}: readback differs from fresh bridge receipt")
    return data


def index(ctx):
    return json.loads(file_bytes(ctx, "recording-index.json"))
