"""Exercise the original-CSS Ice Climbers option with the native character token."""
import json
import re
import sys
from pathlib import Path

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import course_io
import roster


def enter(ctx, fighter):
    routes.quit_training(ctx)
    roster.state(ctx, "ssbu.ui", screen="css.training")
    routes.reach_training(ctx, p1=fighter, cpu="Link", stage="Battlefield", cap=245)
    roster.state(ctx, "ssbu.ui", screen="training")
    return roster.settled(ctx, [routes.fighter_entry(fighter)["kind"], 2])


def preference(ctx, enabled):
    key = "solo_popo_original"
    value = roster.root_row(ctx, key)
    label = "[ON]" if enabled else "[OFF]"
    if value.get("list.value") != label:
        roster.menu_tap(ctx, value, "a", row_id=key, **{"list.value": label})
    routes.tr_close(ctx)


def run(ctx, owned):
    baseline, result = roster.evidence_start(ctx)
    initial = json.loads(baseline)["menu"]
    tile = routes.fighter_entry("Ice Climbers")["tile"]
    build = ctx.runner.plan["target"]["plugin"]["commit"][:8]
    entered = False

    def restore():
        preference(ctx, initial.get("solo_popo_original") == [1, 0])
        if entered:
            result["restored_css"] = enter(ctx, "Pikachu")
        roster.restore_lists(ctx, baseline)
        if not owned:
            roster.swapping(ctx, initial["trio_practice"][0] == 1)
        roster.evidence_end(ctx, baseline, result)

    with film.take(ctx, "original-climbers", cap=film.NATIVE_MP4_MAX_SECONDS, stop_after_body=True,
                   sample_game=True) as cue, roster.restoring(ctx, restore):
        preference(ctx, False)
        if owned:
            for seat in (0, 1):
                roster.set_list(ctx, seat, ["All"])
        else:
            roster.set_list(ctx, 0, ["Mr. Game & Watch", "Palutena", "Pikachu", "Kirby"])
            roster.set_list(ctx, 1, ["Pikachu", "Kirby", "Bowser"])
            roster.swapping(ctx, True)
        entered = True
        result["original"] = enter(ctx, "Ice Climbers")
        result["original_partner"] = roster.partner(ctx, 0, True)
        roster.pick_grid(ctx, 0, tile)
        roster.advance_preview(ctx, tile)
        roster.apply(ctx, tile)
        result["applied_partner"] = roster.partner(ctx, 0, True)
        cue("c04 Nana-led pair after direct pick")
        result["applied"] = str(ctx.shot("c04-applied"))
        result["changes"] = []
        for solo in (True, False):
            before = course_io.events(ctx) if owned else []
            preference(ctx, solo)
            roster.settled(ctx, [routes.fighter_entry("Ice Climbers")["kind"], 2])
            expected = "solo" if solo else "pair"
            partner = roster.partner(ctx, 0, not solo, settle=not owned)
            observation = {"target": expected, "partner": partner}
            if owned:
                pattern = re.compile(rf"\d+ hw=1 path=ic\.refresh build={build} role=p1 costume=04 target={expected}")
                observation["event"] = course_io.new_event(ctx, before, pattern)
            cue("c04 " + expected)
            observation["still"] = str(ctx.shot("c04-" + expected))
            result["changes"].append(observation)
    return routes._save(ctx, "original-climbers", result)
