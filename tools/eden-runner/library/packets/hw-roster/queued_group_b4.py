"""Ledger #78: serve a single Cycle edge issued while the Ice Climbers group builds."""
import hashlib
import json
from pathlib import Path
import re
import sys
import time

import film
import routes

sys.path.insert(0, str(Path(__file__).resolve().parent))
import roster
import roster_custody


ROW = "fighters-queued-group-swap"
P1 = "Pikachu"
CPU = "Link"
LEAD = "Mario"
TARGET = "Ice Climbers"
PAIR = "[4b, 4c]"
LOG = "practice-diagnostics.log"
PREVIOUS = "practice-diagnostics.previous.log"
SIGNED = re.compile(r"(\d+) #(\d+) (.+)")
BUILD = re.compile(r"\[GroupSwap\] background build owner=0 group=(\d+) kinds=(\[[^\]]+\]) special=Pair\b")
QUEUED = re.compile(r"\[CharacterRoster\] queued owner=0 entry=0x[0-9a-f]+ epoch=\d+ selection=Cycle$")
BUILT = re.compile(r"\[GroupSwap\] background built owner=0 group=(\d+) ok=(true|false) reason=.*? kinds=(\[[^\]]+\])")
ATTACH = re.compile(r"\[GroupSwap\] attach owner=0 group=(\d+) member=0 kinds=(\[[^\]]+\])")
SWAP = re.compile(r"\[GroupSwap\] swap owner=0 kind=0x4b\b")


def fresh_lines(before, current, previous=None):
    if not before or not before.endswith(b"\n"):
        raise RuntimeError("Native diagnostic baseline has no complete final line")
    if current.startswith(before):
        suffix = current[len(before):]
    elif previous is not None and previous.startswith(before):
        suffix = previous[len(before):] + current
    else:
        raise RuntimeError("Native diagnostic prefix was lost or rotated more than once")
    return suffix[:suffix.rfind(b"\n") + 1].decode("utf-8", errors="replace").splitlines()


def causal_swap(lines):
    """Qualify one fresh build of this pair and one exact P1 Cycle inside it."""
    signed = [(index, SIGNED.fullmatch(line)) for index, line in enumerate(lines)]
    events = [(index, int(match[1]), int(match[2]), match[3]) for index, match in signed if match]
    if any(a[1] > b[1] or a[2] >= b[2] for a, b in zip(events, events[1:])):
        raise RuntimeError("Native group diagnostics regressed in clock or sequence")

    def find(pattern, accept=lambda match: True):
        return [(index, match) for index, _, _, body in events
                if (match := pattern.match(body)) and accept(match)]

    def only(matches, label):
        if len(matches) != 1:
            raise RuntimeError(f"Expected one fresh {label}, saw {len(matches)}")
        return matches[0]

    start, build = only(find(BUILD, lambda match: match[2] == PAIR), "Ice Climbers background build")
    group = build[1]
    queued, _ = only(find(QUEUED), "P1 Cycle request")
    built, terminal = only(find(BUILT, lambda match: match[1] == group and match[3] == PAIR),
                           "matching background build terminal")
    attached, _ = only(find(ATTACH, lambda match: match[1] == group and match[2] == PAIR),
                       "built group attach")
    swapped, _ = only(find(SWAP), "Ice Climbers swap terminal")
    if terminal[2] != "true" or not start < queued < built < attached < swapped:
        raise RuntimeError("One P1 Cycle must be queued during the successful pair build before attach and swap")
    return {"owner": 0, "group": int(group), "kinds": [0x4b, 0x4c],
            "lines": [lines[index] for index in (start, queued, built, attached, swapped)]}


def diagnostic_reader(ctx):
    if routes.on_switch(ctx):
        observer = routes._control_observer(ctx)

        def read(name):
            digest = observer.file_digest(name)
            data = (observer.run / "bridge/files" / name).read_bytes()
            if hashlib.sha256(data).hexdigest() != digest:
                raise RuntimeError("Native diagnostic mirror changed after its fresh hash receipt")
            return data
        return read
    source = routes.instance_path(ctx, "diag_log")

    def read(name):
        path = source if name == LOG else source.with_name(PREVIOUS)
        return path.read_bytes()
    return read


def qualify(ctx, boot):
    ui = roster.state(ctx, "ssbu.ui", boot=boot, screen="training", **{
        "input.owner": "native", "input.ready": "yes", "pause.open": "no", "dialog": "none",
    })
    practice = roster.state(ctx, "tr.practice", game="none", phase="idle")
    native = routes.native_state(ctx, fresh=("scene", "fighters"))
    if native.get("scene", {}).get("class") != "training" or native.get("stage") != 0:
        raise RuntimeError("Queued group row requires native offline Battlefield Training")
    if set(native.get("fighters", {})) != {0, 1}:
        raise RuntimeError("Queued group row requires exactly the Player and CPU 1")
    return {"ui": ui, "practice": practice, "native": native}


def wait_loading(ctx, previous):
    until = time.monotonic() + 18
    while time.monotonic() < until:
        ctx.check_stop()
        notice = roster.menu(ctx, open=0)
        if notice.get("notice.header") == "Fighters" and (match := re.match(
                r"Loading (\d+)/(\d+)\b", notice.get("notice.body", ""))):
            if int(match[1]) < int(match[2]) and notice["notice.body"] != previous:
                return notice
        time.sleep(.1)
    raise RuntimeError("No fresh native Fighters Loading interval after adding the Ice Climbers")


def require_fixture(menu):
    if (menu["cycle_preload_group_swap"] != [1, 0] or
            menu["cycle_preload_ic_pair_groups"] != [1, 0] or
            menu["cycle_preload_ic_pair_bank"] != [1, 0] or
            menu.get("solo_popo_player_cycle", [0, 1]) != [0, 1] or
            menu["cycle_preload_bank_members"][0] or
            menu["cycle_preload_slots"][0] or
            menu["cycle_preload_sources"] == [0, 1, 0]):
        raise RuntimeError("Needs active fighter preload and Ice Climbers pair groups, with paired Climbers")


def restore(ctx, boot, baseline, original, primary, proof):
    ctx.call("input.reset", {})
    ctx.check_stop()
    roster.state(ctx, "ssbu.ui", boot=boot, screen="training")
    routes.tr_close(ctx)
    qualify(ctx, boot)
    live = routes.fenced_positions(ctx)
    current = json.loads(roster.settings(ctx))["menu"]
    if roster.kinds(live)[0] != primary[0] or current["player_character"] != original["player_character"]:
        roster.pick(ctx, 0, P1)
        current = json.loads(roster.settings(ctx))["menu"]
    if current["player_roster"] != original["player_roster"] or current["cpu_roster"] != original["cpu_roster"]:
        roster.restore_lists(ctx, baseline)
    roster.swapping(ctx, original["trio_practice"] == [1, 0])
    roster.evidence_end(ctx, baseline, proof)
    proof["restored_native"] = qualify(ctx, boot)


def queued_swap(ctx):
    baseline, proof = roster.evidence_start(ctx)
    boot = proof["ui"]["boot"]
    original = json.loads(baseline)["menu"]
    proof["player_selector_before"] = roster_custody.require_ordinary_pikachu(original)
    proof["roster_custody"] = roster_custody.admit(ctx, baseline, boot)
    primary = [routes.fighter_entry(name)["kind"] for name in (P1, CPU)]
    leading = [routes.fighter_entry(LEAD)["kind"], primary[1]]
    intended = [routes.fighter_entry(TARGET)["kind"], primary[1]]
    require_fixture(original)
    proof["qualified"] = qualify(ctx, boot)
    if any(body["situation"] != "0" for body in proof["entry"]["positions"].values()):
        raise RuntimeError("The initial Player and CPU must be grounded")
    proof["scope"] = {"covered": "One P1 Cycle into a newly added Ice Climbers group",
                      "excluded": "Mii, Pokémon Trainer, Pyra/Mythra, start on Mii, and pre-existing groups"}
    proof["original_ranks"] = {key: original[key] for key in roster.ROLE_ROSTERS}
    try:
        roster.set_list(ctx, 0, [LEAD])
        roster.swapping(ctx, True)
        proof["leading"] = roster.pick(ctx, 0, LEAD)
        if roster.kinds(proof["leading"]) != leading:
            raise RuntimeError("The ordinary lead fighter and unchanged CPU did not settle")
        if not film.physical_instance(ctx):
            film.fullscreen(ctx)
        with film.take(ctx, ROW, cap=260, stop_after_body=True, sample_game=True) as cue:
            roster.roster_grid(ctx, 0)
            proof["target_tile"] = roster.cell(ctx, routes.fighter_entry(TARGET)["tile"])
            read_diag = diagnostic_reader(ctx)
            before = read_diag(LOG)
            note = roster.menu(ctx, open=1).get("notice.body", "")
            cue("Add Ice Climbers next after Mario and close Character Cycles")
            roster.touch(ctx, "a")
            roster.close_grid(ctx)
            configured = json.loads(roster.settings(ctx))["menu"]
            if (roster.names(configured["player_roster"]) != [LEAD, TARGET] or
                    configured["cpu_roster"] != original["cpu_roster"]):
                raise RuntimeError("Ice Climbers did not become the next ranked Player fighter")
            proof["edited_ranks"] = {key: configured[key] for key in roster.ROLE_ROSTERS}
            proof["loading"] = wait_loading(ctx, note)
            roster.state(ctx, "ssbu.ui", boot=boot, screen="training", **{
                "input.owner": "native", "pause.open": "no",
            })
            cue("Fighters says Loading; one ZL+Right Cycle press while Mario is on screen")
            ctx.play("cycle-player-88")
            proof["arrival"] = roster.settled(ctx, intended)
            proof["confirmed"] = roster.settled(ctx, intended)
            if not (proof["leading"]["frame"] < proof["arrival"]["frame"] < proof["confirmed"]["frame"]):
                raise RuntimeError("Native fighter observations did not advance across the Cycle")
            proof["result_native"] = qualify(ctx, boot)
            proof["paired_climbers"] = roster.partner_pair(ctx, 0, True)
            current = read_diag(LOG)
            previous = None if current.startswith(before) else read_diag(PREVIOUS)
            proof["diagnostic_sha256"] = {
                key: hashlib.sha256(data).hexdigest()
                for key, data in (("before", before), ("current", current), ("previous", previous)) if data is not None
            }
            proof["diagnostics"] = fresh_lines(before, current, previous)
            proof["causal_swap"] = causal_swap(proof["diagnostics"])
            cue("Ice Climbers arrive from that press; CPU Link stays")
    except BaseException as failure:
        proof["failure"] = str(failure)
        raise
    finally:
        try:
            restore(ctx, boot, baseline, original, primary, proof)
        except BaseException as failure:
            proof["restore_failure"] = str(failure)
            raise
        finally:
            routes._save(ctx, ROW, proof)
    return proof
