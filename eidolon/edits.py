"""Source locations for explicit, reviewed draft edits. Never a trial allowlist."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from .adapters.hyprland.parser import VARIABLE, fields
from .adapters.hyprland.values import number
from .fixes import Fix


@dataclass(frozen=True, slots=True)
class Literal:
    file: str
    start: int
    end: int
    kind: str
    indirect: bool = False

    def replace(self, data, value):
        old = data[self.start : self.end]
        if not isinstance(value, str) or len(value) > 65536 or not value.isprintable():
            raise ValueError("Expected printable literal text")
        if self.kind == "string":
            from .adapters.hyprland.lua_values import Dynamic, string

            try:
                if string(old.decode()) == value:
                    return old
            except Dynamic as exc:
                raise ValueError("Unsupported Lua string escapes") from exc
            quote = chr(old[0])
            value = (
                quote + value.replace("\\", "\\\\").replace(quote, "\\" + quote) + quote
            )
        elif self.kind == "boolean":
            if value not in ("true", "false"):
                raise ValueError("Expected true or false")
        elif self.kind == "number":
            if value == old.decode():
                return old
            if number(value) is None and not re.fullmatch("0x[0-9A-Fa-f]{8}", value):
                raise ValueError("Expected a numeric literal")
        else:
            if value == old.decode():
                return old
            if self.kind == "quoted" and value == old[1:-1].decode():
                return old
            if (
                value != value.strip()
                or any(c in value for c in "#{}$\\")
                or (self.kind == "component" and any(c in value for c in ",\"'"))
            ):
                raise ValueError("Replacement would change Hyprlang syntax")
            if self.kind == "quoted":
                if chr(old[0]) in value:
                    raise ValueError("Cannot preserve quote")
                value = chr(old[0]) + value + chr(old[0])
        return value.encode()


def conf_fields(s, raw):
    key, sep, rhs = raw.partition(b"=")
    if not sep or rhs.strip() != s.value.encode() or b"\\" in rhs:
        return
    names = {
        "Monitor": ["output", "mode", "position", "scale"],
        "Animation": ["leaf", "enabled", "speed", "curve", "style"],
        "Bezier": ["name", "x1", "y1", "x2", "y2"],
        "Keybind": [
            "mods",
            "key",
            *(["description"] if "d" in s.setting[4:] else []),
            "dispatcher",
            "arg",
        ],
        "Unbind": ["mods", "key"],
    }.get(s.category)
    start = s.start_byte + len(key) + 1
    if names:
        offset = 0
        for name, part in zip(names, fields(s.value)):
            token = part.encode()
            pos = rhs.find(token, offset)
            if pos < 0:
                return
            offset = pos + len(token) + 1
            if token and not any(ch in token for ch in b"$'{}\""):
                yield (
                    name,
                    Literal(s.file, start + pos, start + pos + len(token), "component"),
                )
    elif not s.dependencies and not s.unresolved and b"{{" not in rhs:
        token = rhs.strip()
        pos = start + len(rhs) - len(rhs.lstrip())
        kind = (
            "quoted"
            if len(token) > 1 and token[:1] in (b"'", b'"') and token[-1:] == token[:1]
            else "value"
        )
        yield "value", Literal(s.file, pos, pos + len(token), kind)


def lua_fields(node, file, name="value", depth=0):
    from .adapters.hyprland.lua import children, field, text

    if depth > 10:
        return
    if node.type == "string" and node.text[:1] in (b"'", b'"'):
        kind = "string"
    elif node.type in ("true", "false"):
        kind = "boolean"
    elif (
        node.type == "number"
        or node.type == "unary_expression"
        and re.fullmatch(rb"-[0-9.]+", node.text)
    ):
        kind = "number"
    elif node.type in (
        "table_constructor",
        "function_call",
        "field",
        "assignment_statement",
        "variable_declaration",
    ):
        if node.type == "field":
            yield from lua_fields(field(node, "value"), file, name, depth + 1)
            return
        if node.type in ("assignment_statement", "variable_declaration"):
            stmt = children(node)[0] if node.type == "variable_declaration" else node
            if stmt.type == "assignment_statement":
                left, right = children(stmt)
                if len(children(left)) == len(children(right)) == 1:
                    yield from lua_fields(children(right)[0], file, name, depth + 1)
            return
        if node.type == "function_call":
            callee = text(field(node, "name"))
            if not (
                callee.startswith("hl.") or callee in {"require", "dofile", "loadfile"}
            ):
                return
            for i, arg in enumerate(children(field(node, "arguments")), 1):
                yield from lua_fields(arg, file, f"{name}.{i}", depth + 1)
            return
        for i, part in enumerate(children(node), 1):
            key = field(part, "name")
            if key and key.type != "identifier":
                continue
            yield from lua_fields(
                part, file, f"{name}.{text(key) if key else i}", depth + 1
            )
        return
    else:
        return
    yield name, Literal(file, node.start_byte, node.end_byte, kind)


class EditIndex:
    """Build once per immutable graph. Canonical paths catch repeated includes."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.targets: dict[int, dict[str, Literal]] = {}
        self.affected = defaultdict(list)
        self.texts = {k: v.encode() for k, v in cfg.source_text.items()}
        trees = {}
        if cfg.origins:
            from .adapters.hyprland.lua import LANGUAGE, TreeParser

            for file in {origin[0] for origin in cfg.origins.values()}:
                if file in self.texts:
                    trees[file] = TreeParser(LANGUAGE).parse(self.texts[file]).root_node
        variables = {}
        spans = Counter(
            (cfg.files.get(s.file, (s.file,))[0], s.start_byte, s.end_byte)
            for s in cfg.settings
        )
        for s in cfg.settings:
            if (
                s.derived
                or s.category in {"Probe", "Iteration"}
                or s.problem
                and s.category != "Source"
                or s.category in {"Unknown", "Pragma"}
                or s.start_byte is None
                or s.file not in self.texts
            ):
                continue
            ref = (cfg.files.get(s.file, (s.file,))[0], s.start_byte, s.end_byte)
            slots = {}
            if spans[ref] == 1:
                if s.file.endswith(".lua"):
                    from .adapters.hyprland.lua import LANGUAGE, TreeParser

                    if s.file not in trees:
                        trees[s.file] = (
                            TreeParser(LANGUAGE).parse(self.texts[s.file]).root_node
                        )
                    node = trees[s.file].descendant_for_byte_range(
                        s.start_byte, s.end_byte
                    )
                    if (
                        node
                        and (node.start_byte, node.end_byte) == ref[1:]
                        and not node.has_error
                    ):
                        parent = node.parent
                        while parent and parent.type in {
                            "arguments",
                            "table_constructor",
                            "field",
                            "function_call",
                        }:
                            parent = parent.parent
                        if parent and parent.type == "chunk":
                            pairs = list(lua_fields(node, s.file))
                            slots = dict(pairs)
                            if len(slots) != len(pairs):
                                slots = {}
                else:
                    raw = self.texts[s.file][s.start_byte : s.end_byte]
                    slots = dict(conf_fields(s, raw))
            if not slots and s.dependencies:
                origin = cfg.origins.get(s.ordinal)
                if origin and origin[0] in trees:
                    file, start, end = origin
                    literal = trees[file].descendant_for_byte_range(start, end)
                    if literal and (literal.start_byte, literal.end_byte) == (
                        start,
                        end,
                    ):
                        slots = dict(lua_fields(literal, file))
                elif not s.file.endswith(".lua") and (
                    match := VARIABLE.fullmatch(s.value)
                ):
                    slots = variables.get(match[1] or match[2], {})
                slots = {
                    k: Literal(t.file, t.start, t.end, t.kind, True)
                    for k, t in slots.items()
                }
            if s.category == "Variable" and not s.file.endswith(".lua"):
                variables[s.setting[1:]] = slots
            if slots:
                self.targets[s.ordinal] = slots
                for t in slots.values():
                    self.affected[self.identity(t)].append(s.ordinal)

    def identity(self, t):
        return self.cfg.files.get(t.file, (t.file,))[0], t.start, t.end

    def change(self, ordinal, field, value, *, affected=()):
        target = self.targets.get(ordinal, {}).get(field)
        if not target:
            raise ValueError("No unique source literal")
        if self.cfg.settings[ordinal].category == "Source":
            if (
                not isinstance(value, str)
                or not re.fullmatch(r"[\w./-]+", value)
                or ".." in value
                or value.startswith("/")
            ):
                raise ValueError("Only relative source literals can be replaced")
            if not target.file.endswith(".lua"):
                from pathlib import Path

                parent = Path(target.file).resolve().parent
                if not (parent / value).resolve().is_relative_to(
                    parent
                ) or not value.endswith(".conf"):
                    raise ValueError("Source outside configuration directory")
        peers = self.affected[self.identity(target)]
        if (target.indirect or len(peers) > 1) and sorted(affected) != sorted(peers):
            raise ValueError(
                f"Review affected declarations {peers} before editing the origin"
            )
        data = self.texts[target.file]
        return target.file, Fix(
            field,
            target.start,
            target.end,
            data[target.start : target.end],
            target.replace(data, value),
        )
