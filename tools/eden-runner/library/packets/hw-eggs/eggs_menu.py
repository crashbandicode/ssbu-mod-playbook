"""Operate the native Eggs menu and retain source-qualified evidence for the row."""
import hashlib
import json
import time

from physical_bridge import atomic_json
import routes
import smoke_common
import smoke_trace

GAME = ("game.1",)
HITBOXES = (*GAME, "eggsercise_hitboxes")
OPTIONS = {"btt_wrong_flash": "flash", "btt_accuracy": "counters"}
PRECISION = "eggsercise_precision"
PROJECTILES = "eggsercise_projectiles"


def require(ok, description):
    if not ok:
        raise RuntimeError(description)


def descend_platform(ctx, player):
    if player["situation"] == "0" and float(player["y"]) > 8:
        ctx.stick(0, -1, 260)
        time.sleep(1.3)
        return routes.fenced_positions(ctx, entries=(0,))["positions"][0]
    return player


def settings(ctx):
    raw = routes._fetch_settings(ctx, cap=12)
    return {"sha256": hashlib.sha256(raw).hexdigest(), "file": json.loads(raw)}


def rules(ctx):
    return settings(ctx)["file"]["menu"].get(PRECISION, {})


def focus(ctx, *path, room=False):
    if room:
        return routes.tr_menu_in_room(ctx, page="fighters_stages", path=list(path), cap=25)
    return routes.tr_goto(ctx, page="fighters_stages", path=list(path), cap=25)


def menu(ctx, **expected):
    return smoke_common.menu_state(ctx, **expected)


def see(ctx, **expected):
    return smoke_common.observe(ctx, **expected)


def select(ctx, *path, room=False):
    if room:
        return routes.tr_menu_in_room(ctx, page="fighters_stages", path=list(path), then="press", cap=25)
    focus(ctx, *path)
    menu(ctx, open=1, action=path[-1])
    ctx.press("a", 88)


def scalar(ctx, path, wanted):
    focus(ctx, *path)
    seen = set()
    while True:
        current = menu(ctx, open=1, action=path[-1])["list.value"].strip("<> []")
        if current.casefold() == wanted.casefold():
            return
        require(current not in seen, f"{path[-1]} wrapped without {wanted}: {seen}")
        seen.add(current)
        ctx.press("right", 88)


def area(ctx, wanted):
    before = settings(ctx)["file"]["menu"]["eggsercise_area"]
    if before == wanted:
        return
    select(ctx, *GAME, "eggsercise_area")
    popup = {"list": "popup/eggsercise_area", "list.count": 3}
    for index in sorted(range(3), key=lambda i: -wanted[i]):
        if before[index] != wanted[index]:
            current = int(menu(ctx, **popup)["list.index"])
            for _ in range(abs(current-index)):
                ctx.press("down" if index > current else "up", 88)
            menu(ctx, **popup, **{"list.index": index})
            ctx.press("a", 88)
    ctx.press("b", 88)
    routes.tr_close(ctx)
    require(settings(ctx)["file"]["menu"]["eggsercise_area"] == wanted, "Spawn area readback differs")


def close(ctx, *, room=False):
    return routes.tr_menu_in_room(ctx, then="close") if room else routes.tr_close(ctx)


def round_receipts(ctx):
    receipts = getattr(ctx.runner, "eggs_rounds", None)
    if not isinstance(receipts, dict):
        receipts = ctx.runner.eggs_rounds = {}
    return receipts


def round_menu(io, until, scene):
    state = routes._tr_current(io, until, scene)
    require(state.values.get("recording.popup.open") == "0", "Eggs Start/Stop requires an unobstructed menu")
    return state


def round_identity(menu):
    return (menu.block["boot"], menu.values["scene"], routes.native_picker.number(menu, "ack"))


def require_owned_round(ctx, current):
    receipt = round_receipts(ctx).get(ctx.on)
    require(receipt is not None, "Active Eggs round has no run-owned Start receipt")
    menu = round_menu(routes.BridgePickerIO(ctx), time.monotonic() + 5, "training")
    require((round_identity(menu), current.get("step")) == receipt
            and menu.values.get("game") == "Eggs-ercise" and menu.values.get("open") == "0",
            "Active Eggs round no longer matches this run's boot and Start ACK")


def focus_round(io, anchor, until, scene, path):
    if scene == "training":
        opened, _ = routes._open_menu(io, until, None, after=anchor)
        back, right, down, enter = "tap-b1", "tap-r1", "main-menu-down", "tap-a1"
    else:
        routes._room_menu_owner(anchor)
        opened = anchor
        if anchor.values["open"] == "0":
            opened = routes._send_with_retry(io, "tr-menu-open", until, lambda deadline:
                routes._try_tr_condition(io, anchor, deadline, lambda s: s.values["open"] == "1", scene))
            require(opened is not None, "Eggs Start/Stop menu did not open")
        back, right, down, enter = "room-tap-b", "room-tap-r", "room-tap-down", "room-tap-a"

    # Opening the overlay is a chord, outside the worker's menu-button ACK stream.
    routes.native_picker.same_epoch(anchor, opened, in_flight=True)
    require(round_identity(opened) == round_identity(anchor), "Eggs menu ACK changed before navigation")
    page = "fighters_stages"
    current = routes._tr_back_to_page(io, opened, until, scene=scene, back=back)
    for _ in range(len(routes.TR_PAGES)):
        if current.values.get("page") == page:
            break
        require(current.values.get("page") in routes.TR_PAGES, "Eggs Start/Stop menu page is unknown")
        current = routes._tr_input(io, current, right, until, scene=scene)
        require(routes._tr_depth(current) == 0, "Eggs Start/Stop page left the native page ring")
    require(current.values.get("page") == page, "Eggs Start/Stop page was not reached")
    return routes._navigate_menu(io, current, page, routes._tr_path(list(path)),
                                 until, scene=scene, down=down, enter=enter), enter


def toggle_round(ctx, *, starting, room=False, guard=None, title="Eggs-ercise", path=(*GAME, "start.1"), owned=None):
    scene = "lobby" if room else "training"
    io = routes.BridgePickerIO(ctx)
    until = time.monotonic() + 25
    if guard is not None:
        guard()
    anchor = round_menu(io, until, scene)
    expected_game = "" if starting else title
    require(anchor.values.get("game") == expected_game, f"{title} Start/Stop practice changed before navigation")
    if not starting:
        require(round_identity(anchor) == owned and anchor.values["open"] == "0",
                f"Active {title} round no longer matches this run's boot and Start ACK")
    focused, tap = focus_round(io, anchor, until, scene, path)
    if guard is not None:
        guard()
    before = round_menu(io, until, scene)
    routes.native_picker.same_epoch(focused, before, in_flight=True)
    require(round_identity(before) == round_identity(focused)
            and routes._tr_identity(before) == routes._tr_identity(focused)
            and before.values.get("open") == "1" and before.values.get("game") == expected_game,
            f"{title} Start/Stop focus, active game or ACK changed before confirmation")
    ack = round_identity(before)[-1]

    def acknowledged(after):
        received = round_identity(after)[-1]
        if received == ack:
            return False
        require(received == ack + 1 and after.values.get("ack.result") == "handled",
                f"{title} Start/Stop did not have exactly one handled ACK")
        return after.values.get("open") == ("0" if starting else "1") and after.values.get("game") == (
            title if starting else "")

    # Start closes and activates the selected game. Stop disarms its round in place.
    io.send(tap, until=until)
    after = routes._try_tr_condition(io, before, until, acknowledged, scene)
    require(after is not None, f"{title} Start/Stop native transition remained unconfirmed")
    io.finish()
    return round_identity(after)


def stop(ctx, *, room=False, guard=None):
    current = see(ctx)
    if current.get("game") == "eggs":
        # Refuse before opening the menu if this run has no active round receipt.
        receipt = round_receipts(ctx).get(ctx.on)
        require(receipt is not None and current.get("step") == receipt[1],
                "Active Eggs round has no matching run-owned Start receipt")
        toggle_round(ctx, starting=False, room=room, guard=guard, owned=receipt[0])
        round_receipts(ctx).pop(ctx.on, None)
        close(ctx, room=room)
        see(ctx, game="none", phase="idle")
    else:
        require((current.get("game"), current.get("phase")) == ("none", "idle"),
                "Eggs Stop requires idle practice or this run's active Eggs round")


def start(ctx, step, *, room=False, guard=None):
    see(ctx, game="none", phase="idle")
    receipt = toggle_round(ctx, starting=True, room=room, guard=guard)
    state = see(ctx, game="eggs", phase="live", score=0)
    scene = "lobby" if room else "training"
    current = round_menu(routes.BridgePickerIO(ctx), time.monotonic() + 5, scene)
    require(round_identity(current) == receipt and current.values.get("game") == "Eggs-ercise"
            and current.values.get("open") == "0", "Eggs Start ownership changed before live confirmation")
    round_receipts(ctx)[ctx.on] = (receipt, state.get("step"))
    require(state.get("step") == step, f"Eggs Start did not enter {step}")
    return state


def setup(ctx, target="Disc", clock="Free practice"):
    keys = rules(ctx).get("selections", [])
    if keys:
        require_owned_selections(ctx, keys)
    stop(ctx)
    for row, value in (("eggsercise", clock), ("eggsercise_break", "Any attack"),
                       ("eggsercise_speed", "Slow"), ("eggsercise_target", target),
                       ("eggsercise_expiry", "Off"), ("practice_cpu", "Hide")):
        scalar(ctx, (*GAME, row), value)
    routes.tr_close(ctx)
    area(ctx, [1, 0, 0])
    require(settings(ctx)["file"]["menu"]["eggsercise_paths"] == [0, 0, 0, 0, 1], "Expected Pop up only")


def options(ctx, mode="Any selected", projectiles="On", feedback=True):
    display = "On" if feedback else "Off"
    for row, value in (("btt_requirement", mode), ("btt_wrong_flash", display),
                       ("btt_accuracy", display), ("btt_projectiles", projectiles)):
        scalar(ctx, (*HITBOXES, row), value)
    routes.tr_close(ctx)
    snap = settings(ctx)["file"]["menu"]
    opt = snap[PRECISION]["options"]
    require(all(bool(opt.get(k)) == feedback for k in OPTIONS.values()) and bool(opt.get("any")) == (mode == "Any hit")
            and bool(opt.get("random")) == (mode == "Random per target")
            and snap[PROJECTILES] == ([0, 1] if projectiles == "On" else [1, 0]), "Saved options differ")
    return snap[PRECISION]


def selection_receipt(ctx, keys):
    boot = smoke_common.editor.state(ctx, "ssbu.ui")["boot"]
    return {"boot": boot, "selections": keys}


def remember_selections(ctx, keys):
    path = routes.fixture_directory(ctx) / "eggs-owned-selections.json"
    atomic_json(path, selection_receipt(ctx, keys))


def require_owned_selections(ctx, keys):
    path = routes.fixture_directory(ctx) / "eggs-owned-selections.json"
    prior = json.loads(path.read_bytes()) if path.is_file() else None
    require(prior == selection_receipt(ctx, keys) and rules(ctx).get("selections", []) == keys,
            "The focused Eggs selections must match this boot's run-owned keys")


def clear(ctx):
    keys = rules(ctx).get("selections", [])
    if keys:
        require_owned_selections(ctx, keys)
        select(ctx, *HITBOXES, "btt_review_trace")
        ctx.press("y", 81)
        time.sleep(.32)
        require_owned_selections(ctx, keys)
        ctx.press("y", 81)
        smoke_trace.close_review(ctx)
        require(not rules(ctx).get("selections"), "Review failed to clear its saved list")
        remember_selections(ctx, [])


def choose_trace(ctx, weapon=False, count=1):
    clear(ctx)
    scalar(ctx, (*HITBOXES, "btt_projectiles"), "On")
    routes.tr_close(ctx)
    require(settings(ctx)["file"]["menu"][PROJECTILES] == [0, 1], "Enable Projectiles before recording")
    select(ctx, *HITBOXES, "btt_record_trace")
    io = routes.BridgePickerIO(ctx)
    closed = routes._wait_tr_menu(io, time.monotonic()+8, opened=False)
    routes._wait_training_owner(io, closed, time.monotonic()+8, "native")
    body = routes.fenced_positions(ctx, entries=(0,))["positions"][0]
    descend_platform(ctx, body)
    smoke_trace.grounded(ctx)
    ctx.play("record-start")
    if weapon:
        ctx.press("b", 90)
        time.sleep(1.1)
    else:
        ctx.press(routes.gameplay_button(ctx, "attack"), 133)
        time.sleep(.255)
    ctx.play("record-stop")
    probe = smoke_trace.first_active(ctx)
    frame = probe["requested_frame"]
    ctx.press("a", 65)
    if count == 2:
        ctx.press("down", 65)
        ctx.press("a", 65)
    smoke_trace.close_review(ctx)
    kept = rules(ctx)["selections"]
    actual = [(e["key"]["kind"], e["key"]["slot"], e["key"]["part"]) for e in kept]
    require(actual == [(-78 if weapon else 8, i, 0) for i in range(count)], f"Unexpected trace keys: {kept}")
    remember_selections(ctx, kept)
    return {"requested_frame": frame, "before_first_red": probe["before_first_red"]["still"],
            "chosen_frame_still": probe["first_active"]["still"], "selections": kept}


def remove_second(ctx, prior):
    require_owned_selections(ctx, prior)
    select(ctx, *HITBOXES, "btt_review_trace")
    for _ in range(2):
        ctx.press("r", 75)
        time.sleep(.60)
    require_owned_selections(ctx, prior)
    ctx.press("a", 65)
    smoke_trace.close_review(ctx)
    require(rules(ctx)["selections"] == prior[:1], "Review did not remove only the second part")
    remember_selections(ctx, prior[:1])
