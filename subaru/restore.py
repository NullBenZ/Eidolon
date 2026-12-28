"""Three-way reversals use fresh literal provenance, never stored offsets."""

from pathlib import Path

from . import checkpoints, storage, visual
from .adapters.hyprland.comparator import review_changes
from .workspace import Workspace


def direct(analysis, key):
    items = [s for s in analysis.cfg.settings if s.setting == key]
    if len(items) != 1:
        raise ValueError("Missing or repeated declaration")
    s = items[0]
    target = analysis.edits.targets.get(s.ordinal, {}).get("value")
    if (
        not target
        or target.indirect
        or s.dependencies
        or s.derived
        or s.scope
        or s.overridden
        or s.unresolved
        or s.problem
        or s.reason
        or len(analysis.edits.affected[analysis.edits.identity(target)]) != 1
    ):
        raise ValueError("Shared or computed source · inspect manually")
    data = analysis.edits.texts[target.file]
    return s, target, data[target.start : target.end]


class Comparison:
    """Only a draft can leave this object. Publication is Workspace.commit."""

    def __init__(self, token, root=None):
        r = self.record = checkpoints.load(token)
        self.material = checkpoints.material(r)
        if root and str(root) != r["root"]:
            raise ValueError("Checkpoint belongs to a different root")
        w = self.work = Workspace(r["root"], r["root"])
        try:
            current = w.base.cfg
            files = checkpoints.graph(current)
            if not self.material.keys() <= w.files.keys() or any(
                name not in files or files[name][0] != real
                for name, (real, _) in r["graph"].items()
            ):
                raise ValueError(
                    "Conflict · dependency removed or symlink target changed"
                )
            if any(path.resolve() != path for path in self.material):
                raise ValueError("Conflict · canonical file changed")
            self.old = w.parse({p: v[0] for p, v in self.material.items()})
            self.applied = w.parse({p: v[1] for p, v in self.material.items()})
            self.manual = r["kind"] == "manual"
            # Loader.files tracks the live disk even when parsing an overlay.
            # Only the actual parsed bytes can prove that a snapshot is complete.
            sources = self.old.cfg
            self.complete = (
                sources.files.keys() == self.applied.cfg.files.keys()
                and {
                    k: [real, storage.digest(sources.source_text[k].encode())]
                    for k, (real, _) in sources.files.items()
                }
                == r["graph"]
                and not self.old.coverage["missing_sources"]
                and not self.applied.coverage["missing_sources"]
            )
            self.choices = {}
            self.blocked = {}
            self.index()
        except BaseException:
            w.temp.cleanup()
            raise

    def index(self):
        before, after, now = self.old, self.applied, self.work.base
        if self.manual:
            return
        for key in sorted(visual.NESTED):
            a, b = before.cfg.effective.get(key), after.cfg.effective.get(key)
            if a == b:
                continue
            try:
                if (
                    before.cfg.graph != after.cfg.graph
                    or after.cfg.graph != now.cfg.graph
                ):
                    raise ValueError("Dependency graph changed")
                original, first, old = direct(before, key)
                applied, second, new = direct(after, key)
                current, target, actual = direct(now, key)
                if not (
                    first.file == second.file == target.file
                    and first.kind == second.kind == target.kind
                    and original.category == applied.category == current.category
                    and Path(now.cfg.files[target.file][0]) in self.material
                ):
                    raise ValueError("Declaration moved or changed type")
                if new != actual or current.effective != b:
                    raise ValueError("Later value differs from the applied value")
                # Copy only the literal after checking the exact syntax on each side.
                if target.replace(now.edits.texts[target.file], a) != old:
                    raise ValueError("Cannot reproduce the original literal")
                self.choices[key] = (target, old)
            except ValueError as exc:
                self.blocked[key] = str(exc)

    def prepare(self, keys=None):
        w = self.work
        w.check(0)
        if checkpoints.material(self.record) != self.material:
            raise ValueError("Historical files changed")
        changes = {}
        if keys is None:
            for path, (old, new) in self.material.items():
                data = w.files[path].original
                if data == old:
                    continue
                if not self.manual and data != new:
                    raise ValueError(
                        "Conflict · later edits would be overwritten. Select settings or inspect the source."
                    )
                changes[path] = old
        else:
            selected = set(keys)
            if not selected or not selected <= self.choices.keys():
                raise ValueError(
                    "Conflict · choose unambiguous unchanged settings only"
                )
            for key in sorted(
                selected, key=lambda k: self.choices[k][0].start, reverse=True
            ):
                target, value = self.choices[key]
                path = Path(w.base.cfg.files[target.file][0])
                data = changes.get(path, w.files[path].original)
                changes[path] = data[: target.start] + value + data[target.end :]
            result = w.parse(changes)
            old_cfg, new_cfg = w.base.cfg, result.cfg
            if old_cfg.graph != new_cfg.graph or len(old_cfg.settings) != len(
                new_cfg.settings
            ):
                raise ValueError("Conflict · source structure changed")
            for a, b in zip(old_cfg.settings, new_cfg.settings):
                if (a.file, a.setting, a.category, a.scope, a.overridden) != (
                    b.file,
                    b.setting,
                    b.category,
                    b.scope,
                    b.overridden,
                ):
                    raise ValueError("Conflict · declaration changed")
                expected = (
                    self.old.cfg.effective[a.setting]
                    if a.setting in selected
                    else a.effective
                )
                if b.effective != expected:
                    raise ValueError("Conflict · another declaration would change")
            if any(
                f.severity == "ERROR"
                for f in review_changes(old_cfg, new_cfg, w.base.raw, result.raw)[1]
            ):
                raise ValueError("Reversal would introduce errors. Inspect manually.")
        if not changes:
            raise ValueError("No changes to restore")
        w.save(changes, 0)
        w.restore_parent = self.record["id"]
        return w
