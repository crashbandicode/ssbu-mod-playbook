"""Attended stock Smash navigation for the session-gate row; the runner drives the pad."""
import hashlib
import json
import re
from pathlib import Path
import time
import uuid

from console_fixtures import session_root
from ldn_admission import _write_once
import native_picker
from physical_bridge import atomic_json
import routes
from session_discard import wait_battle


RULESET_RECEIPT = "local-smash-ruleset-recovery.json"
RULESET_PENDING = ("pending", "not_restored")
RULE_EDITOR_FACTS = {"screen": "Rules editor"}
RULE_KEYS = ("up", "down", "left", "right", "a", "b", "x")
STICKS = {"stick-left": (-.8, 0, 140), "stick-right": (.8, 0, 140),
          "stick-up": (0, .8, 140), "stick-down": (0, -.8, 140),
          "css-left-long": (-1, 0, 440), "css-down-left": (-.95, -.23, 280)}
FIELDS = ("screen", "screen.context", "screen.tab", "screen.layer", "focus", "focus.id",
          "focus.index", "focus.label", "focus.source", "input.owner", "dialog")
TILES = ("screen", "name", "form", "local.token", "cpu.token", "cpu.placed.at", "settled")


def one_stock(state, stage, pair=None):
    scene, fighters = state.get("scene", {}), state.get("fighters", {})
    return (scene.get("class") == "local_vs" and scene.get("ldn") in ("none", "off")
            and scene.get("netplay") is False and scene.get("battle") is True and scene.get("init") is True
            and state.get("stage") == stage and set(fighters) == {0, 1}
            and all(fighters[i].get("stock") == 1 and fighters[i].get("dead") == 0
                    and type(fighters[i].get("kind")) is int for i in (0, 1))
            and (pair is None or tuple(fighters[i]["kind"] for i in (0, 1)) == pair))


def confirm_answer(challenge, answer, actions, witness, expected):
    if (not isinstance(answer, dict) or answer.get("id") != challenge["id"]
            or answer.get("sha256") != challenge["sha256"] or answer.get("press") not in actions
            or not isinstance(answer.get("description"), str) or not answer["description"].strip()
            or answer.get("witness") != witness):
        raise RuntimeError("Reply must describe this exact still and choose an offered input and witness")
    facts = answer.get("facts", {})
    if not isinstance(facts, dict):
        raise RuntimeError("Visual facts must be an object")
    for key, value in expected.items():
        observed = facts.get(key)
        if value is None:
            if not isinstance(observed, str) or not observed.strip() or observed == "unknown":
                raise RuntimeError(f"Read {key} from the current picture")
        elif type(observed) is not type(value) or observed != value:
            raise RuntimeError(f"The picture must confirm {key}={value!r}, received {observed!r}")
    return {key: facts[key] for key in expected}


class ReadyReadTimeout(RuntimeError):
    """The passive Ready request expired without receiving a provider fence."""


def provider_read(io, provider, cap, *, ready=False):
    connection = io.connection
    try:
        return io.read(provider, cap)
    except (TimeoutError, RuntimeError) as error:
        reason = (rf"no fenced bridge reply for state {re.escape(provider)}: "
                  r"(?:(?:taken from the spool; )?no bridge log lines observed in [0-9.]+ s"
                  r"|[0-9]+ bridge log lines arrived, none a providers fence)")
        if ready and io.connection == connection and (
                isinstance(error, TimeoutError) or re.fullmatch(reason, str(error))):
            raise ReadyReadTimeout(str(error)) from error
        raise


def check_tile(fields, use, facts):
    if use == "ready-retry":
        if any(fields.get(key) != value for key, value in (
                ("screen", "css"), ("local.token", "placed"), ("cpu.token", "placed"))):
            raise RuntimeError("Ready retry requires native CSS and both tokens placed")
        return
    if use == "stage":
        expected = {"name": facts["stage"], "form": facts["form"], "settled": "1"}
    elif use == "css":
        expected = {"local.token": "placed", "cpu.token": "placed"}
    else:
        return
    for key, value in expected.items():
        if fields.get(key) not in (None, "", "unknown", value):
            raise RuntimeError(f"The attended {use} observation contradicts native {key}={fields[key]}")


def sample(data):
    return {"clock": data.clock, "values": data.values}


class LocalSmashRoute:
    def __init__(self, ctx, cue):
        self.ctx, self.cue = ctx, cue
        self.folder = Path(ctx.row_dir)
        self.n = max((int(path.stem.rsplit("-", 1)[1]) for path in self.folder.glob("stock-observation-*.json")
                      if path.stem.rsplit("-", 1)[1].isdigit()), default=0)
        self.boot = None
        self.recovering = False
        self.original = {}
        self.rules_focus = None
        self.pair = None
        self.winners = []
        self.events = []

    def _begin(self, cap=400):
        self.end = time.monotonic() + cap
        self.limit = self.n + 40

    @property
    def ruleset_path(self):
        return session_root(self.ctx.runner) / RULESET_RECEIPT

    def _read_ruleset_receipt(self):
        path = self.ruleset_path
        if path.is_symlink():
            raise RuntimeError("Unexpected ruleset recovery receipt link")
        return json.loads(path.read_bytes()) if path.is_file() else None

    def _write_ruleset_receipt(self, receipt):
        atomic_json(self.ruleset_path, receipt)
        atomic_json(self.folder / RULESET_RECEIPT, receipt)

    def _reserve_ruleset(self):
        original = {key: self.original[key] for key in ("preset", "style", "stocks", "clock", "hazards", "stage", "form")}
        if not self.boot or not self.rules_focus:
            raise RuntimeError("Ruleset edit needs the original preset focus on an owned boot")
        edited = {**original, "stocks": 1, "hazards": "On", "stage": "Smashville", "form": "normal"}
        receipt = {"boot": self.boot, "status": "pending", "original": original, "edited": edited,
                   "focus": self.rules_focus}
        try:
            _write_once(self.ruleset_path, receipt)
        except FileExistsError as error:
            raise RuntimeError("Ruleset edit already reserved for this claimed boot") from error
        if self.folder != self.ruleset_path.parent:
            atomic_json(self.folder / RULESET_RECEIPT, receipt)
        atomic_json(self.folder / "original-local-smash-settings.json", original)

    def _mark_ruleset_restored(self, banner, hazards):
        receipt = self._read_ruleset_receipt()
        if receipt is None or receipt["boot"] != self.boot or receipt["status"] not in RULESET_PENDING:
            raise RuntimeError("No pending original ruleset for this boot")
        self._write_ruleset_receipt({**receipt, "status": "restored", "readback": {"stage": banner, "rules": hazards}})

    def recover_ruleset(self, failure):
        receipt = self._read_ruleset_receipt()
        if receipt is None or receipt["status"] not in RULESET_PENDING:
            return False
        original = receipt["original"]
        steps = (f"On the controller, return to local Smash Rules, highlight {original['preset']!r}, press X to edit it, "
                 f"set {original['style']} {original['stocks']}, time {original['clock']} and Advanced Rules "
                 f"Stage Hazards {original['hazards']}. Select Save and confirm its unchanged name. "
                 f"Reopen the preset to check the saved values, then return its stage cursor to "
                 f"{original['stage']} ({original['form']}).")
        self.recovering = True
        self.boot = receipt["boot"]
        self.original.update(original)
        self.rules_focus = receipt.get("focus")
        try:
            if not isinstance(self.rules_focus, dict) or self.rules_focus.get("label") != original["preset"]:
                raise RuntimeError("Ruleset recovery receipt has no matching original native preset focus")
            self._begin(cap=180)
            current = self._read("stage_select", "rules")
            self._restore_rules(current, recovery=True)
        except Exception as error:
            message = f"ruleset NOT restored. Original values {json.dumps(original, sort_keys=True)}. {steps}"
            self._write_ruleset_receipt({**receipt, "status": "not_restored", "failure": repr(failure),
                                         "recovery_error": repr(error), "message": message})
            raise RuntimeError(f"{message} Recovery: {error!r}. Original row failure: {failure!r}") from failure
        finally:
            self.recovering = False
        return True

    def _ui(self, io, screens, *, after=None, ready=False, rule_editor=False, qualified_menu=False):
        until = min(self.end, time.monotonic() + 15)
        while time.monotonic() < until:
            self.ctx.check_stop()
            data = provider_read(io, native_picker.UI, until - time.monotonic(), ready=ready)
            if self.boot is None:
                self.boot = data.clock[0]
            if (data.clock[0] != self.boot or data.block["filtered"] or data.block["schema"] != "ssbu.ui/1"):
                raise RuntimeError("Stock observation lost the original bridge boot or full UI provider")
            if after is not None:
                native_picker.same_epoch(after, data, in_flight=True)
                if data.clock[1] <= after.clock[1] or data.clock[2] <= after.clock[2]:
                    continue
            v = data.values
            if any(word in str(v.get(k, "")).lower() for word in ("online", "wireless")
                   for k in ("screen", "screen.context", "focus", "screen.tab")):
                raise RuntimeError("Stock route left local Smash")
            if v.get("screen") not in screens:
                continue
            if v["screen"] in ("stage_select", "css.smash", "rules") and v.get("screen.context") not in ("smash", "unknown"):
                continue
            if v["screen"] != "unknown" and v.get("observation.active") != "yes":
                continue
            if rule_editor:
                # Native ownership is reported in the chooser, then disappears inside the editor.
                # Editor input also requires a separate attended witness of the current editor view.
                if (v["screen"] != "rules" or v.get("screen.context") != "smash"
                        or v.get("focus.source") != "unknown"
                        or v.get("input.owner") != "unknown" or v.get("dialog") != "unknown"):
                    continue
            elif (self.recovering or qualified_menu) and v["screen"] in ("rules", "stage_select") and (
                    v.get("screen.context") != "smash" or v.get("input.owner") != "native"
                    or v.get("dialog") != "none"):
                continue
            return data
        raise RuntimeError(f"Did not observe {screens} on this boot")

    def _tile(self, io, ui, *, ready=False):
        if ui.values["screen"] not in ("stage_select", "css.smash"):
            return {}
        try:
            tile = provider_read(io, native_picker.TILE, 2, ready=ready)
        except TimeoutError:
            if io.connection != ui.connection:
                raise RuntimeError("Tile observation lost the native UI connection")
            return {}
        native_picker.same_epoch(ui, tile, in_flight=True)
        screen = "sss" if ui.values["screen"] == "stage_select" else "css"
        if tile.values.get("screen") not in (screen, "unknown"):
            raise RuntimeError("Native tile and UI screens disagree")
        if tile.block["filtered"] or tile.block["schema"] != "tile.cursor/1":
            raise RuntimeError("Unexpected tile provider")
        return {k: tile.values[k] for k in TILES if tile.values.get(k) not in (None, "", "unknown")}

    def _preset_focus(self, data):
        v = data.values
        label, index, focus_id = (v.get("focus.label"), v.get("focus.index"), v.get("focus.id", ""))
        if (v.get("screen") != "rules" or v.get("screen.context") != "smash"
                or v.get("focus.source") != "native" or v.get("input.owner") != "native"
                or v.get("dialog") != "none" or not focus_id.startswith("ruleset_")
                or label in (None, "", "unknown") or re.fullmatch(r"[0-9]+", index or "") is None):
            raise RuntimeError("Expected the positively identified native local Smash Rules chooser")
        # The native id is derived from the title. The active scroll index distinguishes same-title rows.
        focus = {"id": focus_id, "index": index, "label": label}
        if self.rules_focus is not None and focus != self.rules_focus:
            raise RuntimeError("The focused native Rules preset differs from the witnessed original")
        return focus

    def _challenge(self, name, screens, actions, expected, *, navigation=(), tile_use=None,
                   on_pre_start=None, preset_focus=False, rule_editor=False):
        """A reply with no witness permits one listed movement; a witness resolves the checkpoint."""
        ready = name == "ready-local-seats"
        retry = tile_use == "ready-retry"
        io = routes.BridgePickerIO(self.ctx)
        try:
            while self.n < self.limit and time.monotonic() < self.end:
                self.n += 1
                ui_options = {"ready": ready}
                if rule_editor:
                    ui_options["rule_editor"] = True
                if preset_focus:
                    ui_options["qualified_menu"] = True
                before = self._ui(io, screens, **ui_options)
                required = expected
                if preset_focus:
                    required = {**expected, "preset": self._preset_focus(before)["label"]}
                if rule_editor:
                    required = {**expected, **RULE_EDITOR_FACTS}
                tiles = self._tile(io, before, ready=ready)
                if retry:
                    if (before.values.get("screen.context") != "smash" or before.values.get("input.owner") != "native"
                            or before.values.get("dialog") != "none"):
                        raise RuntimeError("Ready retry requires the current native local CSS without a dialog")
                    check_tile(tiles, tile_use, {})
                shot = self.ctx.shot(f"stock-step-{self.n:02d}")
                statuses = ("fresh", "same") if retry else ("fresh", "same", "unverified")
                if shot.parent != self.folder or self.ctx.runner.still_records.get(str(shot), {}).get("status") not in statuses:
                    raise RuntimeError("No current native still in this row")
                with shot.open("rb") as stream:
                    sha = hashlib.file_digest(stream, "sha256").hexdigest()
                request = {"id":uuid.uuid4().hex, "index":self.n, "still":shot.name, "sha256":sha,
                           "ui":sample(before), "tile":tiles, "witness":name, "required_facts":required,
                           "witness_actions":actions, "navigation_actions":navigation}
                if rule_editor:
                    request["navigation_facts"] = RULE_EDITOR_FACTS
                routes._save(self.ctx, f"stock-observation-{self.n:02d}", request)
                reply = self.folder / f"stock-response-{self.n:02d}.json"
                until = min(self.end, time.monotonic() + 32)
                while not reply.is_file() and time.monotonic() < until:
                    self.ctx.check_stop()
                    time.sleep(.15)
                if reply.is_symlink() or not reply.is_file() or time.monotonic() >= until:
                    raise RuntimeError(f"No timely owned response to {name}")
                answer = json.loads(reply.read_bytes())
                witnessed = answer.get("witness") == name
                facts = confirm_answer(request, answer, actions if witnessed else navigation,
                                       name if witnessed else None,
                                       required if witnessed else request.get("navigation_facts", {}))
                if ready and witnessed:
                    self.ready_seats = {key: facts[key] for key in ("p1", "cpu", "cpu_level") if key in facts}
                recheck = self._ui(io, screens, after=before, **ui_options)
                if any(before.values.get(k) != recheck.values.get(k) for k in FIELDS):
                    raise RuntimeError("Stock UI changed after the still; input withheld")
                fresh_tiles = self._tile(io, recheck, ready=ready)
                if any(fresh_tiles.get(k) != v for k,v in tiles.items()):
                    raise RuntimeError("Picker moved after the still; input withheld")
                if witnessed:
                    check_tile(fresh_tiles, tile_use, facts)
                    self.cue(name)
                self.events.append({"observation":request,"response":answer,"before_press":sample(recheck),
                                    "tile_before_press":fresh_tiles})
                routes._save(self.ctx, "local-smash-navigation", self.events)
                if time.monotonic() >= until:
                    raise RuntimeError("Attended input expired")
                self.ctx.check_stop()
                key = answer["press"]
                if witnessed and name == "ready-local-seats" and on_pre_start is not None:
                    try:
                        on_pre_start(recheck)
                    except ReadyReadTimeout as error:
                        raise RuntimeError("Pre-Start observer failed") from error
                    self.ctx.check_stop()
                    if time.monotonic() >= until:
                        raise RuntimeError("Ready confirmation expired during the pre-Start observation")
                if key in STICKS:
                    x, y, duration = STICKS[key]
                    self.ctx.stick(x, y, ms=duration)
                elif key != "observe":
                    if ready and key == "plus":
                        intent = {"id": request["id"], "boot": recheck.clock[0], "bout": len(self.winners) + 1,
                                  "press": key, "milliseconds": 105, "request": request, "answer": answer,
                                  "before_press": sample(recheck), "tile_before_press": fresh_tiles}
                        self._reserve(recheck.clock[0], "start", intent)
                    self.ctx.press(key, 105)
                if witnessed:
                    return {key: facts[key] for key in expected}
            raise RuntimeError(f"Attended navigation did not reach {name}")
        finally:
            io.cursor.close()

    def _read(self, *screens, qualified_menu=False):
        io = routes.BridgePickerIO(self.ctx)
        try:
            return self._ui(io, screens, qualified_menu=qualified_menu)
        finally:
            io.cursor.close()

    def _from_main(self):
        current = self._read("main_menu")
        tab = current.values.get("screen.tab")
        if not routes._main_top(current):
            raise RuntimeError("Expected stock Main top-level tab")
        if tab == "games_and_more":
            routes.main_menu_step(self.ctx, "down", tab, "vault")
            tab = "vault"
        if tab == "vault":
            routes.main_menu_step(self.ctx, "left", tab, "smash")
        current = self._read("main_menu")
        if not routes._fields_match(current, routes._main_tab("smash")):
            raise RuntimeError("Stock Smash tab has not been selected")
        self.ctx.press("a", 105)
        io = routes.BridgePickerIO(self.ctx)
        try:
            until = min(self.end, time.monotonic() + 15)
            while time.monotonic() < until:
                entry = self._ui(io, ("main_menu",))
                if all(entry.values.get(k) == v for k,v in {"screen.layer":"submenu", "screen.tab":"smash",
                        "focus":"main_menu.submenu.smash", "input.owner":"native", "focus.source":"native"}.items()):
                    self.ctx.press("a", 105)
                    return
            raise RuntimeError("Could not confirm the ordinary Smash submenu tile")
        finally:
            io.cursor.close()


    def _keyboard(self, preset):
        """Confirm only the unchanged preset name. Eden exposes this native applet independently."""
        if routes.on_switch(self.ctx):
            self._challenge("prefilled-rule-name", ("rules", "unknown"), ("plus",), {"preset":preset},
                            navigation=("observe",))
            return
        until = time.monotonic() + 4
        while time.monotonic() < until:
            nodes = self.ctx.call("ui.tree", {"target":"QtSoftwareKeyboardDialog", "visible_only":True})
            dialogs = [n for n in nodes or [] if n.get("class") == "QtSoftwareKeyboardDialog" and n.get("visible")]
            if dialogs:
                break
            self.ctx.check_stop()
            time.sleep(.15)
        if len(dialogs) != 1:
            raise RuntimeError("Rules Save did not open its native naming applet")
        dialog = dialogs[0]
        contents = [n for n in nodes if n.get("name") == "text_edit_osk" and n.get("visible")
                    and n.get("window") == dialog.get("id")]
        if (not dialog.get("enabled") or not dialog.get("modality") or not dialog.get("id")
                or dialog.get("window") != dialog["id"] or not dialog.get("properties", {}).get("isActiveWindow", {}).get("value")
                or len(contents) != 1 or contents[0].get("properties", {}).get("plainText", {}).get("value") != preset):
            raise RuntimeError("Stock Rules keyboard does not contain the original preset name")
        self.cue("confirm-prefilled-preset")
        self.ctx.press("plus", 110)

    def _rules(self, first, *, recovery=False):
        phase = "edit" if first else "restore"
        state = self._read("rules", qualified_menu=True)
        label = self._preset_focus(state)["label"]
        fields = {"preset": label, "style": "Stock", "clock": self.original["clock"]}
        if not recovery:
            fields["stocks"] = 3 if first else 1
        preset = self._challenge(phase+"-preset", ("rules",), ("x",), fields,
                                 navigation=("observe",), preset_focus=True)
        if first:
            self.original.update(preset)
        if first:
            # Read the untouched switch before changing any value. A only opens Edit or Advanced Rules.
            before = self._challenge("original-stage-hazards", ("rules",), ("observe",), {"hazards":None},
                                     navigation=("up","down","a","b","observe"), rule_editor=True)
            if before["hazards"] not in ("On", "Off"):
                raise RuntimeError("Original Stage Hazards must be read as On or Off")
            self.original.update(before)
            self._reserve_ruleset()
        desired = "On" if first else self.original["hazards"]
        self._challenge(phase+"-hazards", ("rules",), ("observe",), {"hazards":desired},
                        navigation=RULE_KEYS+("observe",), rule_editor=True)
        count = 1 if first else 3
        self._challenge(phase+"-stock", ("rules",), ("observe",), {"style":"Stock","stocks":count,"clock":preset["clock"]},
                        navigation=RULE_KEYS+("observe",), rule_editor=True)
        self._challenge(phase+"-save", ("rules",), ("a",), {"focus":"Save"},
                        navigation=("up","down","left","right","b","observe"), rule_editor=True)
        self._keyboard(preset["preset"])
        next_screen = self._read("rules", "stage_select", qualified_menu=True).values["screen"]
        if next_screen == "rules":
            self._challenge(phase+"-select-saved-preset", ("rules",), ("a",),
                            {"preset":preset["preset"],"stocks":count,"clock":preset["clock"]},
                            navigation=("observe",), preset_focus=True)

    def _marker(self, boot, action):
        # A different row output can still address this same claimed guest and bout.
        identity = hashlib.sha256(str(boot).encode()).hexdigest()
        return session_root(self.ctx.runner) / f"stock-{identity}-bout-{len(self.winners)+1}-{action}.json"

    def _reserve(self, boot, action, record):
        try:
            _write_once(self._marker(boot, action), record)
        except FileExistsError as error:
            raise RuntimeError(f"Stock {action} already reserved for this boot and bout") from error

    def _ready(self, on_pre_start, on_ready_timeout):
        required = {key: self.original.get(key) for key in ("p1", "cpu", "cpu_level")}
        if self.boot and self._marker(self.boot, "start").exists():
            raise RuntimeError("Stock start already reserved for this boot and bout")
        self.ready_seats = {}
        args = ("ready-local-seats", ("css.smash",), ("plus",))
        try:
            return self._challenge(*args, required, navigation=("up", "down", "left", "right", "a", "b",
                                   "observe", *STICKS), tile_use="css", on_pre_start=on_pre_start)
        except ReadyReadTimeout as error:
            failure = {"id": uuid.uuid4().hex, "boot": self.boot, "bout": len(self.winners)+1,
                       "step": self.n, "error": str(error)}
            _write_once(self.folder / f"stock-ready-failure-{failure['id']}.json", failure)
            seats = {**required, **self.ready_seats}
            if (not self.boot or not all(seats.values()) or on_ready_timeout is None
                    or self._marker(self.boot, "start").exists() or self._marker(self.boot, "retry").exists()
                    or on_ready_timeout(failure.copy()) is not True):
                raise
        self._reserve(self.boot, "retry", failure)
        return self._challenge(*args, {**seats, "stocks": 1, "hazards": "On"}, navigation=(),
                               tile_use="ready-retry", on_pre_start=on_pre_start)

    def enter(self, first=True, *, on_pre_start=None, on_ready_timeout=None):
        if (first and self.pair is not None) or (not first and self.winners != [1]):
            raise RuntimeError("Expected first entry from Main or second entry after the CPU win")
        self._begin()
        if first:
            self._from_main()
            self.rules_focus = self._preset_focus(self._read("rules", qualified_menu=True))
            original = self._challenge("original-preset-for-stage", ("rules",), ("a",),
                                       {"preset":None, "style":"Stock", "stocks":3, "clock":None},
                                       navigation=("observe",), preset_focus=True)
            baseline = self._challenge("original-stage-cursor", ("stage_select",), ("b",),
                                       {"stage":None,"form":None}, navigation=("observe",), tile_use="stage")
            self.original.update({**original, **baseline})
            self._rules(True)
        self._challenge("one-stock-smashville", ("stage_select",), ("a",),
                        {"stage":"Smashville","form":"normal","stocks":1,"clock":self.original["clock"]},
                        navigation=("up","down","left","right","x","observe","stick-left","stick-right","stick-up","stick-down"),
                        tile_use="stage")
        if first:
            css_initial = self._challenge("initial-cpu-level", ("css.smash",), ("observe",),
                                          {"cpu_level":None}, navigation=("observe",))
            self.original.update(css_initial)
        css = self._ready(on_pre_start, on_ready_timeout)
        kinds = tuple(routes.fighter_entry(css[seat])["kind"] for seat in ("p1","cpu"))
        if first:
            self.original.update(css)
        elif kinds != self.pair:
            raise RuntimeError("The two confirmed CSS slots differ from the original match")
        stage = routes.stage_entry("Smashville")["id"]
        entry = wait_battle(self.ctx, lambda s: one_stock(s, stage, kinds), cap=60,
                                   every=.08)
        self.pair = kinds
        self.cue("live-local-one-stock")
        routes._save(self.ctx, "local-smash-entry-" + str(len(self.winners)+1), entry)
        return entry

    def results(self, winner):
        intended = [1, 0]
        if self.pair is None or len(self.winners) >= 2 or type(winner) is not int or winner != intended[len(self.winners)]:
            raise RuntimeError("Results must verify the CPU win first and the P1 win second")
        self._begin()
        screens = ("unknown","results")
        for name, fields in (
                ("winner-portrait", {"winner":winner}),
                ("placement-cards", {"first":winner,"second":1-winner}),
                ("ko-falls", {"winner":winner,"ko":1,"loser":1-winner,"falls":1}),
                ("detailed-results", {"details":True})):
            self._challenge(name, screens, ("a",), fields, navigation=("observe",))
        stage = self._read("stage_select")
        self.winners.append(winner)
        return routes._save(self.ctx, "local-smash-result-"+str(len(self.winners)),
                            {"winner":winner,"stage_select":sample(stage),"fighters":self.pair})

    def _restore_rules(self, current, *, recovery=False):
        if current.values["screen"] == "stage_select":
            expected = {"clock": self.original["clock"]}
            if not recovery:
                expected["stocks"] = 1
            self._challenge("back-to-rules", ("stage_select",), ("b",), expected, navigation=("observe",))
        else:
            self._preset_focus(current)
        if recovery:
            self._rules(False, recovery=True)
        else:
            self._rules(False)
        banner = self._challenge("restored-three-stock-banner", ("stage_select",), ("b",),
                        {"stocks":3, "clock":self.original["clock"], "stage":self.original["stage"],
                         "form":self.original["form"]}, navigation=("up","down","left","right","x",
                         "stick-left","stick-right","stick-up","stick-down","observe"), tile_use="stage")
        self._challenge("reopen-restored-preset", ("rules",), ("x",),
                        {"preset":self.original["preset"],"stocks":3, "clock":self.original["clock"]},
                        navigation=("observe",), preset_focus=True)
        hazards = self._challenge("restored-persisted-hazards", ("rules",), ("observe",),
                        {"hazards":self.original["hazards"]}, navigation=("up","down","a","b","observe"),
                        rule_editor=True)
        self._mark_ruleset_restored(banner, hazards)

    def restore(self):
        if self.winners != [1, 0]:
            raise RuntimeError("Restore requires both attended Results and the returned stage picker")
        self._begin()
        self._restore_rules(self._read("stage_select"))
        self._challenge("exit-restored-editor", ("rules",), ("b",), {},
                        navigation=("b","observe"), rule_editor=True)
        self._challenge("leave-restored-rules", ("rules",), ("b",), {"preset":self.original["preset"],"stocks":3},
                        navigation=("observe",), preset_focus=True)
        current = self._read("main_menu")
        if current.values.get("screen.layer") == "submenu":
            if (current.values.get("screen.tab") != "smash" or current.values.get("input.owner") != "native"
                    or current.values.get("focus.source") != "native"):
                raise RuntimeError("Return reached an unexpected stock submenu")
            self.ctx.press("b", 105)
        io = routes.BridgePickerIO(self.ctx)
        try:
            until = time.monotonic() + 15
            while time.monotonic() < until:
                current = self._ui(io, ("main_menu",))
                if routes._main_top(current):
                    self.cue("restored-stock-main")
                    return routes._save(self.ctx, "local-smash-restored", {"main":sample(current),
                                "original":self.original,"winners":self.winners})
            raise RuntimeError("The top-level stock Main focus was not verified")
        finally:
            io.cursor.close()
