"""Conservative shape checks. Partial results say exactly what was checked."""

import re

from . import dispatch
from .models import normalize_mods
from .parser import fields
from .schema import bundled, dispatchers
from .values import BOOL, number, validate

DISPATCHERS = dispatchers()
# KeybindManager.cpp at v0.54.0. Plugins may register additional names.
LEGACY = frozenset(
    [
        "exec",
        "execr",
        "killactive",
        "forcekillactive",
        "closewindow",
        "killwindow",
        "signal",
        "signalwindow",
        "togglefloating",
        "setfloating",
        "settiled",
        "workspace",
        "renameworkspace",
        "fullscreen",
        "fullscreenstate",
        "movetoworkspace",
        "movetoworkspacesilent",
        "pseudo",
        "movefocus",
        "movewindow",
        "swapwindow",
        "centerwindow",
        "togglegroup",
        "changegroupactive",
        "movegroupwindow",
        "togglesplit",
        "swapsplit",
        "splitratio",
        "focusmonitor",
        "movecursortocorner",
        "movecursor",
        "workspaceopt",
        "exit",
        "movecurrentworkspacetomonitor",
        "focusworkspaceoncurrentmonitor",
        "moveworkspacetomonitor",
        "togglespecialworkspace",
        "forcerendererreload",
        "resizeactive",
        "moveactive",
        "cyclenext",
        "focuswindowbyclass",
        "focuswindow",
        "tagwindow",
        "toggleswallow",
        "submap",
        "pass",
        "sendshortcut",
        "sendkeystate",
        "layoutmsg",
        "dpms",
        "movewindowpixel",
        "resizewindowpixel",
        "swapnext",
        "swapactiveworkspaces",
        "pin",
        "mouse",
        "bringactivetotop",
        "alterzorder",
        "focusurgentorlast",
        "focuscurrentorlast",
        "lockgroups",
        "lockactivegroup",
        "moveintogroup",
        "moveoutofgroup",
        "movewindoworgroup",
        "setignoregrouplock",
        "denywindowfromgroup",
        "event",
        "global",
        "setprop",
        "forceidle",
    ]
)
REQUIRED = frozenset(
    [
        "closewindow",
        "killwindow",
        "signal",
        "signalwindow",
        "workspace",
        "renameworkspace",
        "movetoworkspace",
        "movetoworkspacesilent",
        "movefocus",
        "movewindow",
        "swapwindow",
        "movegroupwindow",
        "splitratio",
        "focusmonitor",
        "movecursortocorner",
        "movecursor",
        "movecurrentworkspacetomonitor",
        "focusworkspaceoncurrentmonitor",
        "moveworkspacetomonitor",
        "resizeactive",
        "moveactive",
        "focuswindowbyclass",
        "focuswindow",
        "tagwindow",
        "submap",
        "pass",
        "sendshortcut",
        "sendkeystate",
        "layoutmsg",
        "dpms",
        "movewindowpixel",
        "resizewindowpixel",
        "swapactiveworkspaces",
        "alterzorder",
        "moveintogroup",
        "movewindoworgroup",
        "global",
        "setprop",
    ]
)
MODIFIERS = {
    "super",
    "shift",
    "alt",
    "ctrl",
    "mod2",
    "mod3",
    "mod5",
    "caps",
    "meta",
    "hyper",
    "mod4",
    "mod1",
    "control",
    "win",
}
BOOL_ACTIONS = {
    "tile",
    "maximize",
    "pseudo",
    "persistent_size",
    "allows_input",
    "focus_on_activate",
    "nearest_neighbor",
    "no_follow_mouse",
    "no_max_size",
    "no_glow",
    "no_wobble",
    "no_shortcuts_inhibit",
    "force_rgbx",
    "sync_fullscreen",
    "render_unfocused",
    "no_screen_share",
    "no_vrr",
    "no_auto_hdr",
    "stay_focused",
    "confine_pointer",
    "no_xdg_drags",
    "blur_popups",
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
    "xdg_tag",
    "content",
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
    if set(normalize_mods(s.mods).split()) - MODIFIERS:
        return None
    key_issue = dispatch.key_issue(s.key)
    if key_issue != "":
        return key_issue
    if any(
        k in s.data.get("flags", {}) and not isinstance(s.data["flags"][k], str)
        for k in ("desc", "description")
    ):
        return "Binding description must be a string"
    if "c" in flags and "g" in flags:
        return "Click and drag flags cannot be combined"
    if "e" in flags and "o" in flags:
        return "Repeat and long press flags cannot be combined"
    if s.dispatcher in ("exec", "execr"):
        return ""
    if "flags" in s.data:
        if s.reason:
            return None
        return dispatch.lua(s.dispatcher, s.arg)
    name, arg = s.dispatcher, s.arg.strip()
    if "m" in flags and name in {"movewindow", "resizewindow"}:
        return ""
    if name not in LEGACY:
        return None
    if name in REQUIRED and not arg:
        return "Missing dispatcher argument for " + name
    if name == "movefocus" and arg not in {
        "l",
        "r",
        "u",
        "d",
        "left",
        "right",
        "up",
        "down",
    }:
        return "Invalid focus direction"
    if name in {
        "workspace",
        "movetoworkspace",
        "movetoworkspacesilent",
        "focusworkspaceoncurrentmonitor",
    }:
        target = arg.partition(",")[0].strip()
        if target in {"", "0", "name:", "special:"} or (
            target.isalpha()
            and target not in {"previous", "previous_per_monitor", "empty", "special"}
        ):
            return "Invalid workspace reference"
    if name == "movecursortocorner" and arg not in {"0", "1", "2", "3"}:
        return "Expected corner 0–3"
    if name == "movecursor" and not re.fullmatch(r"-?[0-9]+\s+-?[0-9]+", arg):
        return "Expected two integer coordinates"
    if name == "dpms" and arg.partition(" ")[0] not in {"on", "off", "toggle"}:
        return "Expected on, off or toggle"
    if name == "sendshortcut" and ("," not in arg or not arg.split(",")[1].strip()):
        return "Expected modifiers, key and optional window selector"
    if name in {"focuswindow", "closewindow", "killwindow", "pass"} and arg in {
        "class:",
        "title:",
        "address:",
        "pid:",
    }:
        return "Empty window selector"
    if name in {"moveactive", "resizeactive"} and not re.fullmatch(
        r"(?:exact )?[+-]?\d+%?\s+[+-]?\d+%?", arg
    ):
        return "Expected two movement or size coordinates"
    if (
        name
        in {
            "exit",
            "killactive",
            "forcekillactive",
            "togglegroup",
            "togglesplit",
            "swapsplit",
            "forcerendererreload",
        }
        and arg
    ):
        return None
    return ""


def fully_checked(s):
    if "flags" in s.data:
        return not s.reason and s.dispatcher not in {"exec", "execr"}
    return s.dispatcher in {
        "exit",
        "killactive",
        "forcekillactive",
        "togglegroup",
        "togglesplit",
        "swapsplit",
        "forcerendererreload",
        "movecursor",
        "movecursortocorner",
        "movefocus",
        "moveactive",
        "resizeactive",
    } or (s.dispatcher == "workspace" and dispatch.workspace(s.arg) == "")


def pattern_issue(pattern):
    """Validate a small RE2 subset in one pass. Never execute a user pattern."""
    if len(pattern) > 4096:
        return None
    pattern = pattern.removeprefix("negative:")
    depth = 0
    atom = False
    i = 0
    while i < len(pattern):
        char = pattern[i]
        i += 1
        if char == "\\":
            if i == len(pattern):
                return "Incomplete escape in rule pattern"
            if pattern[i].isalnum():
                return None
            i += 1
        elif char == "[":
            if pattern[i : i + 4] == "0-9]":
                i += 4
            elif "]" not in pattern[i:]:
                return "Unclosed character class"
            else:
                return None
        elif char in "{}":
            return None
        elif char == "(":
            if pattern.startswith(("?=", "?!", "?<=", "?<!"), i):
                return "RE2 does not support lookaround"
            if pattern.startswith("?", i) or depth >= 64:
                return None
            depth += 1
        elif char == ")":
            if not depth:
                return "Unmatched closing parenthesis"
            depth -= 1
        elif char in "*+?" and not atom:
            return (
                None
                if i > 1 and pattern[i - 2] in "*+?"
                else "Missing repetition operand"
            )
        atom = char not in "(|^$*+?"
    return "Unclosed rule group" if depth else ""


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
        if field in {
            "class",
            "title",
            "initial_title",
            "initial_class",
            "namespace",
            "xdg_tag",
        }:
            if not isinstance(value, str):
                return "Expected a pattern for " + field
            return pattern_issue(value)
        return "" if field in MATCH else None
    if key in BOOL_ACTIONS:
        return "" if str(value).lower() in BOOL else "Expected a boolean for " + key
    if key in {"rounding", "border_size", "gaps_in", "gaps_out"}:
        return validate(
            "decoration.rounding" if key == "rounding" else "general." + key, str(value)
        )
    if key in {"size", "move", "min_size", "max_size"}:
        if isinstance(value, dict):
            return None
        if not isinstance(value, str) or not value.strip():
            return "Expected a position or size"
        return "" if re.fullmatch(r"-?\d+%?\s+-?\d+%?", value) else None
    if key == "idle_inhibit":
        return (
            ""
            if value in ("none", "always", "focus", "fullscreen")
            else "Invalid idle inhibition mode"
        )
    if key == "suppress_event":
        if not isinstance(value, str) or not value:
            return "Missing suppressed events"
        return (
            ""
            if set(value.split())
            <= {
                "fullscreen",
                "maximize",
                "activate",
                "activatefocus",
                "fullscreenoutput",
                "x11configurerequest",
            }
            else None
        )
    if key in TEXT_ACTIONS:
        if value is None or value == "" or isinstance(value, (bool, dict)):
            return "Missing or invalid rule argument for " + key
        return ""
    if key == "ignore_alpha" and type(value) is bool:
        return ""
    if key in {"opacity", "ignore_alpha"}:
        values = [v for v in str(value).split() if v != "override"]
        return (
            ""
            if 1 <= len(values) <= (1 if key == "ignore_alpha" else 3)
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
        if any(not isinstance(k, str) for k in criteria):
            return "Expected named match fields"
        if s.setting == "layerrule" and set(criteria) - {"namespace"}:
            return None
        if s.setting == "windowrule" and "namespace" in criteria:
            return "Namespace selectors belong to layer rules"
        if s.setting in {"layerrule", "workspacerule"}:
            spec = bundled()["classes"][
                "LayerRuleSpec" if s.setting == "layerrule" else "WorkspaceRuleSpec"
            ]
            if s.data.keys() - {k.rstrip("?") for k in spec}:
                return None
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
    if all(str(k).startswith("match.") or k in {"enabled", "name"} for k, v in parts):
        return "Rule is missing an action"
    if s.data.get("float") is True and s.data.get("tile") is True:
        return "Conflicting float and tile requests"
    results = [action(k, v) if isinstance(k, str) else None for k, v in parts]
    return next((r for r in results if r), None if None in results else "")


def complete_rule(s):
    if not s.data or not s.data.get("match"):
        return False
    # Complex effect languages and plugin actions still need a live target.
    if (
        s.data.keys()
        - BOOL_ACTIONS
        - {
            "match",
            "name",
            "tag",
            "rounding",
            "border_size",
            "ignore_alpha",
            "suppress_event",
            "idle_inhibit",
        }
    ):
        return False
    if any(type(s.data[k]) is not bool for k in s.data.keys() & BOOL_ACTIONS):
        return False
    return not (
        s.data["match"].keys()
        - {
            "class",
            "title",
            "initial_class",
            "initial_title",
            "float",
            "xwayland",
            "fullscreen",
            "pin",
            "tag",
            "namespace",
        }
    )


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
    return (
        ""
        if s.data.keys() - {"callback", "registered"} <= {k.rstrip("?") for k in spec}
        else None
    )


def animation(args, data=None):
    leaf = args[0]
    if leaf not in ANIMATIONS:
        return None
    if data:
        if data.keys() - {"leaf", "enabled", "speed", "spring", "bezier", "style"}:
            return None
        if type(data.get("enabled")) is not bool:
            return "Expected boolean animation switch"
        if "bezier" in data and "spring" in data:
            return "Choose either spring or bezier"
        if "speed" in data and type(data["speed"]) not in {float, int}:
            return "Expected numeric animation speed"
    if len(args) > 5:
        return "Too many animation fields"
    style = args[4] if len(args) > 4 else ""
    if not style:
        return ""
    name, _, params = style.partition(" ")
    if leaf.startswith("windows"):
        allowed = {"slide", "popin", "gnomed"}
    elif leaf.startswith("layers"):
        allowed = {"slide", "popin", "fade"}
    elif leaf.startswith(("workspaces", "specialWorkspace")):
        allowed = {"slide", "slidevert", "fade", "slidefade", "slidefadevert"}
    elif leaf == "borderangle":
        allowed = {"once", "loop"}
    else:
        return None
    if name not in allowed:
        return "Style incompatible with " + leaf
    if params and name == "slide" and params in {"left", "right", "top", "bottom"}:
        return ""
    if params and (
        name in {"loop", "once", "gnomed", "fade"}
        or not re.fullmatch(r"(?:100|[0-9]{1,2})%", params)
    ):
        return "Invalid animation style parameter"
    return ""
