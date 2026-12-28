"""Translate Hyprland registrations and describe potential callback effects."""

import json

from .lua_values import (
    Dispatcher,
    Dynamic,
    Function,
    Table,
    Unknown,
    known,
    plain,
    scalar,
)
from .schema import dispatchers

FLAGS = {
    "release": "r",
    "repeating": "e",
    "mouse": "m",
    "locked": "l",
    "non_consuming": "n",
    "transparent": "t",
    "ignore_mods": "i",
    "long_press": "o",
    "click": "c",
    "drag": "g",
    "dont_inhibit": "p",
    "submap_universal": "u",
}
DISPATCHERS = dispatchers()
RULES = {
    "hl.window_rule": "windowrule",
    "hl.layer_rule": "layerrule",
    "hl.workspace_rule": "workspacerule",
    "hl.device": "device",
    "hl.gesture": "gesture",
    "hl.permission": "permission",
}


def table(value):
    if not isinstance(known(value), Table):
        raise Dynamic("Expected a Lua table")
    return value


def config(e, values, prefix="", depth=0):
    if depth > 24:
        raise Dynamic("Deep or recursive configuration table")
    if not values:
        raise Dynamic("Empty configuration table")
    for key, value in values.items():
        e.budget.tick()
        f, file, deps = values.fields[key]
        name = prefix + str(key)
        try:
            if not isinstance(key, str):
                raise Dynamic("Unnamed configuration field")
            if isinstance(value, Table):
                if "colors" in value:
                    colors = table(value["colors"]).array()
                    value = (
                        " ".join(scalar(x) for x in colors)
                        + " "
                        + scalar(value.get("angle", 0))
                        + "deg"
                    )
                elif all(isinstance(k, int) for k in value):
                    value = " ".join(scalar(x) for x in value.array())
                elif set(value) == {"x", "y"}:
                    value = scalar(value["x"]) + " " + scalar(value["y"])
                else:
                    config(e, value, name + ".", depth + 1)
                    continue
            if "." not in name or name.startswith("$"):
                raise Dynamic("Expected a categorized configuration option")
            if (
                type(value) is int
                and 0 <= value <= 0xFFFFFFFF
                and (name.endswith("color") or ".col." in name)
            ):
                value = f"0x{value:08x}"
            item = e.add(
                f,
                name,
                scalar(value),
                location=file,
                deps=deps,
                data={"type": type(value).__name__},
            )
            if key in values.origins:
                e.p.config.origins[item.ordinal] = values.origins[key]
        except Dynamic as exc:
            e.p.config.effective.pop(name, None)
            e.p.config.locations.pop(name, None)
            e.add(f, location=file, reason=f"{name} · {exc}", deps=deps)


def combination(keys):
    parts = [k.strip() for k in scalar(keys).split("+")]
    if any(not k or "," in k for k in parts):
        raise Dynamic("Malformed binding combination")
    return [" ".join(parts[:-1]), parts[-1]]


def callback(e, fn):
    """Collect syntactic call sites without executing handlers or guessing branch outcomes."""
    from .lua import children, field, text

    body = fn.body
    e.budget.allocate(body.end_byte - body.start_byte)
    calls = []
    pending = children(body)
    while pending:
        n = pending.pop()
        e.budget.tick()
        if n.type in {"function_definition", "function_declaration"}:
            continue
        if n.type == "function_call":
            callee = text(field(n, "name"))
            if callee.startswith("hl.get_") or callee in {"hl.dispatch", "hl.exec_cmd"}:
                site = {"line": n.start_point.row + 1, "call": callee}
                if callee == "hl.dispatch":
                    args = children(field(n, "arguments"))
                    if len(args) == 1 and args[0].type == "function_call":
                        name = text(field(args[0], "name")).removeprefix("hl.dsp.")
                        if name in DISPATCHERS:
                            site["dispatcher"] = name
                            site["argument_expressions"] = [
                                text(arg)
                                for arg in children(field(args[0], "arguments"))
                            ]
                calls.append(site)
        pending.extend(reversed(children(n)))
    return {
        "file": fn.file,
        "line": body.start_point.row + 1,
        "source": text(body),
        "potential_calls": calls,
        "runtime_verified": False,
    }


def binding(e, node, args):
    keys = combination(args[0])
    opts = table(args[2]) if len(args) > 2 else Table()
    if any(type(known(v)) is not bool for k, v in opts.items() if k in FLAGS):
        raise Dynamic("Binding flags must be boolean")
    variant = "bind" + "".join(flag for k, flag in FLAGS.items() if opts.get(k))
    desc = opts.get("description", opts.get("desc", ""))
    if not isinstance(desc, str):
        e.add(node, problem="Expected binding description string")
        return
    reason = ""
    extra = opts.keys() - FLAGS.keys() - {"description", "desc"}
    if extra:
        reason = "Unchecked binding flags " + str(sorted(map(str, extra)))
    action = args[1]
    if isinstance(action, Dispatcher):
        name = action.name
        if name in {"exec_cmd", "exec_raw"}:
            if action.args and not isinstance(action.args[0], (str, Unknown)):
                e.add(node, problem="Expected a command string")
                return
            try:
                command = scalar(action.args[0]) if action.args else ""
            except Dynamic as exc:
                command = ""
                reason = "Unresolved command · " + str(exc)
            name = "exec" if name == "exec_cmd" else "execr"
            if len(action.args) > 1:
                reason = "Additional execution rules unchecked"
        else:
            try:
                command = json.dumps(plain_args(e, action.args), separators=(",", ":"))
            except Dynamic as exc:
                reason = "Unresolved dispatcher arguments · " + str(exc)
                command = ""
        if action.name not in DISPATCHERS:
            reason = "Dispatcher absent from 0.57.2 API metadata"
    else:
        name = "callback"
        command = ""
        if not isinstance(action, (Function, Unknown)):
            raise Dynamic("Expected dispatcher or callback")
        reason = (
            action.reason
            if isinstance(action, Unknown)
            else "Binding callback body requires runtime state"
        )
    item = e.add(
        node,
        variant,
        ",".join([*keys, name, command]),
        reason=reason,
        data={"flags": plain(opts, e.budget)},
    )
    if isinstance(action, Function):
        item.data["registered"] = True
        item.data["callback"] = callback(e, action)
    if item.category == "Keybind":
        item.description = scalar(desc)
        item.arg = command
    return SymbolicHandle


def plain_args(e, args):
    return [plain(arg, e.budget) for arg in args]


# A registration may be assigned to a variable. Its methods are runtime-only.
SymbolicHandle = object()


def registration(e, node, name, args):
    if name.startswith("hl.dsp."):
        return Dispatcher(name[7:], args)
    if (
        name in {"hl.config", "hl.monitor", "hl.unbind", *RULES} and len(args) != 1
    ) or (name == "hl.bind" and len(args) not in {2, 3}):
        e.add(node, problem="Invalid argument count for " + name)
        return
    if name in {"hl.config", "hl.monitor", *RULES} and not isinstance(
        known(args[0]), Table
    ):
        e.add(node, problem="Expected a table for " + name)
        return
    if name == "hl.monitor" and "output" not in args[0]:
        e.add(node, problem="Missing monitor output")
        return
    if name == "hl.config":
        config(e, table(args[0]))
    elif name == "hl.bind" and len(args) in (2, 3):
        return binding(e, node, args)
    elif name == "hl.unbind":
        e.add(node, "unbind", ",".join(combination(args[0])))
    elif (
        name == "hl.define_submap"
        and len(args) in (2, 3)
        and isinstance(args[-1], Function)
    ):
        previous = e.p.submap
        e.add(node, "submap", scalar(args[0]))
        try:
            e.invoke(args[-1], [])
        finally:
            e.p.submap = previous
    elif name == "hl.env" and len(args) >= 2:
        e.add(
            node,
            "env",
            ",".join(map(scalar, args)),
            reason="Additional environment flags" if len(args) > 2 else "",
        )
    elif name == "hl.exec_cmd" and args:
        e.add(
            node,
            "exec-once" if e.startup else "exec",
            scalar(args[0]),
            reason="Execution rules unchecked" if len(args) > 1 else "",
        )
    elif name == "hl.on" and len(args) >= 2:
        event = scalar(args[0])
        startup = event == "hyprland.start" and isinstance(args[1], Function)
        item = e.add(
            node,
            "event",
            event,
            reason="" if startup else "Event handler requires live state",
            data={
                "registered": bool(
                    event and len(args) == 2 and isinstance(args[1], Function)
                )
            },
        )
        if isinstance(args[1], Function):
            item.data["callback"] = callback(e, args[1])
        else:
            item.problem = "Expected an event handler function"
        if startup:
            e.invoke(args[1], [], True)
        return SymbolicHandle
    elif name == "hl.monitor":
        opts = plain(table(args[0]), e.budget)
        if (
            not isinstance(opts["output"], str)
            or type(opts.get("disabled", False)) is not bool
        ):
            e.add(node, problem="Expected string output and boolean disabled")
            return
        for key in ("reserved", "reserved_area"):
            if isinstance(opts.get(key), dict):
                opts[key] = " ".join(scalar(v) for v in table(args[0][key]).array())
        v = [scalar(opts.pop("output"))]
        if opts.pop("disabled", False) is True:
            v.append("disable")
        else:
            v.extend(
                scalar(opts.pop(k, d))
                for k, d in (
                    ("mode", "preferred"),
                    ("position", "auto"),
                    ("scale", "auto"),
                )
            )
        e.add(
            node, "monitor", ",".join(v + [f"{k}={scalar(a)}" for k, a in opts.items()])
        )
    elif name == "hl.curve" and len(args) == 2:
        opts = table(args[1])
        if opts.get("type", "bezier") not in {"spring", "bezier"}:
            raise Dynamic("Unsupported curve type")
        if opts.get("type") == "spring":
            e.add(
                node,
                "spring",
                ",".join(
                    [
                        scalar(args[0]),
                        *(scalar(opts[k]) for k in ("mass", "stiffness", "damping")),
                    ]
                ),
            )
        else:
            points = [
                scalar(v)
                for pair in table(opts["points"]).array()
                for v in table(pair).array()
            ]
            e.add(node, "bezier", ",".join([scalar(args[0]), *points]))
    elif name == "hl.animation" and len(args) == 1:
        opts = table(args[0])
        e.add(
            node,
            "animation",
            ",".join(
                scalar(opts.get(k, ""))
                for k in (
                    "leaf",
                    "enabled",
                    "speed",
                    "spring" if "spring" in opts else "bezier",
                    "style",
                )
            ),
            data=plain(opts, e.budget),
        )
    elif name == "hl.gesture" and isinstance(args[0].get("action"), Function):
        spec = {k: plain(v, e.budget) for k, v in args[0].items() if k != "action"}
        spec["action"] = "callback"
        item = e.add(
            node,
            "gesture",
            json.dumps(spec),
            data=spec,
            reason="Gesture callback requires runtime state",
        )
        item.data["registered"] = True
        item.data["callback"] = callback(e, args[0]["action"])
        return SymbolicHandle
    elif name in RULES:
        try:
            data = plain(table(args[0]), e.budget)
            e.add(node, RULES[name], json.dumps(data, separators=(",", ":")), data=data)
        except Dynamic as exc:
            e.add(node, RULES[name], reason=str(exc))
        return SymbolicHandle
    elif name == "hl.plugin.load":
        e.add(
            node,
            "plugin",
            scalar(args[0]),
            reason="Plugin code and options not evaluated",
        )
    else:
        raise Dynamic("Unsupported call or argument count: " + name)
