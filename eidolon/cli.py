import argparse
import json
import subprocess
from pathlib import Path

from . import core
from .adapters.hyprland import machine, run_checks
from .adapters.hyprland.comparator import compact
from .adapters.hyprland.loader import load_config
from .report import say, show_finding, summary
from .settings import load_settings


def analyze(args):
    cfg = load_config(args.path, args.root)
    findings = list(compact(run_checks(cfg, Path(cfg.root).parent, machine.monitors())))
    if args.json:
        print(
            json.dumps(
                {
                    "root": cfg.root,
                    "files": list(cfg.files),
                    "includes": cfg.graph,
                    "settings": [s.model_dump() for s in cfg.settings],
                    "findings": [f.model_dump() for f in findings],
                }
            )
        )
    else:
        say(f"Root · {cfg.root}")
        summary(cfg, findings)
        for f in findings:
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


def arguments(argv):
    parser = argparse.ArgumentParser(
        prog="eidolon",
        description="EIDOLON: A Linux config impact analyzer. See the consequences before you commit the change.",
    )
    verbs = parser.add_subparsers(dest="command", required=True)
    for cmd, help_text in {
        "analyze": "Inspect the configuration graph",
        "check": "Show problems only",
        "edit": "Review a temporary draft",
        "suggest": "Request a visual settings proposal",
        "undo": "Restore the last unused backup",
        "doctor": "Inspect dependencies and compositor IPC",
        "preview": "Simulate a desktop locally",
        "screenshot": "Capture the current desktop explicitly with grim",
    }.items():
        p = verbs.add_parser(cmd, help=help_text)
        if cmd == "doctor":
            p.add_argument("--test-ai", action="store_true")
        else:
            p.add_argument("path", metavar="OUTPUT" if cmd == "screenshot" else "PATH")
        if cmd in {"analyze", "check", "edit", "suggest", "preview"}:
            p.add_argument("--root", help="Root config that includes PATH")
        if cmd in {"analyze", "check"}:
            p.add_argument("--json", action="store_true")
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
            p.add_argument("--preview", action="store_true")
            p.add_argument("--ai", action=argparse.BooleanOptionalAction)
        if cmd in {"preview", "suggest", "edit"}:
            p.add_argument("--wallpaper", "--reference", type=Path)
            p.add_argument("--backend", choices=["auto", "simulated", "isolated"])
            p.add_argument("--open", action=argparse.BooleanOptionalAction)
        if cmd == "preview":
            p.add_argument("--before")
            p.add_argument("--output", type=Path)
    return parser.parse_args(argv)


def main(argv=None):
    args = arguments(argv)
    cmd = args.command
    try:
        if cmd in {"check", "analyze"}:
            return analyze(args)
        if cmd == "undo":
            return core.handle_undo(args.path)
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
        if cmd == "doctor":
            return core.handle_doctor(args.test_ai, settings)
        if args.backend:
            settings.preview.backend = args.backend
        if args.open is not None:
            settings.preview.open_image = args.open
        if cmd == "preview":
            from .preview import display

            cfg = load_config(args.path, args.root)
            prior = load_config(args.before) if args.before else None
            display(
                cfg,
                prior,
                args.output,
                args.wallpaper,
                settings.preview,
                machine.monitors(),
            )
            return
        return core.handle_edit(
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
            print(json.dumps({"error": str(exc)}))
        else:
            say(f"Error: {exc}", "red")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
