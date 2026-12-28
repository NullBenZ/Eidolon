"""Scan a physical Hyprlang line without splitting data in command or regex values."""

import math
import operator
import os
import re
from pathlib import Path


def environment():
    # Never interpolate arbitrary credentials into reports or AI input.
    return {
        **{
            k: os.environ[k]
            for k in (
                "XDG_CONFIG_HOME",
                "XDG_DATA_HOME",
                "XDG_CACHE_HOME",
                "XDG_RUNTIME_DIR",
                "USER",
            )
            if k in os.environ
        },
        "HOME": str(Path.home()),
    }


def scan(raw):
    """Yield key, value, character offsets. Only inline blocks consume trailing braces."""
    # Ordinary assignments need no quote or brace tracking. Keep character
    # positions in the original line for byte-accurate diagnostics and edits.
    if "#" not in raw and "{" not in raw and "}" not in raw:
        left, equals, right = raw.partition("=")
        if equals:
            yield left.strip(), right.strip(), len(left) - len(left.lstrip()), len(raw)
            return
    start = 0
    depth = 0
    n = len(raw)
    while start < n:
        if raw[start].isspace():
            start += 1
            continue
        if raw[start] == "#":
            return
        if raw[start] == "}":
            yield "}", None, start, start + 1
            start += 1
            continue
        end = start
        while end < n and raw[end] not in "{=#":
            end += 1
        key = raw[start:end].strip()
        if end == n or raw[end] == "#":
            yield key, None, start, end
            return
        if raw[end] == "{":
            yield key, "{", start, end + 1
            start = end + 1
            depth += 1
            continue
        pos = end + 1
        quote = ""
        braces = 0
        buf = []
        while pos < n:
            c = raw[pos]
            pair = raw[pos : pos + 2]
            if c == "\\" and len(pair) == 2:
                buf.append(pair)
                pos += 2
                continue
            if quote:
                if c == quote:
                    quote = ""
            elif c in ("'", '"'):
                quote = c
            elif pair == "##":
                buf.append("#")
                pos += 2
                continue
            elif c == "#":
                break
            elif c == "{":
                braces += 1
            elif c == "}":
                if braces:
                    braces -= 1
                elif depth:
                    depth -= 1
                    break
            buf.append(c)
            pos += 1
        value = "".join(buf).strip()
        yield key, value, start, pos
        start = pos


def arithmetic(value, variables, deps):
    """hyprlang 0.6.8 supports exactly two operands per {{ ... }}."""

    def compute(m):
        terms = m[1].split()
        ops = {
            "+": operator.add,
            "-": operator.sub,
            "*": operator.mul,
            "/": operator.truediv,
        }
        if len(terms) != 3 or terms[1] not in ops:
            raise ValueError

        def operand(s):
            if s in variables:
                deps.append(s)
                s = variables[s]
            if len(s) > 64:
                raise ValueError
            return float(s)

        result = ops[terms[1]](operand(terms[0]), operand(terms[2]))
        if not math.isfinite(result):
            raise ValueError
        return str(int(result)) if result.is_integer() else str(result)

    result = re.sub(r"(?<!\\)\{\{([^{}]*)\}\}", compute, value)
    if re.search(r"(?<!\\)\{\{", result):
        raise ValueError
    return result.replace("\\{{", "{{")
