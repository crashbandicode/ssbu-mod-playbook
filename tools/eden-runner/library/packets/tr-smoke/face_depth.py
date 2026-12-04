"""Measure signed normal and tangential offsets on the pinned stock faces."""
import json
import math
from pathlib import Path

MAX_INWARD = .001
MAX_ALONG = .05
REFERENCE = json.loads(Path(__file__).with_name("depth-reference.json").read_bytes())


def inspect(surface, point, *, reference=None):
    section = REFERENCE["contacts"][surface]
    a, b = section["face"]
    ax, ay = a
    bx, by = b
    x, y = point
    if not all(map(math.isfinite, point)):
        raise RuntimeError(f"Nonfinite native cursor on {surface}: {point}")
    vx, vy = bx - ax, by - ay
    length = math.hypot(vx, vy)
    ux, uy = vx / length, vy / length
    rx, ry = section["reference_contact"]["xy"] if reference is None else reference
    along = (x - ax) * ux + (y - ay) * uy
    if not 0 <= along <= length:
        raise RuntimeError(f"{point} does not project onto the finite {surface} face")
    outward = ux * (y - ay) - uy * (x - ax)
    return {"surface": surface, "coordinate": point, "face": [a, b], "face_fraction": along / length,
            "outward_signed_distance": outward, "inward_depth": max(0., -outward),
            "along_reference": [rx, ry], "along_signed_offset": (x-rx)*ux + (y-ry)*uy,
            "asset_sha256": REFERENCE["sha256"]}


def certify(surface, point, *, reference=None, along_limit=MAX_ALONG, contact=True):
    row = inspect(surface, point, reference=reference)
    row["along_limit"] = along_limit
    row["inward_limit"] = MAX_INWARD
    row["native_contact_required"] = contact
    if row["inward_depth"] > MAX_INWARD:
        raise RuntimeError(f"Cursor penetrated the finite {surface} face: {row}")
    if contact and row["outward_signed_distance"] > MAX_INWARD:
        raise RuntimeError(f"Cursor has not reached the finite {surface} face: {row}")
    if along_limit is not None and abs(row["along_signed_offset"]) > along_limit:
        raise RuntimeError(f"Cursor missed the expected along-face position on {surface}: {row}")
    return row
