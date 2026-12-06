"""Read the focused CPU Pilot row from a fresh still of the owned guest."""
import hashlib
from io import BytesIO
from pathlib import Path

from PIL import Image

import routes
from hw_recordings import save


# Native 1280x720 Deluxe panel. Compare the title, the selected > P1, and its value.
PAGE = (1016, 1, 1182, 35)
TITLE = (2, 1, 48, 12)
FOCUS = (8, 20, 17, 30)
P1_LABEL = (20, 19, 36, 31)
VALUE = (112, 19, 158, 31)
REFERENCES = {
    "Player": "2d72c4bf04266143d987b5793b59f1694127812409a4fa3d575ca1b4695ae1c2",
    "CPU": "15bf572053e0d24575d385385360e78cedd3c3b9d7b729cd6f1bacc638eabca6",
}


def mismatch(left, right, box):
    # Reuse the Pilot page classifier's luminance cutoff and per-region limits.
    a = left.crop(box).tobytes()
    b = right.crop(box).tobytes()
    return sum((x >= 180) != (y >= 180) for x, y in zip(a, b)) / len(a)


def identify(frame, refs):
    if frame.width * 9 != frame.height * 16:
        raise ValueError("CPU Pilot requires a 16:9 game still")
    panel = frame.convert("L").resize((1280, 720), Image.Resampling.BOX).crop(PAGE)
    scores = {name: mismatch(panel, ref, VALUE) for name, ref in refs.items()}
    best, other = sorted(scores, key=scores.get)
    anchors = [mismatch(panel, refs[best], box) for box in (TITLE, FOCUS, P1_LABEL)]
    if max(anchors) > 0.02 or scores[best] > 0.015 or scores[other] - scores[best] < 0.035:
        return None, scores, anchors
    return best, scores, anchors


def require_page(ctx, state):
    if state not in REFERENCES:
        raise ValueError(state)
    refs = {}
    for name, digest in REFERENCES.items():
        path = Path(__file__).parent / "refs" / ("pilot-page-" + name.lower() + ".png")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError("CPU Pilot page reference changed: " + name)
        with Image.open(BytesIO(data)) as source:
            refs[name] = source.convert("L")
    io = routes.BridgePickerIO(ctx)
    try:
        before = io.read("ssbu.ui", 8)
    finally:
        io.cursor.close()
    if before.values.get("screen") != "training":
        raise RuntimeError("Focused CPU Pilot proof requires Training")
    still = ctx.shot("focused-pilot-" + state.lower())
    data = Path(still).read_bytes()
    receipt = ctx.runner._still_record(still)
    if (not receipt or receipt.get("status") not in ("fresh", "same")
            or receipt.get("boot") != before.block["boot"]
            or type(receipt.get("frame")) is not int or receipt["frame"] < before.block["frame"]
            or receipt.get("sha256") != hashlib.sha256(data).hexdigest()):
        raise RuntimeError("Missing fresh CPU Pilot still receipt")
    with Image.open(BytesIO(data)) as image:
        identity, scores, anchors = identify(image, refs)
    save(ctx, "focused-pilot-" + state.lower(), {"still": str(still), "observed": identity,
         "state": state, "title_and_focus": anchors, "scores": scores, "receipt": receipt})
    if identity != state:
        raise RuntimeError(f"Focused CPU Pilot P1 row required {state}, read {identity}: {scores}, {anchors}")
    return receipt
