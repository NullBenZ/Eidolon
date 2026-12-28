"""Editor queries on the same graph, schema and findings used for draft review."""

import re
from itertools import islice

from .adapters.hyprland import rules, schema
from .adapters.hyprland.loader import Loader
from .adapters.hyprland.parser import VARIABLE, fields, normalize
from .adapters.hyprland.values import BOOLEANS, COLORS
from .analysis import Analysis
from .visual import ENUMS

PURPOSE = {
    "decoration.rounding": "Window corner radius in logical pixels.",
    "general.gaps_in": "Space between tiled windows.",
    "general.gaps_out": "Space between tiled windows and the workspace edges.",
    "general.border_size": "Window border width.",
    "general.layout": "Tiling algorithm for the workspace.",
    "decoration.blur.enabled": "Blur transparent window backgrounds.",
    "decoration.active_opacity": "Opacity of the focused window.",
}

API = schema.bundled()["classes"]["API"]


def analyze(path, boundary, buffers, machine):
    version, descriptions, monitors = machine
    default = "hyprland" + path.suffix
    candidates = []
    for folder in path.parents:
        if not folder.is_relative_to(boundary):
            break
        candidate = folder / default
        if candidate in buffers or candidate.is_file():
            candidates.append(candidate)
            break
    for root in dict.fromkeys([*candidates, path]):
        cfg = Loader(root, buffers, boundary=boundary).load()
        if str(path) in cfg.files:
            schema.attach(cfg, version, descriptions)
            return Analysis(cfg, monitors)
    raise ValueError("Document is not reachable")


def items(values, detail):
    return dict.fromkeys(sorted(values), detail)


def complete(analysis, path, prefix):
    cfg = analysis.cfg
    line = prefix.rpartition("\n")[2].lstrip()
    lua = path.suffix == ".lua"
    if line.startswith("--" if lua else "#"):
        return {}

    if re.search(r"\$\w*$", line) and not lua:
        return items(cfg.variables, "Configuration variable")
    if (
        line.startswith("source")
        and "=" in line
        or lua
        and re.search(r'require\s*\(?["\'][^"\']*$', line)
    ):
        return items(
            (
                p.stem if lua else p.name
                for p in islice(path.parent.iterdir(), 512)
                if p.suffix == path.suffix and p != path
            ),
            "Sibling source",
        )
    if lua:
        if match := re.search(r"hl\.dsp\.([\w.]*)$", line):
            base = match[1].rpartition(".")[0]
            return items(
                (
                    k.removeprefix(base + ".")
                    for k in rules.DISPATCHERS
                    if not base or k.startswith(base + ".")
                ),
                "Dispatcher",
            )
        if re.search(r"\bhl\.\w*$", line):
            return {k: v for k, v in API.items() if v.startswith("fun")}
        if match := re.search(
            r"hl\.(monitor|animation|gesture|bind)\b[^{]*\{[^}]*$", prefix[-1024:]
        ):
            spec = {
                "monitor": "MonitorSpec",
                "animation": "AnimationSpec",
                "bind": "BindOptions",
                "gesture": "GestureSpec",
            }[match[1]]
            return {
                k.rstrip("?"): v
                for k, v in schema.bundled()["classes"].get(spec, {}).items()
            }
        if "hl.config" not in prefix[-4096:]:
            return {}
    stack = []
    for m in re.finditer(r"\b([\w.-]+)\s*(?:=\s*)?\{|\}", prefix[-8192:]):
        if m[1]:
            stack.append(m[1])
        elif stack:
            stack.pop()
    section = ".".join(stack)
    tail = re.split(r"[,{}]" if lua else r"[{}]", line)[-1].strip()
    key, eq, value = tail.partition("=")
    key = normalize(key.strip())
    if not eq:
        if not lua and ":" in tail:
            section = key.rpartition(".")[0]
        if not lua and line.startswith("bind"):
            return items(
                (
                    "bind" + f
                    for f in (
                        "",
                        "r",
                        "l",
                        "e",
                        "d",
                        "m",
                        "el",
                        "n",
                        "t",
                        "i",
                        "p",
                        "o",
                        "c",
                        "g",
                    )
                ),
                "Binding variant",
            )
        result = {}
        for name, meta in sorted(cfg.options.items()):
            if section and not name.startswith(section + "."):
                continue
            relative = name[len(section) + 1 :] if section else name

            label = (
                relative.split(".")[0]
                if ".col." not in name or not section
                else relative
            )
            result[label] = str(meta["type"]) if relative == label else "Category"
        if not section and not lua:
            result.update(
                items(
                    [
                        "monitor",
                        "bind",
                        "source",
                        "animation",
                        "bezier",
                        "windowrule",
                        "workspace",
                        "exec-once",
                    ],
                    "Directive",
                )
            )
        return result
    return value_completions(analysis, section, key, fields(value))


def value_completions(analysis, section, key, args):
    cfg = analysis.cfg
    if key.startswith("bind"):
        part = len(args) - 1
        if not part:
            return items(
                ["SUPER", "ALT", "CTRL", "SHIFT", "MOD2", "MOD3", "MOD5"], "Modifier"
            )
        if part == 2 + int("d" in key[4:]):
            return items(rules.LEGACY, "Hyprland 0.54 dispatcher")
        if part >= 3 and "workspace" in args[part - 1]:
            return items(
                {
                    s.effective.split(",")[0]
                    for s in cfg.settings
                    if s.setting == "workspace"
                }
                | {"special", "previous", "empty"},
                "Workspace",
            )
    if key == "monitor":
        if len(args) == 1:
            return items((m.name for m in analysis.monitors or []), "Connected output")
        if len(args) == 2:
            return items(
                [
                    "preferred",
                    "highres",
                    "highrr",
                    *(
                        f"{mode.resolution}@{mode.refresh_rate:g}"
                        for m in analysis.monitors or []
                        if m.name == args[0]
                        for mode in m.available_modes
                    ),
                ],
                "Output mode",
            )
    if key == "animation":
        if len(args) == 1:
            return items(rules.ANIMATIONS, "Animation leaf")
        if len(args) == 4:
            return items(
                [
                    "default",
                    "linear",
                    *(
                        s.value.split(",")[0]
                        for s in cfg.settings
                        if s.setting == "bezier"
                    ),
                ],
                "Curve",
            )
        if len(args) == 5:
            return items(
                ["slide", "popin", "fade", "slidefade", "once", "loop"],
                "Style · depends on leaf",
            )
    name = section + "." + key if section else key
    meta = cfg.options.get(name, {})
    if name in BOOLEANS or meta.get("type") == "boolean":
        return items(["true", "false"], "Boolean")
    if name in COLORS:
        return items(["rgb(ffffff)", "rgba(ffffffff)"], "Color")
    return items(ENUMS.get(name, meta.get("allowed", {})), str(meta.get("type")))


def explain(analysis, item):
    cfg = analysis.cfg
    key = item.setting
    meta = cfg.options.get(key, {})
    lines = [key, PURPOSE.get(key, ""), "Value · " + item.effective[:256]]
    if key in cfg.effective:
        lines += [
            "Effective · " + cfg.effective[key][:256],
            "Source · " + cfg.locations.get(key, ""),
        ]
    if meta:
        lines.extend(
            f"{k.title()} · {meta[k]}"
            for k in ("type", "minimum", "maximum", "default")
            if meta.get(k) is not None
        )
        lines.append("Reference · " + cfg.schema_reference)
    from .visual import capability

    lines.append("Preview support · " + capability(item))
    if item.ordinal in cfg.origins and item.dependencies:
        file, start, _ = cfg.origins[item.ordinal]
        lines.append(f"Literal origin · {file} · byte {start}")
    if item.category == "Keybind":
        lines.append(
            f"{item.signature} → {item.dispatcher} · {item.submap or 'default map'}"
        )
    lines.extend(
        f.evidence
        for f in analysis.raw
        if f.ordinal == item.ordinal and f.rule_id not in {"HYP-OK", "HYP-PART"}
    )
    return "\n".join(filter(None, lines))


def occurrences(cfg, item, variable):
    """Yield byte intervals and whether they define the requested symbol."""
    sources = {}
    for s in cfg.settings:
        if s.start_byte is None or s.derived:
            continue
        if variable:
            if s.file not in sources:
                sources[s.file] = cfg.source_text[s.file].encode()
            raw = sources[s.file][s.start_byte : s.end_byte].decode()
            for match in VARIABLE.finditer(raw):
                group = 1 if match[1] else 2
                if match[group] == variable:
                    a = s.start_byte + len(raw[: match.start(group)].encode())
                    yield (
                        s,
                        a,
                        a + len(variable.encode()),
                        s.setting == "$" + variable and match.start() == 0,
                    )
        elif item:
            if item.category == "Keybind":
                if getattr(s, "signature", None) != item.signature:
                    continue
            elif item.setting in {"animation", "bezier"}:

                def curve(d):
                    if d.setting in {"animation", "bezier"}:
                        return (fields(d.effective) + [""] * 4)[
                            3 if d.setting == "animation" else 0
                        ]

                if not curve(item) or curve(item) != curve(s):
                    continue
            elif item.setting != s.setting:
                continue
            yield (
                s,
                s.start_byte,
                s.end_byte,
                s.setting != "animation" and not s.overridden,
            )
