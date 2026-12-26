"""Synthetic GTK clients. Run only inside the preview PID and mount namespaces."""

import sys
from pathlib import Path
from typing import TYPE_CHECKING

import gi

if __name__ != "__main__" or not Path("/input/config.lua").is_file():
    raise RuntimeError("Requires the private Eidolon sandbox")
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GtkLayerShell", "0.1")
from gi.repository import Gdk, GdkPixbuf, GLib, Gtk
from gi.repository import GtkLayerShell as Layer
from PIL import Image, ImageOps

sys.path.insert(0, "/input")
if TYPE_CHECKING:
    from .scene import app
else:
    from scene import app

windows: list = []
background = Image.open("/input/wall.png")


def paint(window, cr, index):
    size = window.get_allocated_width(), window.get_allocated_height()
    if min(size) < 20:
        return True
    picture = (
        ImageOps.fit(background, size) if index < 0 else app(size, index, 1)
    ).convert("RGB")
    buffer = GdkPixbuf.Pixbuf.new_from_bytes(
        GLib.Bytes.new(picture.tobytes()),
        GdkPixbuf.Colorspace.RGB,
        False,
        8,
        *size,
        size[0] * 3,
    )
    Gdk.cairo_set_source_pixbuf(cr, buffer, 0, 0)
    cr.paint_with_alpha(0.84 if index == 1 else 1)
    return True


def create(index, monitor=None):
    w = Gtk.Window(title=["Workspace", "Terminal", "Files", "Background"][index])
    w.set_visual(w.get_screen().get_rgba_visual())
    w.set_app_paintable(True)
    w.set_decorated(False)
    if index < 0:
        Layer.init_for_window(w)
        if monitor is not None:
            Layer.set_monitor(w, monitor)
        Layer.set_namespace(w, "eidolon")
        Layer.set_layer(w, Layer.Layer.BACKGROUND)
        for edge in (
            Layer.Edge.TOP,
            Layer.Edge.LEFT,
            Layer.Edge.RIGHT,
            Layer.Edge.BOTTOM,
        ):
            Layer.set_anchor(w, edge, True)
    w.connect("draw", paint, index)
    windows.append(w)
    w.show_all()


def advance(channel, condition):
    index = sys.stdin.readline().strip()
    if not index:
        Gtk.main_quit()
        return False
    if index == "fullscreen":
        windows[-1].fullscreen()
    else:
        create(int(index))
    return True


display = Gdk.Display.get_default()
for i in range(display.get_n_monitors()):
    create(-1, display.get_monitor(i))
GLib.io_add_watch(sys.stdin, GLib.IO_IN, advance)
Gtk.main()
