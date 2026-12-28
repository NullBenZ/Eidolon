import functools
import os
import signal
import sys
import threading


def analyze(args):
    from .analysis import analyze as analyze_file

    analysis = analyze_file(args.path, args.root)
    cfg, findings = analysis.cfg, analysis.findings
    if args.json:
        import json
        from dataclasses import fields

        @functools.cache
        def names(cls):
            return tuple(f.name for f in fields(cls))

        def record(item):
            return {name: getattr(item, name) for name in names(type(item))}

        from .analysis import describe

        print(
            json.dumps(
                {
                    **(describe(analysis) if args.command == "analyze" else {}),
                    "root": cfg.root,
                    "files": list(cfg.files),
                    "includes": cfg.graph,
                    "effective": cfg.effective,
                    "locations": cfg.locations,
                    "hyprland_version": cfg.schema_version or None,
                    "schema_reference": cfg.schema_reference,
                    "options": {
                        k: cfg.options[k] for k in cfg.effective if k in cfg.options
                    },
                    "settings": cfg.settings,
                    "findings": findings,
                },
                default=record,
            )
        )
    else:
        from .report import compact_path, say, show_finding, summary, unique

        say(f"Root · {compact_path(cfg.root)}")
        summary(cfg, findings)
        grouped = {}
        if not args.verbose:
            for title, members in analysis.index.groups(findings):
                if len(members) > 1 and members[0].rule_id in {"HYP-001", "HYP-005"}:
                    for member in members:
                        grouped[id(member)] = (title, members)
        for f in unique(findings):
            if id(f) in grouped:
                title, members = grouped[id(f)]
                if f is members[0]:
                    say(
                        f"{f.severity.value} · {title} × {len(members)} · {compact_path(f.source)}:{f.line_number}",
                        f.severity.value.lower(),
                    )
                    say(f.recommendation)
                continue
            if (
                args.verbose
                or f.severity != "INFO"
                or (args.command == "analyze" and f.label == "UNKNOWN")
            ):
                show_finding(f)
        if not args.verbose:
            say(
                "Use --verbose for individual checks. Unchecked settings remain UNKNOWN.",
                "dim",
            )
    return int(any(f.severity == "ERROR" for f in findings))


def preview_command(args, options):
    import tempfile
    from contextlib import ExitStack
    from pathlib import Path

    from .adapters.hyprland import machine, run_checks
    from .adapters.hyprland.loader import load_config
    from .preview import display
    from .report import compact_path, say

    cfg = load_config(args.path, args.root)
    prior = load_config(args.before) if args.before else None
    if args.compare and not prior:
        from .adapters.hyprland import parse_config

        prior = parse_config("")
    outputs = machine.monitors() if os.getenv("HYPRLAND_INSTANCE_SIGNATURE") else None
    if args.frames:
        if args.monitor or args.output:
            raise ValueError(
                "--frames needs its own directory without --monitor or --output"
            )
        from .preview import record_frames

        record_frames(cfg, prior, args.frames, options, outputs, args.wallpaper)
        return 0
    with ExitStack() as stack:
        output = args.output
        if not (
            output
            or options.keep_images
            or options.open_image
            or options.display == "viewer"
        ):
            from .paths import sessions

            temp = stack.enter_context(tempfile.TemporaryDirectory(dir=sessions()))
            output = Path(temp) / "preview.png"
        display(
            cfg,
            prior,
            output,
            args.wallpaper,
            options,
            outputs,
            filename=compact_path(args.path),
            monitor=args.monitor,
            warnings=[
                f.evidence
                for f in run_checks(cfg, Path(cfg.root).parent, outputs)
                if f.severity == "ERROR" and f.title == "monitor"
            ],
        )
    if output and not args.output:
        say("Temporary images removed · use --output PATH.png to save", "dim")
    return 0


def arguments(argv):
    if (not argv or argv == ["--no-color"]) and compatible():
        argv = ["tui", *argv]
    commands = {
        "lsp": "Serve editor requests over stdio",
        "try": "Edit and temporarily apply literal appearance settings",
        "status": "Inspect pending recovery",
        "history": "Show recent temporary transactions",
        "rollback": "Restore the pending trial",
        "recover": "Recover interrupted writes",
        "watch": "Open a live draft workspace",
        "tui": "Start an interactive configuration session",
        "analyze": "Inspect the configuration graph",
        "check": "Show problems only",
        "edit": "Review a temporary draft",
        "suggest": "Request a visual settings proposal",
        "undo": "Restore the last unused backup",
        "setup": "Check dependencies or build the isolated host",
        "coverage": "Measure parsing and validation by category",
        "doctor": "Inspect dependencies and compositor IPC",
        "preview": "Render an isolated desktop or a labeled simulation",
        "screenshot": "Capture the current desktop explicitly with grim",
    }
    if not argv or argv in (["--no-color"], ["--help"], ["-h"]):
        print("usage: eidolon [-h] COMMAND ...\n")
        print("EIDOLON: A Linux config impact analyzer.\n")
        for name, description in commands.items():
            print(f"  {name:<12} {description}")
        print("\nRun eidolon COMMAND --help for options.")
        return None

    import argparse

    parser = argparse.ArgumentParser(prog="eidolon")
    verbs = parser.add_subparsers(dest="command")
    selected = argv[0]
    # Full command inventory for help and errors. Build just one parser otherwise.
    for cmd in [selected] if selected in commands else commands:
        help_text = commands[cmd]
        p = verbs.add_parser(cmd, help=help_text, description=help_text)
        if selected == cmd:
            command_options(p, cmd)
    return parser.parse_args(argv)


def command_options(p, cmd):
    import argparse

    p.add_argument("--no-color", action="store_true", help="Disable terminal colors")
    if cmd in {"status", "history", "rollback", "recover"}:
        return
    if cmd == "lsp":
        p.add_argument("--stdio", action="store_true")
        return
    if cmd == "try":
        p.add_argument("path")
        p.add_argument("--root")
        p.add_argument("--timeout", type=int, default=15)
        p.add_argument("--editor")
        return
    if cmd in {"tui", "watch"}:
        p.add_argument("path", nargs="?")
        p.add_argument("--root")
        p.add_argument("--editor")
        if cmd == "watch":
            p.add_argument("--backend", choices=["auto", "nested", "simulated"])
    elif cmd == "setup":
        p.add_argument("component", nargs="?", choices=["native"])
        group = p.add_mutually_exclusive_group()
        for option in ("check", "rebuild", "clean"):
            group.add_argument("--" + option, action="store_true")
        p.add_argument(
            "--arch-bundle",
            action="store_true",
            help="Download pinned signed Arch x86_64 packages for a private build",
        )
    elif cmd == "doctor":
        p.add_argument("--json", action="store_true")
        p.add_argument(
            "--gpu",
            action="store_true",
            help="Test up to eight render nodes with real isolated captures",
        )
        p.add_argument(
            "--test-ai",
            action="store_true",
            help="Explicitly test the configured AI connection",
        )
        p.add_argument(
            "--preview",
            action="store_true",
            help="Test rendering in a private compositor",
        )
    elif cmd in {"check", "coverage", "analyze", "preview", "edit"}:
        p.add_argument(
            "path",
            nargs="?",
            metavar="PATH",
            help="Uses a single unambiguous XDG root if omitted",
        )
    else:
        p.add_argument("path", metavar="OUTPUT" if cmd == "screenshot" else "PATH")
    if cmd in {"coverage", "analyze", "check", "edit", "suggest", "preview"}:
        p.add_argument("--root", help="Root config that includes PATH")
    if cmd == "coverage":
        p.add_argument("--details", action="store_true")
        p.add_argument(
            "--live",
            action="store_true",
            help="Compare read-only IPC keys and option values",
        )
    if cmd in {"coverage", "analyze", "check"}:
        p.add_argument(
            "--json", action="store_true", help="Write machine-readable analysis"
        )
        p.add_argument("-v", "--verbose", action="store_true")
    if cmd == "suggest":
        p.add_argument("request")
    if cmd in {"edit", "suggest", "doctor"}:
        p.add_argument("--provider")
        p.add_argument("--model")
        p.add_argument("--base-url")
        p.add_argument("--api-key-env")
        p.add_argument("--timeout", type=float)
    if cmd in {"edit", "suggest"}:
        p.add_argument("--editor", help="Editor command, e.g. 'code --wait'")
        p.add_argument("--show-diff", action="store_true")
        p.add_argument("--debug", action="store_true")
        p.add_argument(
            "--preview",
            action=argparse.BooleanOptionalAction,
            help="Automatically compare visual draft changes",
        )
        p.add_argument("--ai", action=argparse.BooleanOptionalAction)
    if cmd in {"preview", "suggest", "edit"}:
        from pathlib import Path

        p.add_argument(
            "--gpu",
            metavar="RENDER_NODE",
            help="Require this DRM render node for nested previews",
        )
        p.add_argument(
            "--wallpaper",
            "--reference",
            type=Path,
            help="Use a local PNG, JPEG or WebP background",
        )
        p.add_argument(
            "--backend",
            "--preview-backend",
            choices=["auto", "nested", "simulated", "isolated"],
            help="Require Hyprland with nested, allow fallback with auto",
        )
        p.add_argument(
            "--open",
            action=argparse.BooleanOptionalAction,
            help="Open the local PNG or HTML comparison with xdg-open",
        )
    if cmd == "preview":
        p.add_argument("--monitor", help="Crop the layout to this enabled output")
        p.add_argument(
            "--frames",
            type=Path,
            help="Record private window opening frames to a new directory",
        )
        p.add_argument("--before", help="Compare against another configuration")
        p.add_argument(
            "--compare",
            action="store_true",
            help="Compare to --before or a neutral sample desktop",
        )
        p.add_argument(
            "--output",
            type=Path,
            help="New PNG path, also saves individual images and HTML for comparisons",
        )


def compatible():
    return (
        sys.stdin.isatty()
        and sys.stdout.isatty()
        and os.getenv("TERM", "") not in {"", "dumb", "unknown"}
    )


def main(argv=None):
    def cancel(*_):
        raise SystemExit(143)

    if threading.current_thread() is not threading.main_thread():
        return run(argv)
    previous = signal.signal(signal.SIGTERM, cancel)
    try:
        return run(argv)
    finally:
        signal.signal(signal.SIGTERM, previous)


def run(argv):
    args = arguments(sys.argv[1:] if argv is None else argv)
    if args is None:
        return 0
    import subprocess
    from pathlib import Path

    cmd = args.command
    if cmd == "lsp":
        try:
            from .lsp import serve
        except ImportError:
            print("Install eidolon[lsp] to run the language server", file=sys.stderr)
            return 1
        serve()
        return 0
    try:
        from . import storage

        if cmd in {"status", "history", "rollback", "recover"}:
            from .report import configure, say
            from .trial import recover

            configure(no_color=args.no_color)
            lines = recover(cmd)
            for line in lines:
                say(line)
            return int(any(line.startswith("Unresolved") for line in lines))
        if storage.journal().exists():
            from .trial import recover

            try:
                for line in recover("startup"):
                    print(line, file=sys.stderr)
            except (OSError, ValueError, RuntimeError):
                print(
                    "Recovery pending. Inspect eidolon status before saving.",
                    file=sys.stderr,
                )
        if hasattr(args, "path") and not args.path and cmd not in {"watch", "tui"}:
            from .capabilities import root

            args.path = args.root or str(root())
        if cmd in {"check", "analyze"}:
            if args.json:
                return analyze(args)
            from .paths import settings_path
            from .report import configure

            if settings_path().is_file():
                from .settings import load_settings

                configure(load_settings().ui.theme, args.no_color)
            else:
                configure(no_color=args.no_color)
            return analyze(args)

        from .report import configure, say
        from .settings import load_settings

        configure(no_color=args.no_color)
        if cmd == "try":
            from .trial import interactive

            return interactive(args)
        if cmd in {"tui", "watch"}:
            if not compatible():
                say("Interactive mode needs a terminal. Try eidolon --help.")
                return 2
            try:
                from .tui.app import Eidolon
            except ImportError:
                say(
                    "Interactive mode needs eidolon[tui]. Try ./install.sh standard or eidolon --help."
                )
                return 1
            app = Eidolon(
                load_settings(), args.path or args.root, args.editor, args.no_color
            )
            if cmd == "watch":
                app.launch_watch = True
                app.watch_root = args.root
                app.watch_backend = args.backend
            app.run()
            return 0
        if cmd == "setup":
            from . import native
            from .core import handle_doctor

            if not args.component:
                if args.rebuild or args.clean or args.arch_bundle:
                    raise ValueError("Specify setup native for build options")
                return handle_doctor(settings=load_settings())
            say(
                native.clean()
                if args.clean
                else native.build(args.arch_bundle, args.rebuild, args.check)
            )
            return 0
        if cmd == "coverage":
            from .coverage import report

            return report(args)
        if cmd == "undo":
            from .core import handle_undo

            return handle_undo(args.path)
        if cmd == "screenshot":
            from .preview import screenshot

            return screenshot(Path(args.path))
        settings = load_settings(
            enabled=getattr(args, "ai", None),
            **{
                k: getattr(args, k, None)
                for k in ("provider", "model", "base_url", "api_key_env", "timeout")
            },
        )
        configure(settings.ui.theme, args.no_color)
        if cmd == "doctor":
            from .core import handle_doctor

            return handle_doctor(
                args.test_ai, settings, args.preview, args.gpu, args.json
            )

        from . import gpu

        if args.gpu is not None:
            settings.preview.gpu = str(gpu.validate(args.gpu))
        elif settings.preview.gpu:
            gpu.validate(settings.preview.gpu)
        if args.backend:
            settings.preview.backend = args.backend
        if args.open is not None:
            settings.preview.open_image = args.open
        if cmd == "preview":
            return preview_command(args, settings.preview)
        from .core import handle_edit

        return handle_edit(
            args.path,
            root=args.root,
            settings=settings,
            editor=args.editor,
            no_ai=args.ai is False,
            preview=args.preview,
            wallpaper=args.wallpaper,
            show_diff=args.show_diff,
            debug=args.debug,
            request=getattr(args, "request", None),
        )
    except (KeyboardInterrupt, EOFError):
        from .report import say

        say("Cancelled.")
        return 130
    except (
        OSError,
        ValueError,
        RuntimeError,
        ImportError,
        subprocess.SubprocessError,
    ) as exc:
        if getattr(args, "json", False):
            import json

            print(json.dumps({"error": str(exc)}))
        else:
            from .report import say

            say(f"Error: {exc}", "red")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
