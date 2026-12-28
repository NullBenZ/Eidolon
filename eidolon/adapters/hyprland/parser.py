"""Ordered Hyprlang scanner. Includes are expanded at the point of declaration."""

import os
import re
from collections.abc import Callable

from .hyprlang import arithmetic, environment, scan
from .models import (
    BindDirective,
    Directive,
    ExecDirective,
    HyprlandConfig,
    MonitorDirective,
    SourceDirective,
    UnknownDirective,
    normalize_mods,
)
from .schema import bundled, installed_types

VARIABLE = re.compile(r"(?<!\\)\$(?:\{([\w-]+)\}|([\w-]+))")
SECTIONS = {
    "general",
    "decoration",
    "input",
    "gestures",
    "animations",
    "dwindle",
    "master",
    "scrolling",
    "misc",
    "render",
    "xwayland",
    "device",
    "plugin",
    "debug",
    "binds",
    "cursor",
    "group",
    "ecosystem",
    "opengl",
    "experimental",
    "quirks",
    "layouts",
    "layout",
    "touchpad",
}
REPEAT = {
    "pragma",
    "event",
    "device",
    "spring",
    "workspace",
    "workspacerule",
    "windowrule",
    "windowrulev2",
    "layerrule",
    "animation",
    "bezier",
    "gesture",
    "env",
    "envd",
    "submap",
    "unbind",
    "plugin",
    "permission",
    "monitorv2",
}
MAX_VALUE = 65536


def expand_variables(line: str, variables: dict[str, str]) -> str:
    size = 0

    def replace(m):
        nonlocal size
        value = variables.get(m[1] or m[2], m[0])
        size += len(value)
        if size > MAX_VALUE:
            raise ValueError("Variable expansion exceeded 64 KiB")
        return value

    return VARIABLE.sub(replace, line)


def fields(value: str) -> list[str]:
    """Split unquoted commas, preserving escapes and quoted command text."""
    if not any(c in value for c in ("'", '"', "\\")):
        return [s.strip() for s in value.split(",")]
    result = []
    start = 0
    quote = ""
    chars = enumerate(value)
    for i, char in chars:
        if char == "\\":
            next(chars, None)
        elif quote:
            if char == quote:
                quote = ""
        elif char in "'\"":
            quote = char
        elif char == ",":
            result.append(value[start:i].strip())
            start = i + 1
    result.append(value[start:].strip())
    return result


def normalize(key: str) -> str:
    return key.replace(":", ".").lower()


class Parser:
    def __init__(self, include: Callable | None = None):
        self.config = HyprlandConfig()
        self.sections = SECTIONS | {
            key.partition(".")[0]
            for key in bundled()["types"].keys()
            | bundled(True)["types"].keys()
            | installed_types().keys()
        }
        self.include = include
        self.chain: tuple[str, ...] = ()
        self.probe: Callable | None = None
        self.submap = ""
        self.bindings: dict[str, list[BindDirective]] = {}
        self.last: dict[str, Directive] = {}
        self.modules: dict[str, object] = {}
        self.total = 0
        self.variables = environment()
        self.origins: dict[str, list[str]] = {}
        self.search: list[str] = []
        self.lua: object | None = None
        self.span: tuple[int | None, int | None, int | None] = (None, None, None)

    def add(
        self,
        file: str,
        n: int,
        raw: str,
        key: str,
        value: str,
        *,
        problem="",
        lua=False,
        deps=(),
        scope="",
        reason="",
        span=None,
        data=None,
        derived=False,
    ):
        cfg = self.config
        effective = value
        unresolved = []
        if not lua and "$" in key and not key.startswith("$"):
            deps = [m[1] or m[2] for m in VARIABLE.finditer(key)]
            key = expand_variables(key, self.variables)
        if not lua and ("$" in value or "{{" in value):
            deps = [*deps, *(m[1] or m[2] for m in VARIABLE.finditer(value))]
            effective = expand_variables(value, self.variables)
            if "{{" in effective:
                try:
                    effective = arithmetic(effective, self.variables, deps)
                except (ArithmeticError, ValueError):
                    reason = "Unresolved Hyprlang expression"
            direct = dict.fromkeys(deps)
            for key_name in list(direct):
                direct.update(dict.fromkeys(self.origins.get(key_name, ())))
                if len(direct) > 512:
                    raise ValueError("Variable dependency limit exceeded")
            deps = list(direct)
            unresolved = [m[1] or m[2] for m in VARIABLE.finditer(effective)]
        if not lua and not key.startswith("$") and "\\" in effective:
            effective = re.sub(r"\\([{}\\])", r"\1", effective)
        self.total += len(effective) + len(raw)
        if deps:
            self.total += sum(map(len, deps))
        if self.total > 32 * 1024 * 1024 or len(cfg.settings) >= 100000:
            raise ValueError("Configuration expansion limit exceeded")
        key = key if key.startswith("$") else normalize(key)
        begin, end, last = span or self.span
        common = {
            "start_byte": begin,
            "end_byte": end,
            "end_line": last,
            "reason": reason,
            "ordinal": len(cfg.settings),
            "data": data or {},
            "derived": derived,
            "file": file,
            "line_number": n,
            "raw_line": raw,
            "setting": key,
            "value": value,
            "effective": effective,
            "dependencies": list(deps),
            "unresolved": unresolved,
            "scope": scope,
            "problem": problem,
        }
        section = key.partition(".")[0]
        item = None
        if key.startswith("$"):
            if not lua:
                name = key[1:]
                cfg.variables[name] = self.variables[name] = effective
                self.origins[name] = deps
            item = Directive(**common, category="Variable")
        elif lua and key in {"io.open", "pairs"}:
            item = Directive(
                **common, category="Probe" if key == "io.open" else "Iteration"
            )
        elif key == "monitor":
            parts = fields(effective)
            name, res, pos, scale = (parts + [""] * 4)[:4]
            item = MonitorDirective(
                **common,
                category="Monitor",
                name=name,
                resolution=res,
                position=pos,
                scale=scale,
                extras=parts[4:],
            )
            cfg.monitors.append(item)
        elif re.fullmatch("bind[lrmenitdsopaucg]*", key) and key != "binds":
            parts = fields(effective)
            desc = "d" in key[4:]
            index = 3 if desc else 2
            if (
                len(parts) > index
                and (
                    "+" not in parts[0]
                    or set(normalize_mods(parts[0]).split())
                    <= {"super", "ctrl", "alt", "shift", "mod2", "mod3", "mod5"}
                )
                and parts[1]
                and parts[index]
            ):
                item = BindDirective(
                    **common,
                    category="Keybind",
                    variant=key,
                    mods=parts[0],
                    key=parts[1],
                    description=parts[2] if desc else "",
                    dispatcher=parts[index],
                    arg=",".join(parts[index + 1 :]),
                    submap=self.submap,
                )
                cfg.binds.append(item)
                self.bindings.setdefault(item.signature, []).append(item)
        elif key in {"exec", "exec-once", "execr", "execr-once", "exec-shutdown"}:
            item = ExecDirective(
                **common,
                category="Startup",
                is_once=key.endswith("-once"),
                command=effective,
            )
            cfg.execs.append(item)
        elif key == "source" or lua and key in {"require", "dofile", "loadfile"}:
            path = effective
            if len(path) > 1 and path[0] in "'\"" and path[-1] == path[0]:
                path = path[1:-1]
            item = SourceDirective(
                **common, category="Source", path=path.replace("\\ ", " ")
            )
            cfg.sources.append(item)
        elif section in REPEAT or (section in self.sections and "." in key):
            if key == "unbind" and len(parts := fields(effective)) == 2:
                sig = (
                    (self.submap + "/" if self.submap else "")
                    + normalize_mods(parts[0])
                    + ":"
                    + parts[1].lower()
                )
                for binding in self.bindings.get(sig, []):
                    if binding.key == parts[1]:
                        binding.overridden = True
            if key == "submap":
                self.submap = "" if effective == "reset" else effective
            item = Directive(**common, category=section.capitalize())
        if item is None:
            item = UnknownDirective(
                **common, content=effective if not key else raw.strip()
            )
            cfg.unknowns.append(item)
        if (
            (section in self.sections and "." in key and not scope)
            or key.startswith("$")
            and not lua
            or key == "monitor"
        ):
            ident = (
                "monitor." + item.name if isinstance(item, MonitorDirective) else key
            )
            if ident in self.last and not key.startswith("$"):
                self.last[ident].overridden = True
            self.last[ident] = item
            if not reason and not unresolved:
                cfg.effective[ident] = effective
                cfg.locations[ident] = f"{file}:{n}"
            else:
                cfg.effective.pop(ident, None)
                cfg.locations.pop(ident, None)
        if len(self.chain) > 1:
            cfg.chains[item.ordinal] = self.chain
        cfg.settings.append(item)
        if isinstance(item, SourceDirective) and self.include:
            self.include(item)
        return item

    def parse(self, content: str, file="<memory>"):
        self.config.source_text[file] = content
        lines = content.splitlines()
        offsets = [0]
        ascii_text = content.isascii()
        for line in content.splitlines(True):
            offsets.append(
                offsets[-1] + (len(line) if ascii_text else len(line.encode()))
            )
        conditions: list[tuple[bool, int, str]] = []
        disabled = 0
        stack: list[tuple[str, int, str, int]] = []
        cursor = 0
        while cursor < len(lines):
            n = cursor + 1
            raw = lines[cursor]
            cursor += 1
            if raw.endswith("\\") and cursor < len(lines):
                pieces = []
                while raw.endswith("\\") and cursor < len(lines):
                    pieces.append(raw[:-1])
                    raw = lines[cursor]
                    cursor += 1
                raw = "".join([*pieces, raw])
            if len(raw) > MAX_VALUE:
                raise ValueError(f"Line too long at {file}:{n}")
            offset = offsets[n - 1]
            stripped = raw.lstrip()
            if stripped.startswith("#") and (words := stripped[1:].split())[:1] == [
                "hyprlang"
            ]:
                self.span = (offset, offset + len(raw.encode()), n)
                if len(words) == 3 and words[1] == "if":
                    neg = words[2].startswith("!")
                    var = words[2].lstrip("!$")
                    condition = (
                        bool(os.environ.get(var, self.variables.get(var))) != neg
                    )
                    self.add(
                        file,
                        n,
                        raw,
                        "pragma",
                        "if " + words[2],
                        data={"active": condition},
                    )
                    if len(conditions) >= 128:
                        raise ValueError("Conditional depth limit")
                    disabled += int(not condition)
                    conditions.append((condition, n, raw))
                elif words[1:2] == ["noerror"] and len(words) <= 3:
                    self.add(file, n, raw, "pragma", " ".join(words[1:]))
                elif words[1:] == ["endif"] and conditions:
                    disabled -= int(not conditions.pop()[0])
                else:
                    self.add(
                        file,
                        n,
                        raw,
                        "",
                        raw,
                        problem="Stray endif" if words[1:] == ["endif"] else "",
                        reason="Unsupported Hyprlang pragma",
                    )
                continue
            if disabled:
                self.config.inactive.append((file, n, raw))
                continue
            for key, value, begin, end in scan(raw):
                trimmed = raw[:end].rstrip()
                self.span = (
                    offset + (begin if ascii_text else len(raw[:begin].encode())),
                    offset + (len(trimmed) if ascii_text else len(trimmed.encode())),
                    n,
                )
                if cursor != n:
                    self.span = (
                        offset,
                        offsets[cursor - 1] + len(lines[cursor - 1].encode()),
                        cursor,
                    )
                if key == "}" and stack:
                    section, start, _, first = stack.pop()
                    if section == "monitorv2":
                        options = {
                            s.setting.partition(".")[2]: s.effective
                            for s in self.config.settings[first:]
                            if s.file == file and s.scope == f"monitorv2@{start}"
                        }
                        values = [options.pop("output", "")]
                        if options.pop("disabled", "false").lower() in {
                            "true",
                            "yes",
                            "1",
                            "on",
                        }:
                            values.append("disable")
                        else:
                            values.extend(
                                options.pop(k, d)
                                for k, d in (
                                    ("mode", "preferred"),
                                    ("position", "auto"),
                                    ("scale", "auto"),
                                )
                            )
                        self.add(
                            file,
                            start,
                            "\n".join(lines[start - 1 : n]),
                            "monitor",
                            ",".join(values + [f"{k}={v}" for k, v in options.items()]),
                            derived=True,
                            span=(offsets[start - 1], self.span[1], n),
                        )
                elif value == "{" and key and "=" not in raw.partition("{")[0]:
                    if len(stack) >= 64:
                        raise ValueError("Section depth limit exceeded")
                    stack.append((key, n, raw, len(self.config.settings)))
                elif value is None or not key:
                    self.add(
                        file,
                        n,
                        raw,
                        "",
                        raw.strip(),
                        problem="Unmatched brace" if key == "}" else "",
                    )
                elif not stack:
                    self.add(file, n, raw, key, value)
                else:
                    scope = "/".join(
                        f"{s}@{i}"
                        for s, i, _, _ in stack
                        if s in {"windowrule", "layerrule", "device", "monitorv2"}
                    )
                    self.add(
                        file,
                        n,
                        raw,
                        ".".join([s for s, _, _, _ in stack] + [key]),
                        value,
                        scope=scope,
                    )
        for _, n, raw in conditions:
            self.add(
                file,
                n,
                raw,
                "",
                raw,
                problem="Unclosed hyprlang if",
                span=(offsets[n - 1], offsets[n - 1] + len(raw.encode()), n),
            )
        for _, n, raw, _ in stack:
            self.add(
                file,
                n,
                raw,
                "",
                raw,
                problem="Unclosed section",
                span=(offsets[n - 1], offsets[n - 1] + len(raw.encode()), n),
            )


def parse_config(content: str) -> HyprlandConfig:
    parser = Parser()
    parser.parse(content)
    return parser.config
