"""Positive list shared by preview classification and safe Lua serialization."""

import re

from .adapters.hyprland.values import BOOL, COLORS, GAPS, OPACITY, gradient, number

BOOLEANS = {
    "decoration.blur.enabled",
    "decoration.shadow.enabled",
    "decoration.dim_inactive",
    "decoration.blur.ignore_opacity",
}
RANGES = {
    "decoration.blur.vibrancy": (0, 1, float),
    "decoration.blur.vibrancy_darkness": (0, 1, float),
    "general.border_size": (0, 32, int),
    "decoration.rounding": (0, 128, int),
    "decoration.rounding_power": (1, 10, float),
    "decoration.shadow.range": (0, 64, int),
    "decoration.shadow.render_power": (1, 4, int),
    "decoration.blur.size": (1, 32, int),
    "decoration.blur.passes": (1, 5, int),
    "decoration.dim_strength": (0, 1, float),
    "master.mfact": (0.1, 0.9, float),
    "dwindle.force_split": (0, 2, int),
    **{key: (0, 1, float) for key in OPACITY},
}
ENUMS = {
    "general.layout": {"dwindle", "master", "scrolling", "monocle"},
    "master.orientation": {"left", "right", "top", "bottom", "center"},
}
OFFSET = "decoration.shadow.offset"
SPACING = GAPS - {"general.gaps_workspaces"}
NESTED = {OFFSET} | BOOLEANS | COLORS | SPACING | RANGES.keys() | ENUMS.keys()
SIMULATED = NESTED - {
    OFFSET,
    "decoration.blur.vibrancy",
    "decoration.blur.vibrancy_darkness",
    "decoration.fullscreen_opacity",
    "decoration.rounding_power",
    "decoration.shadow.render_power",
    "dwindle.force_split",
    "decoration.blur.ignore_opacity",
}
UNSUPPORTED = {"general.gaps_workspaces", "animations.enabled"}


def simulated(key, value):
    return key in SIMULATED and (
        key != "master.orientation" or value in {"left", "right"}
    )


def literal(key, value):
    if key == OFFSET and re.fullmatch(r"-?[0-9]{1,2} +-?[0-9]{1,2}", value):
        x, y = map(int, value.split())
        return f"{{x={x},y={y}}}"
    if (key in BOOLEANS or key == "animations.enabled") and value.lower() in BOOL:
        return "true" if value.lower() in {"true", "yes", "on", "1"} else "false"
    if key in RANGES:
        lo, hi, kind = RANGES[key]
        n = number(value)
        if n is not None and lo <= n <= hi and (kind is float or n.is_integer()):
            return str(kind(n))
    if key in SPACING:
        values = value.split()
        if 1 <= len(values) <= 4 and all(
            re.fullmatch("[0-9]{1,3}", s) and int(s) <= 120 for s in values
        ):
            return (
                "{" + ",".join(str(int(v)) for v in values) + "}"
                if len(values) > 1
                else str(int(values[0]))
            )
    if key in ENUMS and value in ENUMS[key]:
        return '"' + value + '"'
    if key in COLORS and (parsed := gradient(value)):
        colors, angle = parsed
        items = ['"rgba(' + c[1:] + ')"' for c in colors]
        if len(items) == 1:
            return items[0]
        if key.endswith("_border") and 0 <= angle <= 360 and float(angle).is_integer():
            return "{colors={" + ",".join(items) + "},angle=" + str(int(angle)) + "}"
    raise ValueError(f"Unsupported or unsafe preview value for {key}")


def assignment(key, value):
    expr = literal(key, value)
    for part in reversed(key.split(".")):
        expr = "{" + part + "=" + expr + "}"
    return "hl.config(" + expr + ")"


def config(settings, screen, window_rules=(), layout=None):
    # Only registry keys and canonical literals reach Lua. No source fragments.
    lines = [
        f'hl.monitor({{output="",mode="{screen.w:d}x{screen.h:d}",position="0x0",transform={screen.transform:d},scale={float(screen.scale)}}})',
        "hl.config({animations={enabled=false},xwayland={enabled=false},misc={disable_watchdog_warning=true,disable_hyprland_logo=true,disable_splash_rendering=true},dwindle={force_split=2}})",
    ]
    if layout and len(layout) > 1:
        lines.pop(0)
        for i, s in enumerate(layout, 1):
            lines.append(
                f'hl.monitor({{output="WAYLAND-{i}",mode="{s.w:d}x{s.h:d}",position="{s.x:d}x{s.y:d}",transform={s.transform:d},scale={float(s.scale)}}})'
            )
            title = ("Workspace", "Terminal", "Files")[i - 1]
            lines.append(
                f'hl.window_rule({{match={{title="^{title}$"}},monitor="WAYLAND-{i}"}})'
            )
    for key in sorted(NESTED & settings.keys()):
        lines.append(assignment(key, settings[key]))
    lines.extend(rule for value in window_rules if (rule := window_rule(value)))
    return "\n".join(lines)


def window_rule(value):
    # A deliberately tiny subset. No user-supplied regex or dispatch options.
    match = re.fullmatch(
        r"match:title\s+(Workspace|Terminal|Files)\s*,\s*(rounding|border_size)\s+([0-9]{1,2})",
        value,
    )
    if match:
        title, key, n = match.groups()
        if key == "rounding" or int(n) <= 32:
            return f'hl.window_rule({{match={{title="^{title}$"}},{key}={int(n)}}})'


def sample_rule(item):
    """Canonicalize the same tiny title/effect subset for both languages."""
    if item.setting != "windowrule" or item.reason or item.unresolved or item.problem:
        return None
    value = item.effective
    if item.data:
        match = item.data.get("match")
        if not isinstance(match, dict) or match.keys() != {"title"}:
            return None
        title = match["title"]
        if not isinstance(title, str):
            return None
        keys = item.data.keys() - {"match"}
        if len(keys) != 1 or not keys <= {"rounding", "border_size"}:
            return None
        key = next(iter(keys))
        if type(item.data[key]) is not int:
            return None
        value = f"match:title {title}, {key} {item.data[key]}"
    value = re.sub(r"^(match:title\s+)\^(Workspace|Terminal|Files)\$", r"\1\2", value)
    return value if window_rule(value) else None


def rules(cfg):
    return [rule for s in cfg.settings if (rule := sample_rule(s))] if cfg else []


def transform(m):
    if m and (match := re.fullmatch(r"transform[,=]([0-7])", ",".join(m.extras))):
        return int(match[1])
    return 0


def motion(cfg):
    """Serialize only checked opening/fade leaves, never raw Lua."""
    from .adapters.hyprland.parser import fields

    enabled = literal(
        "animations.enabled", cfg.effective.get("animations.enabled", "true")
    )
    lines = [f"hl.config({{animations={{enabled={enabled}}}}})"]
    curves = {"default", "linear"}
    for item in cfg.settings:
        if item.setting not in {"bezier", "animation"}:
            continue
        args = fields(item.effective)
        if item.setting == "bezier":
            name = args[0]
            points = [number(v) for v in args[1:]]
            if (
                len(points) != 4
                or not re.fullmatch("[a-zA-Z0-9_]{1,48}", name)
                or not all(p is not None and 0 <= p <= 1 for p in points)
            ):
                raise ValueError("Unsupported curve")
            a, b, c, d = points
            lines.append(
                f'hl.curve("{name}",{{type="bezier",points={{{{{a},{b}}},{{{c},{d}}}}}}})'
            )
            curves.add(name)
            continue
        leaf = args[0]
        if leaf not in {
            "global",
            "windows",
            "windowsIn",
            "windowsMove",
            "fade",
            "fadeIn",
            "border",
            "borderangle",
        }:
            continue
        _, on, speed, curve, style = (args + [""] * 4)[:5]
        on = literal("animations.enabled", on)
        extra = ""
        if on == "true":
            value = number(speed)
            if (
                value is None
                or not 0 < value <= 100
                or curve not in curves
                or not re.fullmatch(
                    r"(?:slide|popin(?: (?:[0-9]{1,2}|100)%)?|once|loop)?", style
                )
            ):
                raise ValueError("Unsupported animation speed, style or curve")
            extra = f',speed={value},bezier="{curve}"'
            if style:
                extra += f',style="{style}"'
        lines.append(f'hl.animation({{leaf="{leaf}",enabled={on}{extra}}})')
    return "\n".join(lines)


def capability(item):
    """Per-value support. A supported input still needs a working backend."""
    key = item.setting
    if key in NESTED:
        if item.reason or item.unresolved:
            return "unresolved"
        try:
            literal(key, item.effective)
        except ValueError:
            return "unsupported"
        return "native+simulation" if simulated(key, item.effective) else "native"
    if item.category == "Monitor":
        from .adapters.hyprland.geometry import AUTO, POSITION, SPECIAL, preview_size

        if item.extras and not re.fullmatch(
            r"transform[,=][0-7]", ",".join(item.extras)
        ):
            return "unsupported"
        if item.reason or item.unresolved:
            return "unresolved"
        if item.resolution in SPECIAL or item.scale == "auto":
            return "hardware-dependent"
        if preview_size(item.resolution, item.scale) and (
            item.position in AUTO or POSITION.fullmatch(item.position)
        ):
            return "virtual layout"
        return "unsupported"
    if item.category in {"Animation", "Bezier", "Spring", "Animations"}:
        return "animation"
    if item.category in {"Windowrule", "Layerrule", "Workspace", "Workspacerule"}:
        return "native" if sample_rule(item) else "runtime rule"
    if (
        key in UNSUPPORTED
        or key.startswith(
            (
                "decoration.",
                "group.",
                "general.col.",
                "cursor.",
                "dwindle.",
                "master.",
                "scrolling.",
            )
        )
        or key
        in {
            "misc.background_color",
            "misc.disable_hyprland_logo",
            "misc.force_default_wallpaper",
        }
    ):
        return "unsupported"
    return "nonvisual"
