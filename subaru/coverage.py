"""Count concrete scanner records, never estimate the total of a Lua program."""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter

from .adapters.hyprland import machine, schema
from .adapters.hyprland.comparator import compact
from .adapters.hyprland.loader import load_config
from .report import compact_path, say, unique
from .visual import capability

COMPLEX_VALUE = re.compile(r"""[\\'"{}$]""")

METRICS = (
    "total",
    "parsed",
    "editable",
    "visual",
    "runtime_candidates",
    "runtime_effects_unknown",
    "registrations",
    "recognized",
    "resolved",
    "validated",
    "partial",
    "unknown",
    "unsupported",
    "unresolved_dependencies",
    "effective",
    "directly_editable",
    "indirectly_editable",
    "manually_editable",
    "correctable",
    "previewable",
    "bindings",
    "effective_bindings",
)
NOTE = "Counts cover encountered records including variables, repeated declarations and unsupported statements. Synthetic monitor summaries are excluded. Dynamic output totals are unknown. Validation counts include failed checks."


def measure(cfg, findings, *, analysis=None):
    from .edits import EditIndex

    # A single plain Hyprlang assignment has one unambiguous RHS. Avoid
    # building a token map if the report only needs a yes/no answer.
    simple = (
        not cfg.sources
        and not cfg.root.endswith(".lua")
        and all(
            s.category != "Unknown"
            and not s.dependencies
            and not s.reason
            and not s.problem
            and not s.scope
            and not s.derived
            and s.file in cfg.source_text
            and s.start_byte is not None
            and s.end_line == s.line_number
            and s.value
            and s.raw_line.endswith(s.value)
            and s.category not in {"Pragma", "Probe", "Iteration"}
            and not COMPLEX_VALUE.search(s.value)
            and (s.category in {"Variable", "Keybind"} or "," not in s.value)
            and "=" in s.raw_line
            for s in cfg.settings
        )
    )
    edits = None if simple else (analysis.edits if analysis else EditIndex(cfg))
    correctable = set()
    candidates = set()
    checked = set()
    incomplete = set()
    uncertainty = defaultdict(list)
    for f in findings:
        if f.severity == "ERROR" or f.rule_id in {"HYP-OPTION", "HYP-003"}:
            candidates.add(f.ordinal)
        if f.label == "UNKNOWN":
            uncertainty[f.ordinal].append(f.evidence)
        elif f.rule_id not in {"HYP-OVERRIDE", "HYP-001", "HYP-OFF"}:
            checked.add(f.ordinal)
            if f.rule_id == "HYP-PART":
                incomplete.add(f.ordinal)
    if analysis and candidates:
        try:
            from bisect import bisect_right

            positions = defaultdict(list)
            for path, fix in analysis.choices(cfg):
                positions[str(path)].append(fix.start)
            for offsets in positions.values():
                offsets.sort()
            for record in cfg.settings:
                if (
                    record.ordinal in candidates
                    and record.file in positions
                    and record.start_byte is not None
                ):
                    offsets = positions[record.file]
                    i = bisect_right(offsets, record.end_byte - 1)
                    if i and offsets[i - 1] >= record.start_byte:
                        correctable.add(record.ordinal)
        except (OSError, ValueError):
            pass
    rows = defaultdict(lambda: dict.fromkeys(METRICS, 0))
    details = []
    failed = set()
    statuses = {}
    for s in cfg.settings:
        if s.derived:
            continue
        recognized = s.category != "Unknown"
        resolved = recognized and not (s.reason or s.problem or s.unresolved)
        if s.problem and s.category != "Source":
            failed.add(s.file)
        unknowns = uncertainty.get(s.ordinal)
        if s.ordinal not in checked:
            status = "unknown"
        elif (
            unknowns
            or s.ordinal in incomplete
            or s.category in {"Startup", "Monitor"}
            or s.category == "Keybind"
            and s.dispatcher in {"exec", "execr"}
        ):
            status = "partial"
        else:
            status = "validated"
        row = rows[s.category]
        row["total"] += 1
        row["parsed"] += int(not s.problem or s.category == "Source" and bool(s.path))
        if s.data.get("registered") and s.category in {"Keybind", "Event", "Gesture"}:
            row["registrations"] += 1
        if (
            s.reason
            or s.unresolved
            or s.category in {"Startup", "Keybind", "Event", "Gesture", "Monitor"}
            and unknowns
        ):
            row["runtime_effects_unknown"] += 1
        if resolved and not s.overridden:
            option = cfg.options.get(s.setting)
            if s.category == "Keybind" or (
                option
                and option.get("type") in {"integer", "number", "string", "boolean"}
            ):
                row["runtime_candidates"] += 1
            row["effective"] += 1
        if s.category == "Keybind":
            row["bindings"] += 1
            if not s.overridden:
                row["effective_bindings"] += 1
        row["manually_editable"] += int(s.file in cfg.source_text)
        if s.ordinal in correctable:
            row["correctable"] += 1
        if simple:
            row["directly_editable"] += 1
            row["editable"] += 1
        else:
            targets = edits.targets.get(s.ordinal)
            if targets:
                indirect = all(t.indirect for t in targets.values())
                row["indirectly_editable" if indirect else "directly_editable"] += 1
                row["editable"] += int(not indirect)
        if s.category not in {"Variable", "Keybind", "Source", "Startup"}:
            visual = capability(s)
            if visual != "nonvisual":
                row["visual"] += 1
                if (
                    not s.overridden
                    and resolved
                    and visual in {"native", "native+simulation", "virtual layout"}
                ):
                    row["previewable"] += 1
        statuses[s.ordinal] = status
        row["recognized"] += int(recognized)
        row["resolved"] += int(resolved)
        row["unsupported"] += int(not recognized)
        row["unresolved_dependencies"] += int(
            bool(s.unresolved or s.category == "Source" and (s.reason or s.problem))
        )
        row[status] += 1
        if unknowns or not resolved or status == "unknown":
            details.append(
                {
                    "file": s.file,
                    "line": s.line_number,
                    "ordinal": s.ordinal,
                    "setting": s.setting,
                    "status": status,
                    "reasons": unknowns
                    or [
                        s.problem
                        or s.reason
                        or (
                            "Unbound shortcut"
                            if s.overridden
                            else "No applicable check"
                        )
                    ],
                }
            )
    labels = Counter()
    severities = Counter()
    for finding in analysis.findings if analysis else compact(findings):
        labels[finding.label.value] += 1
        severities[finding.severity.value] += 1
    totals = {k: sum(r[k] for r in rows.values()) for k in METRICS}
    missing = [
        s
        for s in cfg.sources
        if s.problem in {"Missing source", "Module not found locally"}
    ]
    literal_missing = set()
    for s in missing:
        if s.setting == "require" or any(ch in s.path for ch in "*?["):
            continue
        path = Path(s.path)
        if not s.file.endswith(".lua"):
            path = path.expanduser()
        literal_missing.add(str((Path(s.file).parent / path).absolute()))
    return {
        "root": cfg.root,
        "missing_sources": len(missing),
        "missing_paths": sorted(literal_missing),
        "diagnostic_count": sum(labels.values()),
        "unique_unknown_findings": sum(
            1 for _ in unique(f for f in findings if f.label == "UNKNOWN")
        )
        if labels.get("UNKNOWN")
        else 0,
        "validation_by_ordinal": statuses,
        "format": "Lua" if cfg.root.endswith(".lua") else "Hyprlang",
        "hyprland_version": cfg.schema_version or None,
        "schema_reference": cfg.schema_reference,
        "files_discovered": len(
            set(cfg.files)
            | literal_missing
            | {p for s in cfg.sources for p in s.targets}
        ),
        "files_read": len(cfg.files),
        "files_without_syntax_errors": len(set(cfg.files) - failed),
        "totals": totals,
        "categories": dict(rows),
        "details": details,
        "note": NOTE,
        "runtime_evaluation": False,
        "runtime_resolved": None,
        "inactive_lines": len(cfg.inactive),
        "findings": dict(labels),
        "severity": dict(severities),
    }


def compare_live(cfg, descriptions):
    from .adapters.hyprland import runtime

    binds = machine.query("binds")
    result = {}
    if isinstance(binds, list):
        result["bindings"] = runtime.bindings(cfg, binds)
    if isinstance(descriptions, list):
        result["options"] = runtime.options(cfg, descriptions)
    return result or {"status": "IPC unavailable"}


def support_lines(totals):
    for title, fields in (
        (
            "Records",
            (
                ("total", "encountered"),
                ("recognized", "recognized"),
                ("resolved", "statically resolved"),
            ),
        ),
        (
            "Validation",
            (
                ("validated", "fully checked"),
                ("partial", "partial"),
                ("unknown", "unknown"),
            ),
        ),
        (
            "Editing",
            (
                ("directly_editable", "direct"),
                ("indirectly_editable", "via origin"),
                ("correctable", "correctable"),
            ),
        ),
        ("Appearance", (("visual", "visual"), ("previewable", "still-preview inputs"))),
    ):
        yield f"{title:<12}" + " · ".join(
            f"{totals[name]} {label}" for name, label in fields
        )


def report(args):
    start = perf_counter()
    cfg = load_config(args.path, args.root)
    version, descriptions = schema.current()
    schema.attach(cfg, version, descriptions)
    from .analysis import Analysis

    data = Analysis(cfg, machine.monitors()).coverage
    watched = machine.watched([Path(cfg.root)])
    data["watched_by_session"] = True if watched else None
    if args.live:
        data["live"] = compare_live(cfg, descriptions)
    data["elapsed_ms"] = round((perf_counter() - start) * 1000, 2)
    if args.json:
        print(json.dumps(data))
        return 0
    say(
        f"{data['format']} · {compact_path(cfg.root)} · Hyprland {version or 'unknown (offline)'}",
        "heading",
    )
    say(
        f"Files · {data['files_read']} read / {data['files_discovered']} discovered · {data['files_without_syntax_errors']} without reported syntax errors"
    )
    say("Configuration support", "heading")
    for line in support_lines(data["totals"]):
        say(line)
    say(
        f"Unsupported · {data['totals']['unsupported']}   Unresolved dependencies · {data['totals']['unresolved_dependencies']}"
    )
    if args.details or args.verbose:
        say(NOTE, "muted")
        say(
            "Category           Total  Recognized   Static   Checked   Partial   Unknown",
            "heading",
        )
        for category, row in sorted(data["categories"].items()):
            say(
                f"{category[:17]:17} {row['total']:6} {row['recognized']:11} {row['resolved']:8} {row['validated']:9} {row['partial']:9} {row['unknown']:9}"
            )
    if args.live:
        say("Live comparison", "heading")
        live = data["live"]
        if "status" in live:
            say(live["status"])
        if "bindings" in live:
            b = live["bindings"]
            say(
                f"Bindings · {b['matched']} identities matched · {b['actions_matched']} actions matched · {b['actions_different']} different · {b['actions_unobservable']} inconclusive"
            )
            if b["actions_unobservable"]:
                parts = b["action_comparison"]
                say(
                    f"Inconclusive · {parts['runtime_callback_opaque']} opaque callbacks · "
                    f"{parts['unsupported_comparison']} unsupported · "
                    f"{parts['inconclusive']} insufficient evidence"
                )
            for group in ("static_only", "live_only"):
                for submap, mask, key, release in b[group]:
                    say(
                        f"{group} · {submap or 'default'} · mask {mask} · {key} · {'release' if release else 'press'}"
                    )
        if "options" in live:
            o = live["options"]
            say(
                f"Options · {o['described']} described · {o['comparable']} comparable · {len(o['different'])} different"
            )
            for k in o["different"]:
                say(k)
    if args.details or args.verbose:
        for d in data["details"]:
            say(
                f"{compact_path(d['file'])}:{d['line']}  {d['setting']}  {' · '.join(d['reasons'])}",
                "warning",
            )
    else:
        say("Use --details for unknowns and source locations.", "muted")
    return 0
