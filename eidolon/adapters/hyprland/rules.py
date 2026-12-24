"""Conservative shape checks. Partial results say exactly what was checked."""

import re

from .parser import fields
from .schema import bundled, dispatchers
from .values import BOOL, number, validate

DISPATCHERS = dispatchers()
BOOL_ACTIONS = {
    "float",
    "center",
    "pin",
    "no_focus",
    "no_blur",
    "no_shadow",
    "no_dim",
    "no_initial_focus",
    "keep_aspect_ratio",
    "opaque",
    "immediate",
    "no_anim",
    "blur",
    "decorate",
    "no_border",
    "no_rounding",
    "persistent",
    "default",
    "enabled",
    "fullscreen",
    "xray",
    "dim_around",
}
TEXT_ACTIONS = {
    "workspace",
    "animation",
    "move",
    "size",
    "tag",
    "idle_inhibit",
    "suppress_event",
    "monitor",
    "name",
    "layout",
    "on_created_empty",
}
MATCH = {
    "class",
    "title",
    "initial_title",
    "initial_class",
    "tag",
    "namespace",
    "workspace",
    "fullscreen",
    "xwayland",
    "float",
    "pin",
    "focus",
    "group",
    "modal",
}
ANIMATIONS = {
    "global",
    "windows",
    "windowsIn",
    "windowsOut",
    "windowsMove",
    "layers",
    "layersIn",
    "layersOut",
    "fade",
    "fadeIn",
    "fadeOut",
    "fadeSwitch",
    "fadeShadow",
    "fadeDim",
    "fadeLayers",
    "fadeLayersIn",
    "fadeLayersOut",
    "fadePopups",
    "fadePopupsIn",
    "fadePopupsOut",
    "fadeDpms",
    "border",
    "borderangle",
    "workspaces",
    "workspacesIn",
    "workspacesOut",
    "specialWorkspace",
    "specialWorkspaceIn",
    "specialWorkspaceOut",
    "zoomFactor",
    "monitorAdded",
}


def binding(s):
    flags = s.variant[4:]
    if len(set(flags)) != len(flags):
        return "Repeated binding flag"
    if s.key.startswith(("code:", "mouse:")) and not re.fullmatch(
        r"(?:code|mouse):[0-9]{1,5}", s.key
    ):
        return "Invalid numeric key or mouse code"
    if s.dispatcher in ("exec", "execr"):
        return ""
    if "flags" in s.data:
        if s.dispatcher not in DISPATCHERS:
            return None
        if s.dispatcher in ("global", "submap", "pass") and s.arg in ("[]", "", '[""]'):
            return "Missing dispatcher argument"
    elif s.dispatcher == "global" and not s.arg:
        return "Missing global shortcut identifier"
    if s.dispatcher in {
        "workspace",
        "movetoworkspace",
        "movetoworkspacesilent",
        "focusworkspaceoncurrentmonitor",
    }:
        arg = s.arg.split(",")[0].strip()
        if (
            not arg
            or arg == "0"
            or arg in {"name:", "special:"}
            or (
                arg.isalpha()
                and arg
                not in {"previous", "previous_per_monitor", "empty", "special"}
            )
        ):
            return "Invalid workspace reference"
    elif s.dispatcher in {
        "movefocus",
        "movewindow",
        "resizeactive",
        "submap",
        "sendshortcut",
        "focuswindow",
    }:
        if not s.arg:
            return "Missing dispatcher argument"
        if s.dispatcher == "movefocus" and s.arg not in {
            "l", "r", "u", "d", "left", "right", "up", "down"
        }:
            return "Invalid focus direction"
    elif "flags" not in s.data and s.dispatcher not in {
        "killactive", "fullscreen", "exit", "togglefloating", "global"
    }:
        return None
    return ""


def action(key, value):
    if key.startswith("match."):
        field = key[6:]
        if not str(value).strip() and field not in {
            "title",
            "class",
            "initial_title",
            "initial_class",
        }:
            return "Empty rule match"
        if (
            field in {"float", "xwayland", "fullscreen", "pin"}
            and str(value).lower() not in BOOL
        ):
            return "Expected boolean match for " + field
        if field in {"class", "title", "initial_title", "initial_class", "namespace"}:
            if not isinstance(value, str):
                return "Expected a pattern for " + field
            if value in {"[", "(", "*", "+"}:
                return "Malformed rule expression"
        return "" if field in MATCH else None
    if key in BOOL_ACTIONS:
        return "" if str(value).lower() in BOOL else "Expected a boolean for " + key
    if key in {"rounding", "border_size", "gaps_in", "gaps_out"}:
        return validate(
            "decoration.rounding" if key == "rounding" else "general." + key, str(value)
        )
    if key in TEXT_ACTIONS:
        if value is None or value == "" or isinstance(value, (bool, dict)):
            return "Missing or invalid rule argument for " + key
        return ""
    if key in {"opacity", "ignore_alpha"}:
        values = [v for v in str(value).split() if v != "override"]
        return (
            ""
            if 1 <= len(values) <= 3
            and all(number(v) is not None and 0 <= float(v) <= 1 for v in values)
            else "Expected opacity between zero and one"
        )
    return None


def rule(s):
    if "." in s.setting:
        return action(s.setting.split(".", 1)[1], s.effective)
    parts = []
    if s.data:
        criteria = s.data.get("match", {})
        if not isinstance(criteria, dict):
            return "Rule match must be a table"
        if s.setting == "workspacerule" and not s.data.get("workspace"):
            return "Missing workspace identifier"
        parts.extend(
            ("match." + k, v) for k, v in criteria.items() if isinstance(k, str)
        )
        parts.extend((k, v) for k, v in s.data.items() if k != "match")
    else:
        clauses = fields(s.effective)
        if not clauses[0]:
            return "Empty rule"
        if s.setting == "workspace":
            if clauses.pop(0) in {"0", "name:"}:
                return "Invalid workspace identifier"
        elif not any(c.startswith("match:") for c in clauses):
            return None  # legacy and plugin-specific syntax
        for clause in clauses:
            k, _, v = clause.partition(" ")
            parts.append((k.replace(":", "."), v.strip()))
    if not parts:
        return None
    if all(str(k).startswith("match.") for k, v in parts):
        return "Rule is missing an action"
    results = [action(k, v) if isinstance(k, str) else None for k, v in parts]
    return next((r for r in results if r), None if None in results else "")


def specification(s, options):
    if s.setting.startswith("device."):
        name = s.setting.split(".", 1)[1]
        if name == "name":
            return "" if s.effective else "Missing device name"
        return validate("input." + name, s.effective, options)
    if s.setting == "gesture" and not s.data:
        args = fields(s.effective)
        if len(args) < 3 or not args[0].isdigit() or not args[1] or not args[2]:
            return "Expected fingers, direction and action"
        return ""
    if not s.data:
        return None
    spec = bundled()["classes"][s.setting.capitalize() + "Spec"]
    for key, kind in spec.items():
        name = key.rstrip("?")
        if name not in s.data:
            if not key.endswith("?"):
                return f"Missing required {name}"
            continue
        value = s.data[name]
        if kind == "boolean" and type(value) is not bool:
            return "Expected boolean " + name
        if kind.startswith("string") and not isinstance(value, str):
            return "Expected string " + name
        if (
            kind.startswith(("integer", "number"))
            and number(str(value)) is None
            and not ("boolean" in kind and isinstance(value, bool))
        ):
            return "Expected numeric " + name
        if name == "fingers" and (type(value) is not int or value <= 0):
            return "Expected a positive finger count"
        if s.setting == "device":
            issue = validate("input." + name, str(value), options)
            if issue:
                return issue
    return "" if s.data.keys() <= {k.rstrip("?") for k in spec} else None


def animation(args):
    if args[0] not in ANIMATIONS:
        return None
    style = args[4] if len(args) > 4 else ""
    if style:
        name, _, params = style.partition(" ")
        if name not in {
            "slide",
            "slidevert",
            "slidefade",
            "slidefadevert",
            "fade",
            "popin",
            "once",
            "loop",
            "gnomed",
        }:
            return None
        if (
            name == "popin"
            and params
            and not re.fullmatch(r"(?:100|[0-9]{1,2})%", params)
        ):
            return "Invalid popin percentage"
    return ""
