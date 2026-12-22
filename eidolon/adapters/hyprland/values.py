"""Validation shared by deterministic checks and visual proposals."""

import math
import re
from pathlib import Path

from .schema import bundled, installed_types

BOOL = {"true", "false", "yes", "no", "on", "off", "1", "0"}
GAPS = {"general.gaps_in", "general.gaps_out", "general.gaps_workspaces"}
COLORS = {
    "general.col.active_border",
    "general.col.inactive_border",
    "decoration.shadow.color",
    "decoration.shadow.color_inactive",
}
OPACITY = {
    f"decoration.{name}_opacity" for name in ("active", "inactive", "fullscreen")
}
INTS = {
    "general.border_size",
    "decoration.rounding",
    "decoration.blur.size",
    "decoration.blur.passes",
    "decoration.shadow.range",
    "decoration.shadow.render_power",
    "input.repeat_rate",
    "input.repeat_delay",
}
BOOLEANS = {
    "decoration.blur.enabled",
    "decoration.blur.ignore_opacity",
    "decoration.shadow.enabled",
    "animations.enabled",
    "input.natural_scroll",
    "input.touchpad.natural_scroll",
    "input.touchpad.tap-to-click",
    "input.touchpad.disable_while_typing",
    "input.left_handed",
    "input.numlock_by_default",
    "general.allow_tearing",
    "general.resize_on_border",
    "dwindle.preserve_split",
    "dwindle.pseudotile",
    "misc.disable_hyprland_logo",
    "misc.disable_splash_rendering",
    "xwayland.force_zero_scaling",
    "debug.disable_logs",
}
VISUAL = (
    GAPS
    | COLORS
    | OPACITY
    | {k for k in INTS if not k.startswith("input.")}
    | {
        "decoration.blur.enabled",
        "decoration.shadow.enabled",
        "general.layout",
        "master.mfact",
        "master.orientation",
    }
)


def number(s):
    if len(s) < 64 and re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)", s):
        v = float(s)
        if math.isfinite(v):
            return v
    return None


def color(value: str):
    if re.fullmatch(r"rgb\([0-9a-fA-F]{6}\)", value):
        return "#" + value[4:-1] + "ff"
    if re.fullmatch(r"rgba\([0-9a-fA-F]{8}\)", value):
        return "#" + value[5:-1]
    if re.fullmatch(r"0x[0-9a-fA-F]{8}", value):
        return "#" + value[4:] + value[2:4]
    if re.fullmatch(r"rgba?\([0-9., ]+\)", value):
        parts = [number(v.strip()) for v in value.split("(")[1][:-1].split(",")]
        if len(parts) == (4 if value.startswith("rgba") else 3) and all(
            v is not None and 0 <= v <= 255 and v.is_integer() for v in parts[:3]
        ):
            a = parts[3] if len(parts) == 4 else 1
            if a is not None and 0 <= a <= 1:
                return "#" + bytes([int(v) for v in parts[:3]] + [round(a * 255)]).hex()


def gradient(value):
    tokens = re.findall(r"rgba?\([^()]*\)|\S+", value)
    angle = 0
    if tokens and tokens[-1].endswith("deg"):
        angle = number(tokens.pop()[:-3])
    colors = [color(v) for v in tokens]
    if angle is not None and 1 <= len(colors) <= 10 and all(colors):
        return colors, angle


def validate(key: str, value: str, options=None) -> str | None:
    """None means unchecked, empty string means this specific type/range check passed."""
    if options is None:
        kind = installed_types().get(key) or bundled()["types"].get(key, "")
    else:
        option = options.get(key, {})
        kind = option.get("type") or ""
        if value in option.get("allowed", {}):
            return ""
        numeric = number(value)
        if numeric is not None:
            lo, hi = option.get("minimum"), option.get("maximum")
            if (
                isinstance(lo, (int, float))
                and numeric < lo
                or isinstance(hi, (int, float))
                and numeric > hi
            ):
                return f"Outside declared range {lo} to {hi}"
    if kind == "HL.Vec2Like":
        parts = value.replace(",", " ").split()
        return (
            ""
            if len(parts) == 2 and all(number(v) is not None for v in parts)
            else "Expected two coordinates"
        )
    if kind == "integer|HL.CssGap":
        key = "general.gaps_in"
    if key in GAPS:
        if not 1 <= len(value.split()) <= 4 or not all(
            re.fullmatch(r"-?\d{1,8}", v) for v in value.split()
        ):
            return "Expected one to four integer gaps"
    elif (
        key in COLORS
        or kind == "color"
        or kind == "string|HL.Gradient"
        or key.endswith(".background_color")
    ):
        if not gradient(value):
            return "Expected rgb(RRGGBB), rgba(RRGGBBAA) or a border gradient"
    elif key in OPACITY or key == "master.mfact":
        if number(value) is None or not 0 <= float(value) <= 1:
            return "Expected a number between 0 and 1"
    elif key in INTS:
        if not re.fullmatch(r"\d{1,9}", value):
            return "Expected a non-negative integer"
    elif key in BOOLEANS or kind == "boolean":
        if value.lower() not in BOOL:
            return "Expected a boolean such as true or false"
    elif key == "input.kb_layout":
        layouts = Path("/usr/share/X11/xkb/symbols")
        if not layouts.is_dir() or not value:
            return None
        for layout in value.split(","):
            if not re.fullmatch(r"[\w-]{1,64}", layout.strip()):
                return None
            if not (layouts / layout.strip()).is_file():
                return "Keyboard layout missing from system XKB symbols"
    elif key == "general.layout":
        if value not in {"master", "dwindle", "scrolling", "monocle"}:
            return None
    elif key == "master.orientation":
        if value not in {"left", "right", "top", "bottom", "center"}:
            return None
    elif key in {
        "input.sensitivity",
        "decoration.rounding_power",
        "decoration.blur.noise",
        "decoration.blur.contrast",
        "decoration.blur.brightness",
        "decoration.shadow.scale",
    } or kind.startswith("number"):
        if number(value) is None and not ("boolean" in kind and value in BOOL):
            return "Expected a finite number"
    elif kind in {"integer", "integer|boolean"}:
        if not re.fullmatch(r"-?\d{1,10}", value) and not (
            "boolean" in kind and value in BOOL
        ):
            return "Expected an integer"
    elif kind == "string":
        return ""
    else:
        return None
    return ""
