"""Read the focused CPU Pilot row from a fresh still of the owned guest."""
import hashlib
from io import BytesIO
from pathlib import Path

from PIL import Image

from hw_recordings import save


STATES = ("Player", "CPU")
REFERENCES = {
    (1280, 720): {
        "panel": (1016, 1, 1182, 35),
        "regions": {
            "title": (2, 1, 48, 12),
            "focus": (8, 20, 17, 30),
            "p1": (20, 19, 36, 31),
            "value": (112, 19, 158, 31),
        },
        "states": {
            "Player": ("pilot-page-player.png", "2d72c4bf04266143d987b5793b59f1694127812409a4fa3d575ca1b4695ae1c2"),
            "CPU": ("pilot-page-cpu.png", "15bf572053e0d24575d385385360e78cedd3c3b9d7b729cd6f1bacc638eabca6"),
        },
    },
}


def regions(image, boxes):
    return {name: image.crop(box).tobytes() for name, box in boxes.items()}


def identify(frame):
    registration = REFERENCES.get(frame.size)
    if registration is None:
        width, height = frame.size
        raise RuntimeError(f"No registered CPU Pilot references for game viewport {width}x{height}")

    panel = frame.convert("RGB").crop(registration["panel"])
    boxes = registration["regions"]
    live = regions(panel, boxes)
    refs = {}
    for state in STATES:
        filename, digest = registration["states"][state]
        data = Path(__file__).with_name("refs").joinpath(filename).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError(f"CPU Pilot {state} reference digest changed")
        with Image.open(BytesIO(data)) as source:
            if source.size != panel.size:
                raise RuntimeError(f"CPU Pilot {state} reference has the wrong crop size")
            refs[state] = regions(source.convert("RGB"), boxes)

    if refs["Player"]["value"] == refs["CPU"]["value"]:
        raise RuntimeError("CPU Pilot references do not distinguish Player from CPU")
    matches = {name: {region: pixels == expected[region] for region, pixels in live.items()}
               for name, expected in refs.items()}
    exact = [name for name, result in matches.items() if all(result.values())]
    return (exact[0] if len(exact) == 1 else None), matches


def require_page(ctx, state, view):
    if state not in STATES:
        raise ValueError(state)
    if view.page != "cpu-pilot":
        raise RuntimeError(f"Expected the native CPU Pilot page, observed {view.page}")
    still, receipt = view.shot, view.still
    data = Path(still).read_bytes()
    if receipt.get("sha256") != hashlib.sha256(data).hexdigest():
        raise RuntimeError("The owned CPU Pilot still changed after observation")
    with Image.open(BytesIO(data)) as image:
        viewport = image.size
        identity, matches = identify(image)
    save(ctx, "focused-pilot-" + state.lower(), {"still": str(still), "observed": identity,
         "state": state, "viewport": viewport, "exact_crops": matches, "receipt": receipt})
    if identity != state:
        raise RuntimeError(f"Focused CPU Pilot P1 row required {state}, read {identity}: {matches}")
    return receipt
