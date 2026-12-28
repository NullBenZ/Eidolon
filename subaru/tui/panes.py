"""Compose the selected row's detail in the cells left by the list."""

import os
from functools import lru_cache
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.text import Text

from .art import fit


def combine(app, menu, primary, width, height):
    side = width >= 94
    left = min(52, width * 2 // 5) if menu.kind != "compare" else 32
    room = width - left - 4 if side else width
    rows = list(primary.split("\n", allow_blank=True))
    available = height if side else height - len(rows) - 1
    if available < 2:
        return primary
    details = menu.detail(app.rows[menu.index][1], room, available)
    right = []
    for i, line in enumerate(details):
        if i >= available:
            break
        if isinstance(line, Text):
            right.append(line)
        else:
            right.append(
                app.styled(
                    fit(app.clean(line).replace("\n", " "), room),
                    "heading" if not i else "text",
                    not i,
                )
            )
    if app.pictures:
        offset = 0 if side else len(rows) + 1
        app.pictures = [
            (x + width - room, y + offset, w, h, png)
            for x, y, w, h, png in app.pictures
        ]
    if not side:
        return Text("\n").join([*rows, Text(), *right[:available]])
    body = Text(no_wrap=True, overflow="crop")
    for i in range(min(height, max(len(rows), len(right)))):
        if i:
            body.append("\n")
        line = rows[i] if i < len(rows) else Text()
        if line.cell_len > left:
            line.rstrip()
            line.truncate(left, overflow="ellipsis")
        line.pad_right(left - line.cell_len)
        body.append(line)
        body.append("  │ ", app.ink["muted"])
        if i < len(right):
            body.append(right[i])
    return body


def finding(analysis, f):
    peers = analysis.index.related(f)
    item = analysis.index.items.get(f.ordinal)
    yield {"HYP-005": "Missing executable", "HYP-001": "Repeated shortcut"}.get(
        f.rule_id, f.title
    )
    yield f"{f.severity.value}   ·   {f.label.value}   ·   {f.rule_id}"
    yield f"{Path(f.source).name}:{f.line_number}"
    if hasattr(item, "key"):
        yield f"{item.mods} + {item.key}    {item.submap or 'default map'}"
    yield ""
    yield f.evidence
    if peers:
        yield analysis.index.binding_note(f)
        yield "Registration order · static"
        for n, b in enumerate(peers, 1):
            yield f"{n}   {Path(b.file).name}:{b.line_number}   {b.variant}   {b.dispatcher}"
        yield "Compare observable actions with coverage --live"
    elif f.recommendation:
        yield f.recommendation
    if f.rule_id == "HYP-005":
        yield "Arguments need manual review. No packages are installed."


def graph(work, file):
    a = work.analysis
    name = str(file.link)
    yield file.link.name
    yield "Root" if file.link == work.root else "Included source"
    yield name
    if file.link != file.real:
        yield "Target   " + str(file.real)
    if not os.access(file.real, os.W_OK):
        yield "Read only"
    for source, children in a.cfg.graph.items():
        for child in children:
            if child == name:
                yield "Used by   " + Path(source).name
            if source == name:
                yield ("Includes   " if child in a.cfg.files else "Missing   ") + child
    for f in a.findings:
        if f.source == name:
            yield f"{f.severity.value}   {f.line_number}   {f.title}"


@lru_cache(maxsize=4)
def thumbnail(image, width, height, ratio):
    """Two pixels per text cell. Cache only the small, already downsampled frames."""
    from PIL import Image

    size, pixels, _ = image
    source = Image.frombytes("RGB", size, pixels)
    scale = min(width / source.width, height * ratio / source.height)
    w, h = max(1, int(source.width * scale)), max(1, int(source.height * scale / ratio))
    bitmap = source.resize((w, h * 2))
    rows = []
    for y in range(h):
        row = Text()
        for x in range(w):
            top = bitmap.getpixel((x, y * 2))
            bottom = bitmap.getpixel((x, y * 2 + 1))
            row.append(
                "▀", "#{:02x}{:02x}{:02x} on #{:02x}{:02x}{:02x}".format(*top, *bottom)
            )
        rows.append(row)
    return rows


def cell_ratio():
    import fcntl
    import struct
    import termios

    try:
        rows, cols, x, y = struct.unpack(
            "HHHH", fcntl.ioctl(1, termios.TIOCGWINSZ, bytes(8))
        )
        if x and rows and 1 <= (ratio := y * cols / (x * rows)) <= 4:
            return ratio
    except OSError:
        pass
    return 2


def appearance(app, width, height):
    live = app.live
    index = app.active().index
    if app.active().kind == "appearance" and index < len(app.keys_live):
        key = app.keys_live[index]
        value = (
            app.pending[2]
            if app.pending
            else app.analysis.cfg.effective.get(key, "absent")
        )
        yield f"{key}   {live.work.base.cfg.effective.get(key, 'absent')} → {value}"
    else:
        yield "Appearance"
    yield f"{live.backend} · {live.state} · " + (
        "Previous frame"
        if app.pending or live.current != live.work.revision and live.frames
        else f"revision {live.work.revision}"
    )
    yield "Draft only. Your desktop is unchanged."
    pair = live.samples
    if (
        pair
        and not app.no_color
        and height >= 8
        and app.settings.preview.display != "text"
    ):
        before, after = pair
        side = width >= 52 and before and app.viewport.width >= 110
        mode = getattr(app, "picture", "both")
        if mode != "both":
            side = False
        pane = (width - 3) // 2 if side else width
        ratio = cell_ratio()

        def picture(image, x=0):
            rows = thumbnail(image, pane, height - 6, ratio)
            if image[2]:
                app.pictures.append((x, 4, rows[0].cell_len, len(rows), image[2]))
            return rows

        if side:
            yield set_cell_size("BEFORE", pane + 3) + "DRAFT"
            left = picture(before)
            right = picture(after, pane + 3)
            for i in range(max(len(left), len(right))):
                line = left[i].copy() if i < len(left) else Text()
                line.pad_right(pane + 3 - cell_len(line.plain))
                if i < len(right):
                    line.append(right[i])
                yield line
        else:
            original = before and mode == "before"
            yield "BEFORE" if original else "DRAFT"
            yield from picture(before if original else after)
    if live.detail:
        yield live.detail
    yield "P   Inspect comparison     /refresh   Retry"
