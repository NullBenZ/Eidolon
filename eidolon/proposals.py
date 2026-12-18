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
            indent = old[: len(old) - len(old.lstrip())]
            tail = re.search(r"\s*(?:#.*)?\s*\Z", old)[0]
            if key == "monitor":
                replacement = proposal
            else:
                replacement = old.split("=", 1)[0].strip() + " = " + value.strip()
            lines[i] = indent + replacement + tail
            result = "".join(lines)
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
