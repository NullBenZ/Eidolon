"""Resolve source files without executing them. Overlay bytes are keyed by original canonical path."""

import glob
import os
import re
from itertools import islice
from pathlib import Path

from eidolon.paths import config_home
from eidolon.storage import MAX_FILE, digest, read_config

from .models import HyprlandConfig, SourceDirective
from .parser import Parser


class Loader:
    def __init__(self, root: Path, overlays: dict[Path, bytes], boundary=None):
        self.boundary = boundary
        self.root = root
        self.overlays = overlays
        self.parser = Parser(self.include)
        self.parser.probe = self.probe
        self.cfg = self.parser.config
        self.cfg.root = str(root)
        self.stack: list[Path] = []
        self.required: dict[Path, str] = {}
        self.parser.search = [
            str(root.parent / "?.lua"),
            str(root.parent / "?/init.lua"),
        ]
        self.count = 0
        self.size = 0

    def probe(self, name):
        """Model read-only opens in explicitly searched configuration directories."""
        path = Path(name)
        if not path.is_absolute() or path.suffix != ".lua" or len(name) > 4096:
            raise ValueError("Only absolute Lua config file probes supported")
        real = path.resolve()
        allowed = self.boundary or self.root.resolve().parent
        if not self.boundary and allowed.is_relative_to(config_home().resolve()):
            allowed = config_home().resolve()
        parents = {self.root.resolve().parent}
        parents.update(
            Path(p).parent.resolve() for p in self.parser.search if p.endswith("/?.lua")
        )
        if not real.is_relative_to(allowed) or not any(
            real.is_relative_to(p) for p in parents
        ):
            raise ValueError("Probe outside configuration directories")
        if len(self.cfg.probes) >= 256:
            raise ValueError("File probe limit")
        exists = real in self.overlays or real.is_file() and os.access(real, os.R_OK)
        if not exists and (real.exists() or not os.access(real.parent, os.X_OK)):
            raise ValueError("Cannot confirm file readability")
        self.cfg.probes[name] = (str(real), exists)
        # Never read new content for io.open. Only expose a previously loaded source.
        return exists, self.cfg.source_text.get(name) if self.cfg.files.get(
            name, ("",)
        )[0] == str(real) else None

    def include(self, item: SourceDirective):
        if item.unresolved or not item.path:
            item.problem = "Unresolved or empty include"
            return
        try:
            if "\0" in item.path:
                item.problem = "Invalid source path"
                return
            if item.setting in {"require", "dofile", "loadfile"}:
                if item.setting == "require":
                    if not re.fullmatch(r"[\w-]+(?:[./][\w-]+)*", item.path):
                        item.reason = "Unsupported Lua module pattern"
                        return
                    if len(item.path) > 1024 or any(
                        p.count("?") > 4 or len(p) > 4096 for p in self.parser.search
                    ):
                        item.reason = "Lua module path expansion limit"
                        return
                    names = [
                        p.replace("?", item.path.replace(".", "/"))
                        for p in self.parser.search
                    ]
                else:
                    names = [item.path]
                allowed = [self.root.parent.resolve(), self.root.resolve().parent]
                if self.root.is_relative_to(config_home()):
                    allowed.append(config_home().resolve())
                paths = []
                for name in names[:32]:
                    path = Path(item.file).parent / Path(name)
                    if path.suffix != ".lua" or not any(
                        path.resolve().is_relative_to(d) for d in allowed
                    ):
                        item.reason = "Lua module outside configuration tree or unsupported extension"
                        continue
                    if path.is_file() or path.resolve() in self.overlays:
                        paths = [path]
                        item.reason = ""
                        break
                if item.reason:
                    return
            else:
                pattern = Path(item.path).expanduser()
                if not pattern.is_absolute():
                    pattern = Path(item.file).parent / pattern
                if self.boundary and (
                    glob.has_magic(str(pattern.parent))
                    or not pattern.parent.resolve().is_relative_to(self.boundary)
                ):
                    item.reason = "Source outside editor workspace or dynamic directory"
                    return
                if glob.has_magic(str(pattern)):
                    paths = sorted(
                        Path(p) for p in islice(glob.iglob(str(pattern)), 513)
                    )
                else:
                    paths = (
                        [pattern] if pattern.exists() or pattern.is_symlink() else []
                    )
                if self.boundary:
                    parent = pattern.parent.resolve()
                    paths = sorted(
                        set(paths)
                        | {
                            p
                            for p in self.overlays
                            if p.parent == parent and p.match(pattern.name)
                        }
                    )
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
                real = path.resolve()
                if self.boundary and not real.is_relative_to(self.boundary):
                    item.reason = "Source outside editor workspace"
                    continue
                if item.setting == "loadfile":
                    item.reason = "loadfile reference only, chunk was not run"
                    continue
                if item.setting == "source" and path.suffix == ".lua":
                    item.reason = "Mixed configuration languages are unsupported"
                    continue
                if real in self.stack:
                    item.problem = f"Circular include through {path}"
                elif item.setting != "require" or real not in self.required:
                    if item.setting == "require":
                        self.required[real] = str(path)
                    self.visit(path, real)
                else:
                    self.parser.modules[str(path)] = self.parser.modules.get(
                        self.required[real]
                    )
        except (OSError, RuntimeError, UnicodeError) as exc:
            item.problem = f"Cannot read include ({type(exc).__name__})"

    def load(self):
        try:
            self.visit(self.root, self.root.resolve(strict=self.boundary is None))
            return self.cfg
        finally:
            # Both CLI loads and unsaved editor snapshots own their parser.
            self.parser.probe = None
            self.parser.include = None
            self.parser.lua = None

    def visit(self, path: Path, real: Path):
        self.count += 1
        if self.count > 512 or len(self.stack) >= 48:
            raise ValueError("Include count or depth limit exceeded")
        if self.boundary and not real.is_relative_to(self.boundary):
            raise ValueError("File outside editor workspace")
        overlay = self.overlays.get(real)
        if overlay is not None and (len(overlay) > MAX_FILE or b"\0" in overlay):
            raise ValueError("Expected text up to 4 MiB")
        # Editor buffers can be new. Saveable drafts need the on-disk identity.
        data = overlay if self.boundary and overlay is not None else read_config(real)
        identity = (str(real), digest(data))
        if self.cfg.files.setdefault(str(path), identity) != identity:
            raise ValueError(f"Conflict while reading {path}")
        if overlay is not None:
            data = overlay
        self.size += len(data)
        if self.size > 16 * 1024 * 1024:
            raise ValueError("Include size limit exceeded")
        self.cfg.graph.setdefault(str(path), [])
        self.stack.append(real)
        prior = self.parser.chain
        self.parser.chain = (*prior, str(path))
        try:
            if path.suffix == ".lua":
                from .lua import parse_lua

                parse_lua(self.parser, data, str(path))
            else:
                self.parser.parse(data.decode(), str(path))
        finally:
            self.parser.chain = prior
            self.stack.pop()


def load_config(
    path: Path | str,
    root: Path | str | None = None,
    draft: bytes | None = None,
    *,
    overlays=None,
) -> HyprlandConfig:
    path = Path(path).expanduser().absolute()
    target = path.resolve(strict=True)
    overlays = {target: draft} if draft is not None else (overlays or {})
    if root:
        candidates = [Path(root).expanduser().absolute()]
    else:
        filename = "hyprland.lua" if path.suffix == ".lua" else "hyprland.conf"
        candidates = [p / filename for p in path.parents if (p / filename).is_file()][
            :4
        ]
        if path.is_relative_to(config_home()):
            sibling = config_home() / "hypr" / filename
            if sibling.is_file():
                candidates.append(sibling)
        candidates.append(path)
    for candidate in dict.fromkeys(candidates):
        loader = Loader(candidate, overlays)
        try:
            loader.load()
        except (OSError, ValueError, RuntimeError):
            if root or candidate == path:
                raise
            continue
        if any(real == str(target) for real, _ in loader.cfg.files.values()):
            return loader.cfg
    raise ValueError(f"{path} is not reachable from root {root}. Check source paths.")


def snapshot(cfg: HyprlandConfig):
    return (
        cfg.files,
        cfg.graph,
        cfg.probes,
        [(s.file, s.path, s.problem) for s in cfg.sources],
    )
