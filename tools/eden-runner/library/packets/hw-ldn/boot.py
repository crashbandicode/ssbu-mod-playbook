"""Admit and establish Main on one freshly owned Eden Local Wireless instance."""
import hashlib
import json
from pathlib import Path
import time

import film
from console_fixtures import session_root
import routes

CARD_PLUGINS = "user/sdmc/atmosphere/contents/01006A800016E000/romfs/skyline/plugins"
MODULES = ("libtraining_rooms.nro", "libssbu_hw_bridge.nro", "libssbu_tile_cursor.nro")
ASSET_PREFIXES = ("user/sdmc/ultimate/mods/", "user/sdmc/ultimate/arcropolis/")


def _read(path):
    return json.loads(path.read_bytes())


def _digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _private_card(ctx):
    run = session_root(ctx.runner).resolve()
    config = _read(run / "config.json")
    claim = _read(run / "state/lifecycle.json")
    if (config["label"] != run.name or len(config["instances"]) != 1 or not config["owner"]
            or not claim.get("claimed") or claim.get("released") or not claim.get("token")):
        raise RuntimeError("Expected one freshly claimed canonical Eden run")
    seat, = config["instances"]
    profile = Path(ctx.instance["profile"])
    if seat["key"] != ctx.on or profile.resolve() != profile or not profile.is_relative_to(run / "work"):
        raise RuntimeError("Active Eden seat or private profile differs")
    root = Path(__file__).resolve().parent
    pins = _read(root / "card-pins.json")
    bridge = _read(root / "bridge-release-pin.json")
    folder = profile / CARD_PLUGINS
    actual = {path.relative_to(folder).as_posix(): _digest(path) for path in folder.rglob("*.nro")}
    declared = {plugin["name"]: plugin["sha256"] for plugin in seat["plugins"]}
    if (len(actual) != 21 or actual != pins["plugins"] or actual != declared
            or actual.get("libssbu_hw_bridge.nro") != bridge["nro_sha256"]):
        raise RuntimeError("Private plugin set does not match the exact owned boot pins")
    card = config["card_lineup"]
    if not card.get("staged") or any(card.get(key) != value for key, value in pins["stamp"].items()):
        raise RuntimeError("Private full card stamp differs")
    assets = {asset["to"]: asset["sha256"] for asset in seat["files"] if asset["to"].startswith(ASSET_PREFIXES)}
    expected = {"user/sdmc/" + path: sha for path, sha in pins["assets"].items()}
    if not expected or any(assets.get(path) != sha for path, sha in expected.items()):
        raise RuntimeError("Private staged native assets or their hashes differ")
    approved_aliases = {(Path(path).name, sha) for path, sha in expected.items()
                        if path.startswith(ASSET_PREFIXES[1])}
    for relative, sha in assets.items():
        path = profile / relative
        if (not path.resolve().is_relative_to(profile) or _digest(path) != sha
                or (relative not in expected and (not relative.startswith(ASSET_PREFIXES[1])
                    or (path.name, sha) not in approved_aliases))):
            raise RuntimeError("Private native asset or active user alias differs: " + relative)
    app = seat["app"]
    if _digest(Path(app["path"])) != app["sha256"]:
        raise RuntimeError("Owned Eden executable does not match its admitted release")
    build_ids = {}
    for name in MODULES:
        with (folder / name).open("rb") as plugin:
            plugin.seek(0x40)
            build_ids[name] = plugin.read(32).hex()
    return {
        "label": config["label"], "owner": config["owner"], "seat": ctx.on, "profile": str(profile),
        "executable_sha256": app["sha256"], "plugins": actual, "assets": len(expected), "build_ids": build_ids,
        "bridge_commit": bridge["commit"],
    }


def pretitle(ctx, interface):
    status = ctx.call("status")
    if status.get("running") or status.get("powered_on"):
        raise RuntimeError("Native LDN pretitle must run before the only game load")
    identity = _private_card(ctx)
    routes.configure_boot(ctx, volume=0)
    settings = routes.host_network(ctx, interface=interface, lan_online=False, ldn_mitm=True, room=True)
    ctx.call("settings.save", {})
    ldn = ctx.call("ldn.status", {})
    volume = ctx.call("settings.get", {"key": "core.volume"}).get("value")
    if (str(volume) != "0" or ldn.get("configured_backend") != "ldn_mitm"
            or ldn.get("configured_interface") != interface or ldn.get("lan_online") is not False
            or not settings.get("bridge_file_transport")
            or str(settings["readback"].get("core.airplane_mode")).lower() != "false"):
        raise RuntimeError("Muted private native LDN and its canonical file transport do not match the selected interface")
    return routes._save(ctx, "native-pretitle", {"identity": identity, "interface": interface,
                        "volume": volume, "settings": settings, "network": ldn, "status": status})


def reach_main(ctx):
    attested = _read(Path(ctx.runner.out) / "pretitle/native-pretitle.json")
    if _private_card(ctx) != attested["identity"]:
        raise RuntimeError("Private game identity changed since pretitle")
    ldn = ctx.call("ldn.status", {})
    if (ldn.get("configured_interface"), ldn.get("configured_backend"),
            str(ctx.call("settings.get", {"key": "core.volume"}).get("value"))) != (
                attested["interface"], "ldn_mitm", "0"):
        raise RuntimeError("Private LDN settings changed since pretitle")
    load = routes.load_game(ctx, cap=420, min_fps=1)
    admitted = routes.bridge_on(ctx)
    continuity = routes.bridge_alive(ctx)
    mounted = ctx.call("modules.list")["modules"]
    for name, identity in attested["identity"]["build_ids"].items():
        if not identity.strip("0") or sum(module.get("build_id", "").lower() == identity for module in mounted) != 1:
            raise RuntimeError("Mounted native module does not match " + name)

    film.fullscreen(ctx)
    with film.take(ctx, "owned-title-main", 100, stop_after_body=True, backend="native") as cue:
        cue("Owned muted title before native Start")
        route = routes.to_main(ctx, cap=78)
        io = routes.BridgePickerIO(ctx)
        sample = routes.native_picker.wait_sample(io, routes.native_picker.UI, time.monotonic() + 8)
        values = sample.values
        if (values.get("screen"), values.get("observation.active"), values.get("input.owner"),
                values.get("dialog")) != ("main_menu", "yes", "native", "none"):
            raise RuntimeError("Stock Main and native ownership were not positively observed")
        picture = str(ctx.shot("owned-main-attract-ended"))
        cue("Stock Main visible after native Start")
    return routes._save(ctx, "native-main", {"native": sample.block, "route": route,
                        "load": load, "admission": admitted, "continuity": continuity,
                        "picture": picture, "build_ids": attested["identity"]["build_ids"]})
