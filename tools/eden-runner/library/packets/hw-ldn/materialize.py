"""Bind one Local Wireless packet to exact admitted sources."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re


STANDALONE_MODES = ("peer-host", "rooms-list", "native-join", "already-joined")
MODES = (*STANDALONE_MODES, "paired-session", "paired-join", "boot")
TILE_COMMIT = "fdea33844c83c55aec6ac2f63494257eb1df5db8"
TILE_SHA256 = "20b78d524aaca3d66ecf8411271dec6a911fa68e9dc86ad803f07e8cff11677d"
SHA = re.compile("[0-9a-f]{64}")


def release_pin(proof, role):
    if (not isinstance(proof, dict) or set(proof) != {"commit", "nro_sha256"}
            or not isinstance(proof["commit"], str) or not re.fullmatch("[0-9a-f]{40}", proof["commit"])
            or not isinstance(proof["nro_sha256"], str) or not SHA.fullmatch(proof["nro_sha256"])):
        raise ValueError(f"Explicit {role} pin requires a source commit and release NRO SHA-256")
    return proof


def require_full_card(lineup):
    assets = lineup.get("assets")
    stamp = lineup.get("stamp")
    groups = {
        "ultimate/mods/": ("mods_files", 585),
        "ultimate/arcropolis/config/": ("arcropolis_config_files", 6),
        "ultimate/arcropolis/resources/": ("arcropolis_resource_files", 8),
    }
    if (not isinstance(assets, dict) or len(assets) != 599 or not isinstance(stamp, dict)
            or stamp.get("files") != 20 or not re.fullmatch(r"[0-9]{8}-[0-9]{4}Z", str(stamp.get("stamp", "")))
            or not all(isinstance(stamp.get(key), str) and SHA.fullmatch(stamp[key])
                       for key in ("sums_sha256", "asset_sums_sha256"))
            or not all(stamp.get(key) == count
                       and sum(path.startswith(prefix) for path in assets) == count
                       for prefix, (key, count) in groups.items())
            or not all(PurePosixPath(path).as_posix() == path and ".." not in PurePosixPath(path).parts
                       and isinstance(sha, str) and SHA.fullmatch(sha) for path, sha in assets.items())):
        raise ValueError("Expected the full stamped card with 599 verified asset pins")


def pair_inputs(pair):
    settings = json.loads(pair.read_bytes())
    if (not isinstance(settings, dict) or set(settings) != {"host", "guest"}
            or any(not isinstance(seat, dict) or set(seat) != {"instance", "fighter", "screens"}
                   for seat in settings.values())
            or settings["host"]["instance"] != "peer" or settings["guest"]["instance"] != "sw"
            or any(type(seat["fighter"]) is not int or seat["fighter"] < 0 for seat in settings.values())
            or settings["host"]["fighter"] == settings["guest"]["fighter"]):
        raise ValueError("Private profile needs distinct native fighters from peer host and sw guest")
    sources = {}
    for role, seat in settings.items():
        path = (pair.resolve().parent / seat["screens"]).resolve(strict=True)
        profile = json.loads(path.read_bytes())
        for alternatives in profile["states"].values():
            for reference in alternatives:
                pixels = (path.parent / reference["reference"]).resolve(strict=True).read_bytes()
                digest = hashlib.sha256(pixels).hexdigest()
                if digest != reference["sha256"]:
                    raise ValueError(f"{role}: private reference differs from its pinned SHA-256")
                reference["reference"] = digest + ".png"
                sources["private/" + reference["reference"]] = pixels
        seat["screens"] = "private/" + role + ".json"
        sources[seat["screens"]] = (json.dumps(profile, indent=2) + "\n").encode()
    sources["pair.json"] = (json.dumps(settings, indent=2) + "\n").encode()
    return sources


def add_guest_course(plan, join, match):
    step = "joined_course.py:run"
    row = {
        "id": "ldn-joined-course", "on": "sw", "role": "test",
        "start": join["end"], "end": match["start"], "on_failure": "continue",
        "budget_min": 6, "outcome": "visual",
        "reads": [
            "ssbu.ui:screen", "ssbu.ui:observation.active", "ssbu.ui:input.owner",
            "ssbu.ui:input.ready", "ssbu.ui:dialog", "ssbu.ui:ldn.role", "ssbu.ui:ldn.net.key",
            "ssbu.ui:ldn.net.nodes", "ssbu.ui:ldn.net.bssid", "ssbu.ui:ldn.net.session",
            "ssbu.ui:ldn.request_pending", "ssbu.ui:room.go",
            "tr.menu:open", "tr.menu:editor", "tr.menu:scene",
            "tr.menu:keyboard", "tr.practice:game",
            "tr.practice:phase", "tr.practice:wizard.step", "tr.practice:target.count",
            "tr.practice:wizard.x", "tr.practice:wizard.y",
        ],
        "footprint": [{"path": path, "restore": "baseline"}
                      for path in ("settings.json", "recording-index.json")],
        "steps": [{"run": step, "check": True, "effect": True}],
        "clauses": [
            {"id": "native-guest-save-remove-restore", "effect": "run:" + step},
            {"id": "joined-course-picture", "visual": True},
        ],
    }
    plan["rows"].insert(plan["rows"].index(match), row)
    plan.setdefault("gates", {})["both-native-ready"] = {
        "kind": "hook", "module": "paired.py", "function": "ready_picture", "cap": 8,
    }
    match["start_gate"] = "both-native-ready"
    match["recover"] = [{"run": "paired.py:recover_joined", "check": True}]
    match["reads"].extend(("tr.menu:open", "tr.practice:game", "tr.practice:phase"))


def add_guest_eggs(plan, match):
    row = {
        "id": "ldn-guest-eggs", "on": "sw", "role": "test",
        "start": match["start"], "end": "joined-guest-eggs-observed", "on_failure": "stop",
        "budget_min": 12, "outcome": "visual", "reads": [],
        "footprint": [{"path": "settings.json", "restore": "baseline"}],
        "steps": [{"run": "room_eggs.py:guest", "check": True, "effect": True}],
        "clauses": [{"id": "guest-fresh-room-trace-and-contact", "effect": "run:room_eggs.py:guest"},
                    {"id": "guest-room-native-selector-and-counters", "visual": True}],
    }
    index = plan["rows"].index(match)
    if plan["rows"][index-1]["id"] == "ldn-joined-course":
        plan.setdefault("gates", {})["guest-eggs-native-ready"] = {
            "kind": "hook", "module": "paired.py", "function": "guest_ready_picture", "cap": 8,
        }
        row["start_gate"] = "guest-eggs-native-ready"
        row["recover"] = [{"run": "paired.py:recover_guest_eggs", "check": True}]
    plan["rows"].insert(index, row)
    match["start"] = row["end"]
    return row


def materialize(out, mode, tree, bridge_tree, pins, pair=None, unpublished_create=None,
                hardware=False, bridge_pin=None, tile_tree=None, seat=None, interface=None, training_pin=None,
                commit=None, nro_sha256=None, guest_course=False, guest_panel=False, guest_speed=False, guest_ready=False,
                guest_eggs=False, manual_guest_pick=False):
    if mode not in MODES:
        raise ValueError(f"Unknown Local Wireless packet mode: {mode}")
    if not tree.is_dir() or not bridge_tree.is_dir():
        raise ValueError("Expected both pinned source trees")
    src = Path(__file__).resolve().parent
    paired_session = mode == "paired-session"
    join_only = mode == "paired-join"
    paired = paired_session or join_only
    if type(manual_guest_pick) is not bool or (manual_guest_pick and not (paired or mode == "native-join")):
        raise ValueError("--manual-guest-pick applies only to native-join, paired-join, or paired-session")
    if join_only and not manual_guest_pick:
        raise ValueError("paired-join requires you to opt in with --manual-guest-pick")
    if join_only and hardware:
        raise ValueError("paired-join is only for native Eden")
    if guest_panel and guest_speed:
        raise ValueError("Run the panel and speed comparisons separately, each with its three picture checks")
    if guest_ready and not guest_course:
        raise ValueError("--guest-ready needs the guest course")
    if guest_speed and not paired_session:
        raise ValueError("--guest-speed requires paired-session")
    if guest_panel and not paired_session:
        raise ValueError("--guest-panel requires paired-session")
    if guest_eggs and not paired_session:
        raise ValueError("--guest-eggs requires paired-session")
    if guest_course and not paired_session:
        raise ValueError("--guest-course requires paired-session")
    boot = mode == "boot"
    guest_boot = paired and interface is not None
    if guest_boot:
        if seat not in (None, "sw"):
            raise ValueError("The owned paired Eden guest must use canonical seat sw")
        seat = "sw"
    if boot or guest_boot:
        if hardware:
            raise ValueError("This privately owned boot packet is only for native Eden")
        if (not isinstance(seat, str) or not re.fullmatch("[a-z0-9][a-z0-9_-]{0,31}", seat)
                or not isinstance(interface, str) or interface == "lo"
                or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,14}", interface)):
            raise ValueError("Native Eden boot needs one explicit seat and admitted network interface")
    elif seat is not None or interface is not None:
        raise ValueError("Seat and interface apply only to the owned boot packet")
    join = paired or mode in ("native-join", "boot")
    need_pair = mode in ("already-joined", "paired-session")
    if bool(pair) != need_pair:
        raise ValueError("Provide a private pair profile for already-joined or paired-session")
    initial = "peer-host" if paired else mode
    plan = json.loads((src / (initial + ".rows.json")).read_bytes())
    if paired:
        plan["about"] = ("Owned peer, native discovery and one assisted Join in the same Eden visit"
                         if join_only else
                         "Owned peer, native discovery, one Join and paired match in the same visit")
        parts = STANDALONE_MODES[1:-1] if join_only else STANDALONE_MODES[1:]
        for part in parts:
            incoming = json.loads((src / (part + ".rows.json")).read_bytes())
            if incoming["target"] != plan["target"] or incoming["segments"]:
                raise ValueError(f"{part}: unexpected root target or private segments")
            plan["rows"].extend(incoming["rows"])
        for previous, current in zip(plan["rows"], plan["rows"][1:]):
            current["start"] = previous["end"]
    lineup = json.loads(pins.read_bytes())
    target = plan["target"]
    if (commit is None) != (nro_sha256 is None):
        raise ValueError("Pass --commit and --nro-sha256 together")
    if training_pin is not None and commit is not None:
        raise ValueError("Use one explicit TrainingRooms release pin")
    training = None
    if training_pin is not None:
        training = release_pin(json.loads(training_pin.read_bytes()), "TrainingRooms")
    elif commit is not None:
        training = release_pin({"commit": commit, "nro_sha256": nro_sha256}, "TrainingRooms")
    if training is not None:
        target["plugin"].update(training)
    if bridge_pin is not None:
        proof = release_pin(json.loads(bridge_pin.read_bytes()), "bridge")
        if join and (
                proof["commit"] == target["bridge"]["commit"] or proof["nro_sha256"] == target["bridge_sha256"]):
            raise ValueError("Narrow native Join requires an explicit non-legacy bridge pin")
        target["bridge"]["commit"] = proof["commit"]
        target["bridge_sha256"] = proof["nro_sha256"]
    elif join:
        raise ValueError("Narrow native Join requires an explicit bridge pin")
    plugins = lineup["plugins"]
    if (len(plugins) != 21 or plugins.get("libtraining_rooms.nro") != target["plugin"]["nro_sha256"]
            or plugins.get("libssbu_hw_bridge.nro") != target["bridge_sha256"]
            or not all(isinstance(sha, str) and SHA.fullmatch(sha) for sha in plugins.values())):
        raise ValueError("Full 21-entry card lineup does not match the exact TrainingRooms and bridge pins")
    target["plugin"]["tree"] = str(tree.resolve())
    target["bridge"]["tree"] = str(bridge_tree.resolve())
    if boot or guest_boot or join_only or training is not None:
        require_full_card(lineup)
    if boot or guest_boot:
        if plugins.get("libssbu_tile_cursor.nro") != TILE_SHA256:
            raise ValueError("Native Eden boot needs the pinned Tile Cursor")
        owned_boot = json.loads((src / "boot.rows.json").read_bytes()) if guest_boot else plan
        for row in owned_boot["rows"]:
            row["on"] = seat
        owned_boot["rows"][0]["steps"][0]["args"] = {"interface": interface}
    if unpublished_create is not None:
        if initial != "peer-host" or unpublished_create not in ("allow", "refuse"):
            raise ValueError("Unpublished Create policy applies only to peer hosting")
        plan["rows"][0]["steps"][0]["args"] = {"unpublished_create": unpublished_create}
    sources = pair_inputs(pair) if pair else {}
    if paired:
        if (tile_tree is None or not tile_tree.is_dir()
                or plugins.get("libssbu_tile_cursor.nro") != TILE_SHA256):
            raise ValueError("Paired registration requires the exact Tile Cursor source tree and pinned release")
        target["repos"] = {"tile": {"tree": str(tile_tree.resolve()), "commit": TILE_COMMIT}}
        target["providers"] = {"tile.cursor": {"repo": "tile", "files": ["src/provider.rs"]}}
        host, _, join_row, *remaining = plan["rows"]
        args = {"cap": 60}
        if manual_guest_pick:
            args["manual_guest_pick"] = True
            join_row["reads"].append("ssbu.ui:focus.source")
            host["reads"].extend(f"tile.cursor:{key}" for key in ("screen", "p1.token", "p1.placed.at"))
        else:
            pair_settings = json.loads(sources["pair.json"])
            host["steps"][0].setdefault("args", {})["fighter"] = pair_settings["host"]["fighter"]
            args["guest_fighter"] = pair_settings["guest"]["fighter"]
            for row in (host, join_row):
                row["reads"].extend(f"tile.cursor:{key}" for key in (
                    "screen", "local.token", "placed.kind", "placed.name", "placed.form", "carried",
                ))
        join_row["steps"][0]["args"] = args
        join_row["reads"].append("ssbu.ui:screen.context")
        if guest_boot:
            for key in ("start", "gates", "setup"):
                plan[key] = owned_boot[key]
            host["start"] = owned_boot["rows"][-1]["end"]
            plan["rows"] = owned_boot["rows"] + plan["rows"]
    elif mode == "native-join":
        join_row = plan["rows"][0]
        if manual_guest_pick:
            join_row["steps"][0].setdefault("args", {}).update(cap=60, manual_guest_pick=True)
            join_row["reads"].extend(("ssbu.ui:screen.context", "ssbu.ui:focus.source"))
    if paired_session:
        match = remaining[0]
        pair_settings = json.loads(sources["pair.json"])
        if guest_course:
            add_guest_course(plan, join_row, match)
            if guest_ready:
                course = next(r for r in plan["rows"] if r["id"] == "ldn-joined-course")
                course["steps"][0]["args"] = {"check_ready":True}
                course["reads"].extend(("tr.practice:score","tr.practice:attempt.frames"))
                course["clauses"].append({"id":"fresh-a-after-ready", "effect":"run:joined_course.py:run"})
        if guest_eggs:
            if pair_settings["guest"]["fighter"] != 8:
                raise ValueError("--guest-eggs requires the admitted guest's native Pikachu slot")
            eggs_row = add_guest_eggs(plan, match)
        if guest_speed:
            match["steps"][0].setdefault("args", {})["guest_speed"] = True
            match["reads"] = list(dict.fromkeys([*match["reads"],"tr.menu:open","tr.menu:keyboard",
                                                 "tr.menu:scene","tr.menu:notice.header","tr.menu:notice.body",
                                                 "tr.practice:game","tr.practice:phase"]))
            match["budget_min"] += 3
            match["clauses"].extend([{"id":"ordered-waiting-rates", "effect":"run:paired.py:already_joined"},
                                     {"id":"stock-timer-and-return-speed", "visual":True}])
        if guest_panel:
            match["steps"][0].setdefault("args", {})["guest_panel"] = True
            match["reads"] = list(dict.fromkeys([*match["reads"], "tr.menu:open", "tr.menu:keyboard",
                                                 "tr.practice:game", "tr.practice:phase"]))
            match.setdefault("clauses", []).extend([
                {"id":"native-partners-persist", "effect":"run:paired.py:already_joined"},
                {"id":"joined-strip-plus-cover-and-return", "visual":True}])
        if guest_speed or guest_panel:
            match["footprint"] = [{"path": "settings.json", "restore": "baseline"}]
    if bridge_pin is not None:
        sources["bridge-release-pin.json"] = (json.dumps(proof, indent=2) + "\n").encode()
    if training is not None:
        sources["training-release-pin.json"] = (json.dumps(training, indent=2) + "\n").encode()
    if hardware:
        plan["session_recording"] = {
            "on": "sw", "marks": ["row-start", "shot", "row-end"], "per_row_files": True,
        }
    out.mkdir(parents=True, exist_ok=False)
    hooks = ("boot.py",) if boot else ("paired.py",)
    if guest_boot:
        hooks += ("boot.py",)
    for name in (*hooks, "bindings.json", "catalog.json"):
        (out / name).write_bytes((src / name).read_bytes())
    if pair:
        (out / "private").mkdir()
    if guest_speed:
        (out / "joined_speed.py").write_bytes((src / "joined_speed.py").read_bytes())
    if guest_speed or guest_panel:
        (out / "joined_panel.py").write_bytes((src / "joined_panel.py").read_bytes())
        for name in ("room_panel.py", "room-panel-glyphs.json"):
            (out / name).write_bytes((src.with_name("hw-btt") / name).read_bytes())
    if guest_course:
        (out / "joined_course.py").write_bytes((src / "joined_course.py").read_bytes())
        for name in ("course_io.py", "layout_load.py"):
            (out / name).write_bytes((src.with_name("tr-smoke") / name).read_bytes())
    if guest_eggs:
        spec = importlib.util.spec_from_file_location("room_eggs_manifest",
            src.with_name("hw-eggs") / "room_eggs_manifest.py")
        eggs_manifest = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(eggs_manifest)
        eggs_manifest.stage(out, plan)
        eggs_row["reads"] = eggs_manifest.READS
    for name, data in sources.items():
        (out / name).write_bytes(data)
    # Forward each row's seat because the runner defaults unbound steps to the first instance.
    guest_films = {"ldn-rooms-list": "native_film", "ldn-native-join": "native_film",
                   "ldn-already-joined": "guest_native_film"}
    for row in plan["rows"]:
        if not hardware and row["id"] in guest_films:
            row["steps"][0].setdefault("args", {})[guest_films[row["id"]]] = True
        for step in row["steps"]:
            step.setdefault("on", row["on"])
    (out / "card-pins.json").write_text(json.dumps(lineup, indent=2) + "\n")
    (out / "rows.json").write_text(json.dumps(plan, indent=2) + "\n")
    return plan


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("out", type=Path)
    cli.add_argument("--mode", required=True, choices=MODES)
    cli.add_argument("--tree", type=Path, required=True)
    cli.add_argument("--bridge-tree", type=Path, required=True)
    cli.add_argument("--pins", type=Path, required=True)
    cli.add_argument("--pair", type=Path)
    cli.add_argument("--hardware", action="store_true")
    cli.add_argument("--manual-guest-pick", action="store_true",
                     help="one pilot-driven guest fighter registration after automated host Accept")
    cli.add_argument("--guest-ready", action="store_true", help="prove the fresh A handback after reloading the one-target guest course")
    cli.add_argument("--guest-speed", action="store_true", help="compare the joined guest speed control across the stock match")
    cli.add_argument("--guest-panel", action="store_true", help="verify and restore joined guest partner controls across the match")
    cli.add_argument("--guest-eggs", action="store_true", help="prove the retained Pikachu rule and guest room trace before Match")
    cli.add_argument("--guest-course", action="store_true", help="include the optional joined guest BTT Save and Load row")
    cli.add_argument("--bridge-pin", type=Path)
    cli.add_argument("--training-pin", type=Path, help="an explicit published TrainingRooms release receipt")
    cli.add_argument("--commit", help="nominal TrainingRooms release commit")
    cli.add_argument("--nro-sha256", help="nominal TrainingRooms release NRO SHA-256")
    cli.add_argument("--seat", help="the single canonical instance key for boot")
    cli.add_argument("--interface", help="admitted real network interface for boot, or to prepend the owned Eden guest boot in a paired mode")
    cli.add_argument("--tile-tree", type=Path, help="Tile Cursor source for paired hosting and registration")
    cli.add_argument("--unpublished-create", choices=("allow", "refuse"))
    materialize(**vars(cli.parse_args()))
