"""Live session actions on the existing transcript, menus and composer."""

import subprocess
import threading
from functools import partial
from pathlib import Path
from typing import ClassVar

from textual.binding import Binding

from .. import storage
from ..report import compact_path
from ..settings import editor_command
from ..workspace import Workspace
from . import panes, sources
from .appearance import Controls
from .editor import Editor, open_editor
from .shell import Shell


class LiveShell(Controls, Shell):
    BINDINGS: ClassVar = [
        Binding(k, f"adjust('{k}')", priority=True, show=False)
        for k in (
            "shift+left",
            "shift+right",
            "space",
            "r",
            "p",
            "u",
            "d",
            "ctrl+z",
            "ctrl+y",
        )
    ]

    def check_action(self, action, parameters):
        if action in {"adjust", "key"} and isinstance(self.screen, Editor):
            return False
        if action == "adjust":
            menu = self.active()
            return bool(
                self.live
                and menu
                and not self.input.text
                and (
                    menu.kind in {"appearance", "channels"}
                    or parameters[0] in {"ctrl+z", "ctrl+y"}
                    and menu.kind != "confirm"
                )
            )
        return super().check_action(action, parameters)

    trial_tx = None

    def try_menu(self, revision=None):
        from .. import trial

        timeout = self.settings.recovery.timeout

        changes = self.live.work.review()[1] if self.live else self.draft.changes
        effects = [f"{c.item_id}   {c.before_state} → {c.after_state}" for c in changes]

        def apply(text):
            if text != "TRY":
                self.note("Trial cancelled")
                return

            def work():
                if self.live:
                    w = self.live.work
                    with w.lock:
                        w.check(revision)
                        tx = trial.start(w.base, w.analysis, timeout)
                        w.applied = True
                    self.close_live()
                else:
                    tx = trial.start(self.draft.base, self.draft.analysis, timeout)
                return tx

            def ready(tx):
                self.draft = self.base = None
                self.reset()
                self.trial_tx = tx
                self.choose(
                    "Temporary trial",
                    [
                        ("Restore now   /rollback", partial(self.execute, "rollback")),
                        (
                            "Keep changes   /confirm",
                            lambda: self.ask(
                                "Type KEEP to retain changes",
                                lambda v: (
                                    self.execute("confirm") if v == "KEEP" else None
                                ),
                            ),
                        ),
                    ],
                    kind="trial",
                    detail=lambda *_: [
                        "Temporary changes · backup verified",
                        *effects,
                        *[compact_path(r["target"]) for r in tx["entries"]],
                    ],
                )
                self.note(tx["notice"])
                self.note("\n".join(compact_path(r["target"]) for r in tx["entries"]))
                self.note(
                    "Temporary configuration active · /confirm to keep or /rollback to restore",
                    "warning",
                )
                self.tick_trial()

            self.start("Preparing recovery watchdog", work, ready, write=True)

        self.ask(
            f"Type TRY for {timeout} seconds · literal visual settings only",
            apply,
        )

    def tick_trial(self):
        from .. import trial

        tx = self.trial_tx
        if tx is None:
            return
        if trial.remaining(tx):
            if self.stack and self.stack[-1].kind == "trial":
                self.stack[
                    -1
                ].title = f"Restore in {trial.remaining(tx)}s · watchdog armed"
            self.draw()
            self.set_timer(1, self.tick_trial)
        else:
            self.trial_tx = None
            if self.stack and self.stack[-1].kind == "trial":
                self.home()
            self.draw()
            self.note("Expired · check subaru history for recovery results")

    def live_command(self, name, arg):
        if name in {"confirm", "rollback"}:
            from .. import trial

            if not self.trial_tx:
                self.note("No trial in this session · use subaru status")
            else:
                token = self.trial_tx["id"]

                def done(lines):
                    self.trial_tx = None
                    self.read("Temporary settings", lines)

                self.start(
                    "Finishing trial",
                    partial(trial.finish, token, name == "confirm"),
                    done,
                    write=True,
                )
            return True
        if name == "try":
            if self.live:
                self.start(
                    "Reviewing trial",
                    self.live.work.review,
                    partial(self.live_review, name),
                )
            elif self.draft and not self.draft.restore:
                self.review()
                self.try_menu()
            elif not self.draft:
                self.execute("edit", arg)
            else:
                self.blocked()
            return True
        if name == "recover" and not self.live and not self.draft:
            self.recovery()
        elif name in {"watch", "appearance", "files", "options"} and not self.live:
            if self.draft:
                self.blocked()
            elif not self.path and (not arg or name != "watch"):
                self.ask("Configuration path", partial(self.execute, "watch"))
            else:
                path = arg if name == "watch" and arg else self.path
                self.start(
                    "Preparing private drafts",
                    lambda: Workspace(path, self.watch_root),
                    partial(self.open_live, name, arg),
                )
        elif not self.live:
            if name not in {"changes", "stop", "refresh", "recover"}:
                return False
            self.note("Use /watch first, or finish the current draft.")
        elif name in {"watch", "home"}:
            if arg:
                self.note("Finish this workspace with /stop before switching roots.")
            self.live_menu()
        elif name == "appearance":
            self.controls(arg)
        elif name == "options":
            sources.declarations(self)
        elif name in {"edit", "files"}:
            if arg:
                path = Path(arg).expanduser().resolve()
                if path not in self.live.work.files:
                    raise ValueError("Choose a file in this workspace · /files")
                self.live_file(self.live.work.files[path])
            else:
                self.live_files()
        elif name in {"review", "changes", "apply", "diff"}:
            self.start(
                "Comparing drafts",
                self.live.work.review,
                partial(self.live_review, name),
            )
        elif name == "preview":
            if arg:
                self.note(
                    "Preview follows the combined draft. Finish /watch to preview another path."
                )
            self.live_preview()
        elif name == "refresh":
            self.live.request()
            self.live_menu()
        elif name in {"discard", "stop"}:
            self.end_live()
        elif name in {"analyze", "history", "undo", "suggest", "recover"}:
            self.note(
                "Finish /watch before switching files or restoring backups. Ctrl+Z undoes a draft edit."
            )
            self.live_menu()
        elif name == "check":
            self.start(
                "Validating live edits",
                partial(self.live.work.sync, True),
                lambda _: self.summary(),
            )
        else:
            return False
        return True

    def open_live(self, name, arg, work):
        from ..live import Live

        self.watch_root = None
        self.base = work.base
        self.path = work.root
        options = self.settings.preview.model_copy()
        if self.watch_backend:
            options.backend = self.watch_backend
        if options.display in {"inline", "text"}:
            options.live_window = False
        self.live = Live(work, options, lambda: self.call_later(self.live_updated))
        self.live.sample_cells = options.display != "text" and not self.no_color
        self.live.inline_png = bool(
            self.graphics and options.display in {"auto", "inline"}
        )
        self.live.thread.start()
        self.note(
            f"{len(work.files)} private draft{'s' if len(work.files) != 1 else ''} · originals unchanged until you apply",
            "interactive",
        )
        self.live_updated()
        self.live_menu()
        if name == "appearance":
            self.controls(arg)
        elif name == "files":
            self.live_files()
        elif name == "options":
            sources.declarations(self)

    def live_status(self):
        p = self.live
        w = p.work
        a = w.analysis
        latency = f" · {p.latency * 1000:.0f} ms" if p.latency else ""
        if self.viewport.width < 78:
            return f"LIVE r{w.revision} · {len(w.modified)}/{len(w.files)}* · {len(a.subset('errors'))}E {len(a.subset('warnings'))}W · {p.backend} {p.state}"
        return (
            f"LIVE r{w.revision} · {len(w.modified)}/{len(w.files)} modified · "
            f"{len(a.subset('errors'))}E {len(a.subset('warnings'))}W · {p.backend} {p.state}{latency}"
        )

    def live_updated(self):
        if not self.live or not self.ready:
            return
        self.header()
        if isinstance(self.screen, Editor):
            self.screen.status()
            return
        for menu in self.stack:
            if menu.kind == "live":
                menu.title = self.live_title()
        if (
            self.stack
            and self.stack[-1].kind in {"appearance", "channels"}
            and not self.pending
            and not self.job
            and not self.prompt
        ):
            self.controls(self.category_name, refresh=True)
        self.draw()

    def live_title(self):
        p = self.live
        if p.state not in {"Ready", "Starting", "Updating"}:
            return p.detail
        return (
            p.viewer_error or "Live workspace   ·   Ctrl+Z / Ctrl+Y   Draft undo / redo"
        )

    def live_menu(self):
        self.reset()
        self.choose(
            self.live_title(),
            [
                ("Appearance                 /appearance", self.controls),
                ("Edit draft files           /files", self.live_files),
                ("Check diagnostics          /check", partial(self.execute, "check")),
                (
                    "Review changes             /changes",
                    partial(self.execute, "changes"),
                ),
                ("Preview and comparison     /preview", self.live_preview),
                (
                    "Edit declarations          /options",
                    partial(sources.declarations, self),
                ),
                ("Draft history and reset", self.live_history),
                ("Stop live workspace        /stop", self.end_live),
            ],
            kind="live",
        )

    def live_history(self):
        w = self.live.work
        rows = []
        if w.history:
            rows.append(("Undo draft change", self.undo_live))
        if w.future:
            rows.append(("Redo draft change", partial(self.undo_live, True)))
        if w.modified:
            rows.append(
                (
                    "Reset workspace",
                    lambda: self.confirm(
                        "Reset all drafts?",
                        "Reset drafts",
                        partial(
                            self.save_live, {f.real: f.original for f in w.modified}
                        ),
                    ),
                )
            )
        self.choose("Session history · Ctrl+Z / Ctrl+Y", rows + [("Return", self.back)])

    def undo_live(self, redo=False):
        self.start(
            "Updating drafts",
            partial(self.live.work.undo, redo),
            lambda _: self.refresh_controls(),
        )

    def refresh_controls(self):
        if self.stack and self.stack[-1].kind in {"appearance", "channels"}:
            self.controls(self.category_name, refresh=True)
        else:
            self.live_menu()
        self.header()

    def save_live(self, changes):
        w = self.live.work
        self.start(
            "Checking changes",
            partial(w.save, changes, w.revision),
            lambda _: self.live_menu(),
        )

    def live_files(self):
        w = self.live.work
        self.choose(
            "Draft files   ·   * modified",
            [
                (
                    ("* " if f.data != f.original else "  ")
                    + f.link.name
                    + "   "
                    + compact_path(f.link.parent),
                    partial(self.live_file, f),
                )
                for f in w.files.values()
            ],
            True,
            "files",
            lambda action, *_: panes.graph(w, action.args[0]),
        )

    def live_file(self, file, line=None):
        w = self.live.work
        rows = [
            ("Built-in editor", partial(open_editor, self, w, file, line)),
            ("Open in preferred editor", partial(self.external, file, line)),
            ("Browse declarations", partial(sources.declarations, self, file)),
            (
                "Dependencies and findings",
                partial(self.read, file.link.name, list(panes.graph(w, file))),
            ),
            (
                "Show draft path",
                lambda: self.read(
                    "Temporary workspace",
                    [str(w.folder), str(file.draft), str(file.link)],
                ),
            ),
        ]
        if file.data != file.original:
            rows.extend(
                [
                    (
                        "Inspect diff",
                        lambda: self.read(file.link.name, file.diff().splitlines()),
                    ),
                    (
                        "Reset file",
                        lambda: self.confirm(
                            "Reset " + file.link.name + "?",
                            "Reset draft file",
                            partial(self.save_live, {file.real: file.original}),
                        ),
                    ),
                ]
            )
        self.choose(file.link.name + " · private draft", rows)

    def external(self, file, line):
        argv = editor_command(self.editor or self.settings.editor.command)
        file.read()
        name = Path(argv[0]).name
        if name in {"code", "code-oss", "codium", "subl", "gedit", "kate", "zed"}:
            proc = subprocess.Popen(
                [*argv, str(file.draft)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

            def finished():
                result = proc.wait()
                if result and self.live:
                    self.call_later(
                        self.note, "Graphical editor exited with an error", "warning"
                    )

            threading.Thread(target=finished, daemon=True).start()
        else:
            if line and name in {"vim", "vi", "nvim", "nano", "emacs", "hx"}:
                argv.append(f"+{line}")
            with self.terminal():
                if subprocess.run([*argv, str(file.draft)], check=False).returncode:
                    raise ValueError(
                        "Editor interrupted · saved draft changes retained"
                    )
        self.live_menu()

    def live_preview(self):
        p = self.live
        self.note(p.status)
        if p.viewer_error:
            self.note(p.viewer_error, "warning")
        from .. import viewer
        from .session import export_frames

        revision = p.current

        def export_pair(path):
            self.start(
                "Saving comparison",
                partial(export_frames, p, path, revision),
                lambda _: self.note("Saved " + path),
                write=True,
            )

        def inline():
            with self.terminal():
                ids = viewer.thumbnails(p.folder / "Draft.png")
                try:
                    if ids:
                        input("Enter to return ")
                finally:
                    viewer.clear(ids)
            if not ids:
                self.note("Kitty unavailable · save a comparison instead", "warning")

        def inspect(mode):
            self.picture = mode
            self.draw()

        def save(path):
            from .session import export

            target = Path(path).expanduser()
            if target.suffix != ".png":
                raise ValueError("Choose a new .png file")
            export(target, (p.folder / "Draft.png").read_bytes())
            self.note("Saved " + str(target))

        self.picture = "both"
        rows = [("View current draft", partial(p.request, "Draft"))]
        if (p.folder / "Original.png").is_file():
            rows.extend(
                [
                    ("View original", partial(p.request, "Original")),
                    ("Compare side by side", partial(p.request, "Compare")),
                ]
            )
        if p.frames:
            if (p.folder / "Original.png").is_file():
                rows.append(
                    (
                        "Save comparison · PNG or HTML",
                        partial(self.ask, "New .png or .html path", export_pair),
                    )
                )
            if viewer.kitty() and p.options.display in {"auto", "inline"}:
                rows.insert(0, ("Enlarge draft in Kitty", inline))
            rows.append(
                (
                    "Frame paths and omissions",
                    partial(self.read, "Frames", [str(p.folder), p.status]),
                )
            )
            rows.append(
                ("Save visible draft PNG", partial(self.ask, "New PNG path", save))
            )
            if p.samples:
                rows.extend(
                    (f"Inline · {mode}", partial(inspect, mode))
                    for mode in ("draft", "before", "both")
                    if mode == "draft" or p.samples[0]
                )
        self.choose(
            "Live preview",
            rows
            + [("Refresh", partial(self.execute, "refresh")), ("Return", self.back)],
            kind="compare",
            detail=lambda _, width, height: panes.appearance(self, width, height),
        )

    def live_review(self, name, result):
        revision, changes, fresh, diffs = result
        if self.live.work.revision != revision:
            raise ValueError("New changes · repeat /review")
        self.reset()
        if not diffs:
            self.note("No modified drafts")
            self.live_menu()
            return
        summary = f"{len(diffs)} modified · {len(changes)} changes · {sum(f.severity == 'ERROR' for f in fresh)} new errors · {sum(f.severity == 'WARNING' for f in fresh)} new warnings"
        self.note(summary, "heading")
        self.note(
            f"{len(self.live.work.base.subset('errors'))} existing errors · preview and trial eligibility differ",
            "secondary",
        )
        lines = [
            f"{c.item_id}   {c.before_state} → {c.after_state}    {compact_path(c.location)}"
            for c in changes
        ]
        if self.viewport.width < 98:
            for line in lines[:4]:
                self.note(line)
        combined = "".join(diffs.values()).splitlines()
        rows = [
            ("Continue editing", self.live_menu),
            (
                "All semantic changes",
                lambda: self.read("Changes", lines or ["Only source text changed"]),
            ),
            ("Combined raw diff", lambda: self.read("Live diff", combined)),
            ("Compare appearance", self.live_preview),
            ("Review diagnostics", self.summary),
        ]
        rows.extend(
            (compact_path(path), partial(self.read, path.name, diff.splitlines()))
            for path, diff in diffs.items()
        )
        rows.extend(
            [
                (
                    "Apply reviewed files",
                    partial(self.live_apply, revision, diffs, fresh),
                ),
                ("Try temporarily", partial(self.try_menu, revision)),
                ("Discard workspace", self.end_live),
            ]
        )
        self.choose(
            f"Review revision {revision}",
            rows,
            kind="review",
            detail=lambda *_: [
                "Effects",
                *lines,
                *[f"{f.severity}  {f.evidence}" for f in fresh],
            ],
        )
        if name == "try":
            self.try_menu(revision)
        if name == "diff":
            self.read("Live diff", combined)
        if name == "apply":
            self.live_apply(revision, diffs, fresh)

    def live_apply(self, revision, diffs, fresh):
        w = self.live.work
        if w.problem:
            raise ValueError(w.problem)
        self.note("\n".join(map(str, diffs)), "warning")
        for f in fresh:
            if f.severity == "ERROR":
                self.note(f"{f.source}:{f.line_number} · {f.evidence}", "error")

        def accept(text):
            if text != "APPLY":
                self.note("Application cancelled")
                return

            def commit():
                backups = w.commit(revision)
                self.close_live()
                return backups

            def done(backups):
                self.home()
                self.header()
                self.note(
                    "Applied · backups\n" + "\n".join(map(str, backups)), "success"
                )

            self.start("Saving reviewed drafts", commit, done, write=True)

        self.confirm(
            f"Replace {len(diffs)} files with revision {revision}?",
            "Continue to confirmation",
            lambda: self.ask("Type APPLY to confirm", accept),
        )

    def close_live(self):
        live = self.live
        live.close()
        live.work.temp.cleanup()
        self.live = self.base = None
        panes.thumbnail.cache_clear()
        self.watch_backend = None

    def end_live(self, exit_after=False):
        def done(_):
            if exit_after:
                self.exit()
            else:
                self.home()
                self.header()
                self.note("Live workspace closed · originals unchanged")

        def stop():
            self.start("Closing scene and drafts", self.close_live, done, write=True)

        self.choose(
            "Stop live workspace? Unsaved drafts will be removed",
            [
                ("Cancel", self.back),
                ("Review changes", partial(self.execute, "changes")),
                ("Discard and exit" if exit_after else "Discard and stop", stop),
            ],
            kind="confirm",
        )

    def recovery(self):
        path = storage.journal()
        if not path.exists():
            self.note("No interrupted transaction")
            return
        data = storage.read_journal()
        self.note(str(path))
        import json

        rows = json.loads(data)
        if isinstance(rows, dict):
            from .. import trial

            self.read("Trial recovery", trial.recover("recover"))
            return
        if not isinstance(rows, list) or not all(isinstance(e, dict) for e in rows):
            raise ValueError("Invalid recovery record")
        for entry in rows:
            self.note(f"{entry.get('target')} ← {entry.get('backup')}")
        self.confirm(
            "Recover matching writes?",
            "Restore original files",
            lambda: self.ask(
                "Type RESTORE",
                lambda text: (
                    self.start(
                        "Recovering files",
                        partial(storage.recover, data),
                        lambda lines: self.read("Recovery", lines),
                        write=True,
                    )
                    if text == "RESTORE"
                    else self.back()
                ),
            ),
        )
