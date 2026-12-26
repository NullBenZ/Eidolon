from collections import Counter, defaultdict
from dataclasses import dataclass

from eidolon.models import Finding, Label, Severity

from .checks import executable, finding, unknown
from .models import BindDirective, HyprlandConfig, MonitorDirective, UnknownDirective
from .values import VISUAL


@dataclass
class ConfigChange:
    category: str
    item_id: str
    before_state: str | None
    after_state: str | None
    findings: list[Finding]
    meaning: str | None = None
    fix: str | None = None
    location: str = ""
    impact: str = ""
    affected: tuple[str, ...] = ()


def group(config: HyprlandConfig):
    groups = defaultdict(list)
    for s in config.settings:
        key: str | tuple[str, str] = s.setting
        state = s.effective
        if isinstance(s, MonitorDirective):
            key = s.name or "All"
            state = f"Res: {s.resolution} | Pos: {s.position} | Scale: {s.scale}"
            if s.extras:
                state += " | " + ",".join(s.extras)
        elif isinstance(s, BindDirective):
            key = s.signature
            state = (
                ("" if s.variant == "bind" else s.variant + " ")
                + (s.description + " " if s.description else "")
                + s.dispatcher
                + " "
                + s.arg
            ).strip()
            if s.overridden:
                state += " (unbound)"
        elif isinstance(s, UnknownDirective):
            key = (s.setting, s.raw_line.strip())
            state = (
                s.content
                if not s.setting or s.value == s.effective
                else s.content + " → " + s.effective
            )
        elif s.category == "Startup":
            key = "commands"
            state = s.setting + " " + s.effective
        elif s.category == "Source":
            key = "includes"
            state = s.setting + " " + s.effective
        if s.reason:
            state += " · unresolved · " + s.reason
            if s.category != "Unknown":
                state += " · " + s.raw_line
            callback = s.data.get("callback")
            if callback:
                state += " · " + callback["source"]
        if s.overridden and s.category != "Keybind":
            state += " (overridden)"
        groups[s.category, key].append((state, s))
    return groups


def compact(findings):
    seen = set()
    for f in findings:
        if f.rule_id == "HYP-001":
            if f.evidence in seen:
                continue
            seen.add(f.evidence)
        yield f


def compare_configs(
    old_c: HyprlandConfig, new_c: HyprlandConfig, new_findings: list[Finding]
) -> list[ConfigChange]:
    before, after = group(old_c), group(new_c)
    indexed = defaultdict(list)
    for f in new_findings:
        indexed[f.source, f.line_number].append(f)
    changes = []
    for category, key in dict.fromkeys([*after, *before]):
        left = before[category, key]
        right = after[category, key]

        def states(items):
            return [state for state, _ in items]

        if states(left) == states(right):
            # Same effective value but a different dependency, e.g. replacing $gap with a literal.
            if [s.dependencies for _, s in left] == [s.dependencies for _, s in right]:
                continue

            def dependencies(items):
                return [
                    (", ".join(s.dependencies) + " → " + state, s) for state, s in items
                ]

            left, right = dependencies(left), dependencies(right)
        # Omit shared prefix/suffix for long lists of repeated directives.
        if category != "Keybind":
            while left and right and left[-1][0] == right[-1][0]:
                left.pop()
                right.pop()
            i = 0
            while i < min(len(left), len(right)) and left[i][0] == right[i][0]:
                i += 1
            left, right = left[i:], right[i:]
        item = (right or left)[0][1]
        fs = list(
            compact(
                f
                for _, s in right
                for f in indexed[s.file, s.line_number]
                if f.title == (s.setting or "Unknown syntax")
                and f.ordinal in (None, s.ordinal)
            )
        )
        if not fs and category == "Unknown":
            fs = [unknown(item)]
        impact = "behavior"
        if category == "Unknown" or any(
            s.reason or s.unresolved or s.problem for _, s in left + right
        ):
            impact = "unresolved"
        elif any(f.severity == "ERROR" for f in fs):
            impact = "risk"
        elif key in old_c.effective and old_c.effective.get(key) == new_c.effective.get(
            key
        ):
            impact = "effective value unchanged"
        elif category == "Monitor" or key in VISUAL:
            impact = "visual"
        affected = tuple(
            dict.fromkeys(f"{s.file}:{s.line_number}" for _, s in right + left)
        )
        changes.append(
            ConfigChange(
                category,
                key if category != "Unknown" else "Directive",
                "\n".join(states(left)) if left else None,
                "\n".join(states(right)) if right else None,
                fs,
                location=f"{item.file}:{item.line_number}",
                impact=impact,
                affected=affected,
            )
        )

    # Reordering between different keys can change binding and rule priority.
    def order(c):
        return [
            s.setting + " " + s.effective
            for s in c.settings
            if s.category
            in {
                "Keybind",
                "Windowrule",
                "Windowrulev2",
                "Layerrule",
                "Workspacerule",
                "Workspace",
            }
        ]

    old_order, new_order = order(old_c), order(new_c)
    if (
        old_order != new_order
        and Counter(old_order) == Counter(new_order)
        and not changes
    ):
        i = next(i for i, (a, b) in enumerate(zip(old_order, new_order)) if a != b)
        changes.append(
            ConfigChange(
                "Order",
                "binding or rule priority",
                old_order[i],
                new_order[i],
                [],
                location=new_c.root,
                impact="behavior",
            )
        )
    if not changes and new_c.source_text != old_c.source_text:
        for file in old_c.source_text.keys() | new_c.source_text.keys():
            if old_c.source_text.get(file) == new_c.source_text.get(file):
                continue
            if file.endswith(".lua") or any(
                s.file == file and (s.reason or s.category == "Unknown")
                for s in old_c.settings + new_c.settings
            ):
                changes.append(
                    ConfigChange(
                        "Unknown",
                        "unresolved source change",
                        None,
                        "Inspect raw diff",
                        [],
                        location=file,
                        impact="unresolved",
                    )
                )
    return changes


def safety_changes(old, new):
    def terminals(c):
        return [
            b
            for b in c.binds
            if not b.overridden
            and b.dispatcher in {"exec", "execr"}
            and (executable(b.arg) or "").rsplit("/", 1)[-1]
            in {
                "kitty",
                "alacritty",
                "foot",
                "wezterm",
                "xterm",
                "ghostty",
                "konsole",
                "gnome-terminal",
                "urxvt",
                "st",
            }
        ]

    for name, select in [
        ("terminal launcher", terminals),
        (
            "exit",
            lambda c: [
                b for b in c.binds if not b.overridden and b.dispatcher == "exit"
            ],
        ),
    ]:
        previous = select(old)
        if previous and not select(new):
            yield finding(
                previous[0],
                "HYP-RECOVERY",
                f"Last recognized {name} shortcut removed",
                "Keep a recovery shortcut.",
                Severity.WARNING,
                Label.LIKELY,
            )
    commands = {s.command for s in new.execs}
    for entry in old.execs:
        if entry.command not in commands:
            yield finding(
                entry,
                "HYP-START",
                "Startup command removed or changed",
                "Check services needed after login.",
                Severity.WARNING,
                Label.LIKELY,
            )


def issues(findings):
    return [f for f in compact(findings) if f.severity != Severity.INFO]


def introduced(old, new):
    def signature(f):
        return (
            f.source,
            f.title,
            f.rule_id,
            f.evidence.split(" at ")[0] if f.rule_id == "HYP-001" else f.evidence,
        )

    previous = Counter(map(signature, issues(old)))
    for f in issues(new):
        sig = signature(f)
        if previous[sig]:
            previous[sig] -= 1
        else:
            yield f


def review_changes(old, new, before, findings):
    changes = compare_configs(old, new, findings)
    return changes, [*introduced(before, findings), *safety_changes(old, new)]


def visual(changes):
    return any(c.category == "Monitor" or c.item_id in VISUAL for c in changes)
