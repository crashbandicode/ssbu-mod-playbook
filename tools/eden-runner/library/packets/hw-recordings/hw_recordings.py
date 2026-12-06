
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


REMINDER = ("Record, Play on Player 1, Play on CPU, and the recording pop-up "
            "replace Input Record and Input Playback.")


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


@contextlib.contextmanager
def recording_popup(ctx, observe, *, restore_role=True):
    from recording_inputs import restore_on_exit

    before = observe()
    if before["open"] != "0":
        raise RuntimeError("Recording popup requires the native Training surface")
    original = before["recording.popup.role"]

    def focused():
        state = observe(popup=True)
        if (state["open"] != "0" or state["recording.popup.open"] != "1"
                or not state["list"].startswith("recording/popup/")):
            raise RuntimeError("Recording popup is not on its native library surface")
        return state

    def close():
        state = observe(popup=True)
        if state["recording.popup.open"] == "1":
            focused()
            if restore_role and original in ("player", "cpu"):
                set_role(ctx, original)
                focused()
            ctx.press("b", 88)
            state = observe()
        if state["open"] != "0" or state["recording.popup.open"] != "0":
            raise RuntimeError("Recording popup did not close on native Training")
        if restore_role and original in ("player", "cpu") and state["recording.popup.role"] != original:
            raise RuntimeError("Recording popup did not restore its original role")

    with restore_on_exit(close, "Recording popup"):
        ctx.play("record-popup")
        opened = menu(ctx, **{"recording.popup.open": "1"})
        if opened["recording.popup.role"] not in ("player", "cpu"):
            raise RuntimeError("Recording popup showed an unknown native role")
        if original and opened["recording.popup.role"] != original:
            raise RuntimeError("Opening the popup changed its selected role")
        original = opened["recording.popup.role"]
        focused()
        yield opened


@contextlib.contextmanager
def temporary_record_role(ctx, role, observe, *, keep=False):
    from recording_inputs import restore_on_exit

    original = None
    done = False

    def restore():
        if original is None or (keep and done):
            return
        current = observe()["recording.popup.role"]
        if current == original:
            return
        if current != role:
            raise RuntimeError("Unknown role during recording popup checkout")
        with recording_popup(ctx, observe, restore_role=False):
            set_role(ctx, original)
        if observe()["recording.popup.role"] != original:
            raise RuntimeError("Recording popup changed its role on close")

    with restore_on_exit(restore, "Recording popup role"):
        with recording_popup(ctx, observe, restore_role=False) as opened:
            original = opened["recording.popup.role"]
            set_role(ctx, role)
        if observe()["recording.popup.role"] != role:
            raise RuntimeError("Recording popup changed its role on close")
        yield original
        done = True


def set_popup_role(ctx, role):
    """Select once and return the verified previous role for a caller's checkout."""
    from recording_inputs import training_epoch

    with training_epoch(ctx) as observe, temporary_record_role(ctx, role, observe, keep=True) as original:
        return original


def popup(ctx):
    from recording_inputs import training_epoch

    training(ctx)
    with take(ctx, "recording-popup-roles", 45) as cue, training_epoch(ctx) as observe:
        with recording_popup(ctx, observe) as first:
            role = first["recording.popup.role"]
            opposite = {"player":"cpu","cpu":"player"}[role]
            cue("initial-role")
            other = set_role(ctx, opposite)
            cue("other-role", still=True)
        restored = observe()
        cue("restored-closed")
    save(ctx, "popup-settings-footprint", {"path":"settings.json","restore":"baseline",
              "preclose_sha":hashlib.sha256(routes._fetch_settings(ctx)).hexdigest()})
    return save(ctx, "popup-role-receipts", {"before": first, "switched": other, "restored": restored})


def file_bytes(ctx, name, missing=False):
    # Every allowed path comes from the recording library, never the general SD tree.
    if not re.fullmatch(r"(?:recording-index\.json|macros/[a-z0-9_-]+\.(?:json|pos)|"
                        r"(?:saves|combos|sequences)/[a-z0-9_-]+\.json)(?:\.(?:tmp|bak))?", name):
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
