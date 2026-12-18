"""Tree-sitter frontend. Interpret only literal data, never run a Lua VM."""

import tree_sitter_lua
from tree_sitter import Language
from tree_sitter import Parser as TreeParser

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


def parse_lua(parser: Parser, data: bytes, file: str):
    tree = TreeParser(LANGUAGE).parse(data)
    env = {}
    exports = {}
    deps = []

    def literal(node):
        t = node.type
        s = text(node)
        if t == "string" and s.startswith(("'", '"')) and "\\" not in s:
            return s[1:-1]
        if t in {"true", "false", "number"}:
            return s
        if (
            t == "unary_expression"
            and s.startswith("-")
            and children(node)[0].type == "number"
        ):
            return s
        if t in {"identifier", "dot_index_expression"} and s in env:
            deps.append(s)
            return env[s]
        if t == "binary_expression" and node.child(1).type == "..":
            a, b = children(node)
            value = literal(a) + literal(b)
            if len(value) <= MAX_VALUE:
                return value
        raise ValueError

    def add(node, key="", value=None, problem=""):
        raw = text(node)
        item = parser.add(
            file,
            node.start_point.row + 1,
            raw,
            key,
            raw if value is None else value,
            lua=True,
            deps=deps,
            problem=problem,
        )
        deps.clear()
        return item

    def export(node, prefix=""):
        for k, v, f in table(node):
            try:
                if not k:
                    raise ValueError
                if v.type == "table_constructor":
                    export(v, prefix + k + ".")
                else:
                    exports[prefix + k] = literal(v)
                    add(f, "$" + prefix + k, exports[prefix + k])
            except ValueError:
                add(f)

    def config(node, prefix=""):
        for key, v, f in table(node):
            name = prefix + key
            try:
                if not key:
                    raise ValueError
                if v.type != "table_constructor":
                    add(f, name, literal(v))
                elif name.endswith("_border"):
                    options = {k: x for k, x, _ in table(v)}
                    colors = [literal(x) for _, x, _ in table(options["colors"])]
                    angle = literal(options["angle"]) if "angle" in options else "0"
                    add(f, name, " ".join(colors) + " " + angle + "deg")
                elif name.endswith(("gaps_in", "gaps_out")):
                    add(f, name, " ".join(literal(x) for _, x, _ in table(v)))
                else:
                    config(v, name + ".")
            except (KeyError, ValueError, IndexError):
                add(f)

    def statement(node, startup=False):
        deps.clear()
        if node.has_error:
            add(node, problem="Lua syntax error")
            return
        if node.type == "return_statement":
            export(children(children(node)[0])[0])
            return
        if node.type in {"variable_declaration", "assignment_statement"}:
            assign = children(node)[0] if node.type == "variable_declaration" else node
            left, right = children(assign)
            if (
                len(children(left)) != 1
                or len(children(right)) != 1
                or children(left)[0].type != "identifier"
            ):
                raise ValueError
            name = text(left)
            expr = children(right)[0]
            for key in list(env):
                if key.startswith(name + "."):
                    del env[key]
            if (
                expr.type == "function_call"
                and text(expr.child_by_field_name("name")) == "require"
            ):
                env.pop(name, None)
                module = literal(children(expr.child_by_field_name("arguments"))[0])
                item = add(node, "require", module)
                for target in item.targets:
                    for k, v in parser.modules.get(target, {}).items():
                        env[name + "." + k] = v
                return
            try:
                value = literal(children(right)[0])
            except ValueError:
                env.pop(name, None)
                raise
            env[name] = value
            add(node, "$" + name, value)
            return
        if node.type != "function_call":
            raise ValueError
        name = text(node.child_by_field_name("name"))
        args = children(node.child_by_field_name("arguments"))
        if name == "hl.config":
            config(args[0])
        elif name in {"require", "dofile", "hl.exec_cmd", "hl.env", "hl.submap"}:
            key = {
                "hl.exec_cmd": "exec-once" if startup else "exec",
                "hl.env": "env",
                "hl.submap": "submap",
            }.get(name, name)
            add(node, key, ",".join(literal(a) for a in args))
        elif (
            name == "hl.on"
            and literal(args[0]) == "hyprland.start"
            and args[1].type == "function_definition"
        ):
            body = args[1].child_by_field_name("body")
            if body:
                for stmt in children(body):
                    if (
                        stmt.type == "function_call"
                        and text(stmt.child_by_field_name("name")) == "hl.exec_cmd"
                    ):
                        attempt(stmt, True)
                    else:
                        add(stmt)
        elif name == "hl.monitor":
            opts = {k: literal(v) for k, v, _ in table(args[0])}
            values = [opts.pop("output")]
            if opts.pop("disabled", "false") == "true":
                values.append("disable")
            else:
                values.extend(
                    opts.pop(k, d)
                    for k, d in (
                        ("mode", "preferred"),
                        ("position", "auto"),
                        ("scale", "auto"),
                    )
                )
            add(
                node,
                "monitor",
                ",".join(values + [f"{k}={v}" for k, v in opts.items()]),
            )
        elif name == "hl.bind" and args[1].type == "function_call":
            keys = [s.strip() for s in literal(args[0]).split("+")]
            flags = (
                {k: literal(v) for k, v, _ in table(args[2])} if len(args) > 2 else {}
            )
            mapping = {
                "release": "r",
                "repeating": "e",
                "mouse": "m",
                "locked": "l",
                "non_consuming": "n",
                "transparent": "t",
                "ignore_mods": "i",
                "long_press": "o",
                "click": "c",
                "drag": "g",
            }
            variant = "bind" + "".join(
                s for k, s in mapping.items() if flags.get(k) == "true"
            )
            cmd = text(args[1].child_by_field_name("name"))
            if not cmd.startswith("hl.dsp."):
                raise ValueError
            dispatcher = cmd.removeprefix("hl.dsp.")
            argument = text(args[1].child_by_field_name("arguments"))
            if dispatcher == "exec_cmd":
                dispatcher = "exec"
                argument = literal(
                    children(args[1].child_by_field_name("arguments"))[0]
                )
            if flags.keys() - mapping.keys():
                add(args[2])
            add(
                node,
                variant,
                ",".join([" ".join(keys[:-1]), keys[-1], dispatcher, argument]),
            )
        elif name == "hl.animation":
            opts = {k: literal(v) for k, v, _ in table(args[0])}
            if "spring" in opts:
                raise ValueError
            add(
                node,
                "animation",
                ",".join(
                    opts.get(k, "")
                    for k in ("leaf", "enabled", "speed", "bezier", "style")
                ),
            )
        elif name == "hl.curve":
            opts = {k: v for k, v, _ in table(args[1])}
            points = [
                literal(v)
                for _, pair, _ in table(opts["points"])
                for _, v, _ in table(pair)
            ]
            add(node, "bezier", ",".join([literal(args[0]), *points]))
        elif name in {
            "hl.window_rule",
            "hl.layer_rule",
            "hl.workspace_rule",
            "hl.gesture",
            "hl.device",
        }:
            add(node, name[3:].replace("_", ""))
        else:
            raise ValueError

    def attempt(node, startup=False):
        try:
            statement(node, startup)
        except (IndexError, KeyError, ValueError, RecursionError):
            add(node)

    for node in children(tree.root_node):
        attempt(node)
    parser.modules[file] = exports
