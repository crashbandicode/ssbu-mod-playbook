"""Checked native Rules observations shared by the first bout and its restore leg."""

import time

from stock_qt_osk import wait_prefilled_stock_name


def ruleset_names(value, selected):
    if (type(value) is not list or not value
            or any(type(name) is not str or not name or name != name.strip()
                   or name.casefold() in {"unknown", "create ruleset", "create new ruleset"} for name in value)
            or len({name.casefold() for name in value}) != len(value)
            or type(selected) is not str or value.count(selected) != 1):
        raise RuntimeError("Need all visible rule-card names and a unique matching preset")
    return value


def rule_card(values, facts):
    id_ = values.get("focus.id", "")
    label = values.get("focus.label")
    index = values.get("focus.index")
    if (values.get("screen") != "rules" or values.get("screen.context") != "smash"
            or values.get("input.owner") != "native" or values.get("input.ready") != "yes"
            or values.get("focus.source") != "native" or values.get("dialog") != "none"
            or not id_.startswith("ruleset_") or type(index) is not str or not index.isascii()
            or not index.isdecimal() or label != facts["preset"]):
        raise RuntimeError("Required the exact attended native local Rules card; input withheld")
    return {"focus": id_, "index": index, "label": label,
            "names": ruleset_names(facts["ruleset_names"], label)}


def confirm_name(ctx, preset, deadline, save, *, receipt):
    modal = wait_prefilled_stock_name(ctx, preset, deadline=deadline)
    save(ctx, receipt, modal)
    ctx.check_stop()
    if time.monotonic() >= deadline:
        raise RuntimeError("Stock Rules deadline expired before naming confirmation")
    ctx.press("plus", 110)
    return modal


def ready_for_recording(ctx, deadline):
    """Stay in the current leg and wait until the native frontend renders again."""
    until = min(deadline, time.monotonic() + 15)
    while time.monotonic() < until:
        ctx.check_stop()
        status = ctx.call("status", {})
        fps = status.get("game_fps")
        if (status.get("modal") is False and status.get("running") is True
                and status.get("loading_complete") is True
                and type(fps) in (int, float) and 1 < fps < float("inf")
                and time.monotonic() < until):
            return {key: status[key] for key in ("modal", "running", "loading_complete", "game_fps")}
        time.sleep(min(.15, max(0, until - time.monotonic())))
    raise RuntimeError("Stock Rules applet did not settle to a running non-modal guest before recording")


class RulesFilm:
    """The stock route's existing marks stay inert until a real film has started."""

    def __init__(self, ctx, stack, take, save, name, cap):
        self.ctx = ctx
        self.stack = stack
        self.take = take
        self.save = save
        self.name = name
        self.cap = cap
        self.mark = None

    def start(self, deadline=None):
        if self.mark is not None:
            raise RuntimeError("This native film already started")
        if deadline is not None:
            proof = ready_for_recording(self.ctx, deadline)
            self.save(self.ctx, self.name + "-recorder-admission", proof)
        self.mark = self.stack.enter_context(self.take(self.ctx, self.name, self.cap))

    def require(self):
        if self.mark is None:
            raise RuntimeError("Native stock combat must enter with recording active")
        return self.mark

    def __call__(self, label):
        if self.mark is not None:
            self.mark(label)




def native_rule_card(values):
    focus = values.get("focus.id", "")
    label = values.get("focus.label")
    index = values.get("focus.index")
    if (values.get("screen") != "rules" or values.get("screen.context") != "smash"
            or values.get("focus.source") != "native" or values.get("input.owner") != "native"
            or values.get("input.ready") != "yes" or values.get("dialog") != "none"
            or not isinstance(focus, str) or not focus.startswith("ruleset_")
            or type(index) is not str or not index.isascii() or not index.isdecimal()
            or not isinstance(label, str) or not label.strip() or label == "unknown"):
        return None
    return {"focus": focus, "index": int(index), "label": label}


def walk_step(values, facts, press, index):
    card = native_rule_card(values)
    edge = facts.get("edge")
    if (card is None or card["index"] != index or facts.get("preset") != card["label"]
            or (index == 1 and edge != "top")
            or (index > 1 and edge not in ("card", "bottom"))
            or press != ("observe" if edge == "bottom" else "down")):
        raise RuntimeError("Stock Rules roster requires the current native card and a witnessed list position")
    return {"card": card, "edge": edge}


def qualified_roster(cards):
    if (not cards or [card["index"] for card in cards] != list(range(1, len(cards) + 1))
            or sum(card["label"].casefold() == cards[0]["label"].casefold() for card in cards) != 1):
        raise RuntimeError("ruleset NOT restored: incomplete roster or ambiguous original preset")
    return cards


def match_roster(before, after):
    if qualified_roster(before) != qualified_roster(after):
        raise RuntimeError("ruleset NOT restored: full native Rules roster changed")
    return after
