"""Subaru interactive workflows. Menus only hold actions on the current snapshot."""

import json
from functools import partial
from pathlib import Path

from .. import capabilities, viewer
from ..adapters.hyprland.comparator import visual
from ..report import compact_path, count
from . import panes, preferences, session
from .commands import COMMANDS, DRAFT, HELP
from .live import LiveShell


def location(f):
    return f"{compact_path(f.source)}:{f.line_number or '?'}"


def counts(findings):
    return "  ".join(
        count(sum(f.severity == s for f in findings), s.lower())
        for s in ("ERROR", "WARNING")
    )


def describe(f):
    return f"{f.severity.value} · {f.label.value} · {f.rule_id}   {f.title}\n{location(f)}\n{f.evidence}\n{f.recommendation}"


class Subaru(LiveShell):
    @property
    def analysis(self):
        if self.live:
            return self.live.work.analysis
        return self.draft.analysis if self.draft else self.base

    def execute(self, name, arg=""):
        self.reset()
        self.note("›  /" + name, "interactive")
        if self.live_command(name, arg):
            return
        if name in DRAFT and not self.draft and not self.live:
            self.note("No draft · /edit or /fix", "warning")
            return
        simple = {
            "home": self.home,
            "exit": self.leave,
            "settings": self.settings_menu,
            "discard": self.discard,
            "review": self.review,
        }
        if name in simple:
            simple[name]()
            return
        if name == "clear":
            self.entries.clear()
            self.replay()
        elif name == "help":
            self.read(
                "Keyboard and commands",
                HELP.splitlines() + [f"/{n:<16}{s}" for n, s in COMMANDS.items()],
            )
        elif name == "theme":
            self.setting("ui.theme")
        elif name == "model":
            self.category("AI")
        elif name == "doctor":
            self.start(
                "Inspecting dependencies",
                lambda: capabilities.inventory(self.settings),
                self.doctor,
            )
        elif name in {"apply", "diff"}:
            self.review()
            if name == "apply":
                self.apply_menu()
            else:
                self.raw()
        elif name in {"history", "undo", "analyze", "suggest"} and self.draft:
            self.blocked()
        elif name == "analyze" and not arg:
            self.roots()
        elif name == "suggest":
            if not arg:
                self.ask("Describe a visual change", self.request)
            else:
                self.request(arg)
        elif arg and name in {"analyze", "preview", "edit", "check"}:
            link = Path(arg).expanduser().absolute()
            if (
                self.analysis
                and str(link) in self.analysis.cfg.files
                and name == "edit"
            ):
                self.edit(link)
            elif self.draft:
                self.blocked()
            else:
                self.load(
                    link,
                    lambda: (
                        self.edit(link)
                        if name == "edit"
                        else self.after_check(
                            "preview" if name == "preview" else "check", ""
                        )
                    ),
                )
        elif name == "check" and self.draft:
            draft = self.draft
            self.start(
                "Rechecking draft",
                lambda: session.Draft(
                    draft.base, draft.link, draft.data, draft.restore
                ),
                lambda d: self.review(d),
            )
        else:
            self.ensure(
                lambda: self.after_check(name, arg),
                name in {"check", "history", "undo"},
            )

    def after_check(self, name, arg):
        if name == "check":
            self.summary()
        elif name == "edit":
            self.picker()
        elif name in {"errors", "warnings", "unknown", "acknowledged"}:
            self.inspect_group(name)
        elif name == "coverage":
            self.coverage()
        elif name == "explain":
            self.explain(arg)
        elif name == "fix":
            self.fixes()
        elif name == "preview":
            self.preview()
        elif name == "history":
            from .timeline import browse

            browse(self)
        elif name == "undo":
            self.start(
                "Reading backups",
                lambda: session.history(self.base.cfg.files, records=False),
                self.backups,
            )

    def load(self, path, done):
        def loaded(result):
            self.base = result
            self.path = Path(result.cfg.root)
            self.header()
            done()

        self.start("Analyzing configuration", lambda: session.analyze(path), loaded)

    def ensure(self, done, refresh=False):
        if self.analysis and not refresh:
            done()
        elif self.path:
            self.load(self.path, done)
        else:
            self.roots()

    def roots(self):
        rows = [
            (compact_path(p), partial(self.execute, "analyze", str(p)))
            for p in capabilities.roots()
        ]
        rows.append(
            (
                "Enter a path",
                lambda: self.ask(
                    "Configuration path", partial(self.execute, "analyze")
                ),
            )
        )
        if self.path:
            rows.append(
                ("Remember current root", partial(self.save, "ui.root", str(self.path)))
            )
        self.choose("Select configuration", rows)

    def summary(self):
        r = self.analysis
        totals = r.coverage["totals"]
        pct = totals["recognized"] / max(totals["total"], 1)
        self.note(
            f"{r.elapsed:.0f} ms  ·  {count(len(r.cfg.files), 'file')}  ·  {count(totals['total'], 'record')}  ·  {pct:.0%} parsed",
            "heading",
        )
        self.note(
            f"{counts(r.findings)}   {len(r.subset('unknown'))} unchecked",
            "error"
            if r.subset("errors")
            else "warning"
            if r.subset("warnings")
            else "success",
        )
        self.report_menu()

    def report_menu(self):
        r = self.analysis
        rows = [
            (
                f"Inspect {kind:<14} {len(r.subset(kind))}",
                partial(self.inspect_group, kind),
            )
            for kind in ("errors", "warnings", "unknown")
            if r.subset(kind)
        ]
        if self.acknowledged():
            rows.append(
                (
                    f"Acknowledged          {len(self.acknowledged())}",
                    partial(self.inspect_group, "acknowledged"),
                )
            )
        rows.extend(
            [
                ("View full report", self.report),
                ("View coverage", self.coverage),
                (
                    "Export counts and rule IDs",
                    lambda: self.ask("New JSON file", self.export_report),
                ),
                ("Return", self.back),
            ]
        )
        self.choose(
            "Configuration findings",
            rows,
            kind="diagnostics",
            detail=lambda action, *_: self.finding_panel(action),
        )

    def export_report(self, path):
        r = self.analysis
        data = {
            "totals": r.coverage["totals"],
            "findings": [
                {
                    "rule": f.rule_id,
                    "line": f.line_number,
                    "severity": f.severity,
                    "confidence": f.label,
                }
                for f in r.findings
            ],
        }
        self.start(
            "Saving report",
            lambda: session.export(path, json.dumps(data, indent=2).encode()),
            lambda _: self.note("Report saved", "success"),
            write=True,
        )

    def report(self):
        self.read(
            "All checks",
            ("\n\n".join(map(describe, self.analysis.findings))).splitlines(),
        )

    def coverage(self):
        data = self.analysis.coverage
        header = "Category         Total  Parsed  Checked  Partial  Unknown"
        lines = [header]
        for name, row in [("All", data["totals"]), *data["categories"].items()]:
            lines.append(
                f"{name:<16} {row['total']:5} {row['recognized']:7} {row['validated']:8} {row['partial']:8} {row['unknown']:8}"
            )
        self.note(
            f"Coverage · {data['files_read']} files · {data['totals']['recognized']}/{data['totals']['total']} parsed",
            "after",
        )
        lines.extend(
            [
                "",
                data["note"],
                "",
                *(
                    f"{compact_path(d['file'])}:{d['line']}   {d['setting']}  ·  {', '.join(d['reasons'])}"
                    for d in data["details"]
                ),
            ]
        )
        self.read(
            f"Coverage   ·   {data['format']}   ·   {data['files_read']} files", lines
        )

    def acknowledged(self):
        keys = self.ignored | self.saved
        if not keys:
            return []
        return [
            f
            for f in self.analysis.findings
            if f.severity != "ERROR" and self.analysis.index.fingerprint(f) in keys
        ]

    def inspect_group(self, kind):
        r = self.analysis
        ack = self.acknowledged()
        findings = ack if kind == "acknowledged" else r.subset(kind)
        rows = []
        if kind != "acknowledged" and not self.settings.ui.show_acknowledged:
            hidden = {id(f) for f in ack}
            visible = [f for f in findings if id(f) not in hidden]
            if len(visible) < len(findings):
                rows.append(
                    (
                        f"Acknowledged · {len(findings) - len(visible)}",
                        partial(self.members, [f for f in findings if id(f) in hidden]),
                    )
                )
            findings = visible
        for title, group in r.index.groups(findings):
            if self.settings.ui.group and len(group) > 1:
                rows.append(
                    (
                        f"{len(group)} × {title}   ·   {Path(group[0].source).name}",
                        partial(self.members, group),
                    )
                )
            else:
                rows.extend(self.member_rows(group))
        if not rows:
            self.note("No " + kind + " findings")
            return
        self.diagnostic_menu(kind.capitalize(), rows)

    def finding_panel(self, action):
        args = getattr(action, "args", ())
        if not args:
            return ["Configuration", "Enter to inspect · Esc to go back"]
        value = args[0]
        if isinstance(value, str):
            group = (
                self.acknowledged()
                if value == "acknowledged"
                else self.analysis.subset(value)
            )
            return [
                value.capitalize(),
                *(
                    f"{len(items):3}   {title}"
                    for title, items in self.analysis.index.groups(group)
                ),
            ]
        return panes.finding(
            self.analysis, value[0] if isinstance(value, list) else value
        )

    def diagnostic_menu(self, title, rows):
        self.choose(
            title,
            rows,
            True,
            "diagnostics",
            lambda action, *_: self.finding_panel(action),
        )

    def member_rows(self, group):
        return [
            (
                f"{Path(f.source).name}:{f.line_number}   {f.title}   {f.evidence}",
                partial(self.detail, f),
            )
            for f in group
        ]

    def members(self, group):
        self.diagnostic_menu(f"{len(group)} findings", self.member_rows(group))

    def detail(self, f):
        r = self.analysis
        lines = r.cfg.source_text.get(f.source, "").split("\n")
        number = f.line_number or 0
        excerpt = (
            f"  {number}  │ {lines[number - 1]}" if 0 < number <= len(lines) else ""
        )
        peers = r.index.related(f)
        extra = r.index.binding_note(f)
        if peers:
            extra += "\n" + "\n".join(
                f"{compact_path(b.file)}:{b.line_number}  {b.dispatcher} {b.arg}"
                for b in peers
            )
        if f.rule_id == "HYP-005":
            extra = "This command may fail to start. Arguments are unchecked."
        info = describe(f) + "\n" + excerpt + "\n" + extra
        self.note(
            f"{f.severity.value} · {f.label.value} · {location(f)}",
            "error" if f.severity == "ERROR" else "warning",
        )
        self.note(
            excerpt
            + "\n"
            + f.evidence
            + ("\n" + extra if self.settings.ui.detail == "detailed" or peers else "")
        )
        rows = [
            ("Evidence and advice", lambda: self.read("Diagnostic", info.splitlines()))
        ]
        if f.source in r.cfg.files:
            rows.append(("Edit manually", partial(self.edit, Path(f.source), number)))
        if excerpt:
            start = max(0, number - 4)
            context = [
                f"{'>' if i + 1 == number else ' '} {i + 1:4}  {lines[i]}"
                for i in range(start, min(number + 3, len(lines)))
            ]
            rows.append(("Inspect source", partial(self.read, location(f), context)))
        if self.settings.ai.enabled:
            rows.append(
                (
                    "Ask AI about rule",
                    lambda: self.start(
                        "Requesting explanation",
                        lambda: session.explain(self.settings.ai, f),
                        lambda msg: self.note(
                            "AI · unverified · " + msg, "interactive"
                        ),
                    ),
                )
            )
        if f.severity != "ERROR":
            if f in self.acknowledged():
                rows.append(("Restore finding", partial(self.ack, f, "restore")))
            else:
                rows.extend(
                    [
                        ("Ignore this session", partial(self.ack, f, "session")),
                        ("Acknowledge finding", partial(self.ack, f, "save")),
                    ]
                )
        rows.append(("Back", self.back))
        self.fixes(f, rows)

    def ack(self, f, mode):
        key = self.analysis.index.fingerprint(f)
        if mode == "session":
            self.ignored.add(key)
        else:
            self.saved = preferences.acknowledgements(key, mode == "restore")
            self.ignored.discard(key)
        self.reset()
        self.note(
            "Finding restored"
            if mode == "restore"
            else "Acknowledged · counts unchanged",
            "success",
        )
        self.report_menu()

    def explain(self, arg):
        cfg = self.analysis.cfg
        key = arg.replace(":", ".")
        if key in cfg.options:
            self.read(
                key,
                [f"{k}   {v}" for k, v in cfg.options[key].items() if v is not None],
            )
            return
        rows = [
            (key, partial(self.explain, key))
            for key in sorted(cfg.options)
            if arg.lower() in key.lower()
        ]
        rows += self.member_rows(
            [
                f
                for f in self.analysis.findings
                if arg.lower() in (f.title + " " + f.rule_id).lower()
                and f.rule_id != "HYP-OK"
            ]
        )
        if rows:
            self.choose("Settings and findings", rows, True)
        else:
            self.note("No matching metadata. Try /unknown.")

    def picker(self):
        r = self.analysis
        rows = []
        for file, (real, _) in r.cfg.files.items():
            link = Path(file)
            parents = [
                Path(p).name for p, children in r.cfg.graph.items() if file in children
            ]
            role = "Root" if file == r.cfg.root else "← " + ", ".join(parents)
            loc = compact_path(link.parent)
            tag = " ↗" if file != real else ""
            errors = sum(f.source == file for f in r.subset("errors"))
            warnings = sum(f.source == file for f in r.subset("warnings"))
            rows.append(
                (
                    f"{link.name}{tag}  {errors}E {warnings}W   {role}  ·  {loc}",
                    partial(self.edit, link),
                )
            )
        rows.append(
            (
                "Enter another path",
                lambda: self.ask("File path", partial(self.execute, "edit")),
            )
        )
        self.choose("Configuration files   ·   E errors   W warnings", rows, True)

    def blocked(self):
        self.note("Draft preserved. Review or discard it before switching.", "warning")
        self.review()

    def edit(self, link, line=None):
        if self.live:
            return self.live_file(self.live.work.files[link.resolve()], line)
        if self.draft and self.draft.link != link:
            self.blocked()
            return
        real = self.base.cfg.files[str(link)][0]
        if str(link) != real:
            self.confirm(
                "Symlink target · " + compact_path(real),
                "Edit temporary copy",
                partial(self.launch, link, line),
            )
        else:
            self.launch(link, line)

    def launch(self, link, line):
        original = self.base.cfg.source_text[str(link)].encode()
        data = self.draft.data if self.draft else original
        with self.terminal():
            edited = session.editor_bytes(
                self.editor or self.settings.editor.command, link, line, data
            )
        if edited == data:
            self.note("Editor closed · no changes")
        elif edited == original and self.draft:
            self.discard()
        else:
            self.stage(link, edited)

    def fixes(self, only=None, actions=None):
        if self.draft and only and str(self.draft.link) != only.source:
            self.choose("Diagnostic · other file", actions)
            return

        def ready(choices):
            rows = [
                (
                    fix.label if only else f"{link.name}   {fix.label}",
                    partial(self.show_fix, link, fix),
                )
                for link, fix in choices
            ]
            if rows or actions:
                self.choose(
                    "Diagnostic actions" if actions else "Safe literal corrections",
                    rows + (actions or []),
                    not only,
                    kind="diagnostics",
                    detail=(lambda *_: panes.finding(self.analysis, only))
                    if only
                    else None,
                )
            else:
                self.note("No unambiguous correction. Use /edit.")

        self.start(
            "Checking fixes",
            lambda: self.analysis.choices(
                self.base.cfg, only, self.draft.link if self.draft else None
            ),
            ready,
        )

    def show_fix(self, link, fix):
        data = self.analysis.cfg.source_text[str(link)].encode()
        result = fix.apply(data)
        idx = data.count(b"\n", 0, fix.start)
        self.note(f"{compact_path(link)}:{idx + 1}")
        self.note("− " + data.decode().split("\n")[idx], "error")
        self.note("+ " + result.decode().split("\n")[idx], "success")
        self.choose(
            "Temporary draft only",
            [
                ("Stage correction", partial(self.stage, link, result, data)),
                ("Cancel", self.back),
            ],
        )

    def stage(self, link, data, expected=None):
        if self.live:
            w = self.live.work
            if w.files[link.resolve()].data != expected:
                raise ValueError("Draft changed · select correction again")
            return self.save_live({link.resolve(): data})
        self.start(
            "Validating draft",
            lambda: session.Draft(self.base, link, data),
            self.staged,
        )

    def staged(self, draft):
        self.review(draft)
        options = self.settings.preview
        if options.enabled and options.auto_preview and visual(draft.changes):
            self.preview()

    def review(self, draft=None):
        self.reset()
        if draft:
            self.draft = draft
        d = self.draft
        if d.restore:
            self.note("Restore · " + compact_path(d.restore), "warning")
        self.note(
            f"Draft · {d.link.name}  ·  {count(len(d.changes), 'change')}", "heading"
        )
        self.note(
            "New  " + counts(d.fresh) + "  ·  Total  " + counts(d.analysis.findings),
            "error"
            if d.analysis.subset("errors")
            else "warning"
            if d.fresh
            else "success",
        )

        def change(c):
            return f"{c.item_id}   {c.before_state or '∅'} → {c.after_state or '∅'}"

        for c in d.changes[: 2 if self.settings.ui.compact else 6]:
            self.note(change(c), "after")
        if self.settings.ui.show_existing_issues:
            existing = [
                f.evidence
                for f in d.analysis.findings
                if f.severity != "INFO" and f not in d.fresh
            ]
            if existing:
                self.note("\n".join(existing), "warning")
        rows = [("View raw diff", self.raw)]
        if self.settings.preview.enabled:
            rows.append(("Preview changes", self.preview))
        if d.changes:
            rows.append(
                (
                    "Individual changes",
                    lambda: self.choose(
                        "Semantic changes",
                        [
                            (
                                change(c),
                                partial(
                                    self.read,
                                    c.location,
                                    [change(c), c.impact, *c.affected],
                                ),
                            )
                            for c in d.changes
                        ],
                        True,
                    ),
                )
            )
        if d.fresh:
            rows.append(("New issues", partial(self.members, d.fresh)))
        rows.extend(
            [
                ("Review diagnostics", self.report_menu),
                ("Edit again", partial(self.edit, d.link)),
                ("Restore backup" if d.restore else "Apply changes", self.apply_menu),
                ("Discard draft", self.discard),
            ]
        )
        if not d.restore:
            rows.append(("Try temporarily", self.try_menu))
        self.choose("Review", rows)

    def raw(self):
        self.read(
            "Unified diff   ·   " + self.draft.link.name, self.draft.diff.splitlines()
        )

    def apply_menu(self):
        d = self.draft
        verb = "RESTORE" if d.restore else "APPLY"
        self.note(f"{verb} → {compact_path(d.path)}", "warning")
        for f in d.fresh:
            if f.severity == "ERROR":
                self.note(describe(f), "error")

        def accept(value):
            if value != verb:
                self.note("Confirmation cancelled")
                self.review()
                return

            def complete(path):
                self.draft = self.base = None
                self.home()
                self.note(
                    ("Restored from " if d.restore else "Applied · backup ")
                    + compact_path(path),
                    "success",
                )

            self.start("Saving reviewed bytes", d.commit, complete, write=True)

        self.confirm(
            "Replace " + d.path.name + "?",
            "Continue to confirmation",
            lambda: self.ask("Type " + verb + " to confirm", accept),
        )

    def discard(self, exit_after=False):
        def remove():
            self.draft = None
            self.home()
            self.note("Draft discarded", "muted")
            if exit_after:
                self.exit()

        self.confirm(
            "Unsaved draft",
            "Discard and exit" if exit_after else "Discard draft",
            remove,
        )

    def leave(self):
        if self.live:
            return self.end_live(True)
        if self.draft:
            self.choose(
                "Unsaved draft",
                [
                    ("Cancel", self.back),
                    ("Review draft", self.review),
                    ("Discard and exit", partial(self.discard, True)),
                ],
            )
        elif self.settings.ui.confirm_exit:
            self.confirm("End session?", "Exit", self.exit)
        else:
            self.exit()

    def preview(self, historical=None):
        options = self.settings.preview
        if not options.enabled:
            self.note("Preview disabled in /settings", "warning")
            return
        draft = self.draft
        analysis = self.analysis

        if historical:
            self.note(
                "Regenerated from saved sources · current renderer and wallpaper. Historical pixels may differ.",
                "warning",
            )
            options = options.model_copy(
                update={"open_image": False, "display": "text", "keep_images": False}
            )

        def update(message):
            if self.job and not self.cancel_event.is_set():
                self.progress = self.clean(message)
                self.draw()

        def work():
            return session.render(
                (historical.old if historical.manual else historical.applied)
                if historical
                else analysis,
                draft,
                options,
                self.tmp.name,
                self.cancel_event,
                lambda msg: self.call_from_thread(update, msg),
                **(
                    {"prior": historical.old.cfg}
                    if historical and not historical.manual
                    else {}
                ),
            )

        def ready(result):
            if self.draft is not draft or self.analysis is not analysis:
                return
            view, notes = result
            # Historical evidence only. Never reuse a render as an availability check.
            if any(line.startswith("COMPOSITOR RENDERED") for line in notes):
                self.env[1] = "native host · rendered this session"
            elif any(line.startswith("Nested unavailable") for line in notes):
                self.env[1] = "last preview · simulation fallback"
            image = view.with_suffix(".png")
            pair = (
                [
                    view.with_name("preview-" + part + ".png")
                    for part in ("before", "after")
                ]
                if draft or (historical and not historical.manual)
                else None
            )
            for line in notes:
                if line.startswith(
                    (
                        "SIMULATED",
                        "COMPOSITOR",
                        "Not demonstrated",
                        "Nested unavailable",
                        "No visible",
                    )
                ):
                    self.note(line, "after")
            if options.keep_images:
                self.note(compact_path(view))

            def show(path):
                self.start(
                    "Opening local viewer",
                    lambda: viewer.open_viewer(path),
                    lambda _: self.note("Opened " + path.name),
                )

            def inline():
                with self.terminal():
                    ids = viewer.thumbnails(image, pair)
                    try:
                        if ids:
                            input("Enter to return ")
                    finally:
                        viewer.clear(ids)
                if not ids:
                    self.note(
                        "Kitty protocol unavailable. Open the file instead.", "warning"
                    )

            def save():
                def copy(path):
                    if Path(path).suffix != view.suffix:
                        raise ValueError("Choose an unused " + view.suffix + " path.")
                    self.start(
                        "Saving preview",
                        lambda: session.export(path, view.read_bytes()),
                        lambda _: self.note("Saved " + path, "success"),
                        write=True,
                    )

                self.ask("New " + view.suffix + " path", copy)

            rows = [
                ("Open HTML comparison" if pair else "Open image", partial(show, view))
            ]
            if pair:
                rows.extend(
                    [
                        ("View before", partial(show, pair[0])),
                        ("View after", partial(show, pair[1])),
                    ]
                )
            if options.display in {"auto", "inline"} and viewer.kitty():
                rows.insert(0, ("Show inline in Kitty", inline))
            rows.extend(
                [
                    ("Save " + view.suffix, save),
                    ("Rendering details", partial(self.read, "Preview", notes)),
                    (
                        "Return to review" if draft else "Return",
                        self.review if draft else self.back,
                    ),
                ]
            )
            self.choose(
                ("Regenerated · " if historical else "Preview ready · ")
                + next(
                    note
                    for note in notes
                    if note.startswith(("COMPOSITOR", "SIMULATED"))
                ),
                rows,
            )
            if options.display == "viewer" or options.open_image:
                show(view)

        self.start("Preparing isolated scene", work, ready)

    def backups(self, items):
        if not items:
            self.note("No unused backups for this configuration.")
            return

        def inspect(link, path):
            def ready(draft):
                if isinstance(draft, list):
                    self.read(path.name, draft)
                else:
                    self.review(draft)

            self.start(
                "Comparing backup",
                lambda: session.inspect_backup(self.base, link, path),
                ready,
            )

        self.choose(
            "Backups · newest first",
            [
                (f"{p.name}   {compact_path(link.parent)}", partial(inspect, link, p))
                for _, link, p in items
            ],
            True,
        )

    def doctor(self, result):
        lines = list(capabilities.inventory_lines(result))
        self.note("System diagnostics · " + str(result["Preview"]["Nested"]), "heading")
        self.read("System diagnostics", lines)

    def settings_menu(self):
        self.choose(
            "Settings",
            [(name, partial(self.category, name)) for name in preferences.SECTIONS],
        )

    def category(self, name):
        rows = []
        for key in preferences.SECTIONS[name]:
            value = preferences.options(self.settings, key)[0]
            if key == "ai.base_url":
                value = value or "provider default"
            label = key.split(".")[1].replace("_", " ").capitalize()
            rows.append(
                (
                    f"{label:<22} {value if value != '' else 'default'}",
                    partial(self.setting, key),
                )
            )
        if name == "AI":
            from .. import ai

            settings = self.settings.ai
            self.note(
                "Provider requests share selected values or rule metadata. Keep secrets out of requests.",
                "secondary",
            )
            provider = ai.get_provider(settings)
            self.note(
                f"AI {'enabled' if settings.enabled else 'disabled'} · {'configured' if provider.is_configured else 'incomplete'} · {settings.provider}"
            )
            if settings.enabled:

                def test():
                    self.start(
                        "Testing connection",
                        provider.test_connection,
                        lambda result: self.note(
                            result[1], "success" if result[0] else "warning"
                        ),
                    )

                def models(values):
                    if values:
                        self.choose(
                            "Local models",
                            [(n, partial(self.save, "ai.model", n)) for n in values],
                            True,
                        )
                    else:
                        self.note("No models found.")

                if provider.is_configured:
                    rows.append(("Test connection", test))
                if settings.provider in {"ollama", "openai-compatible"}:
                    rows.append(
                        (
                            "Discover loopback models",
                            lambda: self.start(
                                "Looking up local models",
                                lambda: ai.local_models(settings),
                                models,
                            ),
                        )
                    )
        self.choose(name, rows)

    def setting(self, key):
        value, default, choices = preferences.options(self.settings, key)
        if isinstance(value, bool):
            choices = (True, False)
        rows = [
            ("Midnight" if v == "tokyo-night" else str(v), partial(self.save, key, v))
            for v in choices
        ]
        if not choices:
            rows.append(
                (
                    "Edit value",
                    lambda: self.ask(key, partial(self.save, key), self.clean(value)),
                )
            )
        rows.append((f"Reset to default · {default}", partial(self.save, key, default)))
        if key in preferences.SECTIONS["Appearance"] and choices:
            self.choose(
                key + "   ·   Enter saves   Esc cancels",
                rows,
                kind="appearance setting",
            )
        else:
            self.choose(key + "   ·   " + str(value), rows)

    def save(self, key, value):
        def done(result):
            self.settings = result
            self.reset()
            self.appearance()
            self.note(
                "Saved "
                + key
                + (
                    " · next launch"
                    if key in {"ui.root", "ui.startup", "editor.command"}
                    else ""
                ),
                "success",
            )
            self.settings_menu()
            self.category(
                next(name for name, keys in preferences.SECTIONS.items() if key in keys)
            )

        self.start(
            "Saving setting",
            lambda: preferences.save(self.settings, key, value),
            done,
            write=True,
        )

    def request(self, text):
        if self.live:
            w = self.live.work
            revision = w.revision

            def prepare():
                draft = session.local_request(text, w.analysis, live=True)
                if not draft:
                    raise ValueError("Try set rounding to 12, /appearance or /options")
                w.adjust(*draft, revision)

            self.start("Checking draft", prepare, lambda _: self.execute("changes"))
            return
        if self.draft:
            self.blocked()
            return
        if not text:
            return
        if text.lower().startswith(("why", "explain", "show my")):
            if "monitor" in text.lower():
                self.execute("explain", "monitor")
            else:
                self.execute("warnings" if "bind" in text.lower() else "errors")
            return

        def proposal(result):
            draft, explanation = result
            self.note("AI proposal · unverified · " + explanation, "interactive")
            self.staged(draft)

        def send():
            self.start(
                "Requesting proposal",
                lambda: session.suggest(self.base, self.settings.ai, text),
                proposal,
            )

        def local(draft):
            if draft:
                self.staged(draft)
            elif self.settings.ai.enabled:
                self.confirm(
                    "Send request and supported values?",
                    "Send to " + self.settings.ai.provider,
                    send,
                )
            else:
                self.note(
                    "AI off · /model to configure. Try /edit, /fix or “set gaps to 20”.",
                    "warning",
                )

        def plan():
            self.start(
                "Checking local transformations",
                lambda: session.local_request(text, self.base),
                local,
            )

        self.ensure(plan)
