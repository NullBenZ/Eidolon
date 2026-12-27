"""Count concrete scanner records, never estimate the total of a Lua program."""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from time import perf_counter

from .adapters.hyprland import machine, run_checks, schema
from .adapters.hyprland.comparator import compact
from .adapters.hyprland.loader import load_config
from .adapters.hyprland.models import normalize_mods
from .adapters.hyprland.values import color, number
from .report import compact_path, say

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
)
NOTE = "Counts cover encountered records including variables, repeated declarations and unsupported statements. Synthetic monitor summaries are excluded. Dynamic output totals are unknown. Validation counts include failed checks."


def measure(cfg, findings):
    indexed = defaultdict(list)
    for f in findings:
        indexed[f.ordinal].append(f)
    rows = defaultdict(lambda: dict.fromkeys(METRICS, 0))
    details = []
    failed = set()
    texts, trees = {}, {}
    for s in cfg.settings:
        if s.derived:
            continue
        checks = indexed[s.ordinal]
        recognized = s.category != "Unknown"
        resolved = recognized and not (s.reason or s.problem or s.unresolved)
        if s.problem and s.category != "Source":
            failed.add(s.file)
        unknowns = [f.evidence for f in checks if f.label == "UNKNOWN"]
        checked = any(
            f.rule_id not in {"HYP-OVERRIDE", "HYP-001", "HYP-OFF"}
            and f.label != "UNKNOWN"
            for f in checks
        )
        partial = checked and (
            bool(unknowns)
            or any(f.rule_id == "HYP-PART" for f in checks)
            or s.category in {"Keybind", "Startup", "Monitor"}
        )
        status = "partial" if partial else "validated" if checked else "unknown"
        row = rows[s.category]
        row["total"] += 1
        row["parsed"] += int(not s.problem or s.category == "Source" and bool(s.path))
        if s.data.get("registered"):
            row["registrations"] += 1
        if s.reason or s.unresolved:
            row["runtime_effects_unknown"] += 1
        if resolved and not s.overridden:
            option = cfg.options.get(s.setting)
            if s.category == "Keybind" or (
                option
                and option.get("type") in {"integer", "number", "string", "boolean"}
            ):
                row["runtime_candidates"] += 1
            visual = option and option.get("preview")
            if visual:
                row["visual"] += 1
            if visual and not s.dependencies and s.start_byte is not None:
                from .fixes import literal_change

                try:
                    if s.file not in texts:
                        texts[s.file] = cfg.source_text[s.file].encode()
                    literal_change(s, texts[s.file], s.value, cfg.options, trees=trees)
                    row["editable"] += 1
                except (KeyError, ValueError):
                    pass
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
    for finding in compact(findings):
        labels[finding.label.value] += 1
        severities[finding.severity.value] += 1
    totals = {k: sum(r[k] for r in rows.values()) for k in METRICS}
    return {
        "root": cfg.root,
        "format": "Lua" if cfg.root.endswith(".lua") else "Hyprlang",
        "hyprland_version": cfg.schema_version or None,
        "schema_reference": cfg.schema_reference,
        "files_discovered": len(
            set(cfg.files) | {p for s in cfg.sources for p in s.targets}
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
    binds = machine.query("binds")
    result = {}
    if isinstance(binds, list):
        bits = {
            "shift": 1,
            "caps": 2,
            "ctrl": 4,
            "alt": 8,
            "mod2": 16,
            "mod3": 32,
            "super": 64,
            "mod5": 128,
        }
        static = Counter()
        skipped = 0
        for b in cfg.binds:
            if b.overridden:
                continue
            mods = normalize_mods(b.mods).split()
            if any(mod not in bits for mod in mods):
                skipped += 1
                continue
            static[
                (
                    b.submap,
                    sum(bits[m] for m in mods),
                    b.key.lower(),
                    "r" in b.variant[4:],
                )
            ] += 1
        live = Counter(
            (
                b.get("submap", ""),
                b.get("modmask", 0),
                (
                    "code:" + str(b["keycode"])
                    if b.get("keycode")
                    else str(b.get("key", "")).lower()
                ),
                bool(b.get("release")),
            )
            for b in binds
            if isinstance(b, dict)
        )
        result["bindings"] = {
            "live": len(binds),
            "static_effective": sum(static.values()) + skipped,
            "matched": (live & static).total(),
            "uncompared": skipped,
            "live_only": list((live - static).elements()),
            "static_only": list((static - live).elements()),
            "identity": "submap, modifier mask, key, release. Actions not compared.",
        }
    if isinstance(descriptions, list):
        compared = 0
        different = []
        for d in descriptions:
            if not isinstance(d, dict):
                continue
            key = str(d.get("name", "")).replace(":", ".")
            value = cfg.effective.get(key)
            current = d.get("current")
            if value is None or current is None or key.startswith("plugin."):
                continue
            if isinstance(current, bool) and value.lower() in {
                "true",
                "yes",
                "on",
                "1",
                "false",
                "no",
                "off",
                "0",
            }:
                equal = current == (value.lower() in {"true", "yes", "on", "1"})
            elif type(current) in (float, int) and number(value) is not None:
                equal = abs(number(value) - current) < 1e-5
            elif (
                isinstance(current, str)
                and re.fullmatch("[a-fA-F0-9]{8}", current)
                and color(value)
            ):
                equal = color(value).lower() == color("0x" + current).lower()
            elif (
                isinstance(current, str)
                and cfg.options.get(key, {}).get("type") == "string"
            ):
                equal = value == current
            else:
                continue
            compared += 1
            if not equal:
                different.append(key)
        result["options"] = {
            "described": len(descriptions),
            "comparable": compared,
            "different": different,
        }
    return result or {"status": "IPC unavailable"}


def report(args):
    start = perf_counter()
    cfg = load_config(args.path, args.root)
    version, descriptions = schema.current()
    schema.attach(cfg, version, descriptions)
    findings = run_checks(cfg, Path(cfg.root).parent, machine.monitors())
    data = measure(cfg, findings)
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
    say(NOTE, "muted")
    say(
        "Category           Total   Parsed   Static   Checked   Partial   Unknown",
        "heading",
    )
    for category, row in [*sorted(data["categories"].items()), ("All", data["totals"])]:
        say(
            f"{category[:17]:17} {row['total']:6} {row['recognized']:8} {row['resolved']:8} {row['validated']:9} {row['partial']:9} {row['unknown']:9}"
        )
    say(
        f"Unsupported · {data['totals']['unsupported']}   Unresolved dependencies · {data['totals']['unresolved_dependencies']}   {data['elapsed_ms']} ms"
    )
    say(
        " · ".join(
            f"{key.replace('_', ' ')} {data['totals'][key]}" for key in METRICS[1:7]
        )
    )
    if args.live:
        say(json.dumps(data["live"]))
    if args.details or args.verbose:
        for d in data["details"]:
            say(
                f"{compact_path(d['file'])}:{d['line']}  {d['setting']}  {' · '.join(d['reasons'])}",
                "warning",
            )
    else:
        say("Use --details for unknowns and source locations.", "muted")
    return 0
