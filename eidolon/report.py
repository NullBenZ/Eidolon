"""Terminal rendering. Treat every config, path and provider string as literal text."""

import re

from rich.console import Console
from rich.text import Text

from .adapters.hyprland.comparator import compact, issues, visual
from .adapters.hyprland.geometry import screen

console = Console(highlight=False, markup=False)


def say(value, style=None):
    text = re.sub(
        r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]",
        "?",
        str(value).encode("utf-8", "replace").decode(),
    )
    console.print(Text(text, style=style or ""))


def _parse_monitor_state(state_str, name):
    parts = (state_str or "").split(" | ")
    if len(parts) == 3 and all(
        part.startswith(prefix)
        for part, prefix in zip(parts, ("Res: ", "Pos: ", "Scale: "))
    ):
        return screen(name, *(part.split(": ", 1)[1] for part in parts))


def _render_layout_preview(changes):
    for c in changes:
        if c.category != "Monitor":
            continue
        a, b = (
            _parse_monitor_state(state, c.item_id)
            for state in (c.before_state, c.after_state)
        )
        if not (a or b):
            continue
        say("Layout preview · schematic [LIKELY]", "cyan")
        factor = max(m.width for m in (a, b) if m)
        for title, m in (("BEFORE", a), ("AFTER", b)):
            if m:
                width = max(
                    1, int(max(1, min(console.width - 10, 44)) * m.width / factor)
                )
                say(f"{title} {'━' * width} {m.width:g}×{m.height:g}")
        if a and b:
            if (a.w, a.h) == (b.w, b.h):
                say(f"Physical resolution unchanged at {a.w}×{a.h}.")
            size = (b.scale / a.scale - 1) * 100
            area = (b.width * b.height / (a.width * a.height) - 1) * 100
            say(
                f"Logical area {area:+.1f}% · UI approx. {abs(size):.1f}% {'smaller' if size < 0 else 'larger' if size else 'change'} at equal pixel density."
            )
        for f in c.findings:
            if f.severity == "ERROR" and f.label == "VERIFIED":
                say(f"{f.evidence} (verified)", "red")


def show_finding(f):
    style = {"ERROR": "red", "WARNING": "yellow", "INFO": "dim"}[f.severity]
    say(
        f"{f.source}:{f.line_number}  {f.title}  {f.severity.value} [{f.label.value}]  {f.evidence}",
        style,
    )
    if f.recommendation:
        say(f"  {f.recommendation}")


def summary(cfg, findings, changes=None, new=None):
    problems = issues(findings) if new is None else new
    counts = f"{len(cfg.files)} files · {len(cfg.settings)} settings"
    if changes is not None:
        counts += f" · {len(changes)} changed · visual changes {'yes' if visual(changes) else 'no'}"
    say(counts, "bold")
    unknown = sum(f.label == "UNKNOWN" for f in compact(findings))
    say(
        f"{'New ' if new is not None else ''}{sum(f.severity == 'ERROR' for f in problems)} errors · {sum(f.severity == 'WARNING' for f in problems)} warnings · {unknown} unknown"
        + (
            f" · {sum(f not in new for f in issues(findings))} existing issues"
            if new is not None
            else ""
        )
    )


def render_effect_view(changes, overall_summary=None):
    say("EFFECT VIEW", "bold cyan")
    if not changes:
        say("No semantic changes detected.")
    for c in changes:
        say(f"{c.location}  {c.category}  {c.item_id}", "bold")
        if c.before_state is not None:
            say("BEFORE  " + c.before_state, "red")
        if c.after_state is not None:
            say("AFTER   " + c.after_state, "green")
        for f in c.findings:
            show_finding(f)
        if not c.findings:
            say("[UNKNOWN] No applicable validation result.", "dim")
        if c.meaning:
            say("AI prediction · " + c.meaning, "magenta")
        if c.fix:
            say("AI suggestion · " + c.fix, "magenta")
    _render_layout_preview(changes)
    if overall_summary:
        say("AI summary · " + overall_summary, "magenta")
