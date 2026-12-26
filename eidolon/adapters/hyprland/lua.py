"""Tree-sitter frontend. Interpret only literal data, never run a Lua VM."""

import re
from collections import ChainMap
from pathlib import Path

import tree_sitter_lua
from tree_sitter import Language
from tree_sitter import Parser as TreeParser

from .lua_values import (
    Budget,
    Dynamic,
    Function,
    Limit,
    Symbol,
    Table,
    Unknown,
    binary,
    known,
    numeric,
    scalar,
    string,
    truth,
)
from .parser import MAX_VALUE, Parser

LANGUAGE = Language(tree_sitter_lua.language())


def text(node):
    return node.text.decode()


def children(node):
    return [
        n for n in node.named_children if n.type not in {"comment", "empty_statement"}
    ]


def table(node):
    if node.type != "table_constructor":
        raise ValueError
    for f in children(node):
        key = f.child_by_field_name("name")
        value = f.child_by_field_name("value")
        if not value or (key and key.type not in {"identifier", "string"}):
            raise ValueError
        yield text(key).strip("'\"") if key else "", value, f


class Return(Exception):
    pass


def field(node, name):
    return node.child_by_field_name(name)


class Engine:
    def __init__(self, parser):
        self.p = parser
        self.budget = Budget()
        self.globals = {
            k: Symbol(k)
            for k in (
                "hl",
                "require",
                "dofile",
                "loadfile",
                "ipairs",
                "pairs",
                "tostring",
                "tonumber",
                "type",
                "os",
                "string",
                "math",
                "table",
            )
        }
        package = Table()
        package["path"] = ";".join(parser.search)
        self.globals["package"] = package


class Evaluator:
    def __init__(self, engine, file, env=None):
        self.engine = engine
        self.p = engine.p
        self.budget = engine.budget
        self.env = env if env is not None else ChainMap({}, engine.globals)
        self.file = file
        self.deps = []
        self.startup = False

    def add(
        self,
        node,
        key="",
        value=None,
        *,
        problem="",
        reason="",
        data=None,
        location=None,
        deps=None,
    ):
        raw = text(node)
        return self.p.add(
            location or self.file,
            node.start_point.row + 1,
            raw,
            key,
            raw if value is None else value,
            problem=problem,
            reason=reason,
            lua=True,
            data=data,
            deps=list(dict.fromkeys(self.deps if deps is None else deps))[:256],
            span=(node.start_byte, node.end_byte, node.end_point.row + 1),
        )

    def evaluate(self, node):
        self.budget.tick()
        try:
            value = self.expression(node)
        except (
            Dynamic,
            ArithmeticError,
            IndexError,
            KeyError,
            TypeError,
            ValueError,
        ) as exc:
            return Unknown(str(exc) or "Unsupported Lua expression")
        if isinstance(value, str):
            self.budget.allocate(len(value))
        return value

    def key(self, node):
        name = field(node, "field")
        return (
            text(name)
            if node.type == "dot_index_expression"
            else known(self.evaluate(name))
        )

    def expression(self, node):
        t = node.type
        if t == "string":
            return string(text(node))
        if t == "number":
            s = text(node)
            if len(s) > 64:
                raise Dynamic("Long numeric literal")
            return numeric(
                float(s)
                if any(c in s.lower() for c in ".e") and not s.startswith("0x")
                else int(s, 0)
            )
        if t in {"nil", "true", "false"}:
            return {"nil": None, "true": True, "false": False}[t]
        if t == "identifier":
            name = text(node)
            if name not in self.env:
                raise Dynamic("Unresolved identifier " + name[:80])
            value = self.env[name]
            if not isinstance(value, Symbol) and name != "package":
                self.deps.append(name)
            return value
        if t == "parenthesized_expression":
            return self.evaluate(children(node)[0])
        if t == "function_definition":
            return Function(node, self.env, self.file)
        if t == "table_constructor":
            result = Table()
            index = 1
            for f in children(node):
                k = field(f, "name")
                if not k:
                    key = index
                    index += 1
                elif k.type == "identifier" and not text(f).startswith("["):
                    key = text(k)
                else:
                    key = known(self.evaluate(k))
                if type(key) not in (str, int):
                    raise Dynamic("Unsupported table key")
                start = len(self.deps)
                value = self.evaluate(field(f, "value"))
                result[key] = value
                result.fields[key] = (f, self.file, self.deps[start:])
            return result
        if t in ("dot_index_expression", "bracket_index_expression"):
            start = len(self.deps)
            base = known(self.evaluate(field(node, "table")))
            key = self.key(node)
            if isinstance(base, Symbol):
                return Symbol(base.name + "." + scalar(key))
            if not isinstance(base, Table):
                raise Dynamic("Unknown table reference")
            dependency = text(node)
            if len(dependency) > 512:
                raise Limit("Lua dependency length limit")
            self.deps[start:] = [dependency]
            if key in base.fields:
                self.deps.extend(base.fields[key][2][:32])
            if key not in base:
                return None
            return base[key]
        if t == "unary_expression":
            op = node.child(0).type
            a = known(self.evaluate(children(node)[0]))
            if op == "not":
                return not truth(a)
            if op == "-":
                return -numeric(a)
            if op == "#":
                return (
                    len(a.encode())
                    if isinstance(a, str)
                    else len(a.array())
                    if isinstance(a, Table)
                    else Unknown("Unknown length")
                )
        if t == "binary_expression":
            left, right = children(node)
            op = node.child(1).type
            a = known(self.evaluate(left))
            if op == "and":
                return self.evaluate(right) if truth(a) else a
            if op == "or":
                return a if truth(a) else self.evaluate(right)
            return binary(op, a, self.evaluate(right))
        if t == "function_call":
            func = known(self.evaluate(field(node, "name")))
            args = [self.evaluate(n) for n in children(field(node, "arguments"))]
            if isinstance(func, Function):
                return self.invoke(func, args)
            if not isinstance(func, Symbol):
                raise Dynamic("Unresolved function")
            return self.call(node, func.name, args)
        raise Dynamic("Unsupported Lua " + t)

    def invoke(self, fn, args, startup=False):
        if self.budget.depth >= 16:
            raise Limit("Lua recursion limit")
        names = children(field(fn.body, "parameters"))
        env = fn.env.new_child(
            {text(k): args[i] if i < len(args) else None for i, k in enumerate(names)}
        )
        child = Evaluator(self.engine, fn.file, env)
        child.startup = startup
        self.budget.depth += 1
        try:
            child.block(field(fn.body, "body"))
        except Return as result:
            self.deps.extend(child.deps)
            return result.args[0]
        finally:
            self.budget.depth -= 1

    def call(self, node, name, args):
        from .lua_api import registration

        if name.startswith("hl."):
            return registration(self, node, name, args)
        if name in ("require", "dofile", "loadfile"):
            if len(args) != 1 or not isinstance(known(args[0]), str):
                raise Dynamic("Dynamic module path")
            src = self.add(node, name, args[0])
            if src.targets and not src.problem and not src.reason:
                return self.p.modules.get(src.targets[0], Unknown("No static export"))
            return Unknown(src.problem or src.reason or "Unresolved module")
        if name == "os.getenv" and args == ["HOME"]:
            return str(Path.home())
        if name in ("math.floor", "math.ceil", "math.abs"):
            import math

            return {"math.floor": math.floor, "math.ceil": math.ceil, "math.abs": abs}[
                name
            ](numeric(args[0]))
        if name == "type":
            x = known(args[0])
            return {
                Table: "table",
                bool: "boolean",
                str: "string",
                float: "number",
                int: "number",
                Function: "function",
                type(None): "nil",
            }[type(x)]
        if name == "tostring":
            return "nil" if args[0] is None else scalar(args[0])
        if name == "tonumber":
            return numeric(float(scalar(args[0])))
        if (
            name in ("string.lower", "string.upper")
            and isinstance(args[0], str)
            and args[0].isascii()
        ):
            return args[0].upper() if name.endswith("upper") else args[0].lower()
        if (
            name == "table.concat"
            and len(args) in (1, 2)
            and isinstance(args[0], Table)
        ):
            sep = args[1] if len(args) > 1 else ""
            values = args[0].array()
            if not isinstance(sep, str) or any(
                type(v) not in (str, int) for v in values
            ):
                raise Dynamic("Expected a string or integer array")
            if (
                len(sep) * max(0, len(values) - 1) + sum(len(scalar(v)) for v in values)
                > MAX_VALUE
            ):
                raise Limit("Lua concatenation limit")
            return sep.join(map(scalar, values))
        if name == "string.format" and args and isinstance(args[0], str):
            # Reject all width/precision fields before allocating format output.
            fmt, *values = args
            formats = re.findall(r"%(.)", fmt, re.DOTALL)
            if (len(fmt) - len(fmt.rstrip("%"))) % 2:
                raise Dynamic("Incomplete format string")
            types = [c for c in formats if c != "%"]
            if len(types) != len(values) or any(
                not (
                    kind == "s"
                    and type(value) is str
                    or kind == "d"
                    and type(value) is int
                )
                for kind, value in zip(types, values)
            ):
                raise Dynamic("Only literal %s and %d formatting supported")
            if len(fmt) + sum(len(scalar(v)) for v in values) > MAX_VALUE:
                raise Limit("Lua format limit")
            return fmt % tuple(values)
        if name == "table.insert" and len(args) == 2 and isinstance(args[0], Table):
            target = args[0]
            if len(target) >= 4096:
                raise Limit("Lua table growth limit")
            index = len(target) + 1
            target[index] = args[1]
            target.fields[index] = (node, self.file, list(self.deps))
            return None
        raise Dynamic("Runtime call " + name[:100])

    def assign(self, target, value, local=False):
        if target.type == "identifier":
            name = text(target)
            if local and name in self.env.maps[0]:
                if len(self.env.maps) >= 128:
                    raise Limit("Lexical scope limit")
                self.env = self.env.new_child()
            scope = (
                self.env.maps[0]
                if local
                else next((m for m in self.env.maps if name in m), self.engine.globals)
            )
            scope[name] = value
            return
        if target.type not in ("dot_index_expression", "bracket_index_expression"):
            raise Dynamic("Unsupported assignment")
        obj = known(self.evaluate(field(target, "table")))
        key = self.key(target)
        if not isinstance(obj, Table) or type(key) not in (int, str):
            raise Dynamic("Dynamic table update")
        if obj is self.engine.globals["package"] and key == "path":
            self.p.search = scalar(value).split(";")[:32]
        if len(obj) >= 4096 and key not in obj:
            raise Limit("Lua table growth limit")
        obj[key] = value
        obj.fields[key] = (target, self.file, list(self.deps))

    def scoped(self, body, scope=None):
        old = self.env
        self.env = old.new_child(scope or {})
        try:
            self.block(body)
        finally:
            self.env = old

    def loop(self, node):
        clause = field(node, "clause")
        body = field(node, "body")
        if clause.type == "for_numeric_clause":
            start, end = [
                numeric(self.evaluate(field(clause, k))) for k in ("start", "end")
            ]
            step = (
                numeric(self.evaluate(field(clause, "step")))
                if field(clause, "step")
                else 1
            )
            if not step or not all(type(x) is int for x in (start, end, step)):
                raise Dynamic("Non-integer or zero-step loop")
            items = range(start, end + (1 if step > 0 else -1), step)
            names = [text(field(clause, "name"))]
            rows = ((x,) for x in items)
        else:
            names, expr = children(clause)
            names = [text(k) for k in children(names)]
            call = children(expr)[0]
            if call.type != "function_call":
                raise Dynamic("Dynamic iterator")
            func = known(self.evaluate(field(call, "name")))
            tab = known(self.evaluate(children(field(call, "arguments"))[0]))
            if (
                not isinstance(tab, Table)
                or not isinstance(func, Symbol)
                or func.name not in ("ipairs", "pairs")
            ):
                raise Dynamic("Dynamic iterator")
            if func.name == "pairs" and len(tab) > 1:
                self.add(node, reason="pairs traversal order is runtime-dependent")
            items = (
                list(tab.items())
                if func.name == "pairs"
                else list(enumerate(tab.array(), 1))
            )
            rows = iter(items)
        if len(items) > 512:
            raise Limit("Lua loop limit (512 iterations)")
        for row in rows:
            self.budget.tick()
            self.scoped(body, dict(zip(names, row)))

    def statement(self, node):
        t = node.type
        if node.has_error:
            self.add(node, problem="Lua syntax error")
            return
        if t == "return_statement":
            expr = children(node)
            raise Return(self.evaluate(children(expr[0])[0]) if expr else None)
        if t == "function_declaration":
            self.assign(
                field(node, "name"),
                Function(node, self.env, self.file),
                text(node).startswith("local "),
            )
        elif t in ("variable_declaration", "assignment_statement"):
            local = t == "variable_declaration"
            stmt = children(node)[0] if local else node
            if stmt.type == "variable_list":
                for k in children(stmt):
                    self.assign(k, None, True)
                return
            left, right = children(stmt)
            vals = [self.evaluate(k) for k in children(right)]
            for i, k in enumerate(children(left)):
                v = vals[i] if i < len(vals) else None
                self.assign(k, v, local)
                if isinstance(v, Unknown):
                    if self.budget.depth:
                        raise Dynamic(v.reason)
                    self.add(node, reason=v.reason)
                elif type(v) in (bool, int, float, str):
                    self.add(node, "$" + text(k), scalar(v))
        elif t == "function_call":
            value = self.evaluate(node)
            if isinstance(value, Unknown) and text(field(node, "name")) not in {
                "require",
                "dofile",
                "loadfile",
            }:
                raise Dynamic(value.reason)
        elif t == "do_statement":
            self.scoped(field(node, "body"))
        elif t == "if_statement":
            for part in [node, *node.children_by_field_name("alternative")]:
                if part.type == "else_statement":
                    self.scoped(field(part, "body"))
                    break
                if truth(self.evaluate(field(part, "condition"))):
                    self.scoped(field(part, "consequence"))
                    break
        elif t == "for_statement":
            self.loop(node)
        else:
            raise Dynamic("Unsupported Lua " + t)

    def invalidate(self, node):
        """A skipped branch can change earlier bindings. Invalidate possible writes."""
        pending = [node]
        while pending:
            item = pending.pop()
            self.budget.tick()
            if item.type in {
                "function_definition",
                "function_declaration",
                "variable_declaration",
            }:
                continue
            if item.type == "assignment_statement":
                for target in children(children(item)[0]):
                    while target.type in (
                        "dot_index_expression",
                        "bracket_index_expression",
                    ):
                        target = field(target, "table")
                    if target.type == "identifier":
                        name = text(target)
                        previous = self.env.get(name)
                        if isinstance(previous, Table):
                            for key in previous:
                                self.budget.tick()
                                previous[key] = Unknown(
                                    "Table may change in unresolved control flow"
                                )
                        self.assign(
                            target, Unknown("Assignment in unresolved control flow")
                        )
            pending.extend(children(item))

    def block(self, body):
        if body is None:
            return
        for node in children(body):
            self.budget.tick()
            self.deps = []
            try:
                self.statement(node)
            except (Dynamic, TypeError, KeyError, IndexError, ArithmeticError) as exc:
                if node.type in {
                    "if_statement",
                    "while_statement",
                    "for_statement",
                    "repeat_statement",
                }:
                    self.invalidate(node)
                if self.budget.depth:
                    raise Dynamic(
                        f"{self.file}:{node.start_point.row + 1} · {exc}"
                    ) from exc
                self.add(node, reason=str(exc) or "Unresolved statement")


def parse_lua(parser: Parser, data: bytes, file: str):
    parser.config.source_text[file] = data.decode()
    if parser.lua is None:
        parser.lua = Engine(parser)
    if len(data) > 1 << 20:
        raise ValueError("Lua source exceeds the 1 MiB static parser limit")
    tree = TreeParser(LANGUAGE).parse(data)
    evaluator = Evaluator(parser.lua, file)
    result = None
    try:
        evaluator.block(tree.root_node)
    except Return as ret:
        result = ret.args[0]
        if isinstance(result, Unknown):
            evaluator.add(tree.root_node, reason=result.reason)
    except (RecursionError, Limit) as exc:
        result = Unknown(str(exc))
        evaluator.add(tree.root_node, reason="Static limit reached: " + str(exc))
    parser.modules[file] = result
