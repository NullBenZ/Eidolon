"""Browse only declarations that belong to the reviewed dependency graph."""

from functools import partial
from pathlib import Path

from .. import trial, visual
from ..report import compact_path
from .editor import open_editor


def declarations(app, file=None):
    work = app.live.work
    revision = work.revision
    a = work.analysis
    cfg = a.cfg
    try:
        trial.eligible(a)
        eligibility = "Trial requires both graphs and unchanged dependencies"
    except ValueError as exc:
        eligibility = f"Trial unavailable · {exc}"

    def describe(s):
        yield s.setting or s.category
        yield f"{compact_path(s.file)}:{s.line_number}"
        yield (
            f"Draft   {s.effective}"
            if s.category not in {"Keybind", "Exec"}
            else s.category
        )
        if s.setting in work.base.cfg.effective:
            yield "Saved effective   " + str(work.base.cfg.effective[s.setting])
        if s.overridden:
            yield "Overridden by another declaration"
        if s.dependencies:
            yield "Depends on   " + ", ".join(map(str, s.dependencies))
        yield "Validation   " + a.coverage["validation_by_ordinal"].get(
            s.ordinal, "unknown"
        )
        yield (
            "Still input supported"
            if s.setting in visual.NESTED
            else "No guaranteed still preview"
        )
        yield eligibility

    def inspect(s):
        work.check(revision)
        f = work.files[Path(cfg.files[s.file][0])]
        rows = [
            (
                "Inspect declaration",
                partial(app.read, s.setting, [*describe(s), "", s.raw_line]),
            ),
            ("Edit source", partial(open_editor, app, work, f, s.line_number)),
        ]
        for key, target in a.edits.targets.get(s.ordinal, {}).items():
            label = "Shared origin" if target.indirect else "Edit"
            rows.append(
                (f"{label}   {key}   {target.kind}", partial(edit, s, key, target))
            )
        app.choose(
            f"{s.setting} · {Path(s.file).name}:{s.line_number}",
            rows,
            kind="declaration",
            detail=lambda *_: describe(s),
        )

    def edit(s, key, target):
        work.check(revision)
        data = a.edits.texts[target.file]
        old = data[target.start : target.end].decode()
        consumers = a.edits.affected[a.edits.identity(target)]
        line = data.count(b"\n", 0, target.start) + 1
        origin = work.files[Path(cfg.files[target.file][0])]
        effects = [f"{compact_path(target.file)}:{line}  {old}"]
        for index in consumers:
            item = cfg.settings[index]
            effects.append(
                f"{Path(item.file).name}:{item.line_number}   {item.setting}   {item.category}"
            )

        def submit(value):
            app.start(
                "Rechecking consumers",
                partial(
                    work.edit_literal,
                    s.ordinal,
                    key,
                    value,
                    revision,
                    affected=consumers,
                ),
                lambda _: app.execute("changes"),
            )

        def enter():
            app.ask(
                f"{key} · new {target.kind} · draft only",
                submit,
                old if target.kind not in {"quoted", "string"} else "",
            )

        app.note("\n".join(effects), "warning" if len(consumers) > 1 else "secondary")
        app.choose(
            f"Edit origin · {len(consumers)} affected",
            [
                (
                    "Inspect all affected declarations",
                    partial(app.read, "Affected declarations", effects),
                ),
                ("Open origin", partial(open_editor, app, work, origin, line)),
                ("Enter replacement for all listed consumers", enter),
            ],
            kind="origin",
            detail=lambda *_: effects,
        )

    rows = [
        (
            f"{s.setting or s.category}   {s.category}   {Path(s.file).name}:{s.line_number}"
            + ("   · manual" if s.ordinal not in a.edits.targets else ""),
            partial(inspect, s),
        )
        for s in cfg.settings
        if s.file in cfg.files and (not file or cfg.files[s.file][0] == str(file.real))
    ]
    app.choose(
        "Declarations · filter by key, category or file",
        rows,
        True,
        "options",
        lambda action, *_: describe(action.args[0]),
    )
