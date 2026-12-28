"""The timeline opens verified source comparisons. A choice only creates a draft."""

from functools import partial
from pathlib import Path

from .. import checkpoints, history, trial
from ..diff import compute_diff
from ..report import compact_path
from ..restore import Comparison
from . import session


def browse(app):
    root = app.analysis.cfg.root

    def create():
        def save(label):
            app.start(
                "Saving checkpoint",
                partial(checkpoints.manual, root, label),
                lambda _: app.execute("history"),
                write=True,
            )

        app.note("Pinned snapshot · saved files only")
        app.note("\n".join(compact_path(p) for p in app.analysis.cfg.files))
        app.ask("Optional description · Enter saves this graph", save)

    def ready(items):
        records, events = items

        def legacy():
            app.start(
                "Finding adjacent backups",
                lambda: session.history(app.analysis.cfg.files, records=True),
                app.backups,
            )

        rows = []
        for record in records:
            names = " ".join(Path(r["target"]).name for r in record["files"])
            rows.append(
                (history.title(record) + "   " + names, partial(inspect, app, record))
            )
        rows.extend(
            [
                ("Create manual checkpoint", create),
                ("Browse adjacent backups", legacy),
                (
                    "Trial events",
                    partial(app.read, "Trial events", events or ["No trial events"]),
                ),
            ]
        )
        app.choose(f"Checkpoints · {len(records)} saved", rows, True, "checkpoints")

    def read():
        from datetime import datetime

        return checkpoints.history(root=root), [
            f"{datetime.fromtimestamp(r['time']):%Y-%m-%d %H:%M}   {r['state']}   {r['id']}"
            for r in trial.history()
        ]

    app.start("Reading checkpoint index", read, ready)


def inspect(app, record):
    token = record["id"]

    def analyze():
        compare = Comparison(token, app.analysis.cfg.root)
        with compare.work.temp:
            lines = []
            for path, (old, new) in compare.material.items():
                current = compare.work.files[path].original
                lines.append(compact_path(path))
                if not compare.manual:
                    lines.extend(
                        compute_diff(
                            old.decode(), new.decode(), "before", "applied"
                        ).splitlines()
                    )
                lines.extend(
                    compute_diff(
                        new.decode(),
                        current.decode(),
                        "saved" if compare.manual else "applied",
                        "current",
                    ).splitlines()
                    or ["Current matches saved bytes"]
                )
            return compare, lines

    def ready(result):
        c, diffs = result
        details = [*history.describe(record), "Verified recovery material"]
        details.extend(f"{k}   {reason}" for k, reason in c.blocked.items())
        target = "saved state" if c.manual else "state before this change"
        if c.manual:
            details.append("Restoring replaces subsequent edits to the saved files.")
        rows = [
            ("Inspect differences", partial(app.read, "Source comparison", diffs)),
            ("Files and verification", partial(app.read, "Recovery", details)),
        ]
        if c.complete:
            rows.append(("Regenerate appearance", partial(app.preview, c)))
        else:
            details.append(
                "Historical appearance unavailable · dependency evidence incomplete"
            )
        if c.choices or c.blocked:
            rows.append(("Select settings to reverse", partial(select, app, c)))
        rows.append(("Review " + target, partial(draft, app, token, None)))
        app.note("Verified recovery material · review " + target, "secondary")
        app.choose(
            f"Checkpoint #{record['number']:03}",
            rows,
            kind="checkpoint",
            detail=lambda *_: details,
        )

    app.start("Verifying checkpoint", analyze, ready)


def select(app, c):
    chosen = set()

    def toggle(key):
        chosen.symmetric_difference_update({key})
        update()

    def update():
        rows = [
            (
                f"[{'x' if k in chosen else ' '}] {k}   {c.applied.cfg.effective[k]} → {c.old.cfg.effective[k]}",
                partial(toggle, k),
            )
            for k in c.choices
        ]
        rows.append(
            (
                "Review selected reversals",
                lambda: draft(app, c.record["id"], tuple(sorted(chosen))),
            )
        )
        for k, reason in c.blocked.items():
            rows.append(
                (
                    f"Conflict · {k}",
                    partial(
                        app.read,
                        "Cannot reverse automatically",
                        [reason, "Inspect source differences or edit a private draft."],
                    ),
                )
            )
        menu = app.stack[-1]
        menu.title = f"{len(chosen)} of {len(c.choices)} selected · Enter toggles"
        menu.rows = rows
        app.draw()

    def context(*_):
        yield "Three-way comparison"
        for k in [*c.choices, *c.blocked]:
            yield k
            yield f"Before {c.old.cfg.effective.get(k)}   Applied {c.applied.cfg.effective.get(k)}   Current {c.work.base.cfg.effective.get(k)}"
            if k in c.blocked:
                yield "Conflict · " + c.blocked[k]

    app.choose("Settings", [], kind="restore", detail=context)
    update()


def draft(app, token, keys):
    def prepare():
        c = Comparison(token, app.analysis.cfg.root)
        try:
            return c.prepare(keys)
        except BaseException:
            c.work.temp.cleanup()
            raise

    def ready(work):
        app.open_live("restore", "", work)
        app.execute("changes")

    app.start("Preparing restoration draft", prepare, ready)
