"""Snapshots used by the interactive UI. Only Draft.commit can write a target."""

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from .. import ai, capabilities, core, coverage, fixes, nested, preview, storage
from ..adapters.hyprland import machine, run_checks, schema
from ..adapters.hyprland.comparator import (
    compact,
    compare_configs,
    introduced,
    safety_changes,
)
from ..adapters.hyprland.loader import load_config, snapshot
from ..adapters.hyprland.models import HyprlandConfig
from ..diagnostics import Diagnostics, safe_text
from ..diff import compute_diff
from ..paths import cache, sessions
from ..proposals import _apply_suggestion_to_content, _filter_suggested_lines, allowed


def clean(value, key_env="EIDOLON_API_KEY"):
    text = safe_text(value)
    key = os.getenv(key_env)
    if key:
        text = text.replace(key, "[redacted]")
    text = re.sub(
        r'(?im)^([^\n]*(?:token|password|secret|api[_-]?key)\w*["\x27]?\s*[,=:]).*',
        r"\1 [redacted]",
        text,
    )
    return ai.redact(text)


def discover(root, editor):
    try:
        path = Path(root).expanduser().absolute() if root else capabilities.root()
    except ValueError:
        path = None
    info = machine.query("version") if shutil.which("hyprctl") else None
    version = info.get("version") if isinstance(info, dict) else None
    state = version or ("installed" if shutil.which("Hyprland") else "missing")
    backend = "simulation" if nested.missing() else "native host · untested"
    return path, state, backend, Path(core.editor_command(editor)[0]).name


@dataclass
class Analysis:
    cfg: HyprlandConfig
    monitors: list | None
    elapsed: float = 0

    def __post_init__(self):
        self.raw = run_checks(self.cfg, Path(self.cfg.root).parent, self.monitors)
        self.findings = list(compact(self.raw))
        self.index = Diagnostics(self.cfg)
        self.coverage = coverage.measure(self.cfg, self.raw)

    def subset(self, kind):
        return [
            f
            for f in self.findings
            if kind == "all"
            or (
                f.label == "UNKNOWN"
                if kind == "unknown"
                else f.severity == kind.upper().rstrip("S")
            )
        ]

    def choices(self, original, only=None, link=None):
        result = []
        for file, (real, _) in self.cfg.files.items():
            if (only and only.source != file) or (link and str(link) != file):
                continue
            data = self.cfg.source_text[file].encode()
            for fix in fixes.alternatives(
                original, self.cfg, Path(real), data, self.raw, self.monitors
            ):
                line = data.count(b"\n", 0, fix.start) + 1
                if not only or only.line_number == line:
                    result.append((Path(file), fix))
        return result


def analyze(path, root=None):
    start = time.perf_counter()
    cfg = load_config(path, root)
    schema.attach(cfg, *schema.current())
    result = Analysis(cfg, machine.monitors())
    result.elapsed = (time.perf_counter() - start) * 1000
    return result


@dataclass
class Draft:
    base: Analysis
    link: Path
    data: bytes
    restore: Path | None = None

    def __post_init__(self):
        old = self.base.cfg
        real, expected = old.files[str(self.link)]
        self.path = Path(real)
        self.original = old.source_text[str(self.link)].encode()
        if (
            storage.digest(self.original) != expected
            or self.link.resolve() != self.path
            or snapshot(load_config(self.link, old.root)) != snapshot(old)
        ):
            raise ValueError("Conflict. Files changed since analysis. Run /check.")
        if self.data == self.original:
            raise ValueError("No changes to review.")
        if len(self.data) > storage.MAX_FILE or b"\0" in self.data:
            raise ValueError("Expected UTF-8 text up to 4 MiB.")
        new = load_config(self.link, old.root, self.data)
        new.options = old.options
        new.schema_version = old.schema_version
        new.schema_reference = old.schema_reference
        if any(
            new.files[p] != old.files[p] for p in old.files.keys() & new.files.keys()
        ):
            raise ValueError("Conflict reading draft dependencies.")
        self.analysis = Analysis(new, self.base.monitors)
        self.changes = compare_configs(old, new, self.analysis.raw)
        self.fresh = [
            *introduced(self.base.raw, self.analysis.raw),
            *safety_changes(old, new),
        ]
        self.diff = compute_diff(
            self.original.decode(),
            self.data.decode(),
            str(self.link),
            str(self.restore or "draft"),
        )

    def commit(self):
        return core.commit(
            self.link,
            self.path,
            self.original,
            self.data,
            self.base.cfg,
            self.analysis.cfg,
            self.restore,
        )


def editor_bytes(command, link, line, data):
    argv = core.editor_command(command)
    name = Path(argv[0]).name
    with tempfile.TemporaryDirectory(dir=sessions(), prefix="eidolon-edit-") as folder:
        draft = Path(folder) / ("draft" + link.suffix)
        draft.write_bytes(data)
        if name in {"code", "code-oss", "codium", "subl"}:
            if "--wait" not in argv:
                argv.append("--wait")
            if line and name != "subl":
                argv.extend(["--goto", f"{draft}:{line}"])
            else:
                argv.append(str(draft))
        else:
            if line and name in {"nano", "vi", "vim", "nvim", "emacs", "hx"}:
                argv.append(f"+{line}")
            argv.append(str(draft))
        if subprocess.run(argv, check=False).returncode:
            raise ValueError("Editor cancelled or failed. Nothing applied.")
        if draft.is_symlink():
            raise ValueError("Draft was replaced by a link.")
        return storage.read_config(draft)


def history(files, records=False):
    rows = []
    for file, (real, _) in files.items():
        for suffix in ("bak", "restored", "pre-undo") if records else ("bak",):
            for backup in storage.backups(Path(real), suffix):
                stamp = backup.stem[len(Path(real).name) + 1 :]
                rows.append((tuple(map(int, stamp.split("_"))), Path(file), backup))
    return sorted(rows, reverse=True)


def inspect_backup(base, link, path):
    if path.is_symlink():
        raise ValueError("Backup became a link.")
    data = storage.read_config(path)
    live = base.cfg.source_text[str(link)]
    if path.suffix == ".bak" and live.encode() != data:
        return Draft(base, link, data, path)
    diff = compute_diff(live, data.decode(), str(link), str(path))
    return [
        str(path),
        f"{len(data)} bytes",
        *(diff.splitlines() or ["Identical to current file."]),
    ]


def render(analysis, draft, options, folder, cancel, progress):
    notes = []

    def notice(message, style=None):
        notes.append(str(message))
        progress(str(message))

    parent = cache("previews") if options.keep_images else folder
    output = Path(tempfile.mkdtemp(dir=parent)) / "preview.png"
    view, _ = preview.display(
        analysis.cfg,
        draft.base.cfg if draft else None,
        output,
        None,
        options.model_copy(update={"display": "text", "open_image": False}),
        analysis.monitors,
        warnings=[
            f.evidence for f in analysis.subset("errors") if f.title == "monitor"
        ],
        notify=notice,
        cancel=cancel,
    )
    return view, notes


def export(path, data):
    with preview.exclusive(Path(path).expanduser()) as stream:
        stream.write(data)


def local_request(text, base):
    match = re.fullmatch(
        r"(?:please )?(?:show me what happens if i |preview )?(?:set|change|make) (?:my )?(inner gaps|outer gaps|gaps|rounding|border size|active opacity|inactive opacity) (?:to )?(\d+(?:\.\d+)?)\.?\s*",
        text.lower(),
    )
    if not match:
        return
    key = {
        "inner gaps": "general.gaps_in",
        "outer gaps": "general.gaps_out",
        "gaps": "general.gaps_out",
        "rounding": "decoration.rounding",
        "border size": "general.border_size",
        "active opacity": "decoration.active_opacity",
        "inactive opacity": "decoration.inactive_opacity",
    }[match[1]]
    cfg = base.cfg
    item = next(
        (s for s in reversed(cfg.settings) if s.setting == key and not s.overridden),
        None,
    )
    if not item:
        if cfg.root.endswith(".lua"):
            raise ValueError("No existing literal for " + key + ". Use /edit.")
        lines, _ = _filter_suggested_lines([key + " = " + match[2]])
        if not lines:
            raise ValueError("Value outside supported range.")
        return proposed(base, lines)
    link = Path(item.file)
    data = cfg.source_text[item.file].encode()
    return Draft(base, link, fixes.literal_change(item, data, match[2]).apply(data))


def proposed(base, lines):
    root = base.cfg.root
    content = base.cfg.source_text[root]
    return Draft(
        base, Path(root), _apply_suggestion_to_content(content, lines).encode()
    )


def suggest(base, settings, text):
    provider = ai.get_provider(settings)
    if not settings.enabled or not provider.is_configured:
        raise ValueError("AI unavailable. Try /model, /fix or /edit.")
    if base.cfg.root.endswith(".lua"):
        raise ValueError(
            "AI proposals support Hyprlang only. Use /edit or set a literal locally."
        )
    context = [
        f"{s.setting} = {s.effective}"
        for s in base.cfg.settings
        if s.file == base.cfg.root and allowed(s.setting, s.effective)
    ]
    reply, error = provider.suggest(text, context[:32])
    if not reply:
        raise ValueError(error)
    lines, rejected = _filter_suggested_lines(reply.lines)
    if not lines or rejected:
        raise ValueError("Unsupported proposal rejected. Nothing changed.")
    return proposed(base, lines), reply.explanation


def explain(settings, f):
    if not settings.enabled:
        raise ValueError("AI disabled.")
    # Share rule metadata, never commands, values, locations or source.
    reply, error = ai.get_provider(settings).explain(
        [
            {
                "id": f.rule_id,
                "kind": f.rule_id,
                "status": f.label.value + " " + f.severity.value,
                "recommendation": ai.redact(f.recommendation),
            }
        ]
    )
    if not reply:
        raise ValueError(error)
    for effect in reply.effects:
        if effect.id == f.rule_id and not ai._is_contradiction(effect.meaning, [f]):
            return effect.meaning + " " + effect.fix
    raise ValueError("No applicable explanation.")
