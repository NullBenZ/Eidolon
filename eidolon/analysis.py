"""Shared read-only configuration snapshot for CLI, workspace and editors."""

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
        return [
            f
            for f in self.findings
            if kind == "all"
            or (
                f.label == "UNKNOWN"
                if kind == "unknown"
                else f.severity == kind.upper().rstrip("S")
            )
        ]

    def choices(self, original, only=None, link=None):
        from . import fixes

        result = []
        for file, (real, _) in self.cfg.files.items():
            if (only and only.source != file) or (link and str(link) != file):
                continue
            data = self.cfg.source_text[file].encode()
            for fix in fixes.alternatives(
                original, self.cfg, Path(real), data, self.raw, self.monitors
            ):
                line = data.count(b"\n", 0, fix.start) + 1
                if not only or only.line_number == line:
                    result.append((Path(file), fix))
        return result


def analyze(path, root=None):
    start = time.perf_counter()
    cfg = load_config(path, root)
    schema.attach(cfg, *schema.current())
    result = Analysis(cfg, machine.monitors())
    result.elapsed = (time.perf_counter() - start) * 1000
    return result
