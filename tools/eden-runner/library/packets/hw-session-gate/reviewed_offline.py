"""Release proof boundaries for the byte-exact reviewed offline Smash row."""

from contextlib import contextmanager
import json
from pathlib import Path
import sys
import time
from types import FunctionType

sys.path.insert(0, str(Path(__file__).resolve().parent))

from console_fixtures import session_root
from ldn_admission import _write_once
import local_smash_route as stock
import offline_session as shared
import stock_d_rules as rules


def bind(function, **dependencies):
    """Use the reviewed code with explicit per-call dependencies, without changing its module."""
    if not dependencies.keys() <= function.__globals__.keys():
        raise RuntimeError("Reviewed stock dependency contract changed")
    bound = FunctionType(function.__code__, {**function.__globals__, **dependencies},
                         function.__name__, function.__defaults__, function.__closure__)
    bound.__kwdefaults__ = function.__kwdefaults__
    return bound


class RecorderWithheld(RuntimeError):
    pass


def _visible_guest_without_keyboard(nodes):
    """Check the untargeted visible tree, including the renderer and its window."""
    if not isinstance(nodes, list):
        return False
    objects = {}
    windows = set()
    guest_visible = False
    for node in nodes:
        if not isinstance(node, dict):
            return False
        ident, kind, visible = node.get("id"), node.get("class"), node.get("visible")
        if (not isinstance(ident, str) or not ident.strip() or ident in objects
                or not isinstance(kind, str) or not kind.strip() or kind != kind.strip()
                or not isinstance(visible, bool) or kind == "QtSoftwareKeyboardDialog"):
            return False
        # Widgets and shortcuts carry a window. Actions instead report their associated objects.
        if "window" not in node and not isinstance(node.get("associated"), list):
            return False
        # Only an ownerless shortcut can be hidden in a visible-only reply.
        if not visible and not (node.get("window") == "" and isinstance(node.get("autorepeat"), bool)):
            return False
        objects[ident] = node
        if visible and ("window" in node or kind == "GRenderWindow"):
            window = node.get("window")
            if not isinstance(window, str) or not window:
                return False
            windows.add(window)
            if kind == "GRenderWindow":
                guest_visible = True
    # A visible widget whose window is missing could belong to an omitted dialog.
    return guest_visible and all(window in objects and objects[window]["visible"]
                                 and objects[window].get("window") == window for window in windows)


class StockRecorder:
    def __init__(self, ctx):
        self.ctx = ctx

    def __getattr__(self, name):
        return getattr(self.ctx, name)

    def call(self, method, params, *args, **kwargs):
        if method.startswith("recording."):
            try:
                status = self.ctx.call("status", {})
                nodes = self.ctx.call("ui.tree", {"visible_only": True})
            except (RuntimeError, OSError, ValueError) as error:
                raise RecorderWithheld(f"{method} withheld: cannot read Qt status or visible tree") from error
            if (not isinstance(status, dict) or status.get("modal") is not False
                    or not _visible_guest_without_keyboard(nodes)):
                raise RecorderWithheld(f"{method} withheld without a verified non-modal stock guest")
        return self.ctx.call(method, params, *args, **kwargs)


@contextmanager
def protected_take(ctx, name, cap):
    recorder = ctx if stock.routes.on_switch(ctx) else StockRecorder(ctx)
    witness = None
    try:
        with shared.take(recorder, name, cap) as cue:
            try:
                yield cue
            except BaseException as failure:
                witness = failure
                raise
    except RecorderWithheld as stop:
        shared.save(ctx, name + "-recorder-withheld",
                    {"reason": str(stop), "original_failure": repr(witness) if witness else None})
        if witness is not None and witness is not stop:
            raise witness from stop
        raise


class ReviewedRoute(stock.LocalSmashRoute):
    """Keep the reviewed rules editor, match sequence and durable recovery."""

    def __init__(self, ctx, cue):
        super().__init__(ctx, cue)
        self.roster_before = None
        self.roster_after = None
        self.roster_index = None
        self.roster_previous = None
        self.roster_observed = None

    @property
    def baseline_path(self):
        return session_root(self.ctx.runner) / "local-smash-full-ruleset-baseline.json"

    @property
    def refusal_path(self):
        return session_root(self.ctx.runner) / "local-smash-ruleset-custody-stop.json"

    def _keyboard(self, preset):
        if stock.routes.on_switch(self.ctx):
            return super()._keyboard(preset)
        phase = "restore" if self.winners or self.recovering else "edit"
        rules.confirm_name(self.ctx, preset, self.end, stock.routes._save,
                           receipt="rules-name-" + phase)
        grace = rules.ready_for_recording(self.ctx, self.end)
        stock.routes._save(self.ctx, "rules-name-grace-" + phase, grace)

    def _challenge(self, name, *args, **kwargs):
        if name == "original-preset-for-stage":
            self.roster_before = self._walk_rulesets("before")
        elif name == "reopen-restored-preset":
            self.roster_after = self._check_restore_roster("after")
        elif name == "restore-preset":
            screens, actions, expected = args
            edited = self._read_ruleset_receipt()["edited"]
            expected = {**expected, **{k: edited[k] for k in ("preset", "style", "stocks", "clock")}}
            with self._record_refusal("written-card-values"):
                return super()._challenge(name, screens, actions, expected, **kwargs)
        elif name == "restore-hazards":
            edited = self._read_ruleset_receipt()["edited"]
            observer = bind(stock.LocalSmashRoute._challenge, confirm_answer=self._confirm_inspection)
            with self._record_refusal("written-hazards"):
                observer(self, "inspect-written-hazards", ("rules",), ("observe",), {"hazards": edited["hazards"]},
                         navigation=("up", "down", "a", "observe"), rule_editor=True)
        return super()._challenge(name, *args, **kwargs)

    @staticmethod
    def _confirm_inspection(request, answer, actions, witness, expected):
        facts = stock.confirm_answer(request, answer, actions, witness, expected)
        if answer["press"] == "a" and answer["facts"].get("focus") not in ("Edit", "Advanced Rules"):
            raise RuntimeError("Rules inspection can open only Edit or Advanced Rules")
        return facts

    def _check_restore_roster(self, phase):
        with self._record_refusal(phase):
            current = self._read("rules", qualified_menu=True)
            self._walk_to_top(current)
            return self._walk_rulesets(phase)

    @contextmanager
    def _record_refusal(self, phase):
        try:
            yield
        except RuntimeError as failure:
            record = {"boot": self.boot, "phase": phase, "error": str(failure), "focus": self.rules_focus}
            _write_once(self.refusal_path, record)
            stock.routes._save(self.ctx, "ruleset-custody-stop", record)
            raise

    def _ui(self, io, screens, *, after=None, ready=False, rule_editor=False, qualified_menu=False):
        if self.roster_index is None:
            return super()._ui(io, screens, after=after, ready=ready, rule_editor=rule_editor,
                               qualified_menu=qualified_menu)
        previous = after or self.roster_previous
        while time.monotonic() < self.end:
            current = super()._ui(io, screens, after=previous, qualified_menu=True)
            card = rules.native_rule_card(current.values)
            if card is None:
                previous = current
                continue
            if card["index"] == self.roster_index:
                self.roster_observed = current
                return current
            if (after is not None or self.roster_previous is None
                    or card != rules.native_rule_card(self.roster_previous.values)):
                raise RuntimeError("Stock Rules walk skipped or changed its current native card")
            previous = current
        raise RuntimeError("Stock Rules roster reached its original leg deadline")

    def _walk_rulesets(self, phase):
        baseline = self.roster_before
        if phase != "before" and baseline is None:
            raise RuntimeError("ruleset NOT restored: missing complete native baseline roster")
        proof = {"cards": [], "walk": [], "return": []}
        walk = bind(stock.LocalSmashRoute._challenge, confirm_answer=self._confirm_card_answer)
        first = {"focus": self.rules_focus["id"], "index": int(self.rules_focus["index"]),
                 "label": self.rules_focus["label"]}
        while True:
            self.roster_index = len(proof["cards"]) + 1
            try:
                step = self.roster_index
                preset = first["label"] if step == 1 and phase == "before" else None
                facts = walk(self, f"ruleset-roster-{phase}-{step:02d}", ("rules",),
                             ("down", "observe"), {"preset": preset, "edge": "top" if step == 1 else None},
                             navigation=("observe",), preset_focus=False)
                at = self.roster_observed
                card = rules.native_rule_card(at.values)
                if step == 1 and phase == "before" and card != first:
                    raise RuntimeError("ruleset NOT restored: selected original card changed")
                proof["cards"].append(card)
                proof["walk"].append({"card": card, "edge": facts["edge"], "ui": stock.sample(at)})
                self.roster_previous = at
            finally:
                self.roster_index = None
                self.roster_observed = None
            if facts["edge"] == "bottom":
                break
        proof["terminal_index"] = proof["cards"][-1]["index"]
        stock.routes._save(self.ctx, "ruleset-observed-roster-" + phase, proof)
        if baseline is None:
            rules.qualified_roster(proof["cards"])
        else:
            old = baseline["cards"]
            live = proof["cards"]
            differences = []
            for i in range(max(len(old), len(live))):
                before = old[i] if i < len(old) else None
                now = live[i] if i < len(live) else None
                if before != now:
                    differences.append({"index": i + 1, "before": before, "live": now})
            if differences:
                stock.routes._save(self.ctx, "ruleset-roster-differences-" + phase, differences)
            owned = [card for card in live if card["label"].casefold() == first["label"].casefold()
                     or card["focus"] == first["focus"]]
            if owned != [first]:
                raise RuntimeError("ruleset NOT restored: owned card missing, moved, renamed or duplicated")
            if phase == "after" and differences:
                raise RuntimeError(f"ruleset NOT restored: other Rules cards changed: {differences!r}")

        io = stock.routes.BridgePickerIO(self.ctx)
        try:
            current = self._ui(io, ("rules",), after=at, qualified_menu=True)
            card = rules.native_rule_card(current.values)
            if card != proof["cards"][-1]:
                raise RuntimeError("Stock Rules terminal card changed before returning")
            for expected in reversed(proof["cards"][:-1]):
                self.ctx.check_stop()
                if time.monotonic() >= self.end:
                    raise RuntimeError("Stock Rules roster expired before returning to the original card")
                start = current
                self.ctx.press("up", 105)
                while time.monotonic() < self.end:
                    current = self._ui(io, ("rules",), after=current, qualified_menu=True)
                    new = rules.native_rule_card(current.values)
                    if new == expected:
                        proof["return"].append({"from": stock.sample(start), "arrived": stock.sample(current)})
                        card = new
                        break
                    if new is not None and new != card:
                        raise RuntimeError("Stock Rules return skipped or changed a native card")
                else:
                    raise RuntimeError("Stock Rules return expired before a native predecessor")
        finally:
            self.roster_previous = None
            io.cursor.close()
        proof["returned"] = stock.sample(current)
        return stock.routes._save(self.ctx, "ruleset-full-roster-" + phase, proof)

    def _confirm_card_answer(self, request, answer, actions, witness, expected):
        facts = stock.confirm_answer(request, answer, actions, witness, expected)
        if witness is not None:
            rules.walk_step(request["ui"]["values"], facts, answer["press"], self.roster_index)
        return facts

    def _reserve_ruleset(self):
        if self.roster_before is None:
            raise RuntimeError("Ruleset edit needs the complete pre-edit native roster")
        _write_once(self.baseline_path, {"boot": self.boot, "focus": self.rules_focus,
                                        "roster": self.roster_before})
        super()._reserve_ruleset()

    def _restore_rules(self, current, *, recovery=False):
        if self.refusal_path.exists() or self.refusal_path.is_symlink():
            raise RuntimeError("ruleset NOT restored: retain original native roster refusal; manual cleanup needs approval")
        if self.baseline_path.is_symlink() or not self.baseline_path.is_file():
            raise RuntimeError("ruleset NOT restored: durable original native roster missing")
        baseline = json.loads(self.baseline_path.read_bytes())
        if (baseline["boot"] != self.boot or baseline["focus"] != self.rules_focus
                or current.clock[0] != self.boot):
            raise RuntimeError("ruleset NOT restored: durable native roster belongs to a different boot or card")
        self.roster_before = baseline["roster"]
        rules.qualified_roster(self.roster_before["cards"])
        if current.values["screen"] == "stage_select":
            expected = {"clock": self.original["clock"]}
            if not recovery:
                expected["stocks"] = 1
            self._challenge("back-to-rules", ("stage_select",), ("b",), expected, navigation=("observe",))
        self._check_restore_roster("before-restore")
        super()._restore_rules(self._read("rules", qualified_menu=True), recovery=recovery)

    def _walk_to_top(self, current):
        card = rules.native_rule_card(current.values)
        if card is None:
            raise RuntimeError("ruleset NOT restored: expected a native Rules chooser card")
        io = stock.routes.BridgePickerIO(self.ctx)
        try:
            while card["index"] > 1:
                self.ctx.check_stop()
                if time.monotonic() >= self.end:
                    raise RuntimeError("Rules census expired before the top of the roster")
                self.ctx.press("up", 105)
                while time.monotonic() < self.end:
                    current = self._ui(io, ("rules",), after=current, qualified_menu=True)
                    seen = rules.native_rule_card(current.values)
                    if seen == card or seen is None:
                        continue
                    if seen["index"] != card["index"] - 1:
                        raise RuntimeError("Rules census skipped a card on its way to the top")
                    card = seen
                    break
                else:
                    raise RuntimeError("Rules census could not reach the preceding native card")
        finally:
            io.cursor.close()

    def _mark_ruleset_restored(self, banner, hazards):
        if self.roster_after is None:
            raise RuntimeError("ruleset NOT restored: missing full after roster")
        rules.match_roster(self.roster_before["cards"], self.roster_after["cards"])
        stock.routes._save(self.ctx, "ruleset-restoration", {"status": "restored", "boot": self.boot,
                           "original": self._read_ruleset_receipt()["original"],
                           "before": self.roster_before, "after": self.roster_after,
                           "stage": banner, "rules": hazards})
        super()._mark_ruleset_restored(banner, hazards)


def leave_training(ctx):
    from session_fixture import leave

    exit_receipt = leave(ctx)
    main = shared.observe(ctx, "ssbu.ui", {"screen": "main_menu", "screen.layer": "top", "input.owner": "native"})
    if main.clock[0] != exit_receipt["boot"] or not stock.routes._main_top(main):
        raise RuntimeError("Expected fresh stock Main on the boot that left Training")


def run(ctx, *, qualify_main=None, **witnesses):
    """The shared pending recovery runs before the new match-body qualification."""
    def row_body(*args):
        if qualify_main is None:
            leave_training(ctx)
        else:
            qualify_main()
        return body(*args)

    body = bind(shared._run, take=protected_take)
    run_row = bind(shared.run, LocalSmashRoute=ReviewedRoute, _run=row_body)
    return run_row(ctx, **witnesses)
