import glob
import re
import shlex
import shutil
from collections import defaultdict
from functools import lru_cache
from itertools import chain
from pathlib import Path

from eidolon.models import Finding, Label, Severity

from . import rules, schema
from .geometry import AUTO, SPECIAL, matching_outputs, mode, scale_value, screen
from .models import Directive, HyprlandConfig, MonitorInfo
from .parser import fields
from .values import BOOL, number, validate


def finding(
    item: Directive,
    rule: str,
    text: str,
    fix="",
    severity=Severity.ERROR,
    label=Label.VERIFIED,
):
    return Finding(
        rule_id=rule,
        title=item.setting or "Unknown syntax",
        label=label,
        severity=severity,
        evidence=text,
        recommendation=fix,
        source=item.file,
        line_number=item.line_number,
        ordinal=item.ordinal,
    )


def unknown(item, text="No validation rule for this setting"):
    return finding(item, "HYP-000", text, severity=Severity.INFO, label=Label.UNKNOWN)


def fact(item, text):
    return finding(item, "HYP-OK", text, severity=Severity.INFO)


def check_duplicate_binds(config):
    groups = defaultdict(list)
    for b in config.binds:
        if b.overridden:
            continue
        groups[(b.signature, "r" in b.variant[4:])].append(b)
    for (key, _), group in groups.items():
        if len(group) > 1:
            where = ", ".join(f"{b.file}:{b.line_number}" for b in group[:12])
            if len(group) > 12:
                where += f" and {len(group) - 12} more"
            actions = {
                (b.variant, b.dispatcher, b.arg, str(b.data.get("callback", "")))
                for b in group
            }
            why = (
                "same action"
                if len(actions) == 1
                else "different flags"
                if len({b.variant for b in group}) > 1
                else "multiple actions"
            )
            if any(b.reason for b in group):
                why = "runtime behavior unresolved"
            for b in group:
                yield finding(
                    b,
                    "HYP-001",
                    f"Repeated binding {key} ({why}) at {where}",
                    "Check whether multiple dispatchers are intentional.",
                    Severity.WARNING,
                )


def check_monitor_modes(config, monitors_info):
    rectangles = []
    active = [m for m in config.monitors if not m.overridden]
    if active and all(m.resolution in {"disable", "disabled"} for m in active):
        yield finding(
            active[-1],
            "HYP-OFF",
            "All configured displays disabled",
            "Keep a recovery display enabled.",
            Severity.WARNING,
        )
    elif monitors_info and all(
        any(
            m.name == o.name and m.resolution in {"disable", "disabled"} for m in active
        )
        for o in monitors_info
    ):
        yield finding(
            active[-1],
            "HYP-OFF",
            "Every connected output has a disable rule",
            "Keep a recovery display enabled.",
            Severity.WARNING,
            Label.LIKELY,
        )
    for m in active:
        if m.unresolved:
            continue
        if m.name.startswith("desc:") and not m.name[5:].strip():
            yield finding(m, "HYP-OUTPUT", "Empty description prefix")
            continue
        res = m.resolution
        if res in {"disable", "disabled"}:
            yield fact(m, "Display disabled by directive")
            continue
        dims = mode(res)
        if not dims and res not in SPECIAL:
            if res.startswith(("modeline ", "highrr@", "highres@")):
                yield unknown(m, "Custom mode")
            else:
                yield finding(
                    m,
                    "HYP-MODE",
                    "Invalid resolution or refresh rate",
                    "Use WIDTHxHEIGHT@Hz or preferred.",
                )
            continue
        if not scale_value(m.scale) and m.scale != "auto":
            yield finding(
                m,
                "HYP-SCALE",
                "Invalid monitor scale",
                "Use a positive finite scale or auto.",
            )
            continue
        rect = screen(m.name, res, m.position, m.scale)
        if not screen("", "1x1", m.position, "1") and m.position not in AUTO:
            yield finding(
                m, "HYP-POS", "Invalid monitor position", "Use signed XxY or auto."
            )
            continue
        extras = {}
        entries = iter(m.extras)
        for entry in entries:
            key, sep, val = entry.partition("=")
            extras[key.strip()] = val.strip() if sep else next(entries, "")
        if "transform" in extras:
            if not re.fullmatch("[0-7]", extras["transform"]):
                yield finding(m, "HYP-TRANSFORM", "Expected transform from 0 to 7")
                continue
            if rect:
                rect.transform = int(extras["transform"])
        if "mirror" in extras and (not extras["mirror"] or extras["mirror"] == m.name):
            yield finding(m, "HYP-MIRROR", "Expected a different output to mirror")
            continue
        if (
            "mirror" in extras
            and monitors_info
            and not any(o.name == extras["mirror"] for o in monitors_info)
        ):
            yield unknown(m, "Mirror target not found among connected outputs")
        if rect and m.name and not extras.keys() - {"transform"}:
            for other in rectangles:
                if (
                    rect.x < other.x + other.width
                    and other.x < rect.x + rect.width
                    and rect.y < other.y + other.height
                    and other.y < rect.y + rect.height
                ):
                    yield finding(
                        m,
                        "HYP-OVERLAP",
                        f"Logical bounds overlap {other.name}",
                        "Check positions after scaling.",
                        Severity.WARNING,
                    )
            rectangles.append(rect)
        for field in ("reserved", "reserved_area"):
            if field in extras and validate("general.gaps_in", extras[field]):
                yield finding(m, "HYP-RESERVED", "Expected one to four integer edges")
        if extras.keys() - {"transform", "mirror", "reserved", "reserved_area"}:
            yield unknown(m, "Additional monitor options not checked")
        targets = matching_outputs(m.name, monitors_info)
        if not m.name or res in SPECIAL:
            selector = m.name or "fallback (unmatched outputs)"
            yield finding(
                m,
                "HYP-PART",
                f"Monitor rule for {selector} requests {res}. Actual mode depends on connected outputs.",
                severity=Severity.INFO,
            )
        if not targets and monitors_info and m.name:
            yield finding(
                m,
                "HYP-003",
                f"No connected output matching {m.name}",
                "Check the output name or connection.",
                Severity.WARNING,
                Label.UNKNOWN,
            )
        if not m.name or not dims:
            continue
        if len(targets) != 1 or not targets[0].available_modes:
            yield finding(
                m,
                "HYP-002",
                "Mode syntax accepted. No unique output with advertised modes.",
                severity=Severity.INFO,
                label=Label.UNKNOWN,
            )
            continue
        target = targets[0]
        if any(
            x.resolution == f"{dims[0]}x{dims[1]}"
            and (dims[2] is None or abs(x.refresh_rate - dims[2]) <= 0.5)
            for x in target.available_modes
        ):
            yield fact(m, "Resolution listed by hyprctl (refresh tolerance 0.5 Hz)")
        else:
            avail = ", ".join(
                f"{x.resolution}@{x.refresh_rate}" for x in target.available_modes
            )
            yield finding(
                m,
                "HYP-004",
                f"Mode {res} not listed. Available modes: {avail}",
                "Use an available mode or preferred.",
            )


def executable(command: str, depth=0) -> str | None:
    if depth > 3 or len(command) > 65536:
        return None
    command = command.strip()
    if command.startswith("["):
        _, end, command = command.partition("]")
        if not end:
            return None
    try:
        words = iter(shlex.split(command))
        for word in words:
            if word.rpartition("/")[2] in {"sh", "bash", "dash", "zsh"}:
                flag = next(words, "")
                if flag == "-c" and (script := next(words, "")):
                    if any(c in script for c in ";&|$<>\n\\`"):
                        return None
                    return executable(script, depth + 1)
            if word.startswith("PATH="):
                return None
            if re.match(r"^[A-Za-z_]\w*=", word):
                continue
            if word in {"env", "/usr/bin/env", "exec"}:
                continue
            if (
                word.startswith("-")
                or any(c in word for c in "$`;&|<>()*?")
                or word
                in {
                    "echo",
                    "printf",
                    "alias",
                    "type",
                    "eval",
                    "true",
                    "false",
                    "return",
                    "read",
                    "set",
                    "unset",
                    "umask",
                    "case",
                    "until",
                    "do",
                    "!",
                    "if",
                    "for",
                    "while",
                    "cd",
                    "source",
                    ".",
                    "export",
                    "command",
                    "wait",
                    "test",
                    "[",
                }
            ):
                return None
            if "/" in word and not word.startswith(("/", "~/")):
                return None
            return str(Path(word).expanduser()) if word else None
    except (ValueError, RuntimeError):
        return None
    return None


def shell_dependencies(command, which):
    """Recognize simple unquoted control operators. Never expand or execute shell code."""
    if len(command) > 8192:
        return "Shell expression exceeds analysis limit"
    try:
        words = shlex.split(command)
    except ValueError:
        return "Malformed shell quoting"
    if not words:
        return None
    if (
        Path(words[0]).name in {"sh", "bash", "dash", "zsh"}
        and len(words) == 3
        and words[1] in {"-c", "-lc"}
    ):
        command = words[2]
    if words[0] == "command" and words[1:2] == ["-v"]:
        return "Executable availability probe, conditional action unchecked"
    if words[0] in {"kitty", "alacritty", "foot", "wezterm", "xterm"} and "-e" in words:
        index = words.index("-e") + 1
        if index < len(words) and not which(words[index]):
            return "Terminal child unavailable in current PATH"
    if words[:2] == ["flatpak", "run"] or words[0] in {"gtk-launch", "xdg-open", "gio"}:
        return "Launcher target requires the session application registry"
    if not any(ch in command for ch in ";&|\n"):
        return None
    if (
        any(ch in command for ch in "'\"\\`$()<>\n")
        or command.count(";") + command.count("|") + command.count("&") > 32
    ):
        return "Compound shell syntax, effects unchecked"
    parts = re.split(r"(&&|\|\||[;|&])", command)
    binaries = [executable(c) for c in parts[::2]]
    if len(binaries) == 2 and parts[1] == "||" and binaries[1] and which(binaries[1]):
        return "Conditional fallback executable available. Primary action remains conditional."
    if any(b and not which(b) for b in binaries):
        return "Command chain contains an unavailable executable in this environment"
    return "Shell control flow or pipeline, effects unchecked"


def interpreter_issue(path, which):
    """Inspect only an executable regular file's bounded shebang, never print it."""
    import os
    import stat

    try:
        info = os.lstat(path)
        if not stat.S_ISREG(info.st_mode) or not info.st_mode & 0o111:
            return None
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_NOCTTY)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(info, os.fstat(fd)):
                return "Executable changed during lookup"
            first = stream.readline(256)
        if first.startswith(b"#!"):
            args = first[2:].decode().split()
            if not args or not args[0].startswith("/") or not which(args[0]):
                return "Script interpreter unavailable in this environment"
            if (
                args[0].endswith("/env")
                and len(args) == 2
                and not args[1].startswith("-")
                and not which(args[1])
            ):
                return "Script interpreter unavailable in current PATH"
    except (OSError, UnicodeError):
        return None
    return None


def check_exec_commands(config):
    # PATH can change between analyses. Share only within this pass.
    which = lru_cache(maxsize=256)(shutil.which)
    resolve = lru_cache(maxsize=256)(executable)
    inspect = lru_cache(maxsize=128)(interpreter_issue)
    shell = lru_cache(maxsize=256)(shell_dependencies)
    for item in chain(config.execs, config.binds):
        if item.overridden or item.reason:
            continue
        if item.category == "Keybind" and item.dispatcher not in {"exec", "execr"}:
            continue
        command = item.command if item.category == "Startup" else item.arg
        if not item.file.endswith(".lua") and (
            "#" in item.value and "##" not in item.raw_line or "${" in item.value
        ):
            yield unknown(
                item,
                "Quoted comment or braced substitution differs from Hyprlang 0.6.8",
            )
            if "${" in item.value:
                continue
        binary = resolve(command)
        if not command.strip():
            yield finding(item, "HYP-CMD", "Missing command", "Supply an executable.")
        elif item.unresolved:
            yield unknown(item, "Dynamic or malformed command")
        elif note := shell(command, which):
            if item.category == "Keybind" and rules.binding(item) == "":
                yield finding(
                    item,
                    "HYP-PART",
                    "Shortcut and execution dispatcher recognized",
                    severity=Severity.INFO,
                )
            yield unknown(item, note)
        elif not binary:
            yield unknown(item, "Dynamic or malformed command")
        elif path := which(binary):
            if issue := inspect(path, which):
                yield finding(
                    item,
                    "HYP-INTERPRETER",
                    issue,
                    severity=Severity.WARNING,
                    label=Label.LIKELY,
                )
            else:
                yield fact(item, f"Executable found: {binary} (arguments unchecked)")
        elif any(c in command for c in (";", "&&", "||", "$", "|", "\n", "`")):
            yield unknown(item, "Shell-dependent executable resolution")
        elif binary.startswith("/") and len(binary) < 4096 and Path(binary).is_file():
            yield finding(
                item, "HYP-ACCESS", "File exists but is not executable by this user"
            )
        else:
            yield finding(
                item,
                "HYP-005",
                f"Executable '{binary}' not found in current PATH or not executable",
                "Install it or correct the path.",
            )


def check_source_paths(config, config_dir):
    for src in config.sources:
        if src.unresolved or src.reason:
            continue
        if src.setting == "require" and src.problem == "Module not found locally":
            yield finding(
                src,
                "HYP-LUA",
                src.problem,
                "Check Lua package.path.",
                Severity.WARNING,
                Label.UNKNOWN,
            )
        elif src.problem or (
            not config.root
            and not any(
                Path(p).is_file()
                for p in glob.iglob(str(config_dir / Path(src.path).expanduser()))
            )
        ):
            yield finding(
                src,
                "HYP-006",
                f"{src.problem or 'Missing source'}: {src.path}",
                "Check path relative to including file.",
            )
        else:
            yield fact(src, "Source resolved")


def check_settings(cfg):
    curves = {"default": "bezier", "linear": "bezier"}
    declared = set()
    for s in cfg.settings:
        if s.category == "Variable" and not (s.reason or s.unresolved or s.problem):
            yield fact(s, "Static assignment recorded")
            continue
        if s.overridden and s.category != "Keybind":
            yield finding(
                s,
                "HYP-OVERRIDE",
                "Overridden by a later declaration",
                severity=Severity.WARNING,
            )
        if s.setting in {"bezier", "spring"}:
            name = s.effective.partition(",")[0]
            if name in declared:
                yield finding(
                    s,
                    "HYP-OVERRIDE",
                    "Repeated animation curve " + name,
                    severity=Severity.WARNING,
                )
            declared.add(name)
        binding_issue = None
        if s.category == "Keybind" and not (s.problem or s.unresolved):
            binding_issue = rules.binding(s)
            if binding_issue == "Unknown XKB key symbol":
                yield finding(
                    s,
                    "HYP-KEY",
                    f"Key {s.key} absent from local XKB symbols",
                    severity=Severity.WARNING,
                    label=Label.LIKELY,
                )
                yield unknown(s, "Check compositor key aliases and keyboard layout")
                if not s.reason:
                    continue
                binding_issue = None
        if s.reason and not s.problem:
            if s.category == "Keybind":
                if binding_issue:
                    yield finding(s, "HYP-VALUE", binding_issue)
                elif s.dispatcher in rules.DISPATCHERS:
                    yield finding(
                        s,
                        "HYP-PART",
                        "Known dispatcher with unresolved arguments",
                        severity=Severity.INFO,
                    )
            if s.data.get("registered") and s.category in {
                "Keybind",
                "Gesture",
                "Event",
            }:
                yield finding(
                    s,
                    "HYP-REG",
                    "Static callback registration found. Body not executed.",
                    severity=Severity.INFO,
                )
            if s.setting == "gesture" and s.data.get("action") == "callback":
                issue = rules.specification(s, cfg.options)
                if issue:
                    yield finding(s, "HYP-VALUE", issue)
                elif issue == "":
                    yield fact(s, "Gesture callback registration shape checked")
            yield unknown(s, s.reason)
            continue
        if s.unresolved:
            yield finding(
                s,
                "HYP-VAR",
                "Unresolved variable(s) " + ", ".join(s.unresolved),
                "Define before use or check runtime expansion.",
                Severity.WARNING,
                Label.UNKNOWN,
            )
            continue
        if s.category in {"Monitor", "Startup", "Source"}:
            continue
        if s.problem:
            yield finding(s, "HYP-SYNTAX", s.problem)
            continue
        k, v = s.setting, s.effective
        partial = False
        if not s.file.endswith(".lua") and not k.startswith("$"):
            lhs = s.raw_line.partition("=")[0].strip()
            if "{" in lhs or (
                "." in lhs
                and ":" not in lhs
                and lhs.partition(".")[0]
                in {"general", "input", "decoration", "misc", "animations"}
            ):
                yield unknown(
                    s,
                    "Compatibility spelling. Hyprlang may require a multiline section or colon path.",
                )
                partial = True
        if s.category == "Unknown":
            yield unknown(s, "Unsupported syntax · " + s.raw_line.strip()[:100])
            continue
        if s.category == "Keybind":
            issue = binding_issue
            partial = not rules.fully_checked(s)
            if issue is None:
                yield finding(
                    s,
                    "HYP-PART",
                    "Binding parsed. Dispatcher arguments, key or modifier semantics incomplete.",
                    severity=Severity.INFO,
                )
            if s.dispatcher in {"exec", "execr"} and issue == "":
                continue
            if issue is None:
                yield unknown(
                    s,
                    "Dispatcher or modifiers outside reference API · check plugin or version: "
                    + s.dispatcher,
                )
                continue
        elif k in {"env", "envd"}:
            name, comma, _ = v.partition(",")
            issue = (
                ""
                if comma and re.fullmatch("[A-Za-z_][A-Za-z0-9_]*", name)
                else "Expected environment name and value"
            )
        elif k in {"pragma", "event", "submap"}:
            issue = "" if v else "Missing name"
            partial = True
        elif k == "unbind":
            parts = fields(v)
            issue = ("" if parts[1] else "Missing key") if len(parts) == 2 else None
        elif k.split(".")[0] in {
            "windowrule",
            "layerrule",
            "workspacerule",
            "workspace",
        }:
            issue = rules.rule(s)
            partial = issue != "" or not rules.complete_rule(s)
            if issue is None:
                yield finding(
                    s,
                    "HYP-PART",
                    "Rule structure inspected. Pattern, selector or effect is outside the checked subset.",
                    severity=Severity.INFO,
                )
        elif k == "windowrulev2":
            yield finding(
                s,
                "HYP-LEGACY",
                "Legacy windowrulev2 syntax. Check against the target version.",
                severity=Severity.INFO,
                label=Label.UNKNOWN,
            )
            continue
        elif k.split(".")[0] in {"device", "gesture", "permission"}:
            issue = rules.specification(s, cfg.options)
            partial = True
        elif k == "spring":
            args = fields(v)
            if (
                len(args) != 4
                or not args[0]
                or any(number(x) is None or float(x) <= 0 for x in args[1:])
            ):
                issue = "Expected a name, positive mass, stiffness and damping"
            else:
                curves[args[0]] = k
                issue = ""
        elif k == "bezier":
            args = fields(v)
            if (
                len(args) != 5
                or not args[0]
                or any(number(a) is None for a in args[1:])
            ):
                issue = "Expected curve name and four numeric coordinates"
            else:
                curves[args[0]] = k
                issue = ""
        elif k == "animation":
            args = fields(v)
            issue = rules.animation(args, s.data)
            partial = issue is None
            if len(args) < 2 or args[1].lower() not in BOOL:
                issue = "Invalid animation switch"
            elif args[1].lower() in {"1", "true", "on", "yes"}:
                if len(args) < 4 or not number(args[2]) or float(args[2]) < 0:
                    issue = "Expected positive speed and a curve"
                elif args[3] in curves and s.data and curves[args[3]] not in s.data:
                    issue = "Animation references the wrong curve type"
                elif args[3] not in curves:
                    yield finding(
                        s,
                        "HYP-CURVE",
                        f"Curve {args[3]} not declared earlier",
                        "Check curve name and source order.",
                        Severity.WARNING,
                        Label.LIKELY,
                    )
                    yield unknown(s, "Curve reference unresolved")
                    continue

        elif s.category in {"Probe", "Iteration"}:
            yield fact(
                s,
                "Read-only file probe recorded"
                if k == "io.open"
                else "Independent pairs iterations",
            )
            continue
        else:
            availability = schema.availability(k, cfg)
            if availability != "supported" and "." in k:
                yield finding(
                    s,
                    "HYP-OPTION",
                    f"Option {k} · {availability} for {cfg.schema_reference}",
                    "Check spelling, version or plugin metadata.",
                    Severity.INFO if availability == "plugin" else Severity.WARNING,
                    Label.UNKNOWN,
                )
                continue
            if (
                not s.file.endswith(".lua")
                and re.fullmatch("0[xX][0-9a-fA-F]{1,8}", v)
                and cfg.options.get(k, {}).get("type") == "integer"
            ):
                v = str(int(v, 16))
            issue = validate(k, v, cfg.options)
            if s.data.get("type") is not None:
                kind = cfg.options.get(k, {}).get("type")
                if kind == "string" and s.data["type"] != "str":
                    issue = "Expected a string"
                if kind == "boolean" and s.data["type"] != "bool":
                    issue = "Expected a Lua boolean"
        if issue is None:
            yield unknown(
                s,
                "Unrecognized option or unsupported category"
                if "." in k and k not in cfg.options
                else "No validation rule for this setting",
            )
        elif issue:
            yield finding(s, "HYP-VALUE", issue, "Check the value and units.")
        elif partial or cfg.options.get(k, {}).get("type") == "string":
            yield finding(
                s,
                "HYP-PART",
                "Declaration shape checked. Runtime behavior and additional constraints remain unchecked.",
                severity=Severity.INFO,
            )
        else:
            yield fact(s, "Value matches supported syntax or range")


def run_checks(
    config: HyprlandConfig,
    config_dir: Path,
    monitors_info: list[MonitorInfo] | None = None,
) -> list[Finding]:
    if not config.options:
        schema.attach(config)
    return [
        *check_duplicate_binds(config),
        *check_monitor_modes(config, monitors_info),
        *check_exec_commands(config),
        *check_source_paths(config, config_dir),
        *check_settings(config),
    ]
