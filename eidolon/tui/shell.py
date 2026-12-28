"""The persistent terminal, composer and short-lived keyboard choices."""

import asyncio
import os
import sys
import tempfile
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from importlib.metadata import version
from threading import Event
from typing import ClassVar

from rich.cells import set_cell_size
from rich.text import Text
from textual.app import App
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.widgets import RichLog, Static, TextArea

from .. import paths, report
from ..diagnostics import safe_text
from . import preferences, session
from .commands import COMMANDS, DRAFT, HOME, fuzzy

PLACEHOLDER = "Type a request or / for commands"
KEYS = {
    "left": "left",
    "right": "right",
    "up": "up",
    "down": "down",
    "enter": "submit",
    "escape": "back",
    "tab": "complete",
    "ctrl+c": "cancel",
    "ctrl+l": "clear",
    "ctrl+d": "leave",
    "ctrl+q": "leave",
    "ctrl+j": "newline",
    "ctrl+r": "recall",
    "ctrl+f": "find",
    "pageup": "previous",
    "pagedown": "next",
    "f1": "help",
    "question_mark": "question",
}


@dataclass
class Menu:
    title: str
    rows: list
    search: bool = False
    index: int = 0
    kind: str = ""


class Composer(TextArea):
    def check_consume_key(self, key, character=None):
        if key in {"r", "p", "space"} and self.app.check_action("adjust", (key,)):
            return False
        return super().check_consume_key(key, character)

    async def _on_paste(self, event):
        event.stop()
        event.prevent_default()
        event.text = safe_text(event.text.replace("\r\n", "\n").replace("\r", "\n"))[
            :16384
        ]
        await super()._on_paste(event)


class Shell(App):
    ENABLE_COMMAND_PALETTE = False
    BINDINGS: ClassVar = [
        Binding(k, f"key('{a}')", priority=True, show=False) for k, a in KEYS.items()
    ]
    CSS = """
    Screen { padding: 0 2; }
    #brand { height: 3; margin: 1 0; }
    #gap {height: 1fr;}
    #scroll, RichLog { height: 1fr; scrollbar-size: 1 1; }
    #scroll {height: auto;}
    #log, #menu, #state { height: auto; }
    #state { height: 1; }
    #menu { margin: 0 0 1 0; }
    Composer, Composer:focus { height: 3; border: none; border-left: thick $accent; padding: 1 1; scrollbar-size: 1 1; }
    .small #brand { margin: 0; }
    .small #menu { margin: 0; }
    .small Composer { padding: 0 1; }
    .small { padding: 0 1; }
    """

    def __init__(self, settings, path=None, editor=None, no_color=False):
        self.plain = no_color or "NO_COLOR" in os.environ
        super().__init__(ansi_color=True)
        self.settings = settings
        self.editor = editor
        self.path = path or settings.ui.root
        self.env = ("…", "checking host", "…")
        self.release = version("eidolon")
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.tmp = tempfile.TemporaryDirectory(
            dir=paths.sessions(), prefix="eidolon-ui-"
        )
        self.entries = deque(maxlen=200)
        self.history = deque(maxlen=100)
        self.position = 0
        self.stack = []
        self.rows = []
        self.prompt = None
        self.reader = None
        self.job = None
        self.base = None
        self.live = None
        self.launch_watch = False
        self.watch_root = self.watch_backend = None
        self.draft = None
        self.ignored = set()
        self.saved = set()
        self.palette = None
        self.blinking = False
        self.progress = ""
        self.ready = False
        self.small = False

    def compose(self):
        self.brand = Static(id="brand")
        yield self.brand
        self.scroll = VerticalScroll(id="scroll", can_focus=False)
        with self.scroll:
            self.logbox = Static(id="log")
            yield self.logbox
        self.viewer = RichLog(highlight=False, markup=False, min_width=1, wrap=False)
        self.viewer.can_focus = False
        yield self.viewer
        self.menu = Static(id="menu")
        yield self.menu
        self.gap = Static(id="gap")
        yield self.gap
        self.input = Composer(placeholder=PLACEHOLDER, highlight_cursor_line=False)
        yield self.input
        self.state = Static(id="state")
        yield self.state

    def on_mount(self):
        self.viewer.display = False
        self.input.cursor_blink = False
        self.input.focus()
        self.viewport = self.size
        self.ready = True
        self.appearance()
        self.home()
        self.set_interval(24, self.blink)
        self.start(
            "Discovering environment",
            lambda: session.discover(
                self.path,
                self.editor or self.settings.editor.command,
                self.settings.preview.gpu,
            ),
            self.discovered,
        )

    def discovered(self, result):
        self.path, *self.env = result
        try:
            self.saved = preferences.acknowledgements()
        except OSError:
            self.note("Acknowledgements unavailable", "warning")
        self.header()
        if not self.path:
            self.note("Choose a root with /analyze PATH", "warning")
        if session.storage.journal().exists():
            self.note("Interrupted file transaction · inspect with /recover", "warning")
        if self.launch_watch:
            self.launch_watch = False
            self.execute("watch")
            return
        if self.settings.ui.startup == "check" and self.path:
            self.execute("check")
        if self.settings.ui.startup == "composer":
            self.reset()

    def appearance(self):
        ui = self.settings.ui
        self.no_color = self.plain or ui.theme == "mono" or ui.color == "mono"
        self.theme = {"native": "ansi-dark", "light": "textual-light"}.get(
            ui.theme, "tokyo-night"
        )
        self.ink = dict(zip(report.ROLES, report.PALETTES[ui.theme].split()))
        native = ui.theme == "native" or self.no_color
        self.screen.styles.background = (
            "ansi_default"
            if native
            else "#f7f8fd"
            if ui.theme == "light"
            else "#191b26"
        )
        self.selection = (
            "ansi_blue" if native else "#dfe6fb" if ui.theme == "light" else "#292E42"
        )
        self.input.styles.background = self.selection
        self.input.styles.border_left = (
            "thick",
            "ansi_magenta" if native else self.ink["interactive"],
        )
        self.input.styles.color = "ansi_default" if native else self.ink["text"]
        from rich.color import ColorSystem

        if not hasattr(self, "auto_color"):
            self.auto_color = self.console.color_system
        mode = self.auto_color if ui.color in {"auto", "mono"} else ui.color
        self.console._color_system = {
            "truecolor": ColorSystem.TRUECOLOR,
            "256": ColorSystem.EIGHT_BIT,
            "ansi": ColorSystem.STANDARD,
            "standard": ColorSystem.STANDARD,
        }.get(mode, ColorSystem.TRUECOLOR)
        self.header()
        self.replay()

    def clean(self, value):
        return session.clean(value, self.settings.ai.api_key_env)

    def styled(self, value, role="text", bold=False):
        return Text(self.clean(value), style=("bold " if bold else "") + self.ink[role])

    def blink(self):
        menu = self.active()
        if (
            self.settings.ui.animations
            and self.settings.ui.mascot
            and menu
            and menu.kind == "home"
            and not self.job
        ):
            self.blinking = True
            self.header()

            def reopen():
                self.blinking = False
                self.header()

            self.set_timer(0.14, reopen)

    def header(self):
        if not self.ready:
            return
        ui = self.settings.ui
        mascot = (
            [" ╭───╮  ", " │- -│  " if self.blinking else " │• •│  ", " ╰╮╭╮╯  "]
            if sys.__stdout__.encoding and "utf" in sys.__stdout__.encoding.lower()
            else [" .---.  ", " |o o|  ", " '-^-'  "]
        )
        if not ui.mascot:
            mascot = [""] * 3
        ver, backend, editor = self.env
        root = report.compact_path(self.path) if self.path else "No root selected"
        lang = (
            ("Lua" if str(self.path).endswith(".lua") else "Hyprlang")
            if self.path
            else ""
        )
        lines = [
            f"EIDOLON  {self.release}    Hyprland {ver}  ·  {lang}",
            root,
            f"{backend}  ·  {editor}  ·  AI {self.settings.ai.provider if self.settings.ai.enabled else 'off'}",
        ]
        if self.live:
            lines[2] = self.live_status()
        text = Text(no_wrap=True, overflow="ellipsis")
        for i, (ghost, line) in enumerate(zip(mascot, lines)):
            text.append(self.styled(ghost, "interactive", True))
            room = max(10, self.viewport.width - (2 if self.small else 4) - len(ghost))
            line = set_cell_size(line, room - 1) + "…" if len(line) > room else line
            text.append(
                self.styled(line, ["interactive", "text", "secondary"][i], i == 0)
            )
            if i < 2:
                text.append("\n")
        self.brand.update(text)

    def on_resize(self, event):
        if self.ready:
            self.viewport = event.size
            self.small = event.size.height < 25 or event.size.width < 70
            self.screen.set_class(self.small, "small")
            self.header()
            self.draw()
            self.call_after_refresh(self.scroll.scroll_end, animate=False)

    def note(self, value, role="text"):
        self.entries.append((self.clean(str(value)[:4096]), role))
        self.replay()

    def replay(self):
        body = Text()
        for value, role in self.entries:
            body.append(value + "\n", self.ink[role])
        self.logbox.update(body)
        self.scroll.scroll_end(animate=False, immediate=False)

    def fill(self, text=""):
        if text != self.input.text:
            self.input.load_text(text)
        self.input.move_cursor(self.input.document.end)
        self.input.focus()

    def reset(self):
        self.stack.clear()
        self.prompt = None
        self.palette = None
        self.reader = None
        self.viewer.display = False
        self.viewer.clear()
        self.scroll.display = True
        self.fill()
        self.draw()

    def home(self):
        self.reset()
        names = (["review"] if self.draft else []) + HOME
        self.choose(
            "What would you like to do?",
            [(f"{COMMANDS[n]:<34}/{n}", lambda n=n: self.execute(n)) for n in names],
            kind="home",
        )

    def choose(self, title, rows, search=False, kind=""):
        self.stack.append(Menu(title, rows, search, kind=kind))
        self.call_after_refresh(self.scroll.scroll_end, animate=False)
        self.fill()
        self.draw()

    def ask(self, title, callback, initial=""):
        self.prompt = (title, callback)
        self.fill(initial)
        self.draw()

    def confirm(self, title, label, callback):
        self.choose(title, [("Cancel", self.back), (label, callback)], kind="confirm")

    def back(self):
        if self.prompt:
            self.prompt = None
        elif self.reader is not None:
            self.reader = None
            self.viewer.clear()
            self.viewer.display = False
            self.scroll.display = True
        elif self.palette or self.input.text:
            self.palette = None
        elif self.stack:
            self.stack.pop()
        elif self.live:
            self.live_menu()
        elif self.draft:
            self.review()
        else:
            self.home()
        self.fill()
        self.draw()

    def read(self, title, lines):
        self.reader = [self.clean(line) for line in lines]
        self.match = -1
        self.viewer.clear()
        self.viewer.display = True
        self.scroll.display = False
        self.viewer_title = title
        for line in self.reader:
            role = {"-": "error", "+": "success", "@": "after"}.get(line[:1], "text")
            self.viewer.write(self.styled(line, role), scroll_end=False)
        self.viewer.scroll_home(animate=False)
        self.fill()
        self.draw()

    def find(self, query):
        for i in range(len(self.reader)):
            idx = (self.match + 1 + i) % len(self.reader)
            if query.lower() in self.reader[idx].lower():
                self.match = idx
                self.viewer.scroll_to(x=0, y=idx, animate=False)
                self.viewer_title = f"Match at line {idx + 1} · {self.reader[idx]}"
                self.draw()
                return
        self.viewer_title = "No match · Ctrl+F to search"
        self.draw()

    def on_text_area_changed(self, event):
        text = self.input.text
        if self.reader is not None and not self.prompt and text.startswith("/"):
            self.reader = None
            self.viewer.clear()
            self.viewer.display = False
            self.scroll.display = True
        self.palette = None
        if (
            not self.prompt
            and self.reader is None
            and text.startswith("/")
            and not (
                self.position < len(self.history)
                and self.history[self.position] == text
            )
            and not any(x.isspace() for x in text)
        ):
            rows = [
                (f"/{name:<15}{hint}", lambda name=name: self.submit("/" + name))
                for name, hint in COMMANDS.items()
                if self.draft or self.live or name not in DRAFT
            ]
            self.palette = Menu("Commands", fuzzy(text[1:], rows), kind="palette")
        elif self.stack and self.stack[-1].search:
            self.stack[-1].index = 0
        self.draw()

    def active(self):
        if self.prompt or self.reader is not None:
            return None
        if self.palette:
            return self.palette
        if self.stack and (
            not self.input.text
            or (self.stack[-1].search and not self.input.text.startswith("/"))
        ):
            return self.stack[-1]

    def draw(self):
        if not self.ready:
            return
        width = max(15, self.viewport.width - (2 if self.small else 4))
        self.input.styles.height = min(4, self.input.document.line_count) + (
            0 if self.small else 2
        )
        placeholder = PLACEHOLDER
        menu = self.active()
        self.rows = []
        info = Text(no_wrap=True, overflow="ellipsis")
        hints = "↑↓ History   / Commands   F1 Help   Ctrl+D Exit"
        if self.prompt:
            info.append(self.styled(self.prompt[0], "after"))
            hints = "Enter Accept   Esc Cancel"
            placeholder = "Enter a value"
        elif self.reader is not None:
            placeholder = "Esc to return · Ctrl+F to search"
            info.append(self.styled(self.viewer_title, "after"))
            hints = "↑↓ ←→ Scroll   Ctrl+F Find   Esc Back"
        elif menu:
            self.rows = fuzzy(self.input.text, menu.rows) if menu.search else menu.rows
            if menu.search:
                placeholder = "Filter choices or / for commands"
            n = len(self.rows)
            menu.index = min(menu.index, max(0, n - 1))
            limit = max(2, min(12, self.viewport.height - (12 if self.small else 16)))
            if menu.kind == "home":
                limit = max(limit, min(9, self.viewport.height - 10))
            offset = max(0, min(menu.index - limit // 2, n - limit))
            suffix = f"   {menu.index + 1}/{n}" if n > limit else ""
            title = self.clean(menu.title).replace("\n", " ")
            info.append(
                self.styled(
                    set_cell_size(title, width - len(suffix) - 1).rstrip() + suffix,
                    "after",
                    True,
                )
            )
            if menu.kind == "channels" and not self.no_color:
                for color in self.swatches:
                    if color.startswith("#"):
                        pos = info.plain.find("▉ " + color)
                        if pos >= 0:
                            info.stylize(color[:7], pos, pos + 1)
            if not n:
                info.append("\n  No matches")
            for i, (label, _) in enumerate(self.rows[offset : offset + limit], offset):
                selected = i == menu.index
                line = self.clean(label).replace("\n", " ").expandtabs(2)
                if len(line) > width - 4:
                    line = line[: width - 5] + "…"
                item = self.styled(
                    set_cell_size((" ›  " if selected else "    ") + line, width),
                    "interactive" if selected else "text",
                    selected,
                )
                if selected:
                    item.stylize(
                        "on "
                        + ("blue" if self.selection == "ansi_blue" else self.selection)
                    )
                info.append("\n")
                info.append(item)
            hints = (
                "↑↓ Move   Enter Select   Esc Back   F1 Help"
                if menu.kind != "palette"
                else "↑↓ Move   Tab Complete   Enter Run   Esc Close"
            )
        if menu and menu.kind in {"appearance", "channels"}:
            hints = (
                "←→ Adjust  R Reset  P Compare  Enter Edit  Esc Back"
                if width < 75
                else "←→ Adjust   Shift Large   R Reset   P Compare   Enter Edit   Esc Back"
            )
        if menu and menu.kind == "home" and width >= 70 and self.rows:
            name = self.rows[menu.index][0].split("/")[-1]
            placeholder = {
                "watch": "Edit private drafts with a live preview",
                "edit": "Open one temporary copy in your editor",
                "history": "Compare and restore local backups",
                "preview": "Render a single isolated scene",
            }.get(name, PLACEHOLDER)
        self.input.placeholder = placeholder
        self.gap.display = self.reader is None
        self.scroll.styles.max_height = max(
            1,
            self.viewport.height
            - (6 if self.small else 11)
            - min(3, self.input.document.line_count - 1)
            - (info.plain.count("\n") + 1 if info else 0),
        )
        self.menu.styles.height = info.plain.count("\n") + 1
        self.menu.display = bool(info)
        self.menu.update(info)
        prefix = "DRAFT  " if self.draft else ""
        if getattr(self, "trial_tx", None):
            from ..trial import remaining

            prefix = f"Temporary {remaining(self.trial_tx)}s · /confirm or /rollback  "
        self.state.update(
            self.styled(
                prefix
                + (
                    self.progress + (" · Ctrl+C Cancel" if self.cancel_event else "")
                    if self.progress
                    else hints
                ),
                "warning" if prefix else "secondary",
            )
        )

    def action_key(self, key):
        try:
            self.handle(key)
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - keep the terminal usable
            self.failure(exc)

    def failure(self, exc):
        if isinstance(exc, UnicodeError):
            message = "Invalid UTF-8 configuration"
        elif isinstance(exc, (ValueError, OSError, RuntimeError)):
            message = str(exc)
        else:
            message = f"{type(exc).__name__} · Operation stopped"
        self.note(message, "error")

    def navigate(self, key, menu):
        step = 1 if key == "down" else -1
        if menu and self.rows and key != "recall":
            menu.index = (menu.index + step) % len(self.rows)
            self.draw()
        elif "\n" in self.input.text or self.prompt:
            if key != "recall":
                getattr(self.input, "action_cursor_" + key)()
        elif self.history:
            self.position = min(len(self.history), max(0, self.position + step))
            self.fill(
                self.history[self.position]
                if self.position < len(self.history)
                else ""
            )

    def handle(self, key):
        text = self.input.text
        if key == "question":
            if self.prompt or text or self.job:
                self.input.insert("?")
                return
            key = "help"
        if key == "cancel" and self.job:
            if self.cancel_event:
                self.cancel_event.set()
                self.progress = "Cancelling"
                self.draw()
            return
        if key == "clear":
            self.entries.clear()
            self.replay()
            return
        if key == "back" or key == "cancel":
            self.back()
            return
        if key == "leave" and self.prompt:
            self.back()
            return
        if key == "leave":
            if text:
                self.input.action_delete_right()
            elif not self.job:
                if self.reader is not None:
                    self.back()
                self.leave()
            return
        if key == "help" and not self.prompt and not self.job:
            self.submit("/help")
            return
        if key in {"previous", "next"}:
            area = self.viewer if self.reader is not None else self.scroll
            (area.scroll_page_up if key == "previous" else area.scroll_page_down)(
                animate=False
            )
            return
        if key in {"left", "right"} and (self.reader is None or self.prompt):
            getattr(self.input, "action_cursor_" + key)()
            return
        if key == "newline":
            self.input.insert("\n")
            return
        if self.reader is not None and not self.prompt:
            if key == "submit" and text.startswith("/"):
                self.submit(text.strip())
            elif key == "find":
                self.ask("Search · Enter cycles matches", self.find)
            elif key == "submit" and self.match >= 0:
                self.find(self.query_text)
            elif key in {"up", "down", "left", "right"}:
                getattr(self.viewer, "scroll_" + key)(animate=False)
            return
        menu = self.active()
        if key in {"up", "down", "recall"}:
            self.navigate(key, menu)
            return
        if key == "complete":
            if self.palette and self.rows:
                self.fill(self.rows[menu.index][0].split()[0] + " ")
            return
        if key != "submit" or self.job:
            return
        if self.prompt:
            _, callback = self.prompt
            self.prompt = None
            if self.reader is not None:
                self.query_text = text
            self.fill()
            self.draw()
            callback(text.strip())
        elif menu and self.rows:
            self.rows[menu.index][1]()
        elif text.strip() and not (menu and menu.search):
            self.submit(text.strip())

    def submit(self, text):
        command, _, arg = text.partition(" ")
        if text.startswith("/"):
            name = command[1:]
            if name not in COMMANDS:
                self.reset()
                self.note("Unknown command · /help", "warning")
                return
            self.history.append(command)
            self.position = len(self.history)
            self.execute(name, arg.strip())
        else:
            self.reset()
            self.note("›  Configuration request", "interactive")
            self.request(text)

    def start(self, label, work, done, write=False):
        if self.job:
            return
        self.cancel_event = None if write else Event()
        self.progress = label
        initial_text = self.input.text
        self.draw()

        async def run():
            try:
                result = await asyncio.get_running_loop().run_in_executor(
                    self.pool, work
                )
            except Exception as exc:  # noqa: BLE001 - report worker failures safely
                result = exc
            cancelled = self.cancel_event and self.cancel_event.is_set()
            self.job = None
            self.progress = ""
            if cancelled:
                self.note("Cancelled", "muted")
            elif isinstance(result, Exception):
                self.failure(result)
            else:
                try:
                    pending = self.input.text
                    done(result)
                    if (
                        pending
                        and pending != initial_text
                        and not self.input.text
                        and not self.prompt
                    ):
                        self.fill(pending)
                except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - keep the terminal usable
                    self.failure(exc)
            self.draw()

        self.job = asyncio.create_task(run())

    async def on_unmount(self):
        self.ready = False
        if self.job:
            if self.cancel_event:
                self.cancel_event.set()
            await self.job
        if self.live:
            self.close_live()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.tmp.cleanup()

    @contextmanager
    def terminal(self):
        # Textual resumes after the suspend context exits normally.
        error = None
        with self.suspend():
            try:
                yield
            except BaseException as exc:  # noqa: BLE001 - re-raised after resume
                error = exc
        if error:
            raise error
