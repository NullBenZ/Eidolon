"""Literal byte-span corrections. Recompute after every individual selection."""

import re
from collections import defaultdict
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path

from .adapters.hyprland.geometry import mode
from .adapters.hyprland.values import (
    BOOLEANS,
    GAPS,
    INTS,
    OPACITY,
    installed_types,
    validate,
)
from .visual import NESTED


@dataclass(frozen=True)
class Fix:
    label: str
    start: int
    end: int
    expected: bytes
    replacement: bytes

    def apply(self, data):
        if data[self.start : self.end] != self.expected:
            raise ValueError("Draft changed. Review the new value first.")
        return data[: self.start] + self.replacement + data[self.end :]


def lua_spans(raw, monitor):
    from .adapters.hyprland.lua import LANGUAGE, TreeParser, children, table

    tree = TreeParser(LANGUAGE).parse(raw if monitor else b"return {" + raw + b"}")
    root = tree.root_node
    if root.has_error:
        return {}
    if monitor:
        call = children(root)[0]
        if call.type != "function_call":
            return {}
        fields = table(children(call.child_by_field_name("arguments"))[0])
        offset = 0
    else:
        fields = table(children(children(children(root)[0])[0])[0])
        offset = len(b"return {")
    result = {}
    for key, v, f in fields:
        name = f.child_by_field_name("name")
        if not monitor and name and name.type == "identifier":
            result["key"] = (name.start_byte - offset, name.end_byte - offset)
        if not key or key in result:
            return {}
        if v.type in {"string", "number", "true", "false"} or (
            v.type == "unary_expression" and re.fullmatch(rb"-[0-9.]+", v.text)
        ):
            result[key if monitor else "value"] = (
                v.start_byte - offset,
                v.end_byte - offset,
            )
        else:
            return {}
    return result


def spans(raw, monitor, lua):
    if lua:
        try:
            return lua_spans(raw, monitor)
        except (IndexError, ValueError, AttributeError):
            return {}
    match = re.fullmatch(rb"\s*([\w.:-]+)\s*=\s*([^#{}\r\n]+?)[ \t]*(?:#.*)?", raw)
    if not match:
        return {}
    if not monitor:
        return {"value": match.span(2), "key": match.span(1)}
    if match[1].lower() != b"monitor" or any(ch in match[2] for ch in b"'\"()"):
        return {}
    result = {}
    start = match.start(2)
    for key, val in zip(("output", "mode", "position", "scale"), match[2].split(b",")):
        if val.strip() or key == "output":
            result[key] = (
                start + len(val) - len(val.lstrip()),
                start + (len(val.rstrip()) if val.strip() else len(val)),
            )
        start += len(val) + 1
    return result


def monitor_choices(s, prior, ids, monitors, outputs, offer):
    if ids & {"HYP-004", "HYP-MODE"}:
        offer("mode", "preferred", "Use preferred")
        for m in monitors:
            if m.name != s.name:
                continue
            for item in m.available_modes[:24]:
                value = f"{item.resolution}@{item.refresh_rate:g}"
                if mode(value):
                    offer("mode", value, "Use " + value)
        if prior and (mode(prior.resolution) or prior.resolution == "preferred"):
            offer("mode", prior.resolution, "Restore " + prior.resolution)
    if "HYP-SCALE" in ids:
        offer("scale", "1", "Use scale 1")
        if (
            prior
            and re.fullmatch(r"\d+(?:\.\d+)?", prior.scale)
            and float(prior.scale) > 0
        ):
            offer("scale", prior.scale, "Restore scale " + prior.scale)
    if "HYP-003" in ids or not s.name:
        configured = {o.name for o in outputs}
        for m in monitors:
            if re.fullmatch(r"[\w.-]+", m.name) and m.name not in configured:
                offer("output", m.name, "Select " + m.name)


def source_choices(path, s, data):
    from itertools import islice

    entries = list(islice(path.parent.iterdir(), 513))
    if len(entries) > 512:
        return
    names = [
        p.name
        for p in entries
        if p != path
        and p.suffix == ".conf"
        and not p.is_symlink()
        and p.is_file()
        and re.fullmatch(r"[\w-]+\.conf", p.name)
    ]
    candidates = get_close_matches(s.value, names, n=2, cutoff=0.86)
    value = s.value.encode()
    if len(candidates) == 1 and data[s.start_byte : s.end_byte].count(value) == 1:
        pos = data.index(value, s.start_byte, s.end_byte)
        yield Fix(
            f"Use source {candidates[0]}",
            pos,
            pos + len(value),
            value,
            candidates[0].encode(),
        )


def value_choices(key, options, types, prior, offer):
    values = []
    meta = options.get(key, {})
    if key in BOOLEANS or meta.get("type") == "boolean" or types.get(key) == "boolean":
        values = ["true", "false"]
    elif key in OPACITY:
        values = ["1.0"]
    elif (
        key in INTS
        or key in GAPS
        or key in {"decoration.rounding_power", "master.mfact"}
    ):
        values = ["1"]
    for bound in ("minimum", "maximum"):
        value = meta.get(bound)
        if value is not None and validate(key, str(value), options) == "":
            values.append(str(value))
    for value in values:
        offer("value", value, f"Set {key} to {value}")
    if (
        prior
        and validate(key, prior.value) == ""
        and re.fullmatch(r"-?[\d.]+|true|false", prior.value)
    ):
        offer("value", prior.value, "Restore " + prior.value)


def by_target(cfg, records, attribute):
    """Index once per review. Multiple symlinks may share a target."""
    targets = {name: real for name, (real, _) in cfg.files.items()}
    grouped = defaultdict(list)
    for item in records:
        name = getattr(item, attribute)
        if name not in targets:
            targets[name] = str(Path(name).resolve())
        grouped[targets[name]].append(item)
    return grouped


def alternatives(old, new, path, data, findings, monitors):
    before = by_target(old, old.settings, "file")
    after = by_target(new, new.settings, "file")
    return file_choices(
        before[str(path)], after[str(path)], new, path, data, findings, monitors
    )


def file_choices(before, after, new, path, data, findings, monitors):
    lua = path.suffix == ".lua"
    lines = data.splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))

    previous = {}
    for s in before:
        if not s.overridden and not s.dependencies:
            previous[s.setting, getattr(s, "name", "")] = s
    rules = {}
    for f in findings:
        rules.setdefault((f.source, f.line_number, f.title), set()).add(f.rule_id)
    fixes = []
    types = installed_types()
    known = new.options.keys() or (BOOLEANS | INTS | GAPS | NESTED | types.keys())
    for s in after:
        if (
            s.overridden
            or s.dependencies
            or s.unresolved
            or (
                s.problem
                and not (s.setting == "source" and s.problem == "Missing source")
            )
            or s.reason
            or s.derived
            or s.scope
            or not s.setting
        ):
            continue
        monitor = s.category == "Monitor"
        ids = rules.get((s.file, s.line_number, s.setting), set())
        key = s.setting
        if (
            "HYP-006" in ids
            and s.setting == "source"
            and re.fullmatch(r"[\w-]+\.conf", s.value)
        ):
            fixes.extend(source_choices(path, s, data))
        if "HYP-005" in ids:
            fixes.extend(executable_fixes(s, data))
        if (
            not ids.intersection(
                {"HYP-004", "HYP-MODE", "HYP-SCALE", "HYP-003", "HYP-VALUE"}
            )
            and not (monitor and not s.name and monitors)
            and (key in known or "." not in key)
        ):
            continue
        raw = s.raw_line.encode()
        if (
            not raw
            or (not lua and "##" in s.raw_line)
            or not 1 <= s.line_number <= len(lines)
        ):
            continue
        start = offsets[s.line_number - 1]
        limit = offsets[s.line_number] + len(raw) - 1
        base = data.find(raw, start, limit)
        if base < 0 or data.find(raw, base + 1, limit) >= 0:
            continue
        fields = spans(raw, monitor, lua)
        prior = previous.get((key, getattr(s, "name", "")))

        def offer(field, value, label, fields=fields, raw=raw, base=base, s=s):
            if field not in fields:
                return
            a, b = fields[field]
            original = raw[a:b]
            if lua and field in {"output", "mode"}:
                if not re.fullmatch(r"[a-zA-Z0-9@_.:-]+", value):
                    return
                quote = "'" if original.startswith(b"'") else '"'
                value = quote + value + quote
            replacement = value.encode()
            if replacement != original:
                fixes.append(
                    Fix(
                        f"Line {s.line_number} · {label}",
                        base + a,
                        base + b,
                        original,
                        replacement,
                    )
                )

        if monitor:
            monitor_choices(s, prior, ids, monitors or (), new.monitors, offer)
        elif "HYP-VALUE" in ids:
            value_choices(key, new.options, types, prior, offer)
        elif (
            "key" in fields
            and key not in known
            and len(key) < 80
            and key.split(".")[0]
            in {"general", "decoration", "input", "master", "dwindle"}
        ):
            candidates = get_close_matches(
                key,
                [k for k in known if k.rpartition(".")[0] == key.rpartition(".")[0]],
                n=2,
                cutoff=0.86,
            )
            if (
                len(candidates) == 1
                and candidates[0] not in new.effective
                and validate(candidates[0], s.value) == ""
            ):
                a, b = fields["key"]
                fixed = re.sub(
                    r"[\w-]+$", candidates[0].split(".")[-1], raw[a:b].decode()
                )
                offer("key", fixed, "Correct spelling to " + fixed)
    distinct = {}
    for fix in fixes:
        distinct.setdefault((fix.start, fix.end, fix.replacement), fix)
    return list(distinct.values())


APPLICATIONS = (
    ("kitty", "alacritty", "foot", "wezterm"),
    ("code", "code-oss", "codium", "nvim"),
    ("dolphin", "thunar", "nautilus"),
)


def executable_fixes(item, data):
    """Only a single directly written program, with no shell or arguments."""
    import shutil

    name = getattr(item, "command", getattr(item, "arg", ""))
    family = next((group for group in APPLICATIONS if name in group), ())
    if not family or item.dependencies or item.unresolved or item.start_byte is None:
        return []
    raw = data[item.start_byte : item.end_byte]
    if raw != item.raw_line.encode() or b"\n" in raw:
        return []
    literal = re.escape(name.encode())
    if item.file.endswith(".lua"):
        matches = list(
            re.finditer(
                rb"""\bhl\.(?:dsp\.)?exec_cmd\s*\(\s*(["'])("""
                + literal
                + rb""")\1\s*\)""",
                raw,
            )
        )
        if len(matches) != 1 or raw.count(name.encode()) != 1 or b"--" in raw:
            return []
        start = matches[0].start(2)
    else:
        match = re.fullmatch(
            rb"\s*(?:exec(?:-once)?\s*=|bind\w*\s*=[^#;\n]*,\s*execr?\s*,)\s*("
            + literal
            + rb")\s*(?:#.*)?",
            raw,
        )
        if not match:
            return []
        start = match.start(1)
    offset = item.start_byte + start
    return [
        Fix(
            f"Replace {name} with {app}",
            offset,
            offset + len(name),
            name.encode(),
            app.encode(),
        )
        for app in family
        if app != name and shutil.which(app)
    ]


def literal_change(item, data, value, options=None, *, trees=None):
    if (
        item.dependencies
        or item.unresolved
        or item.overridden
        or item.start_byte is None
        or validate(item.setting, value, options)
        or (item.setting not in NESTED and item.setting != "animations.enabled")
        or not value.isprintable()
    ):
        raise ValueError("No safe literal replacement. Use /edit.")
    raw = data[item.start_byte : item.end_byte]
    field = spans(raw, False, item.file.endswith(".lua")).get("value")
    if item.file.endswith(".lua"):
        from .adapters.hyprland.lua import LANGUAGE, TreeParser

        # A field inside a shared table, callback or loop is not a direct setting.
        if trees is None:
            trees = {}
        if item.file not in trees:
            trees[item.file] = TreeParser(LANGUAGE).parse(data)
        node = trees[item.file].root_node.descendant_for_byte_range(
            item.start_byte, item.end_byte
        )
        direct = node
        while node and node.type in {"field", "table_constructor", "arguments"}:
            node = node.parent
        if (
            not node
            or node.type != "function_call"
            or node.parent.type != "chunk"
            or node.child_by_field_name("name").text != b"hl.config"
        ):
            raise ValueError("Indirect Lua configuration · edit manually")
    if not field and item.file.endswith(".lua") and item.setting.endswith("_border"):
        # A table gradient may contain comments and nested expressions. Only
        # replace one uniquely matched quoted stop in a plain literal table.
        old = item.effective.split()
        new = value.split()
        pairs = [(a, b) for a, b in zip(old, new) if a != b]
        if len(old) == len(new) and len(pairs) == 1 and raw == item.raw_line.encode():
            before, after = pairs[0]
            from .adapters.hyprland.values import color

            if (
                color(before)
                and color(after)
                and direct.type == "field"
                and direct.child_by_field_name("value").type == "table_constructor"
                and "--" not in item.raw_line
                and raw.count(before.encode()) == 1
                and re.search(
                    rb"""['"]""" + re.escape(before.encode()) + rb"""['"]""", raw
                )
            ):
                start = raw.index(before.encode())
                return Fix(
                    item.setting,
                    item.start_byte + start,
                    item.start_byte + start + len(before),
                    before.encode(),
                    after.encode(),
                )
    if not field or item.derived or item.reason:
        raise ValueError("Edit this declaration manually with /edit.")
    start, end = field
    from .visual import literal

    encoded = literal(item.setting, value)
    if not item.file.endswith(".lua"):
        if (
            raw[start:end].decode() != item.effective
            or raw not in item.raw_line.encode()
        ):
            raise ValueError("Computed value · edit manually")
    else:
        if raw != item.raw_line.encode():
            raise ValueError("Source changed · review again")
        old = raw[start:end]
        if encoded.startswith('"') and old.startswith((b"'", b'"')):
            # All string forms are validated by the visual registry above.
            quote = old[:1].decode()
            value = quote + value + quote
        elif old.startswith(b"0x") and re.fullmatch("0x[0-9a-fA-F]{8}", value):
            pass
        else:
            value = encoded
    return Fix(
        item.setting,
        item.start_byte + start,
        item.start_byte + end,
        raw[start:end],
        value.encode(),
    )
