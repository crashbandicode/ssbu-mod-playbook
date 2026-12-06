"""Author and reopen the same native two-color course on distinct boots."""
import json
import math
from pathlib import Path
import re
import sys
import time
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))

import course_io
import editor_hooks as editor
import menu_steps
import routes
import smoke_common as common
import smoke_one_frame as one
import smoke_terrain as terrain
import smoke_trace as trace

KEY = "btt_start_save"
SAVE_ID = re.compile(r"save-(\d+)(?:-\d+)?")
SAVE_PATH = re.compile(r"saves/([a-z0-9_-]{1,48})\.json")
ROLES = ("player", "cpu")
JAB = {"number": 0, "key": {"kind": 8, "motion": 41277334910, "slot": 0, "part": 0,
                            "line": 262685448891185, "ordinal": 1}}


def boot(ctx):
    return editor.state(ctx, "ssbu.ui", {"screen": "training", "pause.open": "no"})["boot"]


def position(ctx):
    return routes.fenced_positions(ctx)["positions"]


def idle_training(ctx):
    common.observe(ctx, game="none", phase="idle")
    common.native_owner(ctx, "native")
    sample = routes.native_state(ctx, fresh=("pos",), cap=6)
    if (sample.get("stage") != 0
            or [sample.get("pos", {}).get(seat, {}).get("kind") for seat in (0, 1)] != [8, 2]):
        raise RuntimeError("Cold BTT requires native Pikachu/Link in normal Battlefield")


def save_path(name):
    return f"saves/{name}.json"


def save_doc(raw):
    if len(raw) > 512 * 1024:
        raise RuntimeError("Unconfirmed native Save catalog size")

    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise RuntimeError("Unconfirmed duplicate native Save field")
        return fields

    doc = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    if (type(doc) is not dict
            or type(doc.get("schema_version")) is not int or doc["schema_version"] != 1
            or not isinstance(doc.get("name"), str)):
        raise RuntimeError("Unconfirmed native Save catalog record")
    label = doc["name"].strip()
    if not 0 < len(label) <= 48 or any(unicodedata.category(ch) == "Cc" for ch in doc["name"]):
        raise RuntimeError("Unconfirmed native Save catalog name")
    json.dumps(doc, allow_nan=False, ensure_ascii=False).encode("utf-8")
    # serde_json's default recursion limit also applies to the saved state payload.
    stack = [(0, doc)]
    while stack:
        depth, value = stack.pop()
        if type(value) is int and value.bit_length() > 1023:
            raise RuntimeError("Unconfirmed native Save catalog number")
        if isinstance(value, (dict, list)):
            if depth >= 127:
                raise RuntimeError("Unconfirmed native Save catalog nesting")
            stack.extend((depth + 1, child) for child in (value.values() if isinstance(value, dict) else value))
    return doc


def next_save(records, occupied):
    names = {doc["name"] for doc in records.values()}
    number = 1
    while f"Save {number}" in names:
        number += 1
    for suffix in range(1, 10000):
        name = f"save-{number}" if suffix == 1 else f"save-{number}-{suffix}"
        path = save_path(name)
        if path not in occupied and path + ".bak" not in occupied:
            return name, f"Save {number}"
    raise RuntimeError("The native Save ID range is full")


def unique_title(name, labels):
    normalized = " ".join(name.casefold().split())
    return sum(" ".join(label.casefold().split()) == normalized for label in labels) == 1


class ColdSaves:
    def __init__(self, ctx, boot_id):
        import cloud
        import save_support

        self.ctx, self.boot, self.cloud, self.io = ctx, boot_id, cloud, save_support
        checks = getattr(ctx.runner, "session_checks", None)
        root = getattr(checks, "baseline", None)
        if root is None and isinstance(getattr(checks, "session", None), (str, Path)):
            root = Path(checks.session) / "data"
        if not isinstance(root, (str, Path)):
            raise RuntimeError("Cold BTT Save needs an admitted checkout")
        self.checkout = Path(root)
        manifest = json.loads((self.checkout / "baseline.json").read_bytes())
        original_files = {path: entry["sha256"] for path, entry in manifest["files"].items()}
        self.present = set(original_files) | set(manifest["directories"])
        if (course_io.session(ctx).get("file_inventory") != original_files
                or "saves" in original_files
                or any(path != "saves" and path.casefold() == "saves" for path in self.present)
                or any(path.endswith(".bak") and SAVE_PATH.fullmatch(path[:-4])
                       and path[:-4] not in self.present for path in original_files)):
            raise RuntimeError("Cold BTT Save inventory or its native recovery state is ambiguous")
        self.claims = self.io.ledger(ctx, "parity-owned-files.json")
        original_folded = {path.casefold() for path in self.present}
        if any(path.casefold() in original_folded for path in self.claims):
            raise RuntimeError("Run-owned Save overlaps the admitted checkout")
        self.catalog = {path: digest for path, digest in (original_files | self.claims).items()
                        if SAVE_PATH.fullmatch(path)}
        self.records = {SAVE_PATH.fullmatch(path)[1]: self.checked_file(path, digest)
                        for path, digest in self.catalog.items()}
        path = "recording-index.json"
        admitted = original_files.get(path)
        self.original = None
        if admitted is not None:
            raw = (self.checkout / "contents" / path).read_bytes()
            if course_io.digest(raw) != admitted:
                raise RuntimeError("The checked-out original recording index changed")
            self.original = json.loads(raw).get("bound_save")
        if (self.original is not None
                and (not isinstance(self.original, str) or save_path(self.original) not in self.catalog
                     or save_path(self.original) not in original_files)):
            raise RuntimeError("The admitted original binding has no original Save")
        self.crumbs = {}
        self.accepted = {}
        self.pending = None

    def same_boot(self):
        if boot(self.ctx) != self.boot:
            raise RuntimeError("Cold BTT Training boot changed")

    def bound(self):
        self.same_boot()
        return self.cloud.index(self.ctx).get("bound_save")

    def checked_file(self, path, digest):
        raw = self.io.observed_file(self.ctx, path)
        if course_io.digest(raw) != digest:
            raise RuntimeError(f"Cold BTT Save differs from its admitted digest: {path}")
        return save_doc(raw)

    def verify_label(self, name, additions=()):
        labels = [doc["name"] for doc in self.records.values()] + list(additions)
        if not unique_title(self.records[name]["name"], labels):
            raise RuntimeError(f"Cold BTT cannot distinguish the native Save title: {name}")

    def switch(self, current, wanted):
        if self.bound() != current:
            raise RuntimeError("Cold BTT Save binding changed before input")
        if current == wanted:
            return
        if wanted is not None:
            self.verify_label(wanted)
            if not self.crumbs.get(wanted):
                raise RuntimeError("Cold BTT lacks a qualified native Save title for rebind")
            self.checked_file(save_path(wanted), self.catalog[save_path(wanted)])
        if current is not None:
            self.verify_label(current)
            self.checked_file(save_path(current), self.catalog[save_path(current)])
            self.cloud.binding(self.ctx, self.records, current, False, boot=self.boot,
                               remember=lambda title: self.crumbs.setdefault(current, title))
        if wanted is not None:
            self.cloud.binding(self.ctx, self.records, wanted, True, boot=self.boot, require_unbound=True,
                               crumb=self.crumbs[wanted])
        if self.bound() != wanted:
            raise RuntimeError(f"Native Save binding did not read back as {wanted}")

    def restore(self):
        if self.pending is not None:
            raise RuntimeError(f"Unconfirmed capture for {self.pending} may still change the native binding")
        current = self.bound()
        if current not in (None, self.original) and current not in self.accepted:
            raise RuntimeError("The current Save is outside the verified cold BTT captures")
        self.switch(current, self.original)

    def reserve(self, name):
        path = save_path(name)
        paths = (path, path + ".tmp", path + ".bak")
        inherited = {item.casefold() for item in self.present}
        if any(item.casefold() in inherited for item in paths):
            raise RuntimeError(f"A cold BTT Save transaction path is inherited: {path}")
        self.io.reserve(self.ctx, path, transaction_files=True)

    def check_companions(self, path):
        if any(self.io.observed_file(self.ctx, path + suffix, allow_absent=True) is not None
               for suffix in (".tmp", ".bak")):
            raise RuntimeError(f"Cold BTT Save has an occupied transaction file: {path}")

    def verify_capture(self, name, doc):
        numbered = SAVE_ID.fullmatch(name)
        if numbered is None or doc["name"] != f"Save {numbered[1]}":
            raise RuntimeError(f"Native Save label differs from its nominated ID: {name}")
        for role, kind in zip(ROLES, (8, 2), strict=True):
            saved = doc[role]
            if saved["saved_stage"] != 0 or saved["fighter_kind"] != kind:
                raise RuntimeError("Cold BTT saves must belong to Pikachu/Link in normal Battlefield")

    def capture(self, name, target):
        ctx = self.ctx
        if next_save(self.records, self.present | self.catalog.keys())[0] != name:
            raise RuntimeError(f"Cold BTT expected the next native Save to be {name}")
        for path, digest in self.catalog.items():
            self.checked_file(path, digest)
        self.reserve(name)
        if numbered_target(ctx, self.cloud) != target or target[0] != self.boot:
            raise RuntimeError("Cold BTT numbered target changed before its Save")
        pair = position(ctx)
        if [int(pair[seat]["kind"]) for seat in (0, 1)] != [8, 2]:
            raise RuntimeError("Cold BTT Save fighter roles changed before its capture")
        self.io.reserve_numbered(ctx, boot=self.boot)
        if self.bound() is not None:
            raise RuntimeError("Cold BTT Save would overwrite a bound file")
        ctx.check_stop()
        self.pending = name
        self.cloud.chord(ctx, "down")
        until = time.monotonic() + 8
        while time.monotonic() < until:
            ctx.check_stop()
            bound = self.bound()
            if bound == name:
                break
            if bound is not None:
                raise RuntimeError("Cold BTT capture bound an unexpected Save")
            time.sleep(.08)
        else:
            raise RuntimeError(f"The native Save did not publish the expected binding {name}")
        path = save_path(name)
        raw = self.io.observed_file(ctx, path)
        doc = save_doc(raw)
        self.verify_capture(name, doc)
        poses = {i: self.io.near_pose(pair[i], doc[role]) for i, role in enumerate(ROLES)}
        numbered = self.cloud.confirm_numbered_write(ctx, target, doc)
        self.check_companions(path)
        if self.bound() != name:
            raise RuntimeError("Cold BTT capture did not settle its named Save transaction")
        digest = self.io.claim(ctx, path, raw)
        self.claims[path] = self.catalog[path] = self.accepted[name] = digest
        self.records[name] = doc
        self.pending = None
        return {"path": path, "sha256": digest, "name": doc["name"], "positions": pair,
                "pose_residuals": poses, "numbered": numbered}


def numbered_target(ctx, cloud):
    settings = routes._current_settings(ctx, 8)["menu"]
    if (settings.get("save_state_enable") != [1, 0] or settings.get("save_state_mirroring") != [1, 0, 0]
            or settings.get("save_state_save") != [int(i in (6, 9)) for i in range(16)]):
        raise RuntimeError("Cold setter needs Save States On, Mirroring None and the native ZL + Down map")
    return cloud.numbered_target(ctx)


def checked_saves(flow, names, expected):
    result = {}
    for name in names:
        digest = expected.get(name)
        path = save_path(name)
        if not isinstance(digest, str) or flow.claims.get(path) != digest:
            raise RuntimeError(f"Cold BTT has no verified run-owned digest for {path}")
        doc = flow.checked_file(path, digest)
        flow.verify_capture(name, doc)
        flow.check_companions(path)
        result[name] = {"sha256": digest, "save": doc}
    first, second = (result[name]["save"]["player"] for name in names)
    if math.dist((first["x"], first["y"]), (second["x"], second["y"])) < 8:
        raise RuntimeError("The comparison save must preserve a distinct P1 pose")
    return result


def config(ctx, on):
    return common.configure_settings(ctx, {KEY: [int(not on), int(on)]})


def quantized(point):
    # Native PathDraft rounds f64::from(f32) * 10.0, with ties away from zero.
    return [int(math.copysign(math.floor(abs(value) * 10 + .5), value)) for value in point]


def cold_cursor(ctx, boot_id):
    current = editor.placement(ctx, 1, fields=("wizard.x", "wizard.y"))
    point = [float(current["values"][key]) for key in ("wizard.x", "wizard.y")]
    if current["boot"] != boot_id or not all(map(math.isfinite, point)):
        raise RuntimeError("Cold BTT needs a finite native cursor on the setter boot")
    return one.represented_anchors([point])[0]


def draw_right(ctx, anchor, boot_id):
    editor.steer(ctx, anchor)
    with editor.hold_r(ctx):
        start = cold_cursor(ctx, boot_id)
        if not starts_at_anchor(start, anchor):
            raise RuntimeError("Cold BTT trace cursor is outside the authored anchor")
        # One forward-only horizontal stroke. Unlike bidirectional steering,
        # it cannot introduce turnarounds between native cursor observations.
        ctx.stick(1, 0, 270)
        held = cold_cursor(ctx, boot_id)
    stroke = {"start": start, "held": held, "released": cold_cursor(ctx, boot_id)}
    stroke_tip(anchor, stroke)
    return stroke


def starts_at_anchor(start, anchor):
    return start[1] == anchor[1] and abs(start[0] - anchor[0]) <= .75


def stroke_tip(anchor, stroke):
    start, held, released = one.represented_anchors(
        [stroke["start"], stroke["held"], stroke["released"]])
    if (not all(math.isfinite(value) for point in (anchor, start, held, released) for value in point)
            or not starts_at_anchor(start, anchor) or released[1] != anchor[1] or held != released
            or not 8 <= released[0] - anchor[0] <= 55):
        raise RuntimeError("Cold BTT did not witness a settled horizontal forward stroke from this anchor")
    # All intermediate points share the height of the two endpoints to within
    # native rounding. In clear air the PathDraft forward extension keeps only
    # this terminal vertex. A clip, reversal or extra vertex fails exact comparison.
    return quantized(released)


def check_layout(saved, layout_path, save_id, geometry):
    data = saved["layout"]
    numbered = re.fullmatch(r"layouts/layout-(\d+)-battlefield(?:-\d+)?\.json", layout_path)
    if (numbered is None or data.get("name") != f"Layout {numbered[1]} · Battlefield"
            or saved["path"] != layout_path or data["schema_version"] != 4 or data["stage"] != 0
            or data.get("purple") != [1] or data.get("start_save") != save_id):
        raise RuntimeError(f"Retained cold layout does not match the requested fixture: {saved}")
    keys = data.get("precision", {}).get("selections", [])
    if json.dumps(keys, sort_keys=True) != json.dumps([JAB], sort_keys=True):
        raise RuntimeError("Retained choice is not the exact first Pikachu Jab ATTACK key")
    anchors = geometry["anchors"]
    strokes = geometry["strokes"]
    if len(anchors) != 2 or len(strokes) != 2:
        raise RuntimeError("Cold BTT needs both independently observed native placements and strokes")
    anchors = one.represented_anchors(anchors)
    if one.represented_anchors(data["targets"]) != anchors:
        raise RuntimeError("Retained cold layout differs from the placed red and purple anchors")
    expected = [{"slot": slot, "via": [stroke_tip(anchors[slot], strokes[slot])],
                 "speed": speed, "back_and_forth": turn}
                for slot, (speed, turn) in enumerate(((512, True), (2048, False)))]
    if json.dumps(data.get("paths"), sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise RuntimeError("Cold layout paths differ from the complete native-quantized strokes or target options")


def setting_color(ctx):
    color = editor.placement(ctx, 1)["values"]
    ctx.press("x", 88)
    after = editor.placement(ctx, 1)["values"]
    return {"before": color, "after": after, "still": common.still(ctx, "cold-purple-next-color")}


def target_options(ctx, anchor, taps, *, label):
    editor.steer(ctx, anchor)
    ctx.press("zr", 66)
    before = common.still(ctx, "cold-target-options-" + label)
    for button in taps:
        ctx.press(button, 88)
        time.sleep(.13)
    after = common.still(ctx, "cold-target-options-updated-" + label)
    ctx.press("b", 76)
    editor.placement(ctx)
    return {"before": before, "after": after, "buttons": taps}


def first_choice(ctx, boot_id, attempt):
    menu_steps.action(ctx, "btt_hitboxes", "btt_record_trace")
    active = menu_steps.go_menu(ctx)
    if active.block["boot"] != boot_id or active.values.get("list.count") != "2":
        raise RuntimeError("Cold BTT requires an empty native Hitboxes draft and no prior trace")
    group, last = menu_steps.walk_menu(ctx, active, menu_steps.FRESH)
    focused = menu_steps.press(ctx, "main-menu-up", last)
    if (focused.block["boot"] != boot_id or focused.values.get("action") != "btt_record_trace"
            or focused.values.get("list.count") != "2"):
        raise RuntimeError("The empty Hitboxes draft changed before Record Trace")
    actions = attempt["attempted_inputs"] = ["arm-trace"]
    attempt["boot"] = boot_id
    routes.play(ctx, "tap-a1")
    owner = common.native_owner(ctx, "native")
    if owner["boot"] != boot_id or owner["menu"].get("open") != "0":
        raise RuntimeError("Cold BTT Record Trace did not hand back its original native Training boot")
    actions.append("record-start")
    ctx.play("record-start")
    actions.append("jab")
    common.attack_jab(ctx)
    actions.append("record-stop")
    ctx.play("record-stop")
    active = trace.qualified_scan(ctx)
    attempt["review_frame"] = active["frame"]
    if boot(ctx) != boot_id:
        raise RuntimeError("Cold BTT Review crossed its original native Training boot")
    actions.append("select-hitbox")
    routes.play(ctx, "tap-a1")
    still = common.still(ctx, "cold-exact-selected-pikachu-jab")
    if boot(ctx) != boot_id:
        raise RuntimeError("Cold BTT Review crossed its original native Training boot")
    actions.append("close-review")
    closed = trace.close_review(ctx)
    if closed.block["boot"] != boot_id:
        raise RuntimeError("Cold BTT did not close its Review on the original boot")
    attempt["review_closed"] = True
    return {"empty_hitboxes": group, "trace": active, "still": still}


def trace_handback(ctx, flow, data, attempt):
    data["terminal_checkout_required"] = True
    handback = data["trace_handback"] = {
        "boot": attempt["boot"], "last_attempted_input": attempt["attempted_inputs"][-1],
        "status": "terminal-checkout", "trace_identity": "unconfirmed",
    }
    # The pinned bridge does not expose Target Trace's epoch or capture phase.
    # Menu ownership and a notice cannot qualify a second Record chord or Review Back.
    try:
        ctx.check_stop()
        flow.same_boot()
        sample = editor.state(ctx, "tr.menu", {"scene": "training"}, fields=("open",), cap=5)
        if sample["boot"] != attempt["boot"]:
            raise RuntimeError("Cold BTT trace observation crossed its original boot")
        values = sample["values"]
        handback["same_boot_menu"] = {key: values.get(key) for key in ("open", "game", "notice.header")}
    except Exception as error:
        handback["observation_error"] = str(error)


def restore_options(ctx, flow, original, wanted):
    flow.same_boot()
    live = routes._current_settings(ctx, 8)["menu"]
    if any(live.get(key) not in (original[key], *values) for key, values in wanted.items()):
        raise RuntimeError("Cold BTT settings are outside this row's attempted values")
    if any(live[key] != original[key] for key in wanted):
        return common.configure_settings(ctx, {key: original[key] for key in wanted})
    return {"verified": {key: original[key] for key in wanted}}


def cleanup(ctx, flow, data, settings, wanted, *, stop=False):
    ctx.check_stop()
    flow.same_boot()
    if flow.pending is not None:
        raise RuntimeError(f"Unconfirmed {flow.pending} capture requires terminal checkout")
    if stop:
        state = common.observe(ctx, fields=("game",))
        if state["game"] not in ("none", "btt"):
            raise RuntimeError("Cold BTT no longer owns the active practice game")
        common.stop(ctx)
    flow.restore()
    data["final_binding"] = flow.bound()
    data["option_restored"] = restore_options(ctx, flow, settings, wanted)


def set_course(ctx, layout_path, save_id, control_id):
    data = {"boot": boot(ctx)}
    idle_training(ctx)
    flow = ColdSaves(ctx, data["boot"])
    data["binding_before"] = original = flow.original
    if flow.bound() != original:
        raise RuntimeError("Cold BTT setter binding differs from its original checkout")
    settings = routes._current_settings(ctx, 8)["menu"]
    data["start_save_before"] = settings[KEY]
    target_a = numbered_target(ctx, flow.cloud)
    if target_a[0] != flow.boot:
        raise RuntimeError("Cold BTT numbered admission is from another boot")
    flow.io.reserve_numbered(ctx, boot=flow.boot)
    occupied = flow.present | flow.catalog.keys()
    first, first_label = next_save(flow.records, occupied)
    second, second_label = next_save(flow.records | {first: {"name": first_label}}, occupied | {save_path(first)})
    if (first, second) != (save_id, control_id):
        raise RuntimeError("Nominated cold BTT Saves are not the next two native outputs")
    labels = [doc["name"] for doc in flow.records.values()] + [first_label, second_label]
    if any(not unique_title(label, labels) for label in (first_label, second_label)):
        raise RuntimeError("A nominated cold BTT Save title is visually ambiguous")
    if original is not None:
        flow.verify_label(original, (first_label, second_label))
    for name in (save_id, control_id):
        flow.reserve(name)
    if course_io.predict_save(ctx) != layout_path:
        raise RuntimeError("The declared course pathname is not the next absent native fixture slot")
    changes = {}
    trace_attempt = {}
    trace_failure = None
    binding_started = placement_started = False
    try:
        with common.take(ctx, "cold-btt-set-two-native-colors-and-a-jab", data, cap=240) as cue:
            # Entering the placement view exposes the red count without clearing inherited targets.
            placement_started = True
            common.place_editor(ctx)
            editor.placement(ctx, 0)
            common.stop(ctx)
            placement_started = False
            data["trace_attempt"] = trace_attempt
            try:
                data["chosen_jab"] = first_choice(ctx, flow.boot, trace_attempt)
            except BaseException as error:
                trace_failure = error
                raise
            binding_started = True
            flow.switch(original, None)
            data["save_a"] = flow.capture(save_id, target_a)
            flow.switch(save_id, None)
            data["save_b_displacement"] = displace(ctx, flow.records[save_id], force=True)
            target_b = numbered_target(ctx, flow.cloud)
            if (target_b[:2] != target_a[:2] or target_b[2] is None
                    or course_io.digest(target_b[2]) != data["save_a"]["numbered"]["sha256"]):
                raise RuntimeError("Cold BTT second Save lacks the exact same-boot numbered capture")
            data["save_b"] = flow.capture(control_id, target_b)
            saves = checked_saves(flow, (save_id, control_id), flow.accepted)
            data["save_digests"] = {name: value["sha256"] for name, value in saves.items()}
            flow.switch(control_id, save_id)
            data["bound_setter"] = flow.bound()
            changes[KEY] = ([0, 1],)
            data["start_save_on"] = config(ctx, True)
            placement_started = True
            common.place_editor(ctx)
            editor.placement(ctx, 0)
            cue("Place a red target and draw its route with held R. Then place a purple target and draw its own route.")
            placed = editor.place(ctx, (-32, 32), 1)
            red = cold_cursor(ctx, flow.boot)
            if (placed["placement"]["boot"] != flow.boot
                    or one.represented_anchors([placed["cursor"]["xy"]])[0] != red):
                raise RuntimeError("Cold BTT red placement and native cursor disagree")
            data["red_path"] = draw_right(ctx, red, flow.boot)
            data["color"] = setting_color(ctx)
            # Native target.count grades red targets only; saved native bytes
            # must attest both colors after appending purple.
            editor.steer(ctx, (-32, 52))
            purple = cold_cursor(ctx, flow.boot)
            ctx.press("a", 88)
            if cold_cursor(ctx, flow.boot) != purple:
                raise RuntimeError("Cold BTT purple placement moved from the admitted native cursor")
            data["purple_path"] = draw_right(ctx, purple, flow.boot)
            geometry = data["authored_geometry"] = {"boot": flow.boot, "anchors": [red, purple],
                                                     "strokes": [data["red_path"], data["purple_path"]]}
            cue("Use Target N to keep red at half speed with a turn, purple at double speed with no turn.")
            data["red_options"] = target_options(ctx, red, ("left",), label="red")
            data["purple_options"] = target_options(ctx, purple, ("right", "down", "left"), label="purple")
            flow.same_boot()
            saved = editor.save_native(ctx, "cold-owned-layout-before-close", expected=layout_path)
            flow.same_boot()
            check_layout(saved, layout_path, save_id, geometry)
            data["owned_layout"] = saved
            common.stop(ctx)
            placement_started = False
            changes[KEY] = ([0, 1], [1, 0])
            config(ctx, False)
            flow.switch(save_id, control_id)
            data["binding_before_close"] = flow.bound()
            data["original_binding_crumb"] = flow.crumbs.get(original)
            data["visual_to_verify"] = ["Both colors and two distinct drawn routes.",
                                         "First active Pikachu Jab selected.",
                                         "Red half-speed turning, purple double-speed one-way."]
    except BaseException as failure:
        original = trace_failure if trace_failure is not None else failure
        if original is not failure:
            original.add_note(f"Cold BTT capture ended with a second error: {failure}")
        if trace_attempt.get("attempted_inputs") and not trace_attempt.get("review_closed"):
            trace_handback(ctx, flow, data, trace_attempt)
            original.add_note("Cold BTT Target Trace awaits stopped terminal checkout; live trace identity was not confirmed.")
        elif binding_started or placement_started:
            try:
                cleanup(ctx, flow, data, settings, changes, stop=placement_started)
            except Exception as error:
                original.add_note(f"Cold BTT state awaits terminal checkout: {error}")
        try:
            common.save(ctx, "cold-btt-set", data)
        except Exception as error:
            original.add_note(f"Could not write the Cold BTT handback receipt: {error}")
        if original is not failure:
            raise original from None
        raise
    common.save(ctx, "cold-btt-set", data)
    return data


def displace(ctx, saved, *, force=False):
    original = position(ctx)
    p1 = original[0]
    reference = saved["player"]
    if not force and math.dist((float(p1["x"]), float(p1["y"])), (reference["x"], reference["y"])) >= 8:
        return {"before": original, "after": original}
    direction = 1 if float(p1["x"]) < 0 else -1
    ctx.stick(.8 * direction, 0, 610)
    time.sleep(.40)
    away = position(ctx)
    reference = saved["player"]
    if math.dist((float(away[0]["x"]), float(away[0]["y"])), (reference["x"], reference["y"])) < 8:
        raise RuntimeError("Native P1 did not move far enough from the recorded bound pose")
    return {"before": original, "after": away}


def preserved(before, after):
    from c_predicates import f32

    differences = {seat: {axis: f32(float(after[seat][axis])) - f32(float(before[seat][axis]))
                          for axis in ("x", "y")} for seat in (0, 1)}
    if any(delta for axes in differences.values() for delta in axes.values()):
        raise RuntimeError(f"Start from save Off changed the native position: {differences}")
    return differences


def await_restore(ctx, named_save):
    from save_support import near_pose

    deadline = time.monotonic() + 8
    while True:
        ctx.check_stop()
        after = position(ctx)
        try:
            residuals = {i: near_pose(after[i], named_save[role]) for i, role in enumerate(("player", "cpu"))}
        except RuntimeError:
            if time.monotonic() >= deadline:
                raise
        else:
            return after, residuals


def admit_cold_pair(ctx, flow, setter, layout_path, save_id, control_id):
    earlier = setter["boot"]
    if not earlier or earlier == flow.boot:
        raise RuntimeError("The cold reader requires the setter receipt from a distinct boot")
    if setter["binding_before"] != flow.original or setter["binding_before_close"] != control_id:
        raise RuntimeError("Cold BTT setter binding evidence disagrees with this checkout")
    names = (save_id, control_id)
    digests = setter["save_digests"]
    if set(digests) != set(names):
        raise RuntimeError("Cold BTT setter did not claim the exact two named Saves")
    geometry = setter.get("authored_geometry")
    if not isinstance(geometry, dict) or geometry.get("boot") != earlier:
        raise RuntimeError("Cold BTT needs the qualified geometry from the setter boot")
    numbered = setter["save_b"]["numbered"]
    if numbered["boot"] != earlier:
        raise RuntimeError("Cold BTT numbered capture does not belong to the setter boot")
    expected = {layout_path: setter["owned_layout"]["sha256"], "save_states.json": numbered["sha256"],
                **{save_path(name): digests[name] for name in names}}
    history = json.loads((flow.checkout / "row-hashes.json").read_bytes()).get("cold-btt-set", {})
    for path, digest in expected.items():
        prior = history.get(path, {})
        if (not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
                or prior.get("boot") != earlier or prior.get("preclose_sha") != digest):
            raise RuntimeError(f"Cold BTT needs the exact distinct-boot preclose receipt for {path}")
    if course_io.ledger(ctx).get(layout_path) != expected[layout_path]:
        raise RuntimeError("Cold BTT course has no matching run-owned layout")
    layout_bytes = course_io.file_bytes(ctx, layout_path)
    if course_io.digest(layout_bytes) != expected[layout_path]:
        raise RuntimeError("Cold reader did not retain the setter course bytes")
    retained = json.loads(layout_bytes)
    if retained != setter["owned_layout"]["layout"]:
        raise RuntimeError("Cold reader course bytes disagree with the setter content receipt")
    check_layout({"layout": retained, "path": setter["owned_layout"]["path"]},
                 layout_path, save_id, geometry)
    raw = flow.io.observed_file(ctx, "save_states.json")
    if course_io.digest(raw) != numbered["sha256"]:
        raise RuntimeError("Cold reader did not retain the setter numbered Save")
    saves = checked_saves(flow, names, digests)
    if flow.bound() != control_id:
        raise RuntimeError("Cold reader did not retain the verified comparison binding")
    if flow.original is not None:
        flow.verify_label(flow.original)
        crumb = setter.get("original_binding_crumb")
        if not isinstance(crumb, list) or not any(crumb) or any(type(pixel) is not bool for pixel in crumb):
            raise RuntimeError("Cold reader lacks evidence to restore the original Save binding")
        flow.crumbs[flow.original] = crumb
    flow.accepted.update(digests)
    return saves, raw


def read_course(ctx, layout_path, save_id, control_id):
    setter = common.read_prior(ctx, "cold-btt-set", "cold-btt-set")
    data = {"current_boot": boot(ctx), "setter_boot": setter["boot"], "setter": setter["owned_layout"]}
    idle_training(ctx)
    flow = ColdSaves(ctx, data["current_boot"])
    saves, numbered = admit_cold_pair(ctx, flow, setter, layout_path, save_id, control_id)
    settings = routes._current_settings(ctx, 8)["menu"]
    original_settings = settings | {KEY: setter["start_save_before"]}
    if (settings[KEY] != [1, 0] or original_settings[KEY] not in ([1, 0], [0, 1])
            or settings["practice_cpu"] not in ([1, 0], [0, 1])):
        raise RuntimeError("Cold reader must start from the actually retained Off setting")
    changes = {KEY: ([1, 0],)}
    load_started = False
    try:
        with common.take(ctx, "cold-btt-read-actual-saved-course-and-bound-poses", data, cap=205) as cue:
            changes["practice_cpu"] = ([0, 1],)
            data["cpu_present"] = common.configure_settings(ctx, {"practice_cpu": [0, 1]})
            cue(f"Fresh native boot. Load {setter['owned_layout']['layout']['name']} with {control_id} bound.")
            data["off_away"] = displace(ctx, saves[save_id]["save"])
            if flow.bound() != control_id:
                raise RuntimeError("The comparison Save binding changed before course Load")
            flow.checked_file(save_path(save_id), saves[save_id]["sha256"])
            flow.checked_file(save_path(control_id), saves[control_id]["sha256"])
            load_started = True
            terrain.load_saved_course(ctx, setter["owned_layout"], data, cue)
            if flow.bound() != save_id:
                raise RuntimeError("The native course Load did not switch binding from the comparison save to the course save")
            data["loaded_binding"] = flow.bound()
            data["start_off"] = one.enter_ready(ctx, 1)
            data["off_after"] = position(ctx)
            data["off_preserved"] = preserved(data["off_away"]["after"], data["off_after"])
            data["off_still"] = common.still(ctx, "cold-off-stays-displaced")
            common.stop(ctx)
            changes[KEY] = ([1, 0], [0, 1])
            data["on"] = config(ctx, True)
            data["on_away"] = displace(ctx, saves[save_id]["save"])
            cue("Start again with Start from save state On. Both fighters must return to the saved native pair.")
            data["start_on"] = one.enter_ready(ctx, 1)
            data["on_after"], data["pose_residuals"] = await_restore(ctx, saves[save_id]["save"])
            data["on_still"] = common.still(ctx, "cold-on-restored-two-native-fighters")
            after = checked_saves(flow, (save_id, control_id), setter["save_digests"])
            data["files_after"] = {name: value["sha256"] for name, value in after.items()}
            if flow.io.observed_file(ctx, "save_states.json") != numbered:
                raise RuntimeError("Native cold read modified the numbered Save file")
            data["visual_to_verify"] = ["Exact named course loads with both original paths and both colors intact.",
                                         "Off keeps P1 displaced. On restores the bound fighter pair."]
    except BaseException as failure:
        try:
            cleanup(ctx, flow, data, original_settings, changes, stop=load_started)
        except Exception as error:
            failure.add_note(f"Cold BTT state awaits terminal checkout: {error}")
        raise
    else:
        cleanup(ctx, flow, data, original_settings, changes, stop=load_started)
    finally:
        common.save(ctx, "cold-btt-read", data)
    return data
