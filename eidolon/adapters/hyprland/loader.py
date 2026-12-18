"""Resolve source files without executing them. A draft substitutes one real path."""

import glob
from itertools import islice
from pathlib import Path

from eidolon.storage import digest, read_config

from .models import HyprlandConfig, SourceDirective
from .parser import Parser


class Loader:
    def __init__(self, root: Path, overlays: dict[Path, bytes]):
        self.root = root
        self.overlays = overlays
        self.parser = Parser(self.include)
        self.cfg = self.parser.config
        self.cfg.root = str(root)
        self.stack = []
        self.required = set()
        self.count = 0
        self.size = 0

    def include(self, item: SourceDirective):
        if item.unresolved or not item.path:
            item.problem = "Unresolved or empty include"
            return
        try:
            if item.setting == "require":
                base = self.root.parent / item.path.replace(".", "/")
                paths = [
                    p
                    for p in (base.with_suffix(".lua"), base / "init.lua")
                    if p.is_file()
                ][:1]
            else:
                pattern = Path(item.path).expanduser()
                if not pattern.is_absolute():
                    pattern = Path(item.file).parent / pattern
                paths = sorted(Path(p) for p in islice(glob.iglob(str(pattern)), 513))
            if len(paths) > 512:
                raise ValueError("Too many include matches")
            if not paths:
                item.problem = (
                    "Module not found locally"
                    if item.setting == "require"
                    else "Missing source"
                )
            for path in paths:
                item.targets.append(str(path))
                self.cfg.graph[item.file].append(str(path))
                real = path.resolve(strict=True)
                if real in self.stack:
                    item.problem = f"Circular include through {path}"
                elif item.setting != "require" or real not in self.required:
                    if item.setting == "require":
                        self.required.add(real)
                    self.visit(path)
        except (OSError, RuntimeError, UnicodeError) as exc:
            item.problem = f"Cannot read include ({type(exc).__name__})"

    def visit(self, path: Path):
        self.count += 1
        if self.count > 512 or len(self.stack) >= 48:
            raise ValueError("Include count or depth limit exceeded")
        real = path.resolve(strict=True)
        data = read_config(real)
        identity = (str(real), digest(data))
        if self.cfg.files.setdefault(str(path), identity) != identity:
            raise ValueError(f"Conflict while reading {path}")
        data = self.overlays.get(real, data)
        self.size += len(data)
        if self.size > 16 * 1024 * 1024:
            raise ValueError("Include size limit exceeded")
        self.cfg.graph.setdefault(str(path), [])
        self.stack.append(real)
        try:
            if path.suffix == ".lua":
                from .lua import parse_lua

                parse_lua(self.parser, data, str(path))
            else:
                self.parser.parse(data.decode(), str(path))
        finally:
            self.stack.pop()


def load_config(
    path: Path | str, root: Path | str | None = None, draft: bytes | None = None
) -> HyprlandConfig:
    path = Path(path).expanduser().absolute()
    target = path.resolve(strict=True)
    overlays = {target: draft} if draft is not None else {}
    if root:
        candidates = [Path(root).expanduser().absolute()]
    else:
        filename = "hyprland.lua" if path.suffix == ".lua" else "hyprland.conf"
        candidates = [p / filename for p in path.parents if (p / filename).is_file()][
            :4
        ] + [path]
    for candidate in dict.fromkeys(candidates):
        loader = Loader(candidate, overlays)
        try:
            loader.visit(candidate)
        except (OSError, ValueError, RuntimeError):
            if root or candidate == path:
                raise
            continue
        if any(real == str(target) for real, _ in loader.cfg.files.values()):
            return loader.cfg
    raise ValueError(f"{path} is not reachable from root {root}. Check source paths.")


def snapshot(cfg: HyprlandConfig):
    return cfg.files, cfg.graph, [(s.file, s.path, s.problem) for s in cfg.sources]
