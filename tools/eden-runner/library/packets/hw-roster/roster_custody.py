"""Prove Character Cycles rollback before either ranked list is edited."""

import hashlib
import json
from pathlib import Path
import re

import console_rows
import eden_checkout
import routes
import switch_hw


SETTINGS = "settings.json"
ROSTERS = ("player_roster", "cpu_roster")


def _active_checkout(ctx, boot):
    checks = getattr(ctx.runner, "session_checks", None)
    if routes.on_switch(ctx):
        if not isinstance(checks, console_rows.RowChecks) or ctx.on != "sw":
            raise RuntimeError("Character Cycles requires the active physical fixture checkout")
        run = routes.fixture_directory(ctx)
        journal = console_rows.read(run / "journal.json")
        switch_hw.require_claim(run, journal)
        root = checks.baseline.parent / "rig"
        if (Path(ctx.runner.boot_directory) != run or checks.observer.run != run
                or checks.observer.boot != boot or journal.get("physical_identity", {}).get("boot") != boot
                or Path(journal.get("session_root", run)) != root):
            raise RuntimeError("Character Cycles backup belongs to another Switch boot or session")
        history = console_rows.read(checks.baseline.parent / "session-journal.json")
        verified = [entry["stage"] for entry in history if entry["state"] == "verified"]
        if (not all(stage in verified for stage in ("sd-only", "baseline", "launched", "ready-for-rows"))
                or not verified.index("sd-only") < verified.index("baseline") < verified.index("launched")
                or any(entry["stage"] in ("down", "released") for entry in history)):
            raise RuntimeError("Character Cycles requires a pre-title physical backup and active session")
        return checks.baseline, "switch"

    if not isinstance(checks, eden_checkout.EdenRowChecks) or checks.tool is not ctx.runner or checks.instance != ctx.on:
        raise RuntimeError("Character Cycles requires the active Eden fixture checkout")
    run = routes.fixture_directory(ctx)
    marker = console_rows.read(run / "state/fixture-checkout.json")
    journal = console_rows.read(run / "state/lifecycle.json")
    data = checks.session / "data"
    identity = console_rows.read(data / "eden.json")
    startup = console_rows.read(data / "startup-boot.json")
    seats = [seat for seat in journal["instances"] if seat.get("key") == ctx.on]
    profile = ctx.instance.get("profile")
    if (not marker.get("token") or marker["token"] != journal.get("token") or journal.get("phase") != "up"
            or journal.get("claimed") is not True or journal.get("released") or journal.get("release_pending") or marker.get("instance") != ctx.on
            or marker.get("session") != str(checks.session) or identity.get("instance") != ctx.on
            or identity.get("instances_path") != str(run / "state/instances.json")
            or len(seats) != 1 or not profile or seats[0].get("profile") != profile
            or not Path(profile).is_relative_to(run / "work") or Path(profile).resolve() != Path(profile)
            or identity.get("profile") != profile or not identity.get("owned_pids")
            or startup.get("boot") != boot):
        raise RuntimeError("Character Cycles backup belongs to another Eden seat or lifecycle")
    return data, "eden"



def require_ordinary_pikachu(menu):
    """Prove that the ordinary Pikachu pick can restore the exact saved selector."""
    catalog = routes.tables()["roster_catalog"]
    pikachu = routes.fighter_entry("Pikachu")["kind"]
    expected = [int(fighter["kind"] == pikachu) for fighter in catalog]
    if expected.count(1) != 1 or menu.get("player_character") != expected:
        raise RuntimeError("The roster row needs the saved ordinary Pikachu selector for exact rollback")
    return menu["player_character"]


def admit(ctx, baseline, boot):
    """Return the proven native or stopped-checkout rollback path without sending input."""
    original = json.loads(baseline)
    menu = original["menu"]
    catalog = routes.tables()["roster_catalog"]
    factory = [1] + [0] * (2 * len(catalog))
    defaults = original.get("defaults_menu", {})
    if all(defaults.get(key, factory) == menu[key] for key in ROSTERS):
        return {"mode": "native-defaults", "roles": list(ROSTERS)}

    row = ctx.runner.current_row
    if not any(item["path"] == SETTINGS and item.get("restore") == "baseline"
               for item in console_rows.footprint(row or {})):
        raise RuntimeError("Character Cycles terminal checkout needs the row's settings.json baseline footprint")
    if not isinstance(boot, str) or not re.fullmatch(r"0x[0-9a-f]+", boot):
        raise RuntimeError("Character Cycles terminal checkout needs the native boot identity")
    try:
        data, backend = _active_checkout(ctx, boot)
        declared = console_rows.read(data / "fixture-footprint.json")
        if SETTINGS not in declared.get(row["id"], ()) or SETTINGS not in console_rows.terminal_footprint(data):
            raise RuntimeError("Character Cycles settings.json is not reserved in this session's terminal checkout")
        expected = console_rows.read(data / "baseline.json")["files"][SETTINGS]
        backup = data / "contents" / SETTINGS
        if backup.resolve() != backup or not backup.is_file():
            raise RuntimeError("Character Cycles needs the original owned settings.json backup")
        digest = hashlib.sha256(baseline).hexdigest()
        if expected != {"bytes": len(baseline), "sha256": digest} or backup.read_bytes() != baseline:
            raise RuntimeError("Character Cycles checkout settings.json does not match the row entry bytes")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError("Character Cycles cannot prove exact owned terminal checkout") from error
    return {"mode": "terminal-checkout", "backend": backend, "boot": boot, "settings_sha256": digest}
