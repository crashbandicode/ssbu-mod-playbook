"""State-qualified native Training Rooms menu navigation."""
import time
import routes

GAME = "game.2"
PAGE = "fighters_stages"
FRESH = ("btt_record_trace", "btt_projectiles")
RECORDED = ("btt_record_trace", "btt_review_trace", "btt_requirement", "btt_projectiles",
            "btt_wrong_flash", "btt_accuracy")


def action(ctx, *keys):
    return routes.tr_goto(ctx, page=PAGE, path=[GAME, *keys], cap=25)


def go_menu(ctx):
    return routes._tr_current(routes.BridgePickerIO(ctx), time.monotonic() + 10)


def press(ctx, macro, menu):
    return routes._tr_input(routes.BridgePickerIO(ctx), menu, macro, time.monotonic() + 8)


def walk_menu(ctx, menu, expected):
    if menu.values.get("list.count") != str(len(expected)):
        raise RuntimeError(f"Expected {len(expected)} visible rows: {menu.values}")
    collected = []
    for expected_action in expected:
        if menu.values["action"] != expected_action:
            raise RuntimeError(f"Expected {expected_action} but saw {menu.values}")
        collected.append(menu.values)
        if expected_action != expected[-1]:
            menu = press(ctx, "main-menu-down", menu)
    return collected, menu
