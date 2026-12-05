"""Set the parity fixture through observable native menu rows only."""
import time

import routes
import menu_steps

BTT_PAGE = "fighters_stages"
DISPLAY_OPTIONS = {
    "input_display_strip": ("Off", "Frame strip"),
    "frame_advantage": ("On", "Off"),
    "spacing_grader": ("On", "Off"),
    "hud": ("On", "Off"),
}
BTT_OPTIONS = {
    "practice_cpu": ("btt_run_settings", ("Hide", "Show")),
    "btt_start_save": ("btt_run_settings", ("Off", "On")),
    "btt_hit_streak": ("btt_run_settings", ("Off", "On")),
    "btt_projectiles": ("btt_hitboxes", ("Off", "On")),
}
LOBBY_OPTIONS = {"lobby_practice", "lobby_items"}
CHORDS = {"game_speed", "input_record", "recording_popup"}


def describe(key, picks):
    if list(picks) not in ([1, 0], [0, 1]):
        raise ValueError(f"{key} requires a two-choice option")
    index = list(picks).index(1)
    if key in DISPLAY_OPTIONS:
        return "display_controls", [key], DISPLAY_OPTIONS[key], index
    if key in BTT_OPTIONS:
        group, choices = BTT_OPTIONS[key]
        return BTT_PAGE, ["game.2", group, key], choices, index
    if key in LOBBY_OPTIONS:
        return BTT_PAGE, [key], ("On", "Off"), index
    raise ValueError(f"No native pad route for {key}")


def change(ctx, key, desired):
    page, path, choices, index = describe(key, desired)
    routes.tr_goto(ctx, page=page, path=path)
    before = menu_steps.go_menu(ctx)
    after = before
    physical = None

    def native_value(snapshot):
        value = snapshot.values.get("list.value", "").strip("<>[] \t").casefold()
        if snapshot.values.get("row_id") != key or value not in {choice.casefold() for choice in choices}:
            raise RuntimeError(f"Expected the exact native row {key}: {snapshot.values}")
        return value

    if native_value(before) != choices[index].casefold():
        # The menu's left/right handler activates both two-choice
        # dropdowns and toggles. Require the fresh handled menu ACK.
        physical = "main-menu-right"
        after = menu_steps.press(ctx, physical, before)
    if native_value(after) != choices[index].casefold():
        raise RuntimeError(f"Native {key} failed to reach {choices[index]}: {after.values}")
    routes.tr_close(ctx)
    return {"before": before.values, "input": physical, "after": after.values}


def apply(ctx, values):
    before = routes._current_settings(ctx, 8)["menu"]
    for key, desired in values.items():
        if key in CHORDS and before.get(key) != desired:
            raise RuntimeError(f"Provision the private {key} chord before admission: {before.get(key)}")
    data = {key: change(ctx, key, desired) for key, desired in values.items() if key not in CHORDS}
    until = time.monotonic() + 5
    while time.monotonic() < until:
        stored = routes._current_settings(ctx, 4)["menu"]
        missing = {key: stored.get(key) for key, expected in values.items() if stored.get(key) != expected}
        if not missing:
            return {"native_menu": data, "verified": {key: stored[key] for key in values}}
    raise RuntimeError(f"Native menu settings did not read back: {missing}")


def lobby_battlefield(ctx):
    """Set the next solo room to normal Battlefield via the native StageGrid."""
    settings = routes._current_settings(ctx, 8)
    before = settings["menu"].get("lobby_stages")
    prefs = settings.get("stage_preferences") or {}
    if not isinstance(before, list) or len(before) < 3 or prefs.get("mode", "rotation") != "rotation":
        raise RuntimeError("The solo-room fixture requires the native Rotation stage grid")
    forms = prefs.get("rotation_forms", [])
    if len(forms) > 1 and forms[1] != "normal":
        raise RuntimeError("The solo-room fixture requires normal Battlefield, as shown on its tile")
    wanted = [0, 0, 1] + [0] * (len(before) - 3)
    if wanted == before:
        return {"before": before, "after": before, "input": []}

    routes.tr_goto(ctx, page=BTT_PAGE, path=["lobby_stages"])
    state = menu_steps.go_menu(ctx)
    if state.values.get("row_id") != "lobby_stages":
        raise RuntimeError(f"Native Lobby Stages row is not focused: {state.values}")
    inputs = []
    # StageGrid page 0 begins All, Waiting Room, Training, Battlefield.
    # A on All then A on one stage leaves that stage as the sole rank 1.
    for macro, cell in (("tap-a1", 0), ("tap-a1", 0),
                        ("main-menu-right", 1), ("main-menu-right", 2), ("main-menu-right", 3),
                        ("tap-a1", 3)):
        state = menu_steps.press(ctx, macro, state)
        if state.values.get("editor.sel") != str(cell):
            raise RuntimeError(f"Native Lobby Stages grid did not settle on cell {cell}: {state.values}")
        inputs.append({"macro": macro, "ack": state.values.get("ack"), "cell": cell})
    routes.tr_close(ctx)
    until = time.monotonic() + 5
    while time.monotonic() < until:
        after = routes._current_settings(ctx, 4)["menu"].get("lobby_stages")
        if after == wanted:
            return {"before": before, "after": after, "input": inputs}
    raise RuntimeError(f"Native StageGrid did not save normal Battlefield as the sole stage: {after}")
