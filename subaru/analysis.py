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
    def edits(self):
        from .edits import EditIndex

        return EditIndex(self.cfg)

    @cached_property
    def coverage(self):
        from .coverage import measure

        return measure(self.cfg, self.raw, analysis=self)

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


def describe(analysis):
    """Enrich analyze JSON without forcing every check to build editor indexes."""
    from bisect import bisect_right

    from .trial import eligible
    from .visual import capability

    cfg = analysis.cfg
    try:
        eligible(analysis)
        trial_reason = ""
    except ValueError as exc:
        trial_reason = str(exc)
    edits = analysis.edits
    records = []
    lines = {}
    for name, data in edits.texts.items():
        lines[name] = [0, *(i + 1 for i, b in enumerate(data) if b == 10)]
    for s in cfg.settings:
        fields = {}
        for key, t in edits.targets.get(s.ordinal, {}).items():
            affected = edits.affected[edits.identity(t)]
            fields[key] = {
                "source": t,
                "affected": affected[:256],
                "affected_count": len(affected),
            }
        column = None
        if s.start_byte is not None and s.file in lines:
            starts = lines[s.file]
            first = starts[bisect_right(starts, s.start_byte) - 1]
            column = len(edits.texts[s.file][first : s.start_byte].decode()) + 1
        records.append(
            {
                "ordinal": s.ordinal,
                "column": column,
                "include_chain": cfg.chains.get(s.ordinal, (s.file,)),
                "validation": analysis.coverage["validation_by_ordinal"].get(s.ordinal),
                "preview": capability(s),
                "literals": fields,
            }
        )
    return {
        "coverage": analysis.coverage,
        "records": records,
        "file_probes": cfg.probes,
        "trial_exclusion": trial_reason or None,
        "inactive": cfg.inactive,
    }
