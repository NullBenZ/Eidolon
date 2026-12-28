"""Keyboard controls for the same bounded values used by the renderer."""

import re
from functools import partial

from .. import visual
from ..adapters.hyprland.values import color, gradient, number
from ..workspace import declaration
from . import panes

CATEGORIES = {
    "general": [
        "general.gaps_out",
        "general.gaps_in",
        "general.border_size",
        "general.col.active_border",
        "general.col.inactive_border",
    ],
    "decoration": [
        "decoration.rounding",
        "decoration.rounding_power",
        "decoration.active_opacity",
        "decoration.inactive_opacity",
        "decoration.fullscreen_opacity",
        "decoration.dim_inactive",
        "decoration.dim_strength",
    ],
    "blur": sorted(k for k in visual.NESTED if ".blur." in k),
    "shadow": sorted(k for k in visual.NESTED if ".shadow." in k),
    "animation": ["animations.enabled"],
    "layout": [
        "general.layout",
        "master.orientation",
        "master.mfact",
        "dwindle.force_split",
    ],
}
SWITCHES = visual.BOOLEANS | {"animations.enabled"}
TOKEN = re.compile(r"rgba?\([^()]*\)|0x[0-9a-fA-F]{8}")


def channel(value, stop, index, step):
    match = list(TOKEN.finditer(value))[stop]
    token = match.group()
    data = bytearray.fromhex(color(token)[1:])
    if not 0 <= data[index] + step <= 255:
        raise ValueError("Color channels range from 0 to 255")
    data[index] += step
    if token.startswith("0x"):
        result = "0x" + (data[3:] + data[:3]).hex()
    elif token.startswith("rgb(") and data[3] == 255:
        result = "rgb(" + data[:3].hex() + ")"
    else:
        result = "rgba(" + data.hex() + ")"
    return value[: match.start()] + result + value[match.end() :]


def bounds(key, cfg):
    low, high, kind = visual.RANGES.get(key, (0, 120, int))
    option = cfg.options[key]
    return (
        max(low, option.get("minimum") or low),
        min(high, option.get("maximum") or high),
        kind,
    )


def label(key, value, cfg):
    group = key.split(".")[-2]
    title = key.split(".")[-1].replace("_", " ").capitalize()
    title = {"Gaps out": "Outer gaps", "Gaps in": "Inner gaps"}.get(title, title)
    if group in {"blur", "shadow"}:
        title = group.title() + " " + title.lower()
    if key == "animations.enabled":
        title = "Animations · edit only"
    if key in SWITCHES:
        value = "[on]" if value.lower() in {"true", "1", "yes", "on"} else "[off]"
    elif (key in visual.RANGES or key in visual.SPACING) and number(value) is not None:
        lo, hi, _ = bounds(key, cfg)
        pos = max(0, min(11, round((float(value) - lo) * 11 / (hi - lo))))
        value = f"{value:<6} " + ("─" * pos + "●" + "─" * (11 - pos))
    return f"{title:<19} {value}"


class Controls:
    pending = None
    timer_adjust = None
    category_name = ""
    swatches = None

    def controls(self, category="", refresh=False):
        cfg = self.analysis.cfg
        category = category.lower().strip().rstrip("s")
        if category == "opacity":
            category = "decoration"
        if category and category not in CATEGORIES:
            raise ValueError("Choose " + ", ".join(CATEGORIES))
        self.category_name = category
        keys = (
            CATEGORIES[category]
            if category
            else [k for group in CATEGORIES.values() for k in group]
        )
        self.keys_live = [k for k in keys if k in cfg.effective and k in cfg.options]
        rows = []
        indirect = {
            s.setting for s in cfg.settings if s.dependencies and not s.overridden
        }
        for key in self.keys_live:
            text = label(key, cfg.effective[key], cfg)
            if key in indirect:
                text = f"{key}   {cfg.effective[key]} · indirect"
            rows.append((text, partial(self.exact, key)))
        missing = [k for k in keys if k not in cfg.effective and k in cfg.options]
        if missing:
            rows.append(
                ("Add setting to root draft…", partial(self.add_setting, missing))
            )
        rows.append(("Other sources · edit manually", self.live_files))
        rows.append(("Try temporarily", partial(self.execute, "try")))
        title = f"Appearance · {category.title() or 'Configured'} · schema {cfg.schema_reference}"
        if refresh:
            menu = self.stack[-1]
            if menu.kind == "channels":
                self.channels(self.color_key, self.stop_index, True)
                return
            menu.rows = rows
            self.draw()
        else:
            self.picture = "both"
            self.choose(
                title,
                rows,
                kind="appearance",
                detail=lambda _, width, height: panes.appearance(self, width, height),
            )

    def add_setting(self, missing):
        w = self.live.work

        def ask(key):
            revision = w.revision

            def insert(value):
                self.start(
                    "Verifying new declaration",
                    partial(w.adjust, key, value, revision, True),
                    lambda _: self.live_menu(),
                )

            self.ask(f"Append {key} to {w.root.name}", insert)

        self.choose(
            "Only if absent · " + str(w.root),
            [(k, partial(ask, k)) for k in missing],
            True,
        )

    def exact(self, key):
        cfg = self.analysis.cfg
        w = self.live.work
        try:
            item = declaration(cfg, key)
        except ValueError as exc:
            self.note(str(exc), "warning")
            for s in cfg.settings:
                if s.setting == key:
                    self.note(f"{s.file}:{s.line_number} · {s.raw_line}")
            self.live_files()
            return
        value = cfg.effective[key]
        self.note(f"{item.file}:{item.line_number} · {key}")
        change = partial(self.change_value, key, w.revision)
        if key in visual.ENUMS:
            self.choose(
                key, [(v, partial(change, v)) for v in sorted(visual.ENUMS[key])]
            )
        elif key in SWITCHES:
            self.choose(key, [(v, partial(change, v)) for v in ["true", "false"]])
        elif key in visual.COLORS and gradient(value):
            rows = [
                (f"Stop {i + 1}   {c}", partial(self.channels, key, i))
                for i, c in enumerate(gradient(value)[0])
            ]
            rows.append(
                ("Enter color or gradient", partial(self.ask, key, change, value))
            )
            self.choose(key, rows)
        else:
            self.ask(key, change, value)

    def channels(self, key, stop, refresh=False):
        self.color_key, self.stop_index = key, stop
        cfg = self.analysis.cfg
        original = self.live.work.base.cfg.effective.get(key, "")
        value = cfg.effective.get(key, "")
        colors = gradient(value)
        if not colors or stop >= len(colors[0]):
            self.live_menu()
            return
        current = colors[0][stop]
        old = gradient(original)
        before = old[0][stop] if old and stop < len(old[0]) else "absent"
        rows = [
            (
                f"{name:<10} {v:3}  " + "━" * round(v / 16),
                partial(self.channel_input, key, stop, i, v),
            )
            for i, (name, v) in enumerate(
                zip(("Red", "Green", "Blue", "Alpha"), bytes.fromhex(current[1:]))
            )
        ]
        title = f"Stop {stop + 1}    ▉ {before}   →   ▉ {current}"
        self.swatches = (before, current)
        if refresh:
            self.stack[-1].rows = rows
            self.stack[-1].title = title
            self.draw()
        else:
            self.choose(title, rows, kind="channels")

    def channel_input(self, key, stop, index, old):
        value = self.analysis.cfg.effective[key]
        revision = self.live.work.revision

        def accept(text):
            if not text.isdigit() or not 0 <= int(text) <= 255:
                raise ValueError("Choose 0–255")
            self.change_value(
                key, revision, channel(value, stop, index, int(text) - old)
            )

        self.ask("Channel · 0–255", accept, str(old))

    def change_value(self, key, revision, value):
        if self.stack[-1].kind not in {"appearance", "channels"}:
            while self.stack and self.stack[-1].kind != "appearance":
                self.stack.pop()
        if key in visual.COLORS and re.fullmatch(
            "#?[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?", value
        ):
            raw = value.lstrip("#")
            value = ("rgb(" if len(raw) == 6 else "rgba(") + raw + ")"
        # Clear provisional slider text, including when validation fails.
        self.controls(self.category_name, refresh=True)
        self.start(
            "Checking draft",
            partial(self.live.work.adjust, key, value, revision),
            lambda _: self.refresh_controls(),
        )

    def flush_adjust(self):
        if self.pending:
            args = self.pending
            self.pending = None
            self.timer_adjust.stop()
            if (
                self.live
                and self.stack
                and self.stack[-1].kind in {"appearance", "channels"}
            ):
                self.change_value(*args)

    def handle(self, key):
        menu = self.active()
        if self.live and menu and menu.kind in {"appearance", "channels"}:
            if key in {"left", "right"}:
                self.adjust_control(key)
                return
            if self.pending:
                self.flush_adjust()
                return
        super().handle(key)

    def action_adjust(self, key):
        try:
            self.adjust_control(key)
        except (ValueError, IndexError, KeyError) as exc:
            self.failure(exc)

    def adjust_control(self, key):
        if self.job:
            return
        if self.pending and key in {"ctrl+z", "ctrl+y", "p"}:
            self.flush_adjust()
            return
        if key in {"ctrl+z", "ctrl+y"}:
            self.undo_live(key == "ctrl+y")
            return
        if key == "d":
            self.end_live()
            return
        if key == "u":
            self.undo_live()
            return
        if key == "p":
            self.live_preview()
            return
        menu = self.active()
        i = menu.index
        channels = menu.kind == "channels"
        if not channels and i >= len(self.keys_live):
            return
        name = self.color_key if channels else self.keys_live[i]
        w = self.live.work
        cfg = self.analysis.cfg
        declaration(cfg, name)
        if key == "space" and name not in SWITCHES:
            return
        value = self.pending[2] if self.pending else cfg.effective[name]
        sign = -1 if key.endswith("left") else 1
        step = sign * (5 if key.startswith("shift") else 1)
        if key == "r":
            if name not in w.base.cfg.effective:
                raise ValueError("No original declaration · reset file instead")
            value = w.base.cfg.effective[name]
        elif channels:
            value = channel(value, self.stop_index, i, step)
        elif name in SWITCHES:
            value = "false" if visual.literal(name, value) == "true" else "true"
        elif name in visual.ENUMS:
            choices = sorted(visual.ENUMS[name])
            value = choices[(choices.index(value) + sign) % len(choices)]
        elif number(value) is not None and name not in visual.COLORS:
            lo, hi, kind = bounds(name, cfg)
            n = float(value) + step * (0.01 if kind is float else 1)
            if not lo <= round(n, 3) <= hi:
                self.note(f"Range {lo}–{hi} · unchanged", "warning")
                return
            value = str(kind(round(n, 3)))
        else:
            self.exact(name)
            return
        if self.pending:
            self.timer_adjust.stop()
        self.pending = (name, self.pending[1] if self.pending else w.revision, value)
        text = "  " + value if channels else label(name, value, cfg)
        menu.rows[i] = (text + "  ·", menu.rows[i][1])
        self.draw()
        self.timer_adjust = self.set_timer(0.12, self.flush_adjust)
