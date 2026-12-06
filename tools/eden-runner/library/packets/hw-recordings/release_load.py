"""Read one pre-armed release point. The same point must witness the positive and negative controls."""
import re


def accepted_target(target):
    if not isinstance(target, str):
        return False
    module, separator, symbol = target.partition("!")
    return (module == "libtraining_rooms.nro" and bool(separator)
            and (symbol in ("on_load_request", "training_rooms::runtime::features::recorder::on_load_request")
                 or re.fullmatch(r"_R\w*14training_rooms7runtime8features8recorder15on_load_request", symbol)))


def read(ctx):
    response = ctx.call("trace.counters", {})
    points = [p for p in response["points"] if accepted_target(p.get("target"))]
    if response.get("boot_error") or len(points) != 1:
        raise RuntimeError("Expected one pre-armed release point for the accepted numbered Load")
    return points[0]


def sample(point):
    if point.get("state") != "armed" or point.get("mode") not in ("records", "counters"):
        raise RuntimeError("The release Load point is not armed")
    identity = {key: point.get(key) for key in ("id", "process_id", "address", "target")}
    if any(value is None or value == "" for value in identity.values()):
        raise RuntimeError(f"Incomplete release Load point identity: {identity}")
    hits = str(point.get("hits", ""))
    if not re.fullmatch(r"[0-9]+", hits):
        raise RuntimeError("The release Load point has no cumulative hit count")
    return {**identity, "hits": int(hits)}


def delta(first, later):
    if any(first[key] != later[key] for key in ("id", "process_id", "address", "target")):
        raise RuntimeError("Release Load point or guest process changed")
    hits = later["hits"] - first["hits"]
    if hits < 0:
        raise RuntimeError("Release Load hit counter regressed")
    return hits
