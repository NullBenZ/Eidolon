"""Bounded simulation, local presentation and explicit live capture."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, PngImagePlugin

from .adapters.hyprland.geometry import AUTO, SPECIAL, mode, scale_value, screen
from .report import say
from .scene import desktop, font, wallpaper


def screens(config, monitors):
    result = []
    outputs = [m for m in config.monitors if not m.overridden]
    if any(m.name for m in outputs):
        outputs = [m for m in outputs if m.name]
    if len(outputs) > 12:
        raise ValueError("Preview supports up to 12 displays")
    for m in outputs:
        if m.resolution in {"disable", "disabled"}:
            continue
        target = next(
            (o for o in monitors or [] if not m.name or o.name == m.name), None
        )
        res = m.resolution
        if res in SPECIAL:
            res = (
                target.active_mode.resolution
                if target and target.active_mode
                else "1600x900"
            )
            say(f"Simulating automatic mode as {res}")
        scale = "1" if m.scale == "auto" else m.scale
        pos = m.position
        if pos in AUTO and mode(res) and scale_value(scale):
            w, h, _ = mode(res)
            x = max((s.x + s.width for s in result), default=0)
            y = 0
            if "left" in pos:
                x = min((s.x for s in result), default=0) - w / float(scale)
            if "up" in pos or "down" in pos:
                x = 0
                y = (
                    min((s.y for s in result), default=0) - h / float(scale)
                    if "up" in pos
                    else max((s.y + s.height for s in result), default=0)
                )
            pos = f"{round(x)}x{round(y)}"
        item = screen(m.name, res, pos, scale)
        if not item or not 0.05 <= item.scale <= 16:
            raise ValueError(
                f"Cannot simulate monitor at {m.file}:{m.line_number}. Check mode, position and scale."
            )
        result.append(item)
    if not outputs:
        active = next((m.active_mode for m in monitors or [] if m.active_mode), None)
        res = active.resolution if active else "1600x900"
        result = [screen("sample", res, "0x0", "1")]
        say(f"No explicit mode. Using {res} at scale 1.")
    return result


def render(config, monitors, background):
    layout = screens(config, monitors)
    if not layout:
        im = Image.new("RGB", (800, 450), "black")
        ImageDraw.Draw(im).text(
            (30, 30),
            "Simulation · all configured displays disabled",
            font=font(18),
            fill="white",
        )
        return im
    left = min(m.x for m in layout)
    top = min(m.y for m in layout)
    width = max(m.x + m.width for m in layout) - left
    height = max(m.y + m.height for m in layout) - top
    factor = min(max(s.scale for s in layout), 2400 / width, 1500 / height)
    image = Image.new(
        "RGB",
        (max(1, round(width * factor)), max(1, round(height * factor))),
        "#090c13",
    )
    for m in layout:
        size = max(1, round(m.width * factor)), max(1, round(m.height * factor))
        tile = desktop(size, factor, config.effective, background)
        image.paste(tile, (round((m.x - left) * factor), round((m.y - top) * factor)))
    return image


def save(im, path, overwrite=False):
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Description", "Eidolon desktop simulation")
    with path.open("wb" if overwrite else "xb") as f:
        im.save(f, "PNG", pnginfo=meta)


def display(cfg, prior, output, reference, options, monitors, overwrite=False):
    say(
        "Simulated desktop · approximate tiling and effects. No desktop capture.",
        "bold cyan",
    )
    if options.backend == "isolated":
        say("Isolated compositor unavailable. Using local simulation.", "yellow")
    if reference:
        try:
            with Image.open(reference, formats=["PNG", "JPEG", "WEBP"]) as im:
                if im.width * im.height > 32000000:
                    raise ValueError("Wallpaper exceeds 32 megapixels")
                background = im.convert("RGB")
        except Image.DecompressionBombError:
            raise ValueError("Wallpaper too large") from None
    else:
        background = wallpaper()
    after = render(cfg, monitors, background)
    before = render(prior, monitors, background) if prior else None
    if output is None:
        output = Path(tempfile.mkdtemp(prefix="eidolon-")) / "simulation.png"
    output = output.expanduser().absolute()
    if output.suffix.lower() != ".png":
        raise ValueError("Choose a .png output path")
    images = {output: after}
    if before is not None:
        w, h = max(before.width, after.width), max(before.height, after.height)
        pair = Image.new("RGB", (2 * w + 12, h + 44), "#10141e")
        for i, (label, im) in enumerate([("before", before), ("after", after)]):
            images[output.with_name(output.stem + "-" + label + ".png")] = im
            x = i * (w + 12)
            ImageDraw.Draw(pair).text(
                (x + 14, 9),
                label.upper() + "   /   SIMULATION",
                font=font(17),
                fill="#d3dbee",
            )
            pair.paste(im, (x + (w - im.width) // 2, 44 + (h - im.height) // 2))
        images[output] = pair
    for path in images:
        if path.is_symlink() or path.exists() and not overwrite:
            raise ValueError(f"Choose an unused output path. {path} exists.")
    for path, im in images.items():
        save(im, path, overwrite)
        say(path)
    if sys.stdout.isatty() and os.getenv("KITTY_WINDOW_ID") and shutil.which("kitten"):
        try:
            subprocess.run(
                ["kitten", "icat", "--stdin=no", str(output)], timeout=10, check=True
            )
        except (OSError, subprocess.SubprocessError):
            say("Inline preview unavailable. Open the PNG above.")
    if options.open_image:
        subprocess.run(["xdg-open", str(output)], timeout=15, check=True)


def screenshot(output: Path):
    output = output.expanduser().absolute()
    if output.suffix.lower() != ".png" or output.exists() or output.is_symlink():
        raise ValueError("Choose an unused .png path for capture")
    with tempfile.TemporaryDirectory(
        prefix="eidolon-capture-", dir=output.parent
    ) as tmp:
        capture = Path(tmp) / "capture.png"
        subprocess.run(["grim", "-t", "png", str(capture)], check=True, timeout=15)
        with Image.open(capture, formats=["PNG"]) as im:
            im.verify()
        capture.chmod(0o600)
        os.link(capture, output)
    say(f"Live screenshot saved to {output}")
