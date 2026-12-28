"""Strict allowlist. Only literal visual directives can be proposed."""

import re

from .adapters.hyprland.geometry import AUTO, POSITION, SPECIAL, mode, scale_value
from .adapters.hyprland.parser import fields, normalize, parse_config
from .adapters.hyprland.values import VISUAL, validate


def allowed(key, value):
    if key == "monitor":
        args = fields(value)
        return (
            len(args) == 4
            and re.fullmatch(r"[\w.-]{0,64}", args[0], re.ASCII)
            and (mode(args[1]) or args[1] in SPECIAL)
            and (args[2] in AUTO or POSITION.fullmatch(args[2]))
            and (args[3] == "auto" or scale_value(args[3]))
        )
    return key in VISUAL and validate(key, value) == ""


def _filter_suggested_lines(lines):
    accepted, rejected = [], []
    for line in lines:
        key, eq, value = line.partition("=")
        if any(c in line for c in ";&|`$"):
            rejected.append("Rejected shell chaining or expansion")
        elif (
            not eq
            or not line.isascii()
            or not line.isprintable()
            or len(line) > 512
            or not re.fullmatch(r"[a-z_.:]+", key.strip())
            or not allowed(normalize(key.strip()), value.strip())
        ):
            rejected.append("Rejected (not a monitor line or allowed visual setting)")
        else:
            accepted.append(line.strip())
    return accepted, rejected


def _apply_suggestion_to_content(original_content, accepted_lines):
    newline = "\r\n" if "\r\n" in original_content else "\n"
    result = original_content
    for proposal in accepted_lines:
        key, _, value = proposal.partition("=")
        key = normalize(key.strip())
        cfg = parse_config(result)
        if any(s.problem for s in cfg.settings):
            raise ValueError("Resolve unmatched braces before suggesting changes")
        lines = result.splitlines(keepends=True)
        existing = next(
            (
                s
                for s in reversed(cfg.settings)
                if s.setting == key and (key != "monitor" or s.name == fields(value)[0])
            ),
            None,
        )
        if existing:
            i = existing.line_number - 1
            old = lines[i]
            if "{" in old or "}" in old:
                raise ValueError("Edit inline sections manually")
            if (
                existing.dependencies
                or existing.unresolved
                or existing.reason
                or existing.end_line != existing.line_number
            ):
                raise ValueError("Edit computed or multiline values manually")
            if key == "monitor" and existing.extras:
                raise ValueError("Preserve additional monitor options manually")
            start, end = existing.start_byte, existing.end_byte
            data = result.encode()
            original = data[start:end]
            if not original.endswith(existing.value.encode()) or not existing.value:
                raise ValueError("No unique value span")
            result = (
                data[: end - len(existing.value.encode())]
                + value.strip().encode()
                + data[end:]
            ).decode()
        else:
            if result and not result.endswith("\n"):
                result += newline
            if key != "monitor":
                section, _, option = key.partition(".")
                proposal = (
                    section
                    + ":"
                    + option.replace("blur.", "blur:").replace("shadow.", "shadow:")
                    + " = "
                    + value.strip()
                )
            result += proposal + newline
    return result


def draft_content(cfg, path, content, lines):
    """A provider supplies values only. It cannot select a Lua expression or write code."""
    from pathlib import Path

    from .adapters.hyprland import schema
    from .fixes import literal_change
    from .workspace import declaration

    if not cfg.root.endswith(".lua"):
        return _apply_suggestion_to_content(content, lines)
    if not cfg.options:
        schema.attach(cfg)
    data = content.encode()
    changes = []
    trees = {}
    for line in lines:
        k, _, raw = line.partition("=")
        key = normalize(k.strip())
        value = raw.strip()
        if (
            key == "monitor"
            or key not in VISUAL
            or validate(key, value, cfg.options) != ""
        ):
            raise ValueError("Unsupported Lua proposal")
        item = declaration(cfg, key)
        if (
            Path(item.file).resolve() != path.resolve()
            or cfg.source_text[item.file] != content
        ):
            raise ValueError("Proposal target is in another source")
        changes.append(literal_change(item, data, value, cfg.options, trees=trees))
    limit = len(data)
    for edit in sorted(changes, key=lambda f: f.start, reverse=True):
        if edit.end > limit:
            raise ValueError("Overlapping proposals")
        data = edit.apply(data)
        limit = edit.start
    return data.decode()
