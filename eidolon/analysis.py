"""Shared read-only configuration snapshot for CLI, workspace and editors."""

import os
import time
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from .adapters.hyprland import machine, run_checks, schema
from .adapters.hyprland.comparator import compact
from .adapters.hyprland.loader import load_config
from .adapters.hyprland.models import HyprlandConfig


@dataclass
class Analysis:
    cfg: HyprlandConfig
    monitors: list | None
    elapsed: float = 0

    def __post_init__(self):
        self.raw = run_checks(self.cfg, Path(self.cfg.root).parent, self.monitors)
        self.findings = list(compact(self.raw))

    @cached_property
    def index(self):
        from .diagnostics import Diagnostics

        return Diagnostics(self.cfg)

    @cached_property
    def coverage(self):
        from .coverage import measure

        return measure(self.cfg, self.raw)

    def subset(self, kind):
        if kind == "all":
            return self.findings.copy()
        if kind == "unknown":
            return [f for f in self.findings if f.label == "UNKNOWN"]
        severity = kind.upper().rstrip("S")
        return [f for f in self.findings if f.severity == severity]

    def choices(self, original, only=None, link=None):
        from . import fixes

        result = []
        before = fixes.by_target(original, original.settings, "file")
        after = fixes.by_target(self.cfg, self.cfg.settings, "file")
        findings = fixes.by_target(self.cfg, self.raw, "source")
        for file, (real, _) in self.cfg.files.items():
            if (only and only.source != file) or (link and str(link) != file):
                continue
            data = self.cfg.source_text[file].encode()
            for fix in fixes.file_choices(
                before[real],
                after[real],
                self.cfg,
                Path(real),
                data,
                findings[real],
                self.monitors,
            ):
                if not only or only.line_number == data.count(b"\n", 0, fix.start) + 1:
                    result.append((Path(file), fix))
        return result


def analyze(path, root=None):
    start = time.perf_counter()
    cfg = load_config(path, root)
    # hyprctl requires a session signature, even for the version query.
    if os.getenv("HYPRLAND_INSTANCE_SIGNATURE"):
        schema.attach(cfg, *schema.current())
        monitors = machine.monitors()
    else:
        schema.attach(cfg)
        monitors = None
    result = Analysis(cfg, monitors)
    result.elapsed = (time.perf_counter() - start) * 1000
    return result
