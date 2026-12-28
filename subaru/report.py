"""Terminal rendering. Treat every config, path and provider string as literal text."""

import os
import re
from pathlib import Path

from rich.console import Console
from rich.text import Text

from .adapters.hyprland.comparator import compact, issues
from .adapters.hyprland.geometry import screen
from .diagnostics import safe_text

ROLES = [
    "text",
    "secondary",
    "heading",
    "before",
    "after",
    "success",
    "warning",
    "error",
    "interactive",
    "muted",
]
SURFACES = {"background": "#18191B", "panel": "#222426", "selected": "#303235", "silver": "#C6C2D3", "line": "#51555A"}
PALETTES = {
    "subaru": "#E8E6DF #B0B1AC #E5C58A #B0B1AC #A8BCC2 #A8BE97 #E2B66D #E08078 #E5C58A #939792",
    "mono": "default " * 10,
    "tokyo-night": "#C0CAF5 #A9B1D6 #7AA2F7 #A9B1D6 #7DCFFF #9ECE6A #E0AF68 #F7768E #BB9AF7 #787C99",
    "native": "default default blue default cyan green yellow red magenta bright_black",
    "light": "#25324a #414f68 #194dad #54627c #006781 #32652a #855600 #a92f51 #653598 #636e86",
}
ALIASES = {
    "red": "error",
    "bold red": "error",
    "green": "success",
    "yellow": "warning",
    "magenta": "interactive",
    "bold cyan": "heading",
    "bold": "heading",
    "dim": "muted",
}


console: Console

def configure(theme="subaru", no_color=False):
    global console, colors
    colors = dict(zip(ROLES, PALETTES[theme].split()))
    console = Console(
        highlight=False, markup=False, no_color=no_color or theme=="mono" or "NO_COLOR" in os.environ
    )


configure()


def compact_path(path):
    value = str(path)
    prefix = str(Path.home()) + "/"
    return "~/" + value[len(prefix) :] if value.startswith(prefix) else value


def say(value, style=None):
    text = safe_text(value)
    console.print(
        Text(text, style=colors.get(ALIASES.get(style, style), colors["text"]))
    )


def _parse_monitor_state(state_str, name):
    parts = (state_str or "").split(" | ")
    if len(parts) == 3 and all(
        part.startswith(prefix)
        for part, prefix in zip(parts, ("Res: ", "Pos: ", "Scale: "))
    ):
        return screen(name, *(part.split(": ", 1)[1] for part in parts))


def unique(findings):
    seen = set()
    for f in compact(findings):
        key = f.source, f.line_number, f.rule_id, f.evidence, f.title
        if key not in seen:
            yield f
            seen.add(key)


def show_finding(f, location=True):
    style = {"ERROR": "error", "WARNING": "warning", "INFO": "muted"}[f.severity]
    title = {
        "HYP-004": "Unsupported display mode",
        "HYP-SCALE": "Monitor scale",
        "HYP-003": "Output name",
    }.get(f.rule_id, f.title)
    if location and f.source:
        say(f"{compact_path(f.source)}:{f.line_number}", "secondary")
    say(f"{title}   {f.severity.value}   [{f.label.value}]", style)
    detail, _, available = f.evidence.partition(" Available modes: ")
    say(
        "  "
        + detail
        + (" (verified)" if not f.source and f.label == "VERIFIED" else ""),
        "secondary",
    )
    if available:
        say("  Available modes   " + available, "after")
    if f.recommendation:
        say("  " + f.recommendation)


def count(n, noun):
    return f"{n} {noun}" + ("" if n == 1 else "s")


def summary(cfg, findings, changes=None, new=None):
    problems = list(unique(issues(findings) if new is None else new))
    say(
        "SUBARU   Configuration review"
        if changes is not None
        else "SUBARU   Configuration check",
        "heading",
    )
    info = (
        [count(len(changes), "change")]
        if changes is not None
        else [count(len(cfg.files), "file"), count(len(cfg.settings), "setting")]
    )
    info.extend(
        [
            count(sum(f.severity == "ERROR" for f in problems), "error"),
            count(sum(f.severity == "WARNING" for f in problems), "warning"),
        ]
    )
    say("   ".join(info))
    if new is not None:
        existing = sum(f not in new for f in unique(issues(findings)))
        if existing:
            say(count(existing, "existing issue") + " · V for details", "muted")
    else:
        say(f"{sum(f.label == 'UNKNOWN' for f in unique(findings))} unchecked", "muted")


def state(value):
    match = re.fullmatch(r"Res: (\S+) \| Pos: (\S+) \| Scale: (\S+)", value)
    if not match:
        return value
    res, _, hz = match[1].partition("@")
    return (
        f"{res}  "
        + (hz.removesuffix("Hz") + " Hz  " if hz else "")
        + f"Scale: {match[3]}  Position: {match[2]}"
    )


def render_effect_view(changes, overall_summary=None, *, fresh=None, compact=True):
    if not changes:
        say("No semantic changes detected.", "muted")
    if fresh is None:
        say("EFFECT VIEW", "heading")
    shown = set()
    for c in sorted(
        changes, key=lambda c: not any(f.severity == "ERROR" for f in c.findings)
    ):
        title = "Display mode" if c.category == "Monitor" else c.category
        if fresh is None and c.category == "Monitor":
            title = "Layout preview"
        if not compact:
            say("")
        say(f"{compact_path(c.location)}  {title} · {c.item_id}", "heading")
        if c.impact:
            say(c.impact, "warning" if c.impact in {"unresolved", "risk"} else "muted")
        if len(c.affected) > 1:
            say("Affected · " + ", ".join(map(compact_path, c.affected[:12])), "muted")
        if c.before_state is not None:
            say("BEFORE   " + state(c.before_state), "before")
        if c.after_state is not None:
            invalid = any(f.severity == "ERROR" for f in c.findings)
            say("AFTER    " + state(c.after_state), "error" if invalid else "after")
        if c.category == "Monitor":
            a, b = (
                _parse_monitor_state(value, c.item_id)
                for value in (c.before_state, c.after_state)
            )
            if a and b:
                area = (b.width * b.height / (a.width * a.height) - 1) * 100
                size = (b.scale / a.scale - 1) * 100
                if area or size:
                    say(
                        f"Logical area {area:+.1f}% · UI scale {size:+.1f}%",
                        "secondary",
                    )
        for f in unique(c.findings):
            identity = (f.source, f.line_number, f.rule_id, f.title, f.evidence)
            if (fresh is None or f in fresh) and identity not in shown:
                show_finding(f, False)
                shown.add(identity)
        if c.meaning:
            say("AI prediction · " + c.meaning, "interactive")
        if c.fix:
            say("AI suggestion · " + c.fix, "interactive")
    for f in unique(fresh or []):
        if (f.source, f.line_number, f.rule_id, f.title, f.evidence) not in shown:
            show_finding(f)
    if overall_summary:
        say("AI summary · " + overall_summary, "interactive")
