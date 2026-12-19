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
        return (self.h if self.transform%2 else self.w) / self.scale

    @property
    def height(self):
        return (self.w if self.transform%2 else self.h) / self.scale


def screen(name, res, pos, scale):
    dims = mode(res)
    p = POSITION.fullmatch(pos)
    s = scale_value(scale)
    if dims and p and s:
        return Screen(name, *dims[:2], int(p[1]), int(p[2]), s)
