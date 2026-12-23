"""A small saved-draft editor. Buffer undo stays local to TextArea."""

import asyncio
import re
from typing import ClassVar

from rich.text import Text
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Input, Static, TextArea

from ..diagnostics import safe_text


class Source(TextArea):
    async def _on_paste(self, event):
        event.text = safe_text(event.text.replace("\r\n", "\n").replace("\r", "\n"))
        await super()._on_paste(event)

    def get_line(self, line_index):
        line = super().get_line(line_index)
        if not self.app.no_color and len(line.plain) < 4096:
            for match in re.finditer(
                r"(?P<comment>#.*|--.*)|(?<![\w.$:])(?P<name>[\w.$:]+)(?=\s*=)|(?P<number>\b(?:true|false|\d+\.?\d*)\b)",
                line.plain,
            ):
                role = {"comment": "muted", "name": "interactive", "number": "after"}[
                    match.lastgroup
                ]
                line.stylize(self.app.ink[role], *match.span())
        return line


class Editor(ModalScreen):
    BINDINGS: ClassVar = [
        Binding(key, action, priority=True)
        for key, action in (
            ("ctrl+s", "save"),
            ("escape", "close"),
            ("ctrl+f", "search"),
            ("ctrl+g", "line"),
        )
    ]
    DEFAULT_CSS = """
    Editor {padding: 1; background: $surface;}
    Editor Static {height: auto; max-height: 3;}
    Editor Source {height: 1fr;}
    """

    def __init__(self, work, file, line):
        super().__init__()
        self.work = work
        self.file = file
        self.saved = file.data
        self.line = line
        self.confirm = False

    def compose(self):
        self.titlebar = Static()
        yield self.titlebar
        self.area = Source(
            self.saved.decode(),
            show_line_numbers=True,
            tab_behavior="indent",
            soft_wrap=False,
        )
        yield self.area
        self.field = Input()
        yield self.field
        self.footer = Static()
        yield self.footer

    def on_mount(self):
        self.field.display = False
        self.area.focus()
        if self.line:
            self.area.move_cursor((self.line - 1, 0), center=True)
        self.status()

    def status(self, message=""):
        dirty = self.area.text.encode() != self.saved
        label = "Unsaved buffer" if dirty else "Temporary draft"
        self.titlebar.update(
            self.app.styled(
                f"{self.file.link.name}   ·   {label}    Ctrl+S Save   Ctrl+F Find   Ctrl+G Line   Esc Close",
                "interactive",
            )
        )
        errors = [
            f
            for f in self.work.analysis.subset("errors")
            if f.source == str(self.file.link)
        ]
        if not message and self.confirm:
            message = "Unsaved buffer · Esc again to discard, Ctrl+S to save draft"
        if errors and not message:
            f = errors[0]
            message = (
                f"Saved draft · {len(errors)} errors · L{f.line_number} {f.evidence}"
            )
        self.footer.update(
            Text(
                self.app.clean(
                    message
                    or "Ctrl+Z Undo   Ctrl+Y Redo   ·   Preview updates after saving"
                )
            )
        )

    def on_text_area_changed(self, event):
        event.stop()
        self.confirm = False
        self.status()

    async def action_save(self):
        if self.file.data != self.saved:
            self.status("Changed externally · close and reopen before editing")
            return
        data = self.area.text.encode()
        try:
            await asyncio.get_running_loop().run_in_executor(
                self.app.pool,
                self.work.save,
                {self.file.real: data},
                self.work.revision,
            )
            self.saved = data
            self.confirm = False
            self.status()
        except (ValueError, OSError, RuntimeError) as exc:
            self.status(str(exc))

    def action_close(self):
        if self.field.display:
            self.field.display = False
            self.area.focus()
        elif not self.confirm and self.area.text.encode() != self.saved:
            self.confirm = True
            self.status(
                "Unsaved buffer · Esc again to discard buffer, Ctrl+S to save draft"
            )
        else:
            self.dismiss()

    def action_line(self):
        self.action_search("Line")

    def action_search(self, title="Find"):
        self.field.placeholder = title
        self.field.value = ""
        self.field.display = True
        self.field.focus()

    def on_input_submitted(self, event):
        text = self.area.text
        if self.field.placeholder == "Line":
            if not re.fullmatch(r"[1-9]\d{0,6}", event.value):
                return
            location = (min(self.area.document.line_count, int(event.value)) - 1, 0)
        else:
            start = self.area.document.get_index_from_location(
                self.area.cursor_location
            )
            index = text.find(event.value, start + 1)
            if index < 0:
                index = text.find(event.value)
            if index < 0:
                self.status("No match")
                return
            location = self.area.document.get_location_from_index(index)
        self.area.move_cursor(location, center=True)
        self.action_close()


def open_editor(app, work, file, line=None):
    if safe_text(
        file.data.decode().replace("\r\n", "\n")
    ) != file.data.decode().replace("\r\n", "\n"):
        raise ValueError("Control characters · use the external draft editor")
    app.push_screen(Editor(work, file, line))
