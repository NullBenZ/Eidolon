"""A private overlay on the original include graph. No compositor access here."""

import os
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from . import fixes, paths, storage, visual
from .adapters.hyprland import schema
from .adapters.hyprland.comparator import review_changes
from .adapters.hyprland.loader import load_config, snapshot
from .adapters.hyprland.values import validate
from .analysis import Analysis, analyze
from .diff import compute_diff


@dataclass
class File:
    link: Path
    real: Path
    draft: Path
    original: bytes
    data: bytes
    inode: list
    revision: int = 0

    def read(self):
        if self.draft.is_symlink() or self.draft.stat().st_nlink != 1:
            raise ValueError(f"Linked draft rejected · {self.draft.name}")
        return storage.read_config(self.draft)

    def diff(self):
        return compute_diff(
            self.original.decode(), self.data.decode(), str(self.link), str(self.draft)
        )


class Workspace:
    def __init__(self, path, root=None):
        self.base = self.analysis = analyze(path, root)
        self.root = Path(self.base.cfg.root)
        self.temp = tempfile.TemporaryDirectory(
            dir=paths.sessions(), prefix="subaru-live-"
        )
        self.folder = Path(self.temp.name)
        self.lock = threading.RLock()
        self.files = {}
        self.revision = 0
        self.history = deque(maxlen=50)
        self.future = []
        self.problem = ""
        self.timings = {}
        self.applied = False
        self.restore_parent = None
        try:
            self.include(self.base.cfg)
        except BaseException:
            self.temp.cleanup()
            raise

    def include(self, cfg):
        # Publish one snapshot so the watcher never iterates a mutating dict.
        files = self.files.copy()
        size = sum(len(f.original) for f in files.values())
        for name, (real, expected) in cfg.files.items():
            real = Path(real)
            if real in files:
                if storage.digest(files[real].original) != expected:
                    raise ValueError(f"External conflict · {name}")
                continue
            if real.is_relative_to(self.folder):
                raise ValueError("A draft cannot include workspace files as sources")
            link = Path(name)
            draft = self.folder / (f"{len(files):03}-" + link.name)
            data = cfg.source_text[name].encode()
            size += len(data)
            if len(files) >= 512 or size > 32 << 20:
                raise ValueError("Live file limit exceeded")
            if storage.digest(data) != expected or storage.read_config(real) != data:
                raise ValueError(f"External conflict · {name}")
            files[real] = File(link, real, draft, data, data, storage.identity(real))

        created = []
        try:
            for path in files.keys() - self.files.keys():
                item = files[path]
                with item.draft.open("xb") as stream:
                    created.append(item.draft)
                    stream.write(item.data)
        except OSError:
            for draft in created:
                draft.unlink(missing_ok=True)
            raise
        self.files = files

    @property
    def modified(self):
        return [f for f in self.files.values() if f.data != f.original]

    def read(self):
        return {p: f.read() for p, f in self.files.items()}

    def verify(self):
        for name, (real, _) in self.base.cfg.files.items():
            if Path(name).resolve() != Path(real):
                raise ValueError(f"External conflict · {name}")
        for p, f in self.files.items():
            if (
                f.link.resolve() != p
                or storage.identity(p) != f.inode
                or storage.read_config(p) != f.original
            ):
                raise ValueError(f"External conflict · {f.link}")

    def parse(self, data):
        start = time.monotonic()
        cfg = load_config(self.root, self.root, overlays=data)
        schema.inherit(cfg, self.base.cfg)
        parsed = time.monotonic()
        result = Analysis(cfg, self.base.monitors)
        checked = time.monotonic()
        result.elapsed = (checked - start) * 1000
        self.timings = {"parse": parsed - start, "validation": checked - parsed}
        return result

    def sync(self, force=False):
        """Read a complete save batch, including inode replacements and new sources."""
        with self.lock:
            if self.applied:
                return
            try:
                data = self.read()
                self.verify()
                if (
                    not force
                    and not self.problem
                    and all(data[p] == f.data for p, f in self.files.items())
                ):
                    return
                result = self.parse(data)
                self.include(result.cfg)
                self.accept(result, data)
            except (OSError, ValueError, RuntimeError) as exc:
                if self.problem != str(exc):
                    self.revision += 1
                self.problem = str(exc)
                raise

    def accept(self, result, data, record=True):
        delta = {
            p: (self.files[p].data, value)
            for p, value in data.items()
            if self.files[p].data != value
        }
        if delta or self.problem or snapshot(result.cfg) != snapshot(self.analysis.cfg):
            self.revision += 1
        for p, (_, value) in delta.items():
            self.files[p].data = value
            self.files[p].revision = self.revision
        if record and delta:
            self.history.append(delta)
            self.future.clear()
            while (
                len(self.history) > 1
                and sum(
                    len(v) for d in self.history for pair in d.values() for v in pair
                )
                > 32 << 20
            ):
                self.history.popleft()
        self.analysis = result
        self.problem = ""

    def check(self, revision):
        if self.applied or revision != self.revision or self.problem:
            raise ValueError(self.problem or "Draft changed · review again")
        self.verify()
        for f in self.files.values():
            if f.read() != f.data:
                raise ValueError("Save in progress · review again")

    def save(self, updates, revision, *, record=True, expected=None):
        with self.lock:
            self.check(revision)
            data = {p: updates.get(p, f.data) for p, f in self.files.items()}
            for value in updates.values():
                if len(value) > storage.MAX_FILE or b"\0" in value:
                    raise ValueError("Invalid draft text")
                value.decode()
            result = self.parse(data)
            if expected:
                key, value = expected
                previous = {s.problem for s in self.analysis.cfg.settings}
                if any(
                    i.problem and i.problem not in previous for i in result.cfg.settings
                ):
                    raise ValueError("Literal replacement introduced a syntax error")
                effective = result.cfg.effective.get(key, "")
                if visual.literal(key, effective) != visual.literal(key, value):
                    raise ValueError("Requested value did not become effective")
                for k, v in self.analysis.cfg.effective.items():
                    if k != key and result.cfg.effective.get(k) != v:
                        raise ValueError(
                            f"Shared declaration also changes {k} · edit manually"
                        )
            self.include(result.cfg)
            self.check(revision)
            for p, value in updates.items():
                target = self.files[p].draft
                with tempfile.NamedTemporaryFile(dir=self.folder, delete=False) as tmp:
                    try:
                        tmp.write(value)
                        tmp.flush()
                        os.replace(tmp.name, target)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
            self.accept(result, data, record)

    def undo(self, redo=False):
        with self.lock:
            source, dest = (
                (self.future, self.history) if redo else (self.history, self.future)
            )
            if not source:
                raise ValueError("No more draft revisions")
            delta = source[-1]
            self.save(
                {p: pair[int(redo)] for p, pair in delta.items()},
                self.revision,
                record=False,
            )
            dest.append(source.pop())

    def adjust(self, key, value, revision, insert=False):
        with self.lock:
            cfg = self.analysis.cfg
            issue = validate(key, value, cfg.options)
            if key not in cfg.options or issue or not value.isprintable():
                raise ValueError(issue or "Setting absent from schema")
            visual.literal(key, value)
            if insert:
                if key in cfg.effective or any(
                    s.problem
                    or s.setting == key
                    or (s.reason and (key in s.reason or "hl.config" in s.raw_line))
                    for s in cfg.settings
                ):
                    raise ValueError(
                        "Cannot prove this setting is absent · edit manually"
                    )
                f = self.files[self.root.resolve()]
                if self.root.suffix == ".lua":
                    line = visual.assignment(key, value)
                else:
                    name = key.replace(".", ":").replace(":col:", ":col.")
                    line = f"{name} = {value}"
                eol = b"\r\n" if b"\r\n" in f.data else b"\n"
                prefix = b"" if f.data.endswith(b"\n") or not f.data else eol
                data = f.data + prefix + line.encode() + eol
                return self.save({f.real: data}, revision, expected=(key, value))
            item = declaration(cfg, key)
            f = self.files[Path(cfg.files[item.file][0])]
            edit = fixes.literal_change(item, f.data, value, cfg.options)
            self.save({f.real: edit.apply(f.data)}, revision, expected=(key, value))

    def edit_literal(self, ordinal, field, value, revision, *, affected=()):
        """Apply a reviewed source token only to a draft and re-evaluate its consumers."""
        with self.lock:
            self.check(revision)
            current = self.analysis
            name, fix = current.edits.change(ordinal, field, value, affected=affected)
            path = Path(current.cfg.files[name][0])
            data = fix.apply(self.files[path].data)
            if data == self.files[path].data:
                return
            proposed = self.parse({**self.read(), path: data})
            if any(
                f.severity == "ERROR"
                for f in review_changes(
                    current.cfg, proposed.cfg, current.raw, proposed.raw
                )[1]
            ):
                raise ValueError("Literal edit introduced an error")
            if current.cfg.settings[ordinal].category != "Source":
                if current.cfg.graph != proposed.cfg.graph or len(
                    current.cfg.settings
                ) != len(proposed.cfg.settings):
                    raise ValueError("Edit changes the configuration graph")
                changed = [
                    b.ordinal
                    for a, b in zip(current.cfg.settings, proposed.cfg.settings)
                    if (a.setting, a.effective, a.reason, a.overridden)
                    != (b.setting, b.effective, b.reason, b.overridden)
                ]
                if set(changed) - {ordinal, *affected}:
                    raise ValueError(f"Review affected declarations {changed}")
            self.save({path: data}, revision)

    def review(self):
        with self.lock:
            # Review still works after an original changes. Commit rechecks
            # both graphs and will refuse the conflicting write.
            if any(f.read() != f.data for f in self.files.values()):
                raise ValueError("New save pending · repeat /review")
            old, new = self.base.cfg, self.analysis.cfg
            changes, fresh = review_changes(old, new, self.base.raw, self.analysis.raw)
            return (
                self.revision,
                changes,
                fresh,
                {f.link: f.diff() for f in self.modified},
            )

    def commit(self, revision):
        with self.lock:

            def verify():
                self.check(revision)
                data = {p: f.data for p, f in self.files.items()}
                for previous, overlay in [
                    (self.base.cfg, {}),
                    (self.analysis.cfg, data),
                ]:
                    current = load_config(self.root, self.root, overlays=overlay)
                    if snapshot(current) != snapshot(previous):
                        raise ValueError(
                            "External conflict · configuration dependencies changed"
                        )

            self.check(revision)
            modified = self.modified
            reachable = {Path(p) for p, _ in self.analysis.cfg.files.values()}
            if any(f.real not in reachable for f in modified):
                raise ValueError("Reset edits to detached files before applying")
            if not modified:
                raise ValueError("No draft changes")
            backups = storage.replace_many(
                {f.real: (f.original, f.data) for f in modified},
                verify,
                context=(self.base.cfg, self.analysis.cfg, self.restore_parent),
            )
            self.applied = True
            return backups


def declaration(cfg, key):
    items = [s for s in cfg.settings if s.setting == key and not s.overridden]
    if len(items) != 1 or key not in cfg.effective:
        raise ValueError("Missing, dynamic or ambiguous source · edit manually")
    item = items[0]
    if item.dependencies or item.unresolved or item.reason:
        related = [
            s.setting
            for s in cfg.settings
            if set(s.dependencies) & set(item.dependencies)
        ]
        raise ValueError(
            "Indirect value · also inspect " + ", ".join(dict.fromkeys(related))
        )
    return item
