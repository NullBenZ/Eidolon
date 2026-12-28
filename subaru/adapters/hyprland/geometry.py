"""Shared, bounded monitor parsing for validation and both previews."""

import math
import re
from dataclasses import dataclass

MODE = re.compile(
    r"([0-9]{1,5})x([0-9]{1,5})(?:@([0-9]{1,5}(?:\.[0-9]{1,9})?)(?:Hz)?)?",
    re.IGNORECASE,
)
POSITION = re.compile(r"(-?\d{1,8})x(-?\d{1,8})")
SPECIAL = {"preferred", "highres", "highrr", "auto"}
AUTO = {
    "auto",
    "auto-left",
    "auto-right",
    "auto-up",
    "auto-down",
    "auto-center-left",
    "auto-center-right",
    "auto-center-up",
    "auto-center-down",
}


def mode(value: str):
    m = MODE.fullmatch(value)
    if m and int(m[1]) and int(m[2]) and (not m[3] or float(m[3]) > 0):
        return int(m[1]), int(m[2]), float(m[3]) if m[3] else None


def scale_value(value: str):
    if re.fullmatch(r"(?:[0-9]{1,5}(?:\.\d{0,12})?|\.\d{1,12})", value):
        s = float(value)
        if math.isfinite(s) and s > 0:
            return s


@dataclass
class Screen:
    name: str
    w: int
    h: int
    x: int
    y: int
    scale: float
    transform: int = 0

    @property
    def width(self):
        return (self.h if self.transform % 2 else self.w) / self.scale

    @property
    def height(self):
        return (self.w if self.transform % 2 else self.h) / self.scale


def screen(name, res, pos, scale):
    dims = mode(res)
    p = POSITION.fullmatch(pos)
    s = scale_value(scale)
    if dims and p and s:
        return Screen(name, *dims[:2], int(p[1]), int(p[2]), s)


def matching_outputs(selector, monitors):
    if selector.startswith("desc:"):
        prefix = selector[5:].strip()
        return [
            o for o in monitors or () if prefix and o.description.startswith(prefix)
        ]
    return [o for o in monitors or () if selector == o.name or not selector]


def selected_mode(output, selector):
    """Return a preview approximation. IPC does not label the preferred mode."""
    if selector in {"highres", "highrr"} and output.available_modes:

        def rank(item):
            w, h, _ = mode(item.resolution)
            return (
                (item.refresh_rate, w * h)
                if selector == "highrr"
                else (w * h, item.refresh_rate)
            )

        return max(output.available_modes, key=rank)
    return output.active_mode


def preview_size(resolution, scale):
    """Bound each preview output before allocating a surface."""
    dims = mode(resolution)
    factor = scale_value(scale)
    if not dims or not factor:
        return False
    w, h, hz = dims
    return (
        0.5 <= factor <= 4
        and max(w, h) <= 3840
        and w * h <= 5200000
        and (w / factor) * (h / factor) <= 8500000
        and (hz or 0) <= 1000
    )
