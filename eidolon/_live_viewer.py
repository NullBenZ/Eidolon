"""GTK companion. Runs in system Python, outside the compositor sandbox."""

import json
import os
import sys
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk

folder = Path(sys.argv[1])
window = Gtk.Window(title="Eidolon  ·  Live preview")
window.set_default_size(900, 590)
box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
window.add(box)
bar = Gtk.Box(spacing=6, margin=6)
box.pack_start(bar, False, False, 0)
canvas = Gtk.DrawingArea()
box.pack_start(canvas, True, True, 0)
status = Gtk.Label(xalign=0, margin=6, ellipsize=3)
box.pack_start(status, False, False, 0)
images: dict = {}
mode = "Draft"
pending = b""


def draw(widget, cr):
    w, h = widget.get_allocated_width(), widget.get_allocated_height()
    labels = ["Original", "Draft"] if mode == "Compare" else [mode]
    width = w / len(labels)
    cr.set_source_rgb(0.07, 0.08, 0.11)
    cr.paint()
    for i, key in enumerate(labels):
        pic = images.get(key)
        if not pic:
            continue
        a, b = pic.get_width(), pic.get_height()
        scale = min(width / a, h / b) if fit.get_active() else 1
        cr.save()
        cr.rectangle(i * width, 0, width, h)
        cr.clip()
        cr.translate(i * width + (width - a * scale) / 2, (h - b * scale) / 2)
        cr.scale(scale, scale)
        Gdk.cairo_set_source_pixbuf(cr, pic, 0, 0)
        cr.paint()
        cr.restore()


def select(name):
    global mode
    mode = name
    window.set_title("Eidolon  ·  " + name)
    canvas.queue_draw()


# A hidden Wayland surface may not paint for many revisions. Keep one
# pending acknowledgement so a covered window cannot accumulate callbacks.
painting = None


def painted(clock):
    global painting
    if painting is not None:
        print(painting, time.monotonic(), flush=True)
        painting = None


def receive(fd, condition):
    global pending, painting
    data = os.read(fd, 8192)
    if not data:
        Gtk.main_quit()
        return False
    pending += data
    while b"\n" in pending:
        line, pending = pending.split(b"\n", 1)
        message = json.loads(line)
        if message.get("mode"):
            select(message["mode"])
        if "status" in message:
            status.set_text(message["status"])
            status.set_tooltip_text(message["status"])
        if "frame" in message:
            for name in ("Original", "Draft"):
                path = folder / (name + ".png")
                if path.exists() and (name == "Draft" or name not in images):
                    images[name] = GdkPixbuf.Pixbuf.new_from_file(str(path))
            print("decoded", message["frame"], time.monotonic(), flush=True)
            canvas.queue_draw()
            painting = message["frame"]
    return True


for name in ("Draft", "Original", "Compare", "Refresh", "Close"):
    button = Gtk.Button(label=name)
    bar.add(button)
    if name == "Refresh":
        button.connect("clicked", lambda *_: print("refresh", flush=True))
    elif name == "Close":
        button.connect("clicked", lambda *_: window.close())
    else:
        button.connect("clicked", lambda _, n=name: select(n))
fit = Gtk.CheckButton(label="Fit")
fit.set_active(True)
fit.connect("toggled", lambda *_: canvas.queue_draw())
bar.add(fit)
canvas.connect("draw", draw)
window.connect("destroy", Gtk.main_quit)
GLib.io_add_watch(0, GLib.IO_IN | GLib.IO_HUP, receive)
window.show_all()
canvas.get_frame_clock().connect("after-paint", painted)
Gtk.main()
