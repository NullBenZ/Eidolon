"""Human and machine presentation of saved changes and trial events."""

import json
import sys
from datetime import datetime
from pathlib import Path

from . import checkpoints, trial
from .report import compact_path, configure, say


def title(r):
    if not r["number"]:
        return r["summary"]
    when = datetime.fromtimestamp(r["time"] / 1e9).strftime("%Y-%m-%d %H:%M")
    count = len(r["files"])
    return f"#{r['number']:03}  {r['summary']}   {when}   {r['kind']} · {count} file{'s' if count != 1 else ''}"


def describe(record):
    yield title(record)
    yield f"ID   {record['id']}"
    yield f"Root   {compact_path(record['root'])}"
    if record.get("parent"):
        yield "Reverses   " + record["parent"]
    for row in record["files"]:
        yield compact_path(row["target"])


def command(args):
    from .capabilities import root
    from .settings import load_settings

    configure(no_color=args.no_color)
    if args.command == "history":
        records = checkpoints.history(
            args.search, Path(args.root).expanduser().absolute() if args.root else None
        )
        events = trial.history()
        if args.json:
            print(
                json.dumps(
                    {"version": 1, "checkpoints": records, "transactions": events}
                )
            )
            return 0
        say("Checkpoints · inspect an ID to verify its recovery data", "heading")
        for r in records:
            say(title(r))
            say(f"  {r['id']}   {compact_path(r['root'])}", "secondary")
        if not records:
            say(
                "No matching checkpoints. Use subaru checkpoint create or /undo for older backups."
            )
        if events:
            say("Trial events", "heading")
            for e in events:
                say(
                    f"{datetime.fromtimestamp(e['time']):%Y-%m-%d %H:%M}   {e['state']}   {e['id']}"
                )
        return 0
    if args.action == "prune":
        if args.value or args.select:
            raise ValueError(
                "Prune uses the recovery settings. Omit paths and selections."
            )
        result = checkpoints.prune(load_settings().recovery, args.apply)
        if args.json:
            print(json.dumps(result))
        else:
            say(f"Indexed data before cleanup   {result['private_bytes_before']} bytes")
            for token in result["eligible"]:
                say(("Removed   " if args.apply else "Eligible   ") + token)
            if not args.apply:
                say(
                    "Preview only · use --apply to remove eligible private records. Adjacent backups stay in place."
                )
        return 0
    if args.apply and args.action != "restore":
        raise ValueError("--apply is for restore or prune")
    if args.action == "create":
        path = Path(args.value).expanduser().absolute() if args.value else root()
        record = checkpoints.manual(path, args.description, not args.unpinned)
    elif args.action == "show":
        record = checkpoints.load(args.value or "")
        checkpoints.material(record)
    else:
        from .restore import Comparison

        comparison = Comparison(args.value or "")
        w = comparison.work
        with w.temp:
            if args.json and args.apply:
                raise ValueError("Restore requires an interactive confirmation")
            comparison.prepare(args.select)
            revision, _, fresh, diffs = w.review()
            if args.json:
                print(
                    json.dumps(
                        {
                            "draft": {str(k): v for k, v in diffs.items()},
                            "new_errors": sum(f.severity == "ERROR" for f in fresh),
                        }
                    )
                )
                return 0
            target = "saved files at" if comparison.manual else "files before"
            if args.select:
                target = "selected settings before"
            say(
                f"Review restoration of {target} " + title(comparison.record), "heading"
            )
            if comparison.manual:
                say("Later changes to the listed files will be replaced.", "warning")
            for diff in diffs.values():
                say(diff)
            for f in fresh:
                say(f"{f.severity.value} · {f.evidence}", "warning")
            if args.apply:
                verb = (
                    "RESTORE WITH ERRORS"
                    if any(f.severity == "ERROR" for f in fresh)
                    else "RESTORE"
                )
                if (
                    not sys.stdin.isatty()
                    or not sys.stdout.isatty()
                    or input(f"Type {verb} to apply this draft: ") != verb
                ):
                    raise ValueError("Restoration cancelled")
                w.commit(revision)
                say("Restoration applied")
            else:
                say("Review only · use --apply for interactive confirmation")
            return 0
    if args.json:
        print(json.dumps(record))
    else:
        for line in describe(record):
            say(line)
        say(
            "Verified recovery material"
            if args.action == "show"
            else "Saved configuration checkpoint"
        )
    return 0
