"""Select a bounded backend, present its results, or explicitly capture live."""

import os
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, PngImagePlugin

from . import nested, viewer, visual
from .adapters.hyprland.comparator import compare_configs
from .adapters.hyprland.geometry import (
    AUTO,
    SPECIAL,
    matching_outputs,
    mode,
    preview_size,
    scale_value,
    screen,
    selected_mode,
)
from .paths import cache
from .report import say
from .scene import desktop, font, wallpaper


def screens(config, monitors):
    result = []
    outputs = [m for m in config.monitors if not m.overridden]
    if monitors and outputs:
        from dataclasses import replace

        claimed = set()
        expanded = []
        for m in sorted(
            outputs, key=lambda m: 2 if not m.name else int(m.name.startswith("desc:"))
        ):
            matches = matching_outputs(m.name, monitors)
            if not matches and m.name:
                expanded.append(m)
            for output in matches:
                if output.name not in claimed:
                    claimed.add(output.name)
                    expanded.append(replace(m, name=output.name))
        outputs = expanded
    elif any(m.name for m in outputs):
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
            selected = selected_mode(target, res) if target else None
            res = selected.resolution if selected else "1600x900"

        scale = "1" if m.scale == "auto" else m.scale
        pos = m.position
        if pos in AUTO and mode(res) and scale_value(scale):
            w, h, _ = mode(res)
            if visual.transform(m) % 2:
                w, h = h, w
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
            if "center" in pos and result:
                if "up" in pos or "down" in pos:
                    x = (
                        min(m.x for m in result)
                        + max(m.x + m.width for m in result)
                        - w / float(scale)
                    ) / 2
                else:
                    y = (
                        min(m.y for m in result)
                        + max(m.y + m.height for m in result)
                        - h / float(scale)
                    ) / 2
            pos = f"{round(x)}x{round(y)}"
        item = screen(m.name, res, pos, scale)
        if not item or not preview_size(res, scale):
            raise ValueError(
                f"Invalid or excessive dimensions (max 3840 per side, 5.2 MP, scale 0.5–4) for monitor at {m.file}:{m.line_number}. Check mode, position and scale."
            )
        item.transform = visual.transform(m)
        result.append(item)
    if not outputs:
        active = next((m.active_mode for m in monitors or [] if m.active_mode), None)
        res = active.resolution if active else "1600x900"
        sample = screen("sample", res, "0x0", "1")
        if (
            not sample
            or max(sample.w, sample.h) > 3840
            or sample.w * sample.h > 5200000
        ):
            raise ValueError("Choose a monitor mode up to 5.2 MP")
        result = [sample]

    return result


def render(config, monitors, background, layout=None):
    if layout is None:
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
    size = max(1, round(width * factor)), max(1, round(height * factor))
    if len(layout) == 1:
        return desktop(size, factor, config.effective, background)
    image = Image.new("RGB", size, "#090c13")
    for m in layout:
        size = max(1, round(m.width * factor)), max(1, round(m.height * factor))
        tile = desktop(size, factor, config.effective, background)
        image.paste(tile, (round((m.x - left) * factor), round((m.y - top) * factor)))
    return image


def changes(cfg, prior):
    """Separate static changes from effects a screenshot cannot show."""
    old = prior.effective if prior else {}
    keys = {
        k
        for k in visual.NESTED | visual.UNSUPPORTED
        if cfg.effective.get(k) != old.get(k)
    }
    unsupported = keys & visual.UNSUPPORTED
    keys -= unsupported

    def outputs(c):
        return {m.name: m for m in c.monitors if not m.overridden} if c else {}

    left, right = outputs(prior), outputs(cfg)
    for name in left.keys() | right.keys():
        a, b = left.get(name), right.get(name)
        if visual.transform(a) != visual.transform(b):
            keys.add("orientation")
        if not a or not b:
            keys.add("resolution")
            if (a or b).scale not in ("1", "1.0"):
                keys.add("scale")
            continue
        if a.scale != b.scale and (
            not scale_value(a.scale) or scale_value(a.scale) != scale_value(b.scale)
        ):
            keys.add("scale")
        if a.resolution != b.resolution:
            if a.resolution.partition("@")[0] != b.resolution.partition("@")[0]:
                keys.add("resolution")
            if a.resolution.partition("@")[2] != b.resolution.partition("@")[2]:
                unsupported.add("refresh rate (static image)")
        if a.position != b.position:
            (keys if len(right) > 1 else unsupported).add("position")
        if a.extras != b.extras and not (visual.transform(a) or visual.transform(b)):
            unsupported.add("monitor extras")
    if any(
        m.extras and not visual.transform(m) and m.extras != ["transform", "0"]
        for m in right.values()
    ):
        unsupported.add("monitor extras including mirroring")
    if visual.rules(cfg) != visual.rules(prior):
        keys.add("window rules")
    if not prior:
        unsupported.update(
            s.setting
            for s in cfg.settings
            if not s.overridden
            and visual.capability(s) in {"unsupported", "runtime rule", "animation"}
        )
    if prior:

        def other_rules(c):
            return [
                (s.setting, s.effective, s.reason)
                for s in c.settings
                if s.category.startswith("Windowrule") and not visual.sample_rule(s)
            ]

        if other_rules(prior) != other_rules(cfg):
            unsupported.add("other window rules")
        for change in compare_configs(prior, cfg, []):
            if change.category.startswith("Windowrule") and "window rules" in keys:
                continue
            if change.item_id not in visual.NESTED and change.category not in {
                "Variable",
                "Source",
                "Monitor",
            }:
                unsupported.add(
                    change.item_id
                    if change.category in {"General", "Decoration", "Master", "Dwindle"}
                    else change.category
                )
    return keys, unsupported


def save(im, path, label):
    meta = PngImagePlugin.PngInfo()
    meta.add_text("Description", "Eidolon · " + label)
    with exclusive(path) as f:
        im.save(f, "PNG", pnginfo=meta, compress_level=1)


def exclusive(path):
    return os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb")


def comparison(before, after, label):
    w, h = max(before.width, after.width), max(before.height, after.height)
    pair = Image.new("RGB", (2 * w + 12, h + 44), "#10141e")
    for i, (title, im) in enumerate([("Before", before), ("After", after)]):
        x = i * (w + 12)
        ImageDraw.Draw(pair).text(
            (x + 14, 9), title + "   /   " + label, font=font(17), fill="#d3dbee"
        )
        pair.paste(im, (x + (w - im.width) // 2, 44 + (h - im.height) // 2))
    return pair


def background_image(reference):
    if not reference:
        return wallpaper()
    try:
        with Image.open(
            Path(reference).expanduser(), formats=["PNG", "JPEG", "WEBP"]
        ) as im:
            if im.width * im.height > 16000000:
                raise ValueError("Wallpaper exceeds 16 megapixels")
            return im.convert("RGB")
    except Image.DecompressionBombError:
        raise ValueError("Wallpaper too large") from None


def generate(
    configs, layouts, monitors, background, options, keys, *, notify=say, cancel=None
):
    if options.backend == "isolated":
        notify(
            "Legacy isolated option uses simulation. Choose nested for genuine rendering.",
            "yellow",
        )
    if options.backend in {"auto", "nested"}:
        try:
            deadline = time.monotonic() + options.timeout
            images = []
            selected = []  # Keep both comparison states on the same verified node.
            for cfg, layout in zip(configs, layouts):
                if cancel is not None:
                    check_cancel(cancel)
                    notify(
                        "Rendering original configuration"
                        if len(configs) == 2 and not images
                        else "Rendering preview"
                    )
                images.append(
                    nested.render(
                        cfg.effective,
                        layout,
                        background,
                        max(0.01, deadline - time.monotonic()),
                        visual.rules(cfg),
                        fullscreen="decoration.fullscreen_opacity" in keys,
                        gpu_path=selected[0] if selected else options.gpu,
                        selected=selected,
                        **({"cancel": cancel} if cancel is not None else {}),
                    )
                )
            return images, "COMPOSITOR RENDERED"
        except (
            OSError,
            RuntimeError,
            ValueError,
            subprocess.SubprocessError,
            ImportError,
        ) as exc:
            if options.backend == "nested":
                raise ValueError(
                    f"UNAVAILABLE · {exc}. Run eidolon doctor --preview."
                ) from exc
            notify(f"Nested unavailable · {exc}. Using simulation.", "yellow")
    if cancel is not None:
        check_cancel(cancel)
        notify("Rendering simulation")
    return [
        render(c, monitors, background, layout) for c, layout in zip(configs, layouts)
    ], "SIMULATED"


def omitted_effects(configs, keys, label):
    skipped = set()
    if label == "COMPOSITOR RENDERED" and "decoration.fullscreen_opacity" in keys:
        skipped.update(
            keys
            - {"decoration.fullscreen_opacity", "resolution", "scale", "orientation"}
        )
    for key in keys:
        if key.startswith(("master.", "dwindle.")) and not any(
            c.effective.get("general.layout", "dwindle") == key.split(".")[0]
            for c in configs
        ):
            skipped.add(key)
        if key.endswith("_border") and all(
            c.effective.get("general.border_size") == "0" for c in configs
        ):
            skipped.add(key)
        for prefix in ("decoration.blur.", "decoration.shadow."):
            if (
                key.startswith(prefix)
                and not key.endswith(".enabled")
                and all(
                    c.effective.get(prefix + "enabled", "true").lower()
                    in {"0", "false", "off", "no"}
                    for c in configs
                )
            ):
                skipped.add(key)
    if label == "SIMULATED":
        skipped.update(
            keys - visual.SIMULATED - {"resolution", "scale", "position", "orientation"}
        )
        for c in configs:
            for key in keys & c.effective.keys() & visual.NESTED:
                if not visual.simulated(key, c.effective[key]):
                    skipped.add(key)
                    continue
                try:
                    visual.literal(key, c.effective[key])
                except ValueError:
                    skipped.add(key)
    return skipped


def display(
    cfg,
    prior,
    output,
    reference,
    options,
    monitors,
    *,
    filename=None,
    warnings=(),
    notify=say,
    cancel=None,
    monitor=None,
):
    started = time.monotonic()
    keys, skipped = changes(cfg, prior)
    if not keys:
        raise ValueError(
            "UNAVAILABLE · No renderable visual changes. " + ", ".join(sorted(skipped))
        )
    if output is not None:
        output = output.expanduser().absolute()
        if output.suffix.lower() != ".png" or output.exists() or output.is_symlink():
            raise ValueError("Choose an unused .png output path")
    configs = [prior, cfg] if prior else [cfg]
    layouts = [screens(c, monitors) for c in configs]
    background = background_image(reference or options.wallpaper)
    images, label = generate(
        configs,
        layouts,
        monitors,
        background,
        options,
        keys,
        notify=notify,
        cancel=cancel,
    )
    if monitor:
        for i, (im, layout) in enumerate(zip(images, layouts)):
            screen = next((m for m in layout if m.name == monitor), None)
            if not screen:
                raise ValueError("Selected output missing or disabled")
            left = min(m.x for m in layout)
            top = min(m.y for m in layout)
            sx = im.width / (max(m.x + m.width for m in layout) - left)
            sy = im.height / (max(m.y + m.height for m in layout) - top)
            x, y = round((screen.x - left) * sx), round((screen.y - top) * sy)
            images[i] = im.crop(
                (
                    x,
                    y,
                    x + max(1, round(screen.width * sx)),
                    y + max(1, round(screen.height * sy)),
                )
            )
    skipped.update(omitted_effects(configs, keys, label))
    if (
        prior
        and images[0].size == images[1].size
        and not ImageChops.difference(*images).getbbox()
    ):
        skipped.update(keys)
        notify("No visible pixel difference in this scene.", "yellow")
    notes = [
        label
        + (
            " · PARTIAL"
            if skipped and keys - skipped
            else " · UNAVAILABLE effect"
            if skipped
            else ""
        )
    ]
    if keys - skipped:
        notes.append("Rendered · " + ", ".join(sorted(keys - skipped)))
    if skipped:
        notes.append("Not demonstrated · " + ", ".join(sorted(skipped)))
    if any(
        m.resolution in SPECIAL or m.scale == "auto"
        for c in configs
        for m in c.monitors
        if not m.overridden
    ):
        notes.append(
            "Automatic modes use the active or sample size. Auto scale uses 1×."
        )
    if any(c.monitors for c in configs):
        notes.append("Virtual modes do not verify physical display support.")
    for text in notes:
        notify(text)
    if prior:
        for key in sorted(keys & visual.NESTED):
            notes.append(
                f"{key}   {prior.effective.get(key, 'default')[:120]} → {cfg.effective.get(key, 'default')[:120]}"
            )
    else:
        for text in warnings:
            notify(text, "warning")
    notes.extend(warnings)
    for layout, title in zip(layouts, ["Before", "After"] if prior else ["After"]):
        notes.append(
            title
            + "   "
            + "   ".join(
                f"{s.w}×{s.h} at {s.scale:g}× · {s.width:g}×{s.height:g} logical"
                for s in layout
            )
        )
    if cancel is not None:
        check_cancel(cancel)
        notify("Writing comparison" if prior else "Writing image")
    default = output is None
    if default:
        output = Path(tempfile.mkdtemp(prefix="eidolon-", dir=cache("previews"))) / (
            "comparison.png" if prior else "after.png"
        )
    files = {output: images[-1]}
    view = output
    if prior:
        a, b = [
            output.with_name(("" if default else output.stem + "-") + part + ".png")
            for part in ("before", "after")
        ]
        view = output.with_suffix(".html")
        files = {a: images[0], b: images[1], output: comparison(*images, label)}
    for path in {*files, view}:
        if path.exists() or path.is_symlink():
            raise ValueError(f"Choose an unused output path. {path} exists.")
    for path, im in files.items():
        save(im, path, label)
    if prior:
        with exclusive(view) as f:
            f.write(
                viewer.page(
                    a,
                    b,
                    output,
                    str(filename or cfg.root),
                    "\n".join(notes),
                    options.comparison,
                ).encode()
            )
    notify(f"{output} · {time.monotonic() - started:.2f}s", "dim")
    if prior:
        notify(view, "dim")
    else:
        notify(notes[-1], "dim")
    inline = None
    if options.display in {"auto", "inline"}:
        inline = viewer.thumbnails(output, (a, b) if prior else None)
    if options.open_image or options.display == "viewer":
        viewer.open_viewer(view)
    return view, inline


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
    say(f"LIVE CAPTURE saved to {output}")


def check_cancel(cancel):
    from concurrent.futures import CancelledError

    if cancel.is_set():
        raise CancelledError()


def record_frames(cfg, prior, path, options, monitors, wallpaper):
    if options.backend not in {"auto", "nested"}:
        raise ValueError("Animation frames require the private nested compositor")
    path = path.expanduser()
    path.mkdir(mode=0o700)
    for label, config in (("before", prior), ("after", cfg)):
        if not config:
            continue
        layout = screens(config, monitors)
        if len(layout) != 1 or layout[0].w * layout[0].h > 3_000_000:
            raise ValueError("Recording needs a single output up to 3 MP")
        frames = nested.render(
            config.effective,
            layout,
            background_image(wallpaper or options.wallpaper),
            options.timeout,
            visual.rules(config),
            gpu_path=options.gpu,
            animation=config,
        )
        for i, (elapsed, image) in enumerate(frames):
            save(
                image,
                path / f"{label}-{i}-{round(1000 * elapsed)}ms.png",
                "COMPOSITOR RENDERED · window opening",
            )
        say(
            f"{label} · 8 half-resolution samples over {frames[-1][0]:.2f}s · window opening only"
        )
