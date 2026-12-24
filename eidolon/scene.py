"""Deterministic desktop illustration. All documents and shell output are synthetic."""

import math
import random
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

INK = "#d4d9e8"
MUTED = "#8490a6"
TEAL = "#82dac8"
BLUE = "#91baff"
GOLD = "#f9c482"
PINK = "#ddabfb"


@lru_cache(maxsize=48)
def font(size):
    for path in (
        "NotoSansMono-Regular.ttf",
        "DejaVuSansMono.ttf",
        "LiberationMono-Regular.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            pass
    return ImageFont.load_default(size)


@lru_cache(maxsize=1)
def wallpaper():
    """A mountain landscape drawn once at a fixed aspect ratio."""
    rng = random.Random(18)
    sky = Image.linear_gradient("L").resize((1600, 1000))
    im = ImageOps.colorize(
        sky, "#283964", "#fbac7d", mid="#aa7d9e", midpoint=106, whitepoint=155
    )
    draw = ImageDraw.Draw(im)
    for _ in range(180):
        x, y = rng.randrange(1600), rng.randrange(330)
        draw.point((x, y), "#e6d4c9")
    draw.ellipse((1120, 310, 1280, 470), "#ffdcab")
    for layer, color in enumerate(
        ("#a3667b", "#865477", "#533f68", "#333452", "#18263d")
    ):
        heights = [rng.uniform(-90, 90) for _ in range(10)]
        points = []
        for x in range(1600):
            k = x // 200
            f = x / 200 - k
            y = (
                415
                + layer * 100
                + heights[k] * (1 - f)
                + heights[k + 1] * f
                + 66 * math.sin(x / 210 + layer)
                + 26 * math.sin(x / 63 + layer)
                + 9 * math.cos(x / 19)
                + rng.uniform(-4, 4)
            )
            points.append((x, y))
            if layer >= 3 and rng.random() < 0.48:
                h = rng.randint(7, 25) * (layer - 2)
                draw.polygon(
                    [(x - h / 6, y + 7), (x, y - h), (x + h / 6, y + 7)], color
                )
        draw.polygon(points + [(1600, 1000), (0, 1000)], fill=color)
    return im


def paint_border(size, value, default):
    from .adapters.hyprland.values import gradient

    colors, degrees = gradient(value) or ([default], 0)
    if len(colors) == 1:
        return Image.new("RGBA", size, colors[0])
    angle = math.radians(degrees % 360)
    dx, dy = math.cos(angle), math.sin(angle)
    w, h = size
    span = abs(dx) * w + abs(dy) * h
    strip = Image.new("RGBA", (len(colors), 1))
    for i, c in enumerate(colors):
        strip.paste(c, (i, 0, i + 1, 1))
    strip = strip.resize((1024, 1), Image.Resampling.BILINEAR)
    return strip.transform(
        size,
        Image.Transform.AFFINE,
        (
            1023 * dx / span,
            1023 * dy / span,
            1023 * (max(-dx * w, 0) + max(-dy * h, 0)) / span,
            0,
            0,
            0.5,
        ),
    )


def app(size, kind, unit):
    w, h = size
    im = Image.new("RGBA", size, ("#171b27", "#111722", "#202532")[kind])
    d = ImageDraw.Draw(im)
    fs = max(7, round(15 * unit))
    f = font(fs)
    line = round(fs * 1.55)
    pad = fs

    def label(x, y, s, c=INK):
        d.text((x, y), s, font=f, fill=c)
        return x + round(d.textlength(s, font=f))

    def row(n, parts):
        x = pad
        for s, c in parts:
            x = label(x, pad + n * line, s, c)

    if kind == 0:
        d.rectangle((0, 0, w, 2 * fs), fill="#232a39")
        label(pad, fs // 3, "  config.py    +    │   test_config.py", TEAL)
        lines = [
            ("from ", "pathlib", " import ", "Path"),
            ("from ", "dataclasses", " import ", "dataclass"),
            (),
            (),
            ("@dataclass", "", "", ""),
            ("class ", "Workspace", ":", ""),
            ("    ", "root", ": ", "Path"),
            ("    ", "layout", ": str = ", '"dwindle"'),
            (),
            ("    def ", "modules", "(self):", ""),
            ("        return ", "sorted", "(self.root.glob(", "'*.conf'))"),
            (),
            ("    def ", "describe", "(self):", ""),
            ("        ", "count", " = len(self.modules())", ""),
            ("        return ", "f", "", '"{count} files"'),
            (),
            (),
            ("if ", "__name__", " == ", '"__main__":'),
            ("    ", "path", " = Path.home() / ", "'.config/hypr'"),
            ("    ", "workspace", " = Workspace(path)", ""),
            ("    ", "print", "(workspace.describe())", ""),
            (),
            ("# Keep local overrides last.", "", "", ""),
        ]
        for n, parts in enumerate(lines, 1):
            y = fs * 2 + fs // 2 + (n - 1) * line
            if n == 10:
                d.rectangle((0, y - 1, w, y + line - 1), fill="#242c40")
            x = label(pad, y, f"{n:2}   ", MUTED)
            for s, c in zip(parts, (PINK, BLUE, INK, GOLD)):
                x = label(x, y, s, c)
        d.rectangle((0, h - 2 * fs, w, h), fill="#293143")
        label(pad, h - 2 * fs + fs // 3, "NORMAL   main   config.py", TEAL)
        if w > fs * 26:
            label(w - fs * 9, h - 2 * fs + fs // 3, "py   10:12", INK)
    elif kind == 1:
        row(0, [("dev ", TEAL), ("~/src/eidolon ", BLUE), ("on main", PINK)])
        row(1, [("> ", TEAL), ("git status --short", INK)])
        row(2, [(" M ", GOLD), ("eidolon/report.py", INK)])
        row(3, [("?? ", GOLD), ("tests/test_preview.py", INK)])
        row(5, [("> ", TEAL), ("python -m pytest -q", INK)])
        row(6, [("." * 32, TEAL), ("  [100%]", MUTED)])
        row(7, [("32 passed in 0.86s", TEAL)])
        row(9, [("> ", TEAL), ("ls", INK)])
        row(10, [("eidolon/   tests/   ", BLUE), ("README.md   pyproject.toml", INK)])
        row(12, [("> ", TEAL), ("█", INK)])
    else:
        d.rectangle((0, 0, w, 3 * fs), fill="#2b3242")
        label(pad, fs * 0.8, "‹   ›    Home  /  src  /  eidolon", INK)
        sidebar = fs * 8 if w > fs * 25 else 0
        if sidebar:
            d.rectangle((0, fs * 3, sidebar, h), fill="#191f2c")
            for i, s in enumerate(
                ["Home", "Desktop", "Documents", "Downloads", "Pictures", "Trash"]
            ):
                label(pad, fs * 4 + i * line * 1.35, s, TEAL if i == 0 else MUTED)
        for i, s in enumerate(
            ["eidolon", "tests", "LICENSE", "README.md", "pyproject.toml"]
        ):
            x = sidebar + pad
            y = round(fs * 4 + i * line * 1.4)
            if i == 0:
                d.rectangle((sidebar, y - fs // 3, w, y + line), fill="#364565")
            if i < 2:
                d.rectangle((x, y, x + fs * 0.5, y + fs * 0.4), fill=BLUE)
                d.rounded_rectangle(
                    (x, y + fs * 0.2, x + fs * 1.25, y + fs), 2, fill=BLUE
                )
            else:
                d.rectangle((x + fs * 0.15, y, x + fs * 0.95, y + fs), outline=INK)
            label(x + fs * 2, y, s)
            if w - x > fs * 21:
                label(
                    w - fs * 7,
                    y,
                    ["Folder", "Folder", "1.1 KB", "6.4 KB", "892 B"][i],
                    MUTED,
                )
    return im


def gaps(value, unit, limit):
    from .adapters.hyprland.values import number

    parts = [number(x) for x in value.split()]
    if not 1 <= len(parts) <= 4 or None in parts:
        return [0] * 4
    t, r, b, l = (parts * 4)[:4]
    if len(parts) == 3:
        l = r
    return [max(0, min(limit, round(n * unit))) for n in (t, r, b, l)]


def desktop(size, unit, settings, background):
    from .adapters.hyprland.values import gradient, number

    w, h = size
    backdrop_image = ImageOps.fit(background, size)
    canvas = backdrop_image.copy()
    if min(size) < 48:
        return canvas
    get = settings.get

    def scalar(key, default, cap):
        v = number(get(key, str(default)))
        return max(0, min(cap, default if v is None else v))

    def enabled(key, default):
        return get(key, default).lower() in ("yes", "true", "1", "on")

    top, right, bottom, left = gaps(get("general.gaps_out", "20"), unit, min(size) // 5)
    it, ir, ib, il = gaps(get("general.gaps_in", "5"), unit, min(size) // 10)
    x, y = w - right, h - bottom
    layout = get("general.layout", "dwindle")
    ratio = scalar("master.mfact", 0.55, 1) if layout == "master" else 0.5
    mid = left + round((x - left) * ratio)
    half = (top + y) // 2
    boxes = [
        (left, top, mid - ir, y),
        (mid + il, top, x, half - ib),
        (mid + il, half + it, x, y),
    ]
    if layout == "master" and get("master.orientation") == "right":
        boxes = [(w - c, b, w - a, d) for a, b, c, d in boxes]
    if layout == "scrolling":
        boxes = [(left, top, mid - ir, y), (mid + il, top, x, y)]
    elif layout == "monocle":
        boxes = [(left, top, x, y)]
    for kind, (a, b, c, d) in enumerate(boxes):
        width, height = c - a, d - b
        if min(width, height) < 20:
            continue
        border = min(
            round(unit * scalar("general.border_size", 2, 64)), min(width, height) // 4
        )
        radius = min(
            round(unit * scalar("decoration.rounding", 0, 128)), min(width, height) // 2
        )
        state = "inactive" if kind else "active"
        alpha = scalar(f"decoration.{state}_opacity", 1, 1)
        if kind == 1:
            alpha *= 0.84
        if kind and enabled("decoration.dim_inactive", "false"):
            content_dim = 1 - scalar("decoration.dim_strength", 0.5, 1)
        else:
            content_dim = 1
        mask = Image.new("L", (width, height))
        ImageDraw.Draw(mask).rounded_rectangle(
            (0, 0, width - 1, height - 1), radius, fill=255
        )
        if enabled("decoration.shadow.enabled", "true"):
            spread = round(unit * scalar("decoration.shadow.range", 6, 64))
            if spread:
                # Pillow uses three box blurs. Include their full support and
                # preserve the original edge behavior at the canvas boundary.
                pad = 3 * (spread + 1)
                x0, y0 = max(0, a - pad), max(0, b + spread // 2 - pad)
                x1, y1 = min(w, c + pad), min(h, d + spread // 2 + pad)
                shade = Image.new("L", (x1 - x0, y1 - y0))
                shade.paste(mask, (a - x0, b + spread // 2 - y0))
                shade = shade.filter(ImageFilter.GaussianBlur(spread)).point(
                    lambda p: p * 0.65
                )
                shadow = get(
                    "decoration.shadow.color"
                    if not kind
                    else "decoration.shadow.color_inactive",
                    get("decoration.shadow.color", ""),
                )
                tint = (gradient(shadow) or (["#080910ff"], 0))[0][0]
                canvas.paste(
                    tint[:7],
                    (x0, y0, x1, y1),
                    shade.point(lambda p, alpha=int(tint[7:], 16): p * alpha / 255),
                )
        window = canvas.crop((a, b, c, d))
        if border:
            fill = paint_border(
                window.size,
                get(f"general.col.{state}_border", ""),
                "#89b4fa" if not kind else "#484e62",
            )
            window.paste(fill, (0, 0), fill)
        inner = (width - 2 * border, height - 2 * border)
        content = app(inner, kind, unit).convert("RGB")
        if alpha < 1:
            backdrop = backdrop_image.crop(
                (a + border, b + border, c - border, d - border)
            )
            if enabled("decoration.blur.enabled", "true"):
                r = (
                    scalar("decoration.blur.size", 8, 64)
                    * scalar("decoration.blur.passes", 1, 8) ** 0.5
                )
                backdrop = backdrop.filter(ImageFilter.GaussianBlur(r * unit))
            content = Image.blend(backdrop, content, alpha)
        if content_dim < 1:
            content = content.point(lambda p, dim=content_dim: p * dim)
        inner_mask = Image.new("L", inner)
        ImageDraw.Draw(inner_mask).rounded_rectangle(
            (0, 0, inner[0] - 1, inner[1] - 1), max(0, radius - border), fill=255
        )
        window.paste(content, (border, border), inner_mask)
        canvas.paste(window, (a, b), mask)
    return canvas
