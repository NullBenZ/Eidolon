"""Orchestrate review. Both manual and proposed edits use the same session."""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from rich.prompt import Confirm, Prompt

from . import ai, storage
from .adapters.hyprland import machine, run_checks
from .adapters.hyprland.comparator import (
    compare_configs,
    introduced,
    safety_changes,
)
from .adapters.hyprland.loader import load_config, snapshot
from .diff import compute_diff
from .proposals import _apply_suggestion_to_content, _filter_suggested_lines, allowed
from .report import render_effect_view, say, show_finding, summary
from .settings import Settings
from .storage import backup_file, get_file_hash

__all__ = [
    "backup_file",
    "get_file_hash",
    "handle_doctor",
    "handle_edit",
    "handle_suggest",
    "handle_undo",
    "resolve_target",
]


def resolve_target(path: Path) -> Path:
    real = path.resolve(strict=True)
    if path.is_symlink() or path.absolute() != real:
        say(f"Symlink target · {real}")
        if not Confirm.ask("Edit the real target?", default=False):
            raise SystemExit(0)
    return real


def editor_command(command=""):
    argv = shlex.split(command or os.getenv("VISUAL") or os.getenv("EDITOR") or "nano")
    if not argv:
        raise ValueError("Specify an editor command")
    return argv


def run_editor(path: Path, command=""):
    result = subprocess.run([*editor_command(command), str(path)], check=False)
    if result.returncode:
        raise ValueError(
            f"Editor exited with status {result.returncode}. Nothing applied."
        )


def _suggest(request, cfg, path, provider):
    if (
        path.suffix.lower() == ".lua"
        or Path(cfg.root).suffix.lower() == ".lua"
        or not any(
            w in request.lower()
            for w in [
                "monitor",
                "resolution",
                "display",
                "screen",
                "scale",
                "refresh",
                "hz",
                "gaps",
                "gap",
                "border",
                "opacity",
                "blur",
                "shadow",
                "rounding",
                "layout",
            ]
        )
    ):
        say(
            "Not supported yet. Suggestions cover Hyprlang monitors and visual settings."
        )
        return
    if not provider.is_configured:
        say("AI unavailable. Configure a provider and model first.")
        return
    context = [
        f"{s.setting} = {s.effective}"
        for s in cfg.settings
        if Path(s.file).resolve() == path and allowed(s.setting, s.effective)
    ]
    reply, err = provider.suggest(request, context[:32])
    if not reply:
        say(f"AI failed · {err}")
        return
    accepted, rejected = _filter_suggested_lines(reply.lines)
    for reason in rejected:
        say(reason, "yellow")
    if not accepted:
        say("No applicable suggestions.")
        return
    say("AI-suggested draft · " + reply.explanation, "magenta")
    return accepted


def _explain(provider, changes, cache):
    items = ai.changes_to_ai_items(changes)
    if not items:
        return
    key = repr(items)
    if key not in cache:
        try:
            cache[key] = provider.explain(items)
        except KeyboardInterrupt:
            cache[key] = None, "Cancelled"
    reply, error = cache[key]
    if not reply:
        say(f"AI explanation unavailable · {error}")
        return
    by_id = {e.id: e for e in reply.effects}
    for c in changes:
        effect = by_id.get(f"{c.category}:{c.item_id}")
        if effect and not ai._is_contradiction(effect.meaning, c.findings):
            c.meaning, c.fix = effect.meaning, effect.fix


def handle_edit(
    target_path: str,
    show_diff=False,
    debug=False,
    no_ai=False,
    *,
    root=None,
    editor="",
    settings=None,
    request=None,
    preview=False,
    wallpaper=None,
):
    link = Path(target_path).expanduser()
    if not link.exists():
        say(f"Error: File {link} does not exist.")
        raise SystemExit(1)
    path = resolve_target(link)
    storage.check_writable(path)
    original = storage.read_config(path)
    old = load_config(link, root)
    if any(
        v != storage.digest(original) for p, v in old.files.values() if p == str(path)
    ):
        raise ValueError("Conflict reading original")
    legacy = settings is None
    settings = settings or Settings()
    content = original.decode()
    editing = request is None
    cache = {}
    if not editing:
        if no_ai:
            say("The suggest command needs AI.")
            return 1
        provider = ai.get_provider(settings.ai) if not legacy else ai.GemmaProvider()
        proposals = _suggest(request, old, path, provider)
        if not proposals:
            return 1
        content = _apply_suggestion_to_content(content, proposals)
    with tempfile.TemporaryDirectory(prefix="eidolon-") as temp:
        draft = Path(temp) / ("draft" + link.suffix)
        draft.write_bytes(content.encode())
        while True:
            if editing:
                run_editor(draft, editor or settings.editor.command)
            editing = True
            if draft.is_symlink():
                raise ValueError("Draft was replaced by a link")
            data = storage.read_config(draft)
            if data == original:
                say("No changes made.")
                return
            if link.resolve() != path or snapshot(
                load_config(link, old.root)
            ) != snapshot(old):
                say("Conflict. The configuration changed during editing.", "red")
                raise SystemExit(1)
            new = load_config(link, old.root, data)
            monitors = machine.monitors()
            if debug:
                say(f"Root {old.root} · {len(monitors or [])} runtime outputs")
            before = run_checks(old, path.parent, monitors)
            findings = run_checks(new, path.parent, monitors)
            changes = compare_configs(old, new, findings)
            fresh = [*introduced(before, findings), *safety_changes(old, new)]
            summary(new, findings, changes, fresh)
            if show_diff or not changes:
                say(compute_diff(original.decode(), data.decode(), str(link), "draft"))
            if not no_ai and settings.ai.enabled and request is None:
                _explain(ai.get_provider(settings.ai), changes, cache)
            render_effect_view(changes)
            for f in fresh:
                if not any(f in c.findings for c in changes):
                    show_finding(f)
            if preview:
                try:
                    from .preview import display

                    display(
                        new,
                        old,
                        Path(temp) / "simulation.png",
                        wallpaper,
                        settings.preview,
                        monitors,
                        overwrite=True,
                    )
                except (
                    OSError,
                    ValueError,
                    ImportError,
                    subprocess.SubprocessError,
                ) as exc:
                    say(f"Preview unavailable · {exc}", "yellow")
            if any(f.severity == "ERROR" for f in fresh):
                say("New errors detected. Applying may break your desktop.", "bold red")
            if sys.stdin.isatty():
                import termios

                try:
                    termios.tcflush(sys.stdin, termios.TCIFLUSH)
                except termios.error:
                    pass
            choice = Prompt.ask(
                "Action", choices=["apply", "a", "discard", "d", "edit again", "e"]
            )
            if choice in {"edit again", "e"}:
                continue
            if choice not in {"apply", "a"}:
                say("Changes discarded.")
                return

            def verify(data=data, new=new):
                if (
                    link.resolve() != path
                    or snapshot(load_config(link, old.root)) != snapshot(old)
                    or snapshot(load_config(link, old.root, data)) != snapshot(new)
                ):
                    raise ValueError(
                        "Conflict. Target or dependencies changed after review."
                    )

            backup = storage.replace(path, data, original, verify)
            say(f"Applied. Backup saved to {backup}", "green")
            return


def handle_suggest(target_path, request, no_ai=False, debug=False, **kwargs):
    return handle_edit(target_path, request=request, no_ai=no_ai, debug=debug, **kwargs)


def handle_undo(target_path):
    try:
        latest = storage.undo(Path(target_path).expanduser())
    except ValueError as exc:
        say(exc, "red")
        raise SystemExit(1) from None
    say(f"Restored from {latest}")


def handle_doctor(test_ai=False, settings=None):
    settings = settings or Settings()
    for cmd in (
        editor_command(settings.editor.command)[0],
        "hyprctl",
        "grim",
        "kitten",
        "xdg-open",
    ):
        say(f"{cmd} · {shutil.which(cmd) or 'unavailable'}")
    version = machine.query("version")
    if isinstance(version, dict):
        say(f"Hyprland {version.get('version', 'unknown')}")
        for name in ("monitors", "binds", "workspaces", "devices", "descriptions"):
            result = machine.query(name)
            say(
                f"{name} · {len(result) if isinstance(result, (list, dict)) else 'unavailable'}"
            )
    else:
        say("Compositor IPC unavailable. Hardware checks limited.")
    say(
        f"AI · {settings.ai.provider} · {'enabled' if settings.ai.enabled else 'disabled'}"
    )
    if test_ai:
        ok, msg = ai.get_provider(settings.ai).test_connection()
        say(msg)
        return int(not ok)
