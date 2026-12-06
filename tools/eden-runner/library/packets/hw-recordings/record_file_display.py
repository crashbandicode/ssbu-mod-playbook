"""Check the recording library sizes and linked start shown for a run-owned macro."""
import hashlib
import json
import sys
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recording_batch as batch
import routes
from hw_recordings import file_bytes, save, take, training
from record_file import focus_macro, macros, open_active_control
from recording_library import at, section


def owned_json(ctx, owners, path):
    raw = file_bytes(ctx, path)
    if hashlib.sha256(raw).hexdigest() != owners.get(path):
        raise RuntimeError(f"Recording display fixture differs from its owned file: {path}")
    return json.loads(raw)


def file_display(ctx):
    training(ctx)
    identifier = batch.load(ctx)["roles"]["player"]
    owners = batch.shared_owners(ctx)
    macro = owned_json(ctx, owners, f"macros/{identifier}.json")
    start = owned_json(ctx, owners, f"saves/{macro['start_save']}.json")
    paths = [PurePosixPath(path) for path in set(batch.originals(ctx)) | set(owners)]
    counts = {folder: sum(path.parent == PurePosixPath(folder) and path.suffix == ".json" for path in paths)
              for folder in ("saves", "macros")}
    library = macros(ctx)
    with take(ctx, "recording-file-indicators", 90) as cue:
        try:
            saves = section(ctx, 8, 0)
            cue("saves-count", still=True)
            with focus_macro(ctx, identifier, "player", library) as files:
                cue("macros-count-footer", still=True)
                open_active_control(ctx, identifier, "player", library)
                first = at(ctx, "recording/file", 0)
                cue("file-start-footer", still=True)
        finally:
            routes.tr_close(ctx)
        if int(saves["list.count"]) != counts["saves"] or int(files["list.count"]) != counts["macros"] + 2:
            raise RuntimeError(f"Library count mismatch: expected {counts}, native rows {saves}, {files}")
        if first["list.value"] != start["name"] + " · On":
            raise RuntimeError(f"File start differs from its enabled linked save {start['name']!r}: {first}")
    capture = json.loads((Path(ctx.row_dir) / "recording-file-indicators-take.json").read_bytes())
    return save(ctx, "file-indicators", {"capture": capture, "counts": counts,
                "macro_id": identifier, "macro_name": macro["name"],
                "start_id": macro["start_save"], "start_save": start["name"], "saves_page": saves,
                "macros_page": files, "first_file_row": first})
