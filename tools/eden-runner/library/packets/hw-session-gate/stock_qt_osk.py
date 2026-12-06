"""Observe the settled stock Rules naming applet without mutating its text."""

import time


def prefilled_stock_name(nodes, preset):
    dialogs = [node for node in nodes if node.get("class") == "QtSoftwareKeyboardDialog"
               and node.get("visible")]
    if not dialogs:
        return None
    if len(dialogs) != 1:
        raise RuntimeError("Stock Rules requires one native naming applet")
    dialog = dialogs[0]
    window = dialog.get("id")
    if (not window or dialog.get("window") != window or not dialog.get("enabled")
            or not dialog.get("modality")
            or dialog.get("properties", {}).get("isActiveWindow", {}).get("value") is not True):
        raise RuntimeError("Stock Rules naming applet is not the active enabled native modal")
    controls = [node for node in nodes if node.get("window") == window and node.get("visible")
                and ((node.get("class"), node.get("name")) in
                     {("QLineEdit", "line_edit_osk"), ("QPlainTextEdit", "text_edit_osk"),
                      ("QTextEdit", "text_edit_osk")})]
    if (len(controls) != 1 or controls[0].get("enabled") is not True
            or controls[0].get("properties", {}).get("focus", {}).get("value") is not True):
        raise RuntimeError("Stock Rules naming applet has no unique visible name field")
    field = controls[0]
    props = field.get("properties", {})
    read_fields = ("text", "displayText") if field["class"] == "QLineEdit" else ("plainText",)
    values = {key: props.get(key, {}).get("value") for key in read_fields}
    if any(name != preset for name in values.values()):
        raise RuntimeError("Stock Rules naming applet changed the prefilled original name")
    return {"window": window, "field": field["id"], "class": field["class"], "properties": values}


def wait_prefilled_stock_name(ctx, preset, *, deadline):
    until = min(deadline, time.monotonic() + 4)
    while time.monotonic() < until:
        result = prefilled_stock_name(ctx.call("ui.tree", {"visible_only": True}), preset)
        if result is not None:
            if time.monotonic() >= until:
                break
            return result
        ctx.check_stop()
        time.sleep(min(.15, max(0, until - time.monotonic())))
    raise RuntimeError("Stock Rules Save did not open its native naming applet in the original four-second cap")
