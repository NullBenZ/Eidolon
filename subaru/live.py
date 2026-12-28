"""Event-driven preview. A single worker owns the scene, viewer and frame files."""

import ctypes
import io
import json
import os
import select
import struct
import subprocess
import tempfile
import threading
import time
from concurrent.futures import CancelledError
from pathlib import Path

from . import nested, paths, preview, visual
from .adapters.hyprland.values import validate
from .diagnostics import safe_text


def visual_state(analysis):
    cfg = analysis.cfg
    for item in cfg.settings:
        if item.overridden:
            continue
        location = f"{Path(item.file).name}:{item.line_number}"
        if not item.setting and not item.reason and item.file.endswith(".conf"):
            raise ValueError(f"{location} · unrecognized syntax")
        if item.problem:
            raise ValueError(f"{location} · {item.problem}")
        if item.reason and (
            item.reason.split(" · ")[0] in visual.NESTED
            or item.raw_line.lstrip().startswith("hl.config")
        ):
            raise ValueError(f"{location} · dynamic visual expression")
        if item.setting in visual.NESTED:
            if item.reason or item.unresolved:
                raise ValueError(f"{location} · unresolved {item.setting}")
            problem = validate(item.setting, item.effective, cfg.options)
            if problem:
                raise ValueError(f"{location} · {item.setting} · {problem}")
            try:
                visual.literal(item.setting, item.effective)
            except ValueError as exc:
                raise ValueError(f"{location} · {exc}") from exc
    layout = preview.screens(cfg, analysis.monitors)
    values = {
        k: visual.literal(k, v) for k, v in cfg.effective.items() if k in visual.NESTED
    }
    return layout, values, visual.rules(cfg)


# MODIFY, ATTRIB, CLOSE_WRITE, MOVE_FROM/TO, CREATE, DELETE, DELETE_SELF.
MASK = 0x7CE


def watch_folder(folder):
    # Linux inotify watches the directory, not the inode an editor replaces.
    libc = ctypes.CDLL(None)
    fd = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
    if fd >= 0:
        if libc.inotify_add_watch(fd, os.fsencode(folder), MASK) >= 0:
            return fd
        os.close(fd)
    return None


def watch_sources(fd, files):
    # Never watch whole trees. Only react to the recorded names in each
    # original directory, including both ends of a symlink.
    watched = {}
    if fd is not None:
        add = ctypes.CDLL(None).inotify_add_watch
        for file in files:
            for path in {file.link, file.real}:
                wd = add(fd, os.fsencode(path.parent), MASK)
                if wd >= 0:
                    watched.setdefault(wd, set()).add(os.fsencode(path.name))
    return watched


def relevant(fd, files, sources):
    data = os.read(fd, 65536)
    names = {os.fsencode(f.draft.name) for f in files}
    pos = 0
    while pos < len(data):
        wd, mask, _, length = struct.unpack_from("iIII", data, pos)
        pos += 16
        if mask & 0xC400 or data[pos : pos + length].rstrip(b"\0") in sources.get(
            wd, names
        ):
            return True
        pos += length
    return False


class Live:
    def __init__(self, workspace, options, notify=lambda: None):
        self.work = workspace
        self.options = options
        self.notify = notify
        self.stop = threading.Event()
        self.temp = tempfile.TemporaryDirectory(
            dir=paths.sessions(), prefix="subaru-frames-"
        )
        self.folder = Path(self.temp.name)
        self.reader, self.writer = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.thread = threading.Thread(target=self.run, name="subaru-preview")
        self.scene = self.viewer = self.last = self.background = None
        self.samples = None
        self.sample_cells = False
        self.inline_png = False
        self.original_sample = None
        self.backend = options.backend
        self.state = "Starting"
        self.detail = self.viewer_error = ""
        self.current = self.attempted = -1
        self.original_backend = ""
        self.frames = 0
        self.timings = {}
        self.latency = 0
        self.published = 0
        self.mode = "Draft"
        self.fallback = ""

    @property
    def status(self):
        stale = (
            " · previous frame"
            if self.frames and self.current != self.work.revision
            else ""
        )
        label = self.backend
        if self.original_backend and self.original_backend != self.backend:
            label += " (original " + self.original_backend + ")"
        return f"{label} · {self.state}{stale} · r{self.work.revision} · {self.detail}"

    def send(self, **message):
        if self.viewer:
            try:
                os.write(
                    self.viewer.stdin.fileno(), json.dumps(message).encode() + b"\n"
                )
            except (BrokenPipeError, BlockingIOError):
                self.viewer_error = "Viewer disconnected · reopen preview"

    def report(self, state, detail="", **message):
        self.state = state
        self.detail = safe_text(detail)[:280]
        self.send(status=self.status, **message)
        self.notify()

    def request(self, mode=None):
        if self.writer is None:
            return
        if mode:
            self.mode = mode
        try:
            os.write(self.writer, b"v" if mode else b"+")
        except BlockingIOError:
            pass

    def window(self):
        if not self.viewer:
            try:
                if not (os.getenv("WAYLAND_DISPLAY") or os.getenv("DISPLAY")):
                    raise ValueError("No graphical display")
                self.viewer = subprocess.Popen(
                    [
                        "/usr/bin/python3",
                        "-I",
                        str(Path(__file__).with_name("_live_viewer.py")),
                        str(self.folder),
                    ],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                os.set_blocking(self.viewer.stdin.fileno(), False)
                self.viewer_error = ""
            except (OSError, ValueError) as exc:
                self.viewer_error = str(exc)
        self.send(status=self.status, mode=self.mode, frame=self.current)
        self.notify()

    def close(self):
        if self.writer is None:
            return
        self.stop.set()
        self.request()
        if self.thread.ident:
            self.thread.join()
        os.close(self.reader)
        os.close(self.writer)
        self.writer = None
        self.temp.cleanup()

    def drop_scene(self):
        if self.scene:
            self.scene.close()
            self.scene = None

    def render(self, analysis, layout, rules):
        if self.background is None:
            self.background = preview.background_image(self.options.wallpaper)
        if self.options.backend in {"auto", "nested"}:
            for retry in range(3):
                try:
                    if self.scene and layout != getattr(
                        self.scene, "layout", [self.scene.screen]
                    ):
                        self.drop_scene()
                    if not self.scene:
                        self.scene = nested.LiveScene(
                            layout, self.background, self.options, self.stop
                        )
                    frame = self.scene.render(analysis.cfg.effective, rules)
                    self.timings.update(self.scene.timings)
                    self.fallback = ""
                    self.backend = "Nested"
                    return frame
                except (RuntimeError, OSError, ValueError) as exc:
                    self.drop_scene()
                    if retry == 2 or isinstance(exc, ValueError) or nested.missing():
                        if self.options.backend == "nested":
                            raise
                        self.fallback = str(exc)
                        self.report("Degraded", self.fallback)
                        break
                    self.report("Restarting", str(exc))
                    if self.stop.wait(0.2 * (2**retry)):
                        raise CancelledError()
        self.backend = "Simulated"
        image = preview.render(analysis.cfg, analysis.monitors, self.background, layout)
        data = io.BytesIO()
        image.save(data, "PNG", compress_level=1)
        return data.getvalue()

    def update(self, force=False, started=None):
        started = started or time.monotonic()
        w = self.work
        with w.lock:
            self.attempted = revision = w.revision
            analysis = w.analysis
            if w.problem:
                self.report("Stale", w.problem)
                return
        try:
            t = time.monotonic()
            state = visual_state(analysis)
            self.timings = {**w.timings, "effective": time.monotonic() - t}
        except ValueError as exc:
            self.report("Invalid draft", str(exc))
            return
        if not self.options.enabled:
            self.report("Disabled", "Enable preview in settings and restart /watch")
            return
        layout, values, rules = state
        changed, skipped = preview.changes(analysis.cfg, w.base.cfg)
        if state != self.last or force:
            self.report("Updating" if self.frames else "Starting")
            try:
                frame = self.render(analysis, layout, rules)
                if self.stop.is_set():
                    return
                sample = None
                if self.sample_cells:
                    from PIL import Image

                    with Image.open(io.BytesIO(frame)) as img:
                        img.thumbnail((192, 120))
                        # Reuse the immutable PNG only for local graphics. Bound the
                        # terminal write even on very large virtual desktops.
                        png = (
                            frame
                            if self.inline_png and len(frame) <= 512 * 1024
                            else None
                        )
                        sample = img.size, img.convert("RGB").tobytes(), png
                with w.lock:
                    if revision == 0 and not self.frames:
                        self.original_backend = self.backend
                        self.original_sample = sample
                        (self.folder / "Original.png").write_bytes(frame)
                    if revision != w.revision or any(
                        f.read() != f.data for f in w.files.values()
                    ):
                        self.report("Stale", "Newer save pending")
                        return
                    temp = self.folder / "next"
                    temp.write_bytes(frame)
                    temp.replace(self.folder / "Draft.png")
                    if sample:
                        self.samples = (self.original_sample, sample)
                    self.frames += 1
                    self.last = state
            except (RuntimeError, OSError, ValueError) as exc:
                self.report("Failed", str(exc))
                return
            self.published = time.monotonic()
            self.latency = self.published - started
            self.timings["total"] = self.latency
            message = {"frame": revision}
        else:
            message = {}
        self.current = revision
        if self.backend == "Simulated":
            skipped.update(
                preview.omitted_effects(
                    [w.base.cfg, analysis.cfg], changed, "SIMULATED"
                )
            )
        if "decoration.fullscreen_opacity" in changed:
            skipped.add("fullscreen opacity (tiled scene)")
        summary = ", ".join(
            f"{k} {analysis.cfg.effective.get(k, 'reset')}"
            for k in sorted(changed)
            if k in values
        )
        if skipped:
            summary += " · omitted " + ", ".join(sorted(skipped))
        if self.fallback:
            summary += " · nested unavailable: " + self.fallback
        self.report("Ready", f"{self.latency * 1000:.0f} ms · {summary}", **message)

    def viewer_reply(self):
        force = False
        reply = os.read(self.viewer.stdout.fileno(), 4096)
        if not reply:
            if self.viewer.wait():
                self.viewer_error = (
                    "GTK viewer unavailable · check system Python and display"
                )
            self.viewer.stdin.close()
            self.viewer.stdout.close()
            self.viewer = None
            self.notify()
        revision = str(self.current).encode() + b" "
        for line in reply.splitlines():
            if line == b"refresh":
                force = True
            elif line.startswith(b"decoded " + revision):
                self.timings["decoded"] = float(line.split()[2]) - self.published
            elif line.startswith(revision):
                self.timings["viewer"] = float(line.split()[1]) - self.published
        return force

    def run(self):
        fd = watch_folder(self.work.folder)
        try:
            if self.options.live_window and self.options.enabled:
                self.window()
            sources = watch_sources(fd, self.work.files.values())
            watched = len(self.work.files)
            self.update()
            while not self.stop.is_set():
                inputs = [self.reader]
                if fd is not None:
                    inputs.append(fd)
                if self.viewer:
                    inputs.append(self.viewer.stdout)
                if self.scene:
                    inputs.append(self.scene.proc.stdout)
                ready = select.select(inputs, [], [], None if fd is not None else 0.75)[
                    0
                ]
                if self.stop.is_set():
                    break
                force = False
                if self.viewer and self.viewer.stdout in ready:
                    force = self.viewer_reply()
                if self.scene and self.scene.proc.stdout in ready:
                    self.drop_scene()
                    self.report("Degraded", "Scene exited · refresh to retry")
                    self.last = None
                if self.reader in ready:
                    requests = os.read(self.reader, 65536)
                    if b"v" in requests:
                        self.window()
                    force |= b"+" in requests
                start = time.monotonic()
                event = fd in ready and relevant(fd, self.work.files.values(), sources)
                if event:
                    # Drain whole bursts, including atomic-renaming editors.
                    while select.select(
                        [fd, self.reader], [], [], self.options.debounce_ms / 1000
                    )[0] == [fd]:
                        relevant(fd, self.work.files.values(), sources)
                        if time.monotonic() - start > 1:
                            break
                if not (event or force or fd is None):
                    continue
                if self.stop.is_set():
                    break
                revision = self.work.revision
                if event:
                    self.report("Analyzing", "Checking saved draft")
                t = time.monotonic()
                try:
                    self.work.sync(force)
                    if len(self.work.files) != watched:
                        sources = watch_sources(fd, self.work.files.values())
                        watched = len(self.work.files)
                except (OSError, ValueError, RuntimeError) as exc:
                    self.report("Stale", str(exc))
                    continue
                if self.work.applied:
                    break
                if (
                    event
                    or force
                    or self.work.revision != revision
                    or self.work.revision != self.attempted
                ):
                    self.update(force, start)
                    self.timings["event"] = start
                    self.timings["debounce"] = t - start
        except CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001 - keep drafts usable on renderer failure
            self.report("Failed", str(exc))
        finally:
            self.drop_scene()
            if fd is not None:
                os.close(fd)
            if self.viewer:
                self.viewer.terminate()
                try:
                    self.viewer.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    self.viewer.kill()
                    self.viewer.wait()
                self.viewer.stdin.close()
                self.viewer.stdout.close()
            if self.stop.is_set():
                self.state = "Stopped"
