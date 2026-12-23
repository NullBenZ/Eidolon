"""Opt-in GPU acceptance test. Every edit, backup and restore uses this fixture."""

import argparse
import os
import statistics
import tempfile
import time
from pathlib import Path

from PIL import Image, ImageChops

from eidolon import storage
from eidolon.live import Live
from eidolon.settings import Preview
from eidolon.workspace import Workspace


def verify(folder, repeat, window):
    os.environ["XDG_STATE_HOME"] = str(folder)
    root = folder / "hyprland.conf"
    style = folder / "decoration.conf"
    root.write_text(
        "monitor=,1280x800,0x0,1\n$gap=5\ngeneral:gaps_out=5\ngeneral:gaps_in=$gap\n"
        "general:border_size=2\ngeneral:col.active_border=rgb(7788dd)\n"
        "source=decoration.conf\nbind=SUPER,T,exec,kitty\n"
    )
    style.write_text(
        "decoration:rounding=0\ndecoration:blur:enabled=false\n"
        "decoration:inactive_opacity=1\ndecoration:shadow:range=$gap\n"
    )
    w = Workspace(root, root)
    a, b = w.files[root].draft, w.files[style].draft
    p = Live(w, Preview(backend="nested", live_window=window))
    samples = []

    def until(condition):
        deadline = time.monotonic() + 20
        while not condition():
            if p.state == "Failed" or time.monotonic() > deadline:
                raise RuntimeError(p.status)
            time.sleep(0.005)

    def image():
        with Image.open(p.folder / "Draft.png") as frame:
            return frame.convert("RGB")

    def save(path, old, new, visible=True, invalid=False):
        before = image()
        revision, count = w.revision, p.frames
        text = path.read_text()
        assert old in text
        path.write_text(text.replace(old, new))
        until(
            lambda: (
                w.revision > revision
                and (p.state == "Invalid draft" if invalid else p.current == w.revision)
            )
        )
        assert p.scene.identity == identity
        assert p.frames == count + int(visible)
        assert bool(ImageChops.difference(before, image()).getbbox()) == visible
        if visible:
            samples.append(p.latency * 1000)

    p.thread.start()
    try:
        until(lambda: p.current == 0)
        identity = p.scene.identity
        print(f"Cold frame {p.latency:.2f} s")
        save(a, "out=5", "out=20")
        save(a, "out=20", "out=40")
        save(b, "rounding=0", "rounding=16")
        save(a, "size=2", "size=6")
        save(a, "7788dd", "ff8844")
        save(b, "false", "true")
        save(b, "opacity=1", "opacity=0.7")
        save(a, "$gap=5", "$gap=12")
        save(b, "opacity=0.7", "opacity=2", False, True)
        save(b, "opacity=2", "opacity=0.8")
        save(a, "SUPER,T", "SUPER,W", False)
        count = p.frames
        text = a.read_text()
        for i in range(21, 37):
            a.write_text(text.replace("out=40", f"out={i}"))
        until(lambda: p.frames > count)
        assert (
            p.frames == count + 1
            and w.analysis.cfg.effective["general.gaps_out"] == "36"
        )
        save(b, "rounding=16", "rounding=10")
        for redo in (False, True):
            w.undo(redo)
            until(lambda: p.current == w.revision)
        for i in range(repeat):
            save(a, f"out={36 + i % 2}", f"out={37 - i % 2}")
        revision, _, _, diffs = w.review()
        assert len(diffs) == 2 and all(
            f.real.read_bytes() == f.original for f in w.modified
        )
        assert p.scene.identity == identity
        proc = p.scene.proc
        w.commit(revision)
        for file in w.modified:
            assert file.real.read_bytes() == file.data
            storage.undo(file.link)
            assert file.real.read_bytes() == file.original
    finally:
        p.close()
        w.temp.cleanup()
    assert proc.poll() is not None
    print(
        f"{p.frames} frames · one child · {len(samples)} warm saves to PNG · "
        f"median {statistics.median(samples):.0f} ms · p95 {sorted(samples)[int(0.95 * len(samples))]:.0f} ms"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, default=10)
    parser.add_argument("--window", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="eidolon-live-test-") as tmp:
        verify(Path(tmp), args.repeat, args.window)
