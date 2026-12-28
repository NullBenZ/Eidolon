"""Offline argument checks for the 0.57.2 Lua dispatcher constructors."""

import json
import re
from functools import lru_cache

from .schema import dispatchers

DIRECTIONS = {"left", "right", "up", "down", "l", "r", "u", "d"}
TOGGLE = {"toggle", "on", "off", "enable", "disable"}
NO_ARGS = {
    "no_op",
    "exit",
    "release_input_capture",
    "reload_config",
    "force_renderer_reload",
    "window.drag",
    "window.toggle_swallow",
}
STRINGS = {"event", "global", "layout", "submap", "workspace.toggle_special"}
# Each alternative is a complete shape. A question mark marks an optional field.
SHAPES = {
    "focus": (
        "direction",
        "workspace on_current_monitor?",
        "monitor",
        "window",
        "urgent_or_last",
        "last",
    ),
    "window.move": (
        "window? direction group_aware?",
        "window? workspace follow?",
        "window? monitor follow?",
        "window? x y relative?",
        "window? into_group",
        "window? into_or_create_group",
        "window? out_of_group",
    ),
    "window.resize": ("keep_aspect_ratio?", "window? x y relative?"),
    "window.swap": ("direction", "target", "next", "prev"),
    "window.fullscreen": ("window? action? mode? layout_aware?",),
    "window.fullscreen_state": ("window? action? internal client layout_aware?",),
    "window.cycle_next": ("window? next? tiled? floating?",),
    "window.alter_zorder": ("window? mode",),
    "window.signal": ("window? signal",),
    "window.tag": ("window? tag",),
    "window.set_prop": ("window? prop value",),
    "window.deny_from_group": ("action?",),
    "group.active": ("window? index",),
    "group.move_window": ("window? forward?",),
    "group.lock": ("all? action?", "window? action?"),
    "workspace.change_id": ("workspace id",),
    "workspace.rename": ("workspace name?",),
    "workspace.move": ("workspace? monitor",),
    "workspace.swap_monitors": ("monitor1 monitor2",),
    "cursor.move": ("x y",),
    "cursor.move_to_corner": ("window? corner",),
    "dpms": ("monitor? action?",),
    "send_shortcut": ("window? mods key",),
    "send_key_state": ("window? mods key state",),
    **{
        name: ("window?",)
        for name in (
            "pass",
            "window.close",
            "window.kill",
            "window.center",
            "window.clear_tags",
            "window.bring_to_top",
            "group.next",
            "group.prev",
            "group.toggle",
        )
    },
    **{
        name: ("window? action?",)
        for name in ("window.float", "window.pseudo", "window.pin", "group.lock_active")
    },
}
BOOL_FIELDS = {
    "relative",
    "follow",
    "on_current_monitor",
    "last",
    "urgent_or_last",
    "next",
    "prev",
    "tiled",
    "floating",
    "layout_aware",
    "keep_aspect_ratio",
    "forward",
    "group_aware",
    "all",
}


@lru_cache(maxsize=1)
def xkb():
    import ctypes

    try:
        lookup = ctypes.CDLL("libxkbcommon.so.0").xkb_keysym_from_name
    except (AttributeError, OSError):
        return None
    lookup.argtypes = [ctypes.c_char_p, ctypes.c_int]
    lookup.restype = ctypes.c_uint32
    return lookup


def key_issue(key):
    if len(key) > 128:
        return "Invalid binding key"
    return keysym(key)


@lru_cache(maxsize=2048)
def keysym(key):
    if key.lower() in {
        "catchall",
        "mouse_up",
        "mouse_down",
        "mouse_left",
        "mouse_right",
    }:
        return ""
    if key.startswith(("code:", "mouse:")):
        return (
            ""
            if re.fullmatch(r"(?:code|mouse):[0-9]{1,5}", key)
            and 0 < int(key.split(":")[1]) <= 65535
            else "Invalid key or button code"
        )
    if not key or "\0" in key:
        return "Invalid binding key"
    if (
        key.startswith(("switch:", "switch:on:", "switch:off:"))
        or key.isdecimal()
        and len(key) > 1
    ):
        return None
    lookup = xkb()
    if lookup is None or "&" in key:
        return None
    return "" if lookup(key.encode(), 1) else "Unknown XKB key symbol"


def workspace(value):
    if type(value) is int:
        return "" if value > 0 else "Expected a positive workspace ID"
    if not isinstance(value, str) or value in {"", "0", "name:", "special:"}:
        return "Invalid workspace reference"
    if re.fullmatch(
        r"(?:[1-9]\d*|[emr]?[+-]\d+|(?:name|special):.+)", value
    ) or value in {"previous", "previous_per_monitor", "empty", "special"}:
        return ""
    return None


def field_issue(name, key, v):
    if key == "workspace":
        return workspace(v)
    if key in BOOL_FIELDS:
        return "" if type(v) is bool else "Expected boolean " + key
    if key in {"x", "y", "id", "index", "signal", "internal", "client", "corner"}:
        if type(v) not in (int, float) or key not in {"x", "y"} and type(v) is not int:
            return "Expected numeric " + key
        if key == "id" and v <= 0 or key == "corner" and v not in range(4):
            return "Invalid " + key
        return ""
    if key == "out_of_group" and v is True:
        return ""
    if key == "value":
        return None
    if key.startswith("monitor") and type(v) is int:
        return ""
    if not isinstance(v, str) or not v.strip() and key != "mods":
        return "Expected string " + key
    if key == "action":
        allowed = (
            {"toggle", "set", "unset"}
            if name.startswith("window.fullscreen")
            else TOGGLE
        )
    elif key == "mode":
        allowed = (
            {"top", "bottom"}
            if name == "window.alter_zorder"
            else {"fullscreen", "maximized"}
        )
    elif key in {"direction", "into_group", "into_or_create_group", "out_of_group"}:
        allowed = DIRECTIONS
    elif key == "state":
        allowed = {"down", "up"}
    elif key in {"window", "target", "monitor", "monitor1", "monitor2", "mods", "prop"}:
        return "Empty selector" if v.endswith(":") else None
    elif key == "key":
        return key_issue(v)
    else:
        return ""
    return "" if v in allowed else "Invalid dispatcher " + key


def lua(name, encoded):
    if name not in dispatchers():
        return None
    args = json.loads(encoded)
    if name in NO_ARGS:
        return "Unexpected dispatcher arguments" if args else ""
    if name in STRINGS:
        if name == "workspace.toggle_special" and not args:
            return None
        if name == "global" and len(args) == 2 and type(args[1]) is bool:
            args = args[:1]
        if len(args) != 1 or not isinstance(args[0], str) or not args[0]:
            return "Expected one nonempty dispatcher string"
        if name == "global" and not re.fullmatch(r"[^:\s]+:[^:\s]+", args[0]):
            return None
        return None if name == "layout" else ""
    if name == "force_idle":
        return "" if len(args) == 1 and type(args[0]) is int else "Expected one integer"
    if name not in SHAPES:
        return None
    if args and (len(args) != 1 or not isinstance(args[0], dict)):
        return "Expected a dispatcher options table"
    spec = args[0] if args else {}
    known = set()
    for shape in SHAPES[name]:
        keys = shape.split()
        required = {k for k in keys if not k.endswith("?")}
        allowed = {k.rstrip("?") for k in keys}
        known.update(allowed)
        if required <= spec.keys() <= allowed:
            issues = [field_issue(name, k, v) for k, v in spec.items()]
            return next((i for i in issues if i), None if None in issues else "")
    if spec.keys() - known:
        return None
    return "Missing or incompatible dispatcher fields for " + name
