"""Shared pad actions and structured evidence for the CPU/visualization packet."""
from contextlib import contextmanager
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))

import film
from console_fixtures import session_root
import routes
from routes import speed_choice
from predicates import gap, require

CPU = "cpu"
DISPLAY = "display_controls"
P1_CPU = ("Pikachu", "Link")
STAGE = {"Battlefield": 0, "Training": 308}
PLUGIN_DIR = "user/sdmc/atmosphere/contents/01006A800016E000/romfs/skyline/plugins"


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def save(ctx, label, data):
    return routes._save(ctx, label, data)


def settings(ctx, *, cap=8):
    if routes.on_switch(ctx):
        data = routes._fetch_settings(ctx, cap=cap)
    else:
        data = routes.instance_path(ctx, "sdmc:ultimate/TrainingRooms/settings.json").read_bytes()
    return json.loads(data)["menu"]


def menu(ctx, cap=6):
    return routes._tr_current(routes.BridgePickerIO(ctx), time.monotonic() + cap)


def state(ctx, provider, expected, cap=6):
    def match(block):
        values = block["values"]
        return not block["filtered"] and all(values.get(k) == v for k, v in expected.items()), str(values)
    block, _ = ctx.runner._state_block(ctx.on, provider, cap, match, ask_every=.04)
    return block["values"]


def tap_menu(ctx, before, button, cap=6):
    return routes._tr_input(routes.BridgePickerIO(ctx), before, button, time.monotonic() + cap)


def verify_stage(ctx, stage, pair):
    state = routes.native_state(ctx, fresh=("pos",), cap=4)
    require(state.get("scene", {}).get("class") == "training"
            and state.get("stage") == STAGE[stage], "native Training stage mismatch")
    actors = [state["pos"][index] for index in (0, 1)]
    require([actor["kind"] for actor in actors] == [routes.fighter_entry(name)["kind"] for name in pair],
            "wrong fighter roles")
    return actors


def boot_pin(ctx):
    plan = ctx.runner.plan
    config = json.loads((session_root(ctx.runner) / "config.json").read_bytes())
    require(config["card_lineup"].get("staged"), "full card lineup was not staged")
    plugins = Path(ctx.instance["profile"]) / PLUGIN_DIR
    expected = {"libtraining_rooms.nro": plan["target"]["plugin"]["nro_sha256"],
                "libssbu_hw_bridge.nro": plan["target"]["bridge_sha256"]}
    observed = {}
    modules = ctx.call("modules.list")["modules"]
    for name, sha in expected.items():
        path = plugins / name
        actual = digest(path)
        with path.open("rb") as stream:
            build_id = stream.read(0x60)[0x40:0x60].hex()
        require(actual == sha and len([m for m in modules if m.get("build_id", "").lower() == build_id]) == 1,
                f"mounted {name} does not match the admitted binary")
        observed[name] = {"sha256": actual, "build_id": build_id}
    return observed


def verify_lineup(ctx):
    config = json.loads((session_root(ctx.runner) / "config.json").read_bytes())
    pins = json.loads(Path(__file__).with_name("card-pins.json").read_bytes())["plugins"]
    plugins = Path(ctx.instance["profile"]) / PLUGIN_DIR
    actual = {path.relative_to(plugins).as_posix(): digest(path) for path in sorted(plugins.rglob("*.nro"))}
    require(config["card_lineup"].get("staged") and actual == pins and len(actual) == 21,
            "mounted plugin inventory differs from the full card snapshot")
    return actual


def physical_journal(ctx):
    return json.loads((session_root(ctx.runner) / "journal.json").read_bytes())


def frontend(ctx):
    if routes.on_switch(ctx):
        journal = physical_journal(ctx)
        target = ctx.runner.plan["target"]
        pinned = json.loads(Path(__file__).with_name("card-pins.json").read_bytes())["plugins"]
        lineup = journal["lineup"]
        require(lineup.get("plugins") == pinned and lineup.get("plugin_count") == 21
                and lineup.get("release_sha256") == target["plugin"]["nro_sha256"]
                and pinned.get("libssbu_hw_bridge.nro") == target["bridge_sha256"]
                and journal.get("physical_identity", {}).get("boot"),
                "physical admission does not match the exact card pins")
        return save(ctx, "cpu-vis-boot", {"bridge": routes.bridge_alive(ctx),
                    "main": routes.switch_boot(ctx), "boot": journal["physical_identity"]["boot"],
                    "plugins": pinned})
    installed = verify_lineup(ctx)
    gdb = None if ctx.instance.get("trace_jsonl") else ctx.instance.get("gdb_port")
    require(gdb or ctx.instance.get("trace_jsonl"), "owned Title observation was not configured")
    routes.configure_boot(ctx, volume=0, gdb_port=gdb)
    routes._setting(ctx, "core.lan_online", False)
    routes._pin_bridge_file_transport(ctx)
    ctx.call("settings.save", {})
    require(str(ctx.call("settings.get", {"key": "core.volume"})["value"]) == "0",
            "volume 0 did not persist before boot")
    load = routes.load_game(ctx, gdb_port=gdb, cap=420)
    bridge = routes.bridge_on(ctx)
    return save(ctx, "cpu-vis-boot", {"loaded": load, "bridge": bridge, "plugins": installed,
                                      "pins": boot_pin(ctx)})


def admitted(ctx):
    physical = routes.on_switch(ctx)
    if not physical:
        verify_lineup(ctx)
    route = routes.reach_training(ctx, p1=P1_CPU[0], cpu=P1_CPU[1], stage="Battlefield", cap=210)
    pins = physical_journal(ctx)["lineup"]["plugins"] if physical else boot_pin(ctx)
    return save(ctx, "admission", {"route": route, "pins": pins,
                                  "roles": verify_stage(ctx, "Battlefield", P1_CPU)})


def select_train(ctx, stage="Battlefield", pair=P1_CPU):
    try:
        return verify_stage(ctx, stage, pair)
    except (ValueError, KeyError):
        route = routes.reach_training(ctx, p1=pair[0], cpu=pair[1], stage=stage, cap=210)
        save(ctx, "row-route", route)
        return verify_stage(ctx, stage, pair)


def training_checkpoint(io, previous=None, *, admitted=False):
    picker = routes.native_picker
    until = time.monotonic() + 8
    here = picker.wait_sample(io, picker.UI, until, previous, in_flight=True)
    if previous is not None:
        picker.same_epoch(previous, here, in_flight=True)
    screen = routes._reach_training_screen(here)
    if screen == "training":
        require(here.values.get("pause.open") == "no", "temporary Training requires an unpaused visit")
    elif not admitted and screen in ("css.training", "stage_select", "main_menu"):
        require(screen != "main_menu" or routes._reach_training_main_checkpoint(here),
                "temporary Training lost its admissible Main Menu checkpoint")
    else:
        raise RuntimeError("temporary Training lost native ownership of its visit")
    return here


@contextmanager
def training_fixture(ctx, stage=None, pair=P1_CPU):
    """Return a partial stock CSS route and its saved CPU pick to the admitted Training fixture."""
    io = routes.BridgePickerIO(ctx)
    try:
        here = training_checkpoint(io, admitted=True)
        _, cpu = roles(ctx)
        baseline = settings(ctx)
        player = baseline["player_character"]
        admission = (f"cannot restore CPU selector {baseline.get('cpu_character')!r}; "
                     "expected Link alone at value 1")
        try:
            saved_cpu = routes._roster_value({"menu": baseline}, "cpu_character", cpu["kind"])
        except RuntimeError as error:
            raise ValueError(f"{admission} ({error})") from error
        require(sum(saved_cpu) == 1, admission)
        here = training_checkpoint(io, here, admitted=True)
        failure = None
        try:
            if stage is not None:
                select_train(ctx, stage, pair)
                here = training_checkpoint(io, here, admitted=True)
            yield lambda: training_checkpoint(io, here, admitted=True)
        except Exception as error:
            failure = error
            raise
        finally:
            try:
                here = training_checkpoint(io, here)
                routes.reach_training(ctx, p1=P1_CPU[0], cpu=P1_CPU[1], stage="Battlefield", cap=210)
                here = training_checkpoint(io, here, admitted=True)
                roles(ctx)
                if settings(ctx)["cpu_character"] != saved_cpu:
                    here = training_checkpoint(io, here, admitted=True)
                    routes.set_cpu(ctx, P1_CPU[1])
                restored = settings(ctx)
                require(restored["cpu_character"] == saved_cpu and restored["player_character"] == player,
                        "native Training roster selectors differ from their baseline")
                roles(ctx)
                training_checkpoint(io, here, admitted=True)
            except Exception as cleanup:
                if failure is None:
                    raise
                failure.add_note(f"Training fixture restoration unconfirmed: {cleanup}")
    finally:
        io.cursor.close()


def play(ctx, name):
    return routes.play(ctx, name)


def tap(ctx, button, milliseconds=88):
    return ctx.call("input.button", {"button": button, "state": "tap",
                    "duration_ms": milliseconds, "lease_ms": milliseconds + 300})


EDEN_BUTTONS = {"attack": "a", "shield": "zl", "grab": "l", "special": "b", "jump": "r"}


def action_button(ctx, action):
    if not routes.on_switch(ctx):
        return EDEN_BUTTONS[action]
    from console_mapping import qualified_button

    boot = physical_journal(ctx)["physical_identity"]["boot"]
    path = session_root(ctx.runner) / "control-mapping.json"
    return qualified_button(json.loads(path.read_bytes()), boot, action)


def tap_action(ctx, action, milliseconds=88):
    return tap(ctx, action_button(ctx, action), milliseconds)


@contextmanager
def held(ctx, *buttons, until=3500):
    acquired = []
    failure = None
    try:
        for button in buttons:
            acquired.append(button)
            ctx.call("input.button", {"button": button, "state": "press",
                                      "duration_ms": until, "lease_ms": until})
        yield
    except Exception as error:
        failure = error
        raise
    finally:
        failures = []
        for button in reversed(acquired):
            try:
                ctx.call("input.button", {"button": button, "state": "release",
                                          "duration_ms": 1, "lease_ms": 150})
            except Exception as error:
                failures.append(f"{button}: {error}")
        if failures:
            message = f"could not confirm chord release: {failures}"
            if failure is None:
                raise RuntimeError(message)
            failure.add_note(message)


def speed_popup(ctx, label, prior=None, *, boot=None):
    def accept(block):
        values = block["values"]
        header = values.get("notice.header", "")
        choice = speed_choice(block)
        current = prior is None or (block["boot"] == prior["boot"] and block["rev"] > prior["rev"])
        labels = label if isinstance(label, tuple) else (label,)
        expected = header != "Game speed" if label is None else header == "Game speed" and choice in labels
        return (not block["filtered"] and current and expected and boot in (None, block["boot"])
                and values.get("scene") == "training" and values.get("open") == "0"), str(values)

    block, _ = ctx.runner._state_block(ctx.on, "tr.menu", 3, accept, ask_every=.12)
    return block


def speed_sample(ctx, boot):
    counter = "cpu.1.ai_thinks"

    def accept(block):
        values = block["values"]
        return (not block["filtered"] and block["boot"] == boot
                and values.get("game") == "none" and values.get("phase") == "idle"
                and values.get(counter, "").isdigit()), str(values)

    practice, _ = ctx.runner._state_block(ctx.on, "tr.practice", 4, accept, ask_every=.12, with_clock=True)
    require("wall" in practice, "native CPU counter reply has no wall timestamp")
    positions = routes.fenced_positions(ctx)["positions"]
    require(0 in positions and 1 in positions, "speed check requires live P1 and CPU")
    return {
        "practice": practice, "positions": positions,
        "counter": int(practice["values"][counter]), "wall": practice["wall"],
    }


SPEED_LABELS = ("1 Frame", "1/4", "1/2", "2/3", "x1", "x1.5")
SPEED_RATE_TOLERANCE = .08


def speed_chord(ctx):
    require(settings(ctx)["game_speed"] == [int(i in (5, 8)) for i in range(16)],
              "card speed chord was not R+D-pad Up")
    return held(ctx, "r", "up", until=9000)


def select_speed(ctx, initial, target, on_open=None, *, boot=None, on_observed=None):
    # A read-only probe and every same-boot continuation start at a closed popup.
    before = speed_popup(ctx, None, boot=boot) if boot is not None or target is None else None
    with speed_chord(ctx):
        time.sleep(.24)
        opened = current = speed_popup(ctx, initial, before)
        if on_open:
            on_open()
        if on_observed is not None:
            on_observed(opened)
        if target is not None:
            start, end = SPEED_LABELS.index(speed_choice(current)), SPEED_LABELS.index(target)
            step = 1 if end > start else -1
            for index in range(start + step, end + step, step):
                ctx.press("right" if step == 1 else "left", 108)
                current = speed_popup(ctx, SPEED_LABELS[index], current)
    return opened, current, speed_popup(ctx, None, current)


def normal_speed(ctx, *, restore=False, boot=None):
    _, _, closed = select_speed(ctx, SPEED_LABELS if restore else "x1", "x1", boot=boot)
    return closed


def speed(ctx, direction, expected, *, on_open=None, boot=None, on_observed=None):
    initial, target = {("left", .25): ("x1", "1/4"), ("right", 1): ("1/4", "x1")}[direction, expected]
    opened, selected, closed = select_speed(ctx, initial, target, on_open, boot=boot, on_observed=on_observed)
    actual = measure_speed(ctx, closed["boot"])
    actual["ratio"] = actual["fps"] / 60
    require(abs(actual["ratio"] - expected) < SPEED_RATE_TOLERANCE,
            f"native logic rate did not match {expected}: {actual}")
    return {**actual, "opened": opened, "selected": selected, "closed": closed}


def measure_speed(ctx, boot):
    """Measure native CPU cadence with the popup closed."""
    # The bridge update ring ticks at engine rate, including updates in a slow game frame.
    # The CPU callback counter reflects the gameplay cadence once the popup has closed.
    before = speed_sample(ctx, boot)
    time.sleep(2.2)
    after = speed_sample(ctx, boot)
    require(after["practice"]["rev"] > before["practice"]["rev"]
            and all(after["positions"][entry]["kind"] == before["positions"][entry]["kind"] for entry in (0, 1)),
            "speed check lost its original live fighter roles")
    frames = after["counter"] - before["counter"]
    ms = after["wall"] - before["wall"]
    require(frames > 0 and ms > 0, "no measured continuous native game progression")
    fps = frames * 1000 / ms
    return {"fps": fps, "frames": frames, "ms": ms, "start": before, "end": after}


@contextmanager
def recorded_quarter(ctx, proof=None, restored_key=None, *, slow_key="slow"):
    """Arm from the witnessed x1 popup before sending any speed adjustment."""
    boot = None

    def own_speed(opened):
        nonlocal boot
        boot = opened["boot"]

    try:
        selected = speed(ctx, "left", .25, on_observed=own_speed)
        if proof is not None:
            proof[slow_key] = selected
        yield selected
        if restored_key is None:
            normal_speed(ctx, restore=True, boot=boot)
        else:
            proof[restored_key] = speed(ctx, "right", 1, boot=boot)
    except Exception as error:
        if boot is not None:
            try:
                normal_speed(ctx, restore=True, boot=boot)
            except Exception as cleanup:
                error.add_note(f"Game speed restoration unconfirmed: {cleanup}")
        raise


@contextmanager
def taking(ctx, name, cap):
    proof = {"cues": [], "settings": [], "samples": {}}
    physical = film.physical_instance(ctx)
    if not physical:
        film.fullscreen(ctx)
    try:
        with film.take(ctx, name, cap=cap, before=.5, after=.65,
                       stop_after_body=True, backend="obs" if physical else "native", fps=60) as cue:
            def mark(label):
                stamp = {"label": label}
                if not physical:
                    status = ctx.call("status")
                    rec = ctx.call("recording.status")
                    require(rec.get("state") == "recording", "native film stopped before the action")
                    stamp.update(captured_frames=rec.get("frames"), game_fps=status.get("game_fps"),
                                 stats_age_ms=status.get("stats_age_ms"))
                proof["cues"].append(stamp)
                cue(label)
            yield proof, mark
    finally:
        media = Path(ctx.row_dir) / f"{name}-take.json"
        if media.is_file():
            proof["capture"] = json.loads(media.read_bytes())
        save(ctx, name + "-witness", proof)
    capture = proof.get("capture", {})
    if physical:
        require(film.session_row_receipt(ctx, capture), f"OBS mark range does not belong to this row: {name}")
    else:
        require(capture.get("capture_status") == 0 and capture.get("film_probe"),
                f"native media receipt or successful probe missing: {name}")


def roles(ctx, stage="Battlefield", pair=P1_CPU):
    return verify_stage(ctx, stage, pair)


def action_positions(ctx, reference):
    """Read the same actors at a fresh paired callback without reparsing the entire spool."""
    cap = 2
    deadline = time.monotonic() + cap
    for _ in range(3):
        reply = routes.fenced_positions(ctx, cap=cap)
        pair = []
        for entry in (0, 1):
            raw = reply["positions"][entry]
            pair.append({
                **{key: int(raw[key]) for key in ("kind", "frame", "status", "situation")},
                **{key: float(raw[key]) for key in ("x", "y", "lr", "dmg")},
            })
        require([actor["kind"] for actor in pair] == [actor["kind"] for actor in reference],
                "wrong fighter roles during action")
        first, second = (actor["frame"] for actor in pair)
        require(min(first, second) >= reply["frame"], "position callback predates its request fence")
        if first == second:
            return pair
        # A request serviced between the two actor callbacks can split across frames.
        # Re-arm the passive read; neither callback survives into the next pair.
        cap = deadline - time.monotonic()
        if cap <= 0:
            break
    raise ValueError("action requires both fighter callbacks on one native frame")


def observe(ctx, out, read, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        ctx.check_stop()
        current = read()
        if not out or all(a["frame"] > b["frame"] for a, b in zip(current, out[-1])):
            out.append(current)


def reset(ctx, read):
    play(ctx, "reset-lra")
    time.sleep(.55)
    baseline = read()
    require(all(actor["dmg"] == 0 for actor in baseline), "L+R+A did not establish a zero-damage start")
    return baseline


def approach(ctx, read, distance=10, *, spacing=2):
    baseline = read()
    if gap(baseline) > distance + 7:
        ctx.stick(1 if baseline[0]["x"] < baseline[1]["x"] else -1, 0, 610)
        time.sleep(.20)
    positions = read()
    tried_platform_jump = False
    for _ in range(9):
        p1, cpu = positions
        dx, rise = cpu["x"] - p1["x"], cpu["y"] - p1["y"]
        error = abs(dx) - distance
        require(p1["situation"] == cpu["situation"] == 0 and (abs(rise) < 2 or 16 < rise < 30),
                "approach lacks grounded same-floor or side-platform geometry")
        if not tried_platform_jump and 3 < abs(dx) < 15 and 16 < rise < 30:
            tried_platform_jump = True
            tap_action(ctx, "jump", 145)
            time.sleep(.90)
        elif abs(error) <= spacing:
            require(abs(rise) < 2, "the side-platform jump did not establish a common floor")
            if p1["lr"] * dx >= 0:
                return positions
            ctx.stick(.45 if dx > 0 else -.45, 0, 60)
            time.sleep(.18)
        else:
            towards = 1 if dx > 0 else -1
            ctx.stick(towards * (.55 if error > 0 else -.45), 0, min(240, max(65, int(abs(error) * 11))))
            time.sleep(.20)
        positions = read()
    raise RuntimeError(f"could not reach qualified spacing {distance}: {positions}")


def set_option(ctx, page, row, kind, target, labels=None):
    current = settings(ctx)
    previous = current[row]
    require(len(previous) == len(target), f"{row}: unexpected width")
    if kind == "number":
        return set_number(ctx, page, row, previous, target, labels)
    if previous == target:
        return {"row": row, "before": previous, "after": target, "writer": "unchanged"}
    delay_editor = kind == "checklist" and row in ("throw_delay", "pummel_delay", "fast_fall_delay")
    if delay_editor:
        require(current.get(row + "_range", []) == [] and all(weight in (0, 1) for weight in previous),
                f"{row}: inherited range or weights cannot be restored by ticking boxes")
    routes.tr_close(ctx)
    writer = routes.LogCursor(routes.instance_path(ctx, "bridge_log"), hold=False)
    try:
        return edit_option(ctx, page, row, kind, previous, target, labels, delay_editor)
    except Exception:
        # Closing commits the native menu. A lost tick acknowledgment can leave the
        # old file visible until the writer runs. Fence that write before rollback.
        routes.tr_close(ctx)
        try:
            routes._wait_writer(ctx, writer, time.monotonic() + 8)
        except RuntimeError as error:
            raise RuntimeError(f"{row}: edit unconfirmed after closing. Complete terminal baseline checkout.") from error
        raise
    finally:
        writer.close()


def set_number(ctx, page, row, previous, target, labels, numeric_baseline=None):
    require(labels == tuple(map(str, range(len(target)))) and target.count(1) == sum(target) == 1
            and previous.count(1) == sum(previous) == 1, f"{row}: invalid numeric selector")
    wanted = target.index(1)
    routes.tr_close(ctx)
    try:
        routes.tr_goto(ctx, page=page, path=[row])
        def position(here):
            value = here.values.get("list.value", "").strip(" <>")
            require(here.values.get("row_id") == row and value in labels, f"{row}: unrecognized live selector")
            return labels.index(value)
        here = menu(ctx)
        index = position(here)
        if numeric_baseline:
            require(previous.index(1) == index, f"{row}: live selector and saved baseline differ")
            numeric_baseline(previous)
        step = 1 if wanted > index else -1
        button = "main-menu-right" if step == 1 else "main-menu-left"
        for expected in range(index + step, wanted + step, step):
            here = tap_menu(ctx, here, button)
            require(position(here) == expected, f"{row}: selector did not reach {expected}")
    finally:
        routes.tr_close(ctx)
    return {"row": row, "before": previous, "after": await_setting(ctx, row, target), "menu_value": str(wanted)}


def edit_option(ctx, page, row, kind, previous, target, labels, delay_editor):
    if labels is None and kind != "direction" and not delay_editor:
        return routes.tr_set(ctx, page=page, path=[row], kind=kind, value=target)["verified"]
    routes.tr_goto(ctx, page=page, path=[row])
    here = menu(ctx)
    require(here.values.get("row_id") == row, f"wrong menu focus for {row}")
    value = here.values.get("list.value", "").strip(" <>")
    if labels is not None and value:
        require(sum(target) == 1 and len(labels) >= len(target), f"{row}: invalid dropdown fixture")
        wanted = labels[target.index(1)]
        for _ in labels:
            if value == wanted:
                break
            here = tap_menu(ctx, here, "main-menu-right")
            require(here.values.get("row_id") == row, f"left dropdown {row}")
            value = here.values.get("list.value", "").strip(" <>")
        require(value == wanted, f"{row}: live dropdown did not reach {wanted}")
    elif kind == "direction":
        depth = routes._tr_depth(here)
        here = tap_menu(ctx, here, "tap-a1")
        require(here.values.get("row_id") == row and routes._tr_depth(here) == depth + 1,
                "direction editor did not open")
        cursor, here = direction_focus(ctx, here)
        for index, (old, new) in enumerate(zip(previous, target)):
            if old == new:
                continue
            for direction in direction_path(cursor, index):
                here = tap_menu(ctx, here, f"main-menu-{direction}")
            for _ in range((new - old) % 6):
                focused, here = direction_focus(ctx, here)
                require(focused == index and here.values.get("row_id") == row,
                        f"{row}: live direction cell does not match {index}")
                here = tap_menu(ctx, here, "tap-a1")
            cursor = index
        tap_menu(ctx, here, "tap-b1")
    elif delay_editor:
        here = tap_menu(ctx, here, "tap-a1")
        count = len(target) + 2  # The two range handles follow the delay ticks.
        def cursor(here):
            fields = here.values
            require(fields.get("list") == f"popup/{row}" and fields.get("list.count") == str(count),
                    f"{row}: wrong native delay list")
            return int(fields["list.index"])
        index = cursor(here)
        for wanted, (old, new) in enumerate(zip(previous, target)):
            if old == new:
                continue
            for _ in range((wanted - index) % count):
                here = tap_menu(ctx, here, "main-menu-down")
                index = (index + 1) % count
                require(cursor(here) == index, f"{row}: delay cursor did not advance by one")
            require(cursor(here) == wanted, f"{row}: wrong tick before selection")
            here = tap_menu(ctx, here, "tap-a1")
            require(cursor(here) == wanted, f"{row}: delay tick focus changed")
        tap_menu(ctx, here, "tap-b1")
    else:
        return routes.tr_set(ctx, page=page, path=[row], kind=kind, value=target)["verified"]
    routes.tr_close(ctx)
    actual = await_setting(ctx, row, target)
    return {"row": row, "before": previous, "after": actual, "menu_value": value}


def await_setting(ctx, row, target):
    until = time.monotonic() + 8
    value = None
    while (remaining := until - time.monotonic()) > 0:
        value = settings(ctx, cap=remaining)[row]
        if value == target:
            return value
        time.sleep(.12)
    raise RuntimeError(f"{row}: expected persisted {target}, saw {value}")


# Native CHIP_POS, chip_xy, CHIP_SIZE and ACCENT from the released UI.
DIRECTION_CELLS = ((2, 1), (2, 0), (1, 0), (0, 0), (0, 1), (0, 2),
                   (1, 2), (2, 2), (1, 1), (3, 0), (3, 1))


def direction_focus(ctx, before):
    from PIL import Image

    io = routes.BridgePickerIO(ctx)
    try:
        start = routes._tr_current(io, time.monotonic() + 6)
        keys = ("ack", "open", "page", "row_id", "depth", "focus")
        require(start.block["boot"] == before.block["boot"] and start.values.get("ack", "").isdigit()
                and all(start.values.get(k) == before.values.get(k) for k in keys),
                "Direction editor changed before its focus picture")
        path = ctx.shot("direction-cell")
        raw = Path(path).read_bytes()
        record = ctx.runner._still_record(path) or {}
        with Image.open(BytesIO(raw)) as source:
            cell = direction_cell(source.convert("RGB"))
        after = routes._tr_current(io, time.monotonic() + 6)
        routes.native_picker.same_epoch(start, after, in_flight=True)
        require(record.get("status") in ("fresh", "same") and record.get("sha256") == sha256(raw).hexdigest()
                and record.get("boot") == start.block["boot"] and type(record.get("frame")) is int
                and start.block["frame"] <= record["frame"] <= after.block["frame"]
                and all(start.values.get(k) == after.values.get(k) for k in keys),
                "Direction cell picture is outside the current native focus")
        return cell, after
    finally:
        io.cursor.close()


def direction_cell(image):
    width, height = image.size
    require(width * 9 == height * 16 and height >= 360, "direction cell needs a 16:9 game image")
    def accent(x, y):
        r, g, b = image.getpixel((round(x * width / 1920), round(y * height / 1080)))
        return r >= 110 and r > 2 * max(g, b)
    focused = []
    for index, (col, row) in enumerate(DIRECTION_CELLS):
        x = 660 + 206 * col + (70 if col == 3 else 0)
        y = 323 + 206 * row
        # The 184-unit tile covers a 200-unit accent square. Sample inside
        # its exposed ring and outside the four corners to reject red scenery.
        if all(accent(x + dx * 96, y + dy * 96) and not accent(x + dx * 103, y + dy * 103)
               for dx in (-1, 1) for dy in (-1, 1)):
            focused.append(index)
    require(len(focused) == 1, "direction cell focus ring is missing or ambiguous")
    return focused[0]


def direction_path(start, goal):
    cells = DIRECTION_CELLS
    queue = [(start, [])]
    seen = {start}
    for here, path in queue:
        if here == goal:
            return path
        x, y = cells[here]
        for name, dx, dy in (("left", -1, 0), ("right", 1, 0), ("up", 0, -1), ("down", 0, 1)):
            cell = next((((x + i*dx) % 4, (y + i*dy) % 3) for i in range(1, 5)
                         if ((x + i*dx) % 4, (y + i*dy) % 3) in cells))
            index = cells.index(cell)
            if index not in seen:
                seen.add(index)
                queue.append((index, [*path, name]))
    raise ValueError("unreachable direction tile")


@contextmanager
def restoring(ctx, proof):
    old = {}
    changes = proof["settings"]

    def set_value(row, picks, kind="checklist", page=CPU, labels=None):
        original = settings(ctx)[row]
        def remember(value):
            old.setdefault(row, (page, row, kind, value, labels))
        target = [int(i in picks) for i in range(len(original))]
        if kind == "number" and row not in old:
            changes.append(set_number(ctx, page, row, original, target, labels, numeric_baseline=remember))
            return
        remember(original)
        if row == "hitbox_vis":
            target[3] = original[3]
        changes.append(set_option(ctx, page, row, kind, target, labels))
    failure = None
    try:
        yield set_value
    except Exception as error:
        failure = error
        raise
    finally:
        failures = []
        for args in reversed(tuple(old.values())):
            for attempt in range(2):
                try:
                    changes.append({"restore": set_option(ctx, *args)})
                    break
                except Exception as error:
                    if attempt:
                        failures.append(f"{args[1]}: {error}")
        if failures:
            message = f"option restoration failed: {failures}"
            if failure is None:
                raise RuntimeError(message)
            failure.add_note(message)
