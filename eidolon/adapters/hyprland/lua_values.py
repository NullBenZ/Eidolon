"""The static interpreter's entire value domain. No Python eval or Lua VM."""

import math
import operator
import re
from dataclasses import dataclass

from .parser import MAX_VALUE


class Dynamic(Exception):
    """Insufficient evidence for this expression."""


class Limit(Exception):
    """Shared across files, loops and invocations."""


@dataclass
class Unknown:
    reason: str


@dataclass
class Symbol:
    name: str


@dataclass(eq=False)
class Function:
    body: object
    env: object
    file: str


@dataclass
class Dispatcher:
    name: str
    args: list


@dataclass
class Handle:
    contents: str | None
    closed: bool = False


class Results(tuple):
    """Only the last function call in a Lua expression list expands."""


class Table(dict):
    def __init__(self):
        super().__init__()
        self.fields = {}
        self.origins = {}

    def array(self):
        if set(self) != set(range(1, len(self) + 1)):
            raise Dynamic("Expected a dense array")
        return [self[i] for i in range(1, len(self) + 1)]


def known(value):
    if isinstance(value, Unknown):
        raise Dynamic(value.reason)
    return value


def scalar(value):
    known(value)
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (int, float, str)):
        result = str(value)
        if len(result) > MAX_VALUE:
            raise Limit("Lua string limit")
        return result
    raise Dynamic("Expected a scalar")


def plain(value, budget, depth=0):
    budget.tick()
    if depth > 24:
        raise Dynamic("Cyclic or deep table")
    if isinstance(value, Table):
        budget.allocate(sum(len(k) for k in value if isinstance(k, str)))
        return {k: plain(v, budget, depth + 1) for k, v in value.items()}
    if isinstance(value, str):
        budget.allocate(len(value))
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise Dynamic(
        value.reason if isinstance(value, Unknown) else "Runtime function in table"
    )


def truth(value):
    return known(value) is not None and value is not False


def string(s):
    if s.startswith("["):
        n = s.index("[", 1) + 1
        return s[n:-n].removeprefix("\n")

    def escape(m):
        if m[1] in "nrt":
            return {"n": "\n", "r": "\r", "t": "\t"}[m[1]]
        if m[1] in ("'", '"', "\\"):
            return m[1]
        raise Dynamic("Unsupported Lua string escape")

    return re.sub(r"\\(.)", escape, s[1:-1], flags=re.DOTALL)


def numeric(value):
    if (
        type(known(value)) not in (float, int)
        or not math.isfinite(value)
        or abs(value) > 2**53
    ):
        raise Dynamic("Expected a bounded number")
    return value


def binary(op, a, b):
    known(a)
    known(b)
    if op == "..":
        if isinstance(a, bool) or isinstance(b, bool):
            raise Dynamic("Cannot concatenate a boolean")
        return scalar(scalar(a) + scalar(b))
    if op in ("==", "~="):
        if isinstance(a, Table) or isinstance(b, Table):
            equal = a is b
        else:
            equal = isinstance(a, bool) == isinstance(b, bool) and a == b
        return equal if op == "==" else not equal
    if op in ("<", ">", "<=", ">="):
        return {
            "<": operator.lt,
            ">": operator.gt,
            "<=": operator.le,
            ">=": operator.ge,
        }[op](a, b)
    ops = {
        "+": operator.add,
        "-": operator.sub,
        "*": operator.mul,
        "/": operator.truediv,
        "//": operator.floordiv,
        "%": operator.mod,
    }
    if op not in ops:
        raise Dynamic("Unsupported operator " + op)
    return numeric(ops[op](numeric(a), numeric(b)))


class Budget:
    def __init__(self):
        self.steps = 60000
        self.bytes = 8 << 20
        self.depth = 0

    def tick(self):
        self.steps -= 1
        if self.steps < 0:
            raise Limit("Lua evaluation step limit")

    def allocate(self, size):
        self.bytes -= size
        if self.bytes < 0 or size > MAX_VALUE:
            raise Limit("Lua data limit")
