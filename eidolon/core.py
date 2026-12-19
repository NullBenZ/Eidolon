"""Orchestrate review. Both manual and proposed edits use the same session."""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from rich.prompt import Confirm, Prompt

from . import ai, report, storage
from .adapters.hyprland import machine, run_checks
from .adapters.hyprland.comparator import (
    compare_configs,
    introduced,
    safety_changes,
)
from .adapters.hyprland.loader import load_config, snapshot
from .diff import compute_diff
from .fixes import alternatives
from .proposals import _apply_suggestion_to_content, _filter_suggested_lines, allowed
from .report import compact_path, render_effect_view, say, show_finding, summary, unique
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
        if not Confirm.ask(
            "Edit the real target?", default=False, console=report.console
        ):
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


def ask(*args, **kwargs):
    return Prompt.ask(*args, console=report.console, **kwargs)


def action(actions, resize=None):
    """Uppercase shortcuts are immediate. Lowercase and long forms take Enter."""
    import select
    import termios
    import tty

    say("")
    rows = []
    row = ""
    for k, label in actions.items():
        item = f"[{k.upper()}] {label}"
        if row and len(row) + 3 + len(item) > report.console.width:
            rows.append(row)
            row = ""
        row = (row + "   " + item).strip()
    row = "\n".join([*rows, row])
    say(row, "interactive")
    while True:
        key = ""
        if sys.stdin.isatty() and sys.stdout.isatty():
            fd = sys.stdin.fileno()
            try:
                previous = termios.tcgetattr(fd)
            except termios.error:
                previous = None
        else:
            previous = None
        if previous:
            try:
                tty.setcbreak(fd, termios.TCSANOW)
                size = shutil.get_terminal_size()
                while resize and not select.select([fd], [], [], 0.35)[0]:
                    current = shutil.get_terminal_size()
                    if size != current:
                        size = current
                        resize()
                        say(row, "interactive")
                key = os.read(fd, 1).decode(errors="replace")
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, previous)
            if not key or key == "\x04":
                raise EOFError
            if key.isupper() and key.lower() in actions:
                return key.lower()
            if key in ("\n", "\r"):
                continue
        answer = (
            ask("Action", default="", show_default=False).strip()
            if not key
            else key + input(key if key.isprintable() else "")
        )
        answer = answer.lower().strip()
        for shortcut, label in actions.items():
            if answer in {shortcut, label.lower()}:
                return shortcut
        say("Choose an action above. Enter never applies.", "warning")


def review(
    old,
    new,
    path,
    data,
    original,
    findings,
    fresh,
    monitors,
    options,
    auto,
    wallpaper,
    temp,
    fixes,
):
    from . import viewer
    from .preview import changes, display

    keys, skipped = changes(new, old)
    actions = {
        "e": "Edit again",
        "d": "Discard",
        "a": "Apply",
        "v": "Details",
        "r": "Raw diff",
    }
    if fixes:
        actions = {"f": "Fix", **actions}
    if keys and options.enabled:
        actions = {"p": "Preview", **actions}
    if "refresh rate (static image)" in skipped and not keys:
        say("A still image cannot show a refresh rate change.", "muted")
    view = inline = None

    def preview(open_now):
        nonlocal view, inline
        try:
            if not view:
                output = None
                if not options.keep_images:
                    output = Path(tempfile.mkdtemp(dir=temp)) / "comparison.png"
                view, inline = display(
                    new,
                    old,
                    output,
                    wallpaper,
                    options.model_copy(
                        update={
                            "open_image": False,
                            "display": "text"
                            if options.display == "viewer"
                            else options.display,
                        }
                    ),
                    monitors,
                    filename=compact_path(path),
                    warnings=[f.evidence for f in fresh if f.severity == "ERROR"],
                )
            if open_now or options.open_image or options.display == "viewer":
                viewer.open_viewer(view)
        except (
            OSError,
            ValueError,
            RuntimeError,
            ImportError,
            subprocess.SubprocessError,
            KeyboardInterrupt,
        ) as exc:
            say(f"Preview unavailable · {exc or 'cancelled'}", "warning")

    def resize():
        nonlocal inline
        if not inline or not view:
            return
        viewer.clear(inline)
        prefix = "" if options.keep_images else view.stem + "-"
        inline = viewer.thumbnails(
            view.with_suffix(".png"),
            [view.with_name(prefix + part + ".png") for part in ("before", "after")],
        )

    try:
        if auto and "p" in actions:
            preview(False)
        risky = any(f.severity == "ERROR" and f.label == "VERIFIED" for f in fresh)
        if risky:
            say("New verified errors require a second confirmation.", "warning")
        while True:
            choice = action(actions, resize if inline else None)
            if choice == "p":
                preview(True)
            elif choice == "r":
                say(compute_diff(original.decode(), data.decode(), str(path), "draft"))
            elif choice == "v":
                for f in unique([*fresh, *findings]):
                    show_finding(f)
            elif choice == "f":
                for i, fix in enumerate(fixes, 1):
                    say(f"{i:2}  {fix.label}")
                say("[E] Edit again   [Enter] Cancel", "interactive")
                reply = ask("Fix", default="", show_default=False).strip().lower()
                if reply == "e":
                    return "e", None
                if (
                    reply.isascii()
                    and reply.isdigit()
                    and len(reply) < 7
                    and 1 <= int(reply) <= len(fixes)
                ):
                    return "f", fixes[int(reply) - 1].apply(data)
                if reply:
                    say("No fix selected.", "muted")
            elif choice == "a" and risky:
                if (
                    ask(
                        "Type APPLY to accept the verified errors",
                        default="",
                        show_default=False,
                    )
                    == "APPLY"
                ):
                    return choice, None
            else:
                return choice, None
    finally:
        viewer.clear(inline)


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
    preview=None,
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
            render_effect_view(changes, fresh=fresh, compact=settings.ui.compact)
            if settings.ui.show_existing_issues:
                for f in unique(findings):
                    if f.severity != "INFO" and f not in fresh:
                        show_finding(f)
            options = settings.preview.model_copy()
            if preview is not None:
                options.enabled = preview
            auto = preview is True or (
                preview is None
                and options.auto_preview
                and sys.stdin.isatty()
                and sys.stdout.isatty()
            )
            fixes = alternatives(old, new, path, data, findings, monitors)
            choice, corrected = review(
                old,
                new,
                link,
                data,
                original,
                findings,
                fresh,
                monitors,
                options,
                auto,
                wallpaper,
                temp,
                fixes,
            )
            if choice == "e":
                continue
            if choice == "f":
                if draft.is_symlink() or storage.read_config(draft) != data:
                    raise ValueError("Conflict. Draft changed during review.")
                storage.check_writable(draft)
                draft.write_bytes(corrected)
                editing = False
                continue
            if choice != "a":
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


def handle_doctor(test_ai=False, settings=None, test_preview=False):
    import importlib.util
    import platform

    from . import nested, viewer
    from .adapters.hyprland import parse_config

    settings = settings or Settings()
    say("System", "heading")
    say(
        f"{platform.system()} {platform.release()} · {os.getenv('XDG_SESSION_TYPE', 'session unknown')}"
    )
    version = machine.query("version")
    outputs = machine.monitors()
    say("Hyprland · " + (shutil.which("Hyprland") or "unavailable"))
    say(
        "IPC · "
        + (
            "available · " + str(version.get("version", "unknown"))
            if isinstance(version, dict)
            else "unavailable"
        )
    )
    say(
        "Monitors · "
        + (
            ", ".join(
                m.name
                + " "
                + (m.active_mode.resolution if m.active_mode else "inactive")
                for m in outputs or []
            )
            or "unavailable"
        )
    )
    base = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config") / "hypr"
    for name, fmt in [("hyprland.lua", "Lua"), ("hyprland.conf", "Hyprlang")]:
        if (base / name).is_file():
            say(f"Config candidate · {compact_path(base / name)} ({fmt})")
    say("Editor", "heading")
    editor = editor_command(settings.editor.command)
    say(f"{editor[0]} · " + ("available" if shutil.which(editor[0]) else "unavailable"))
    say("Preview", "heading")
    say(
        "Simulation · "
        + ("Pillow installed" if importlib.util.find_spec("PIL") else "unavailable")
    )
    for cmd in ["grim", "kitten", "xdg-open", "bwrap"]:
        say(f"{cmd} · " + ("installed" if shutil.which(cmd) else "unavailable"))
    say(
        "Kitty graphics · "
        + ("detected, not tested" if viewer.kitty() else "unavailable on this terminal")
    )
    say(
        "Offline viewer · "
        + (
            "available"
            if Path(viewer.__file__).with_name("viewer.html").is_file()
            else "unavailable"
        )
    )
    problem = nested.missing()
    if problem:
        say("Nested unavailable · " + problem, "warning")
    elif test_preview:
        from .preview import display

        try:
            with tempfile.TemporaryDirectory() as temp:
                display(
                    parse_config("monitor=,1280x800,0x0,1"),
                    None,
                    Path(temp) / "probe.png",
                    None,
                    settings.preview.model_copy(
                        update={
                            "backend": "nested",
                            "display": "text",
                            "open_image": False,
                            "wallpaper": "",
                        }
                    ),
                    [],
                )
            say("Nested · successfully tested", "success")
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            problem = str(exc)
            say(problem, "warning")
    else:
        say("Nested · host installed, not tested. Use doctor --preview.")
    say("AI", "heading")
    say(f"{settings.ai.provider} · {'enabled' if settings.ai.enabled else 'disabled'}")
    say("Model · " + (settings.ai.model or "not configured"))
    say(
        "Credentials · "
        + ("configured" if os.getenv(settings.ai.api_key_env) else "not configured")
    )
    if test_ai:
        ok, msg = ai.get_provider(settings.ai).test_connection()
        say(msg)
        return int(not ok)
    return int(test_preview and bool(problem))
