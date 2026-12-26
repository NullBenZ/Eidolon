"""Render one isolated state per PID namespace. The only output is grim's stdout."""

import io
import json
import math
import os
import select
import signal
import struct
import subprocess
import tempfile
import time
from pathlib import Path

from . import gpu, native
from .paths import sessions
from .visual import config


def missing():
    for name in ("bwrap", "Hyprland", "hyprctl", "grim", "python3"):
        if not os.access("/usr/bin/" + name, os.X_OK):
            return f"Install {name} in /usr/bin for nested rendering"
    if not os.access(native.host() / "host", os.X_OK):
        return "Build the private wlroots host with eidolon setup native"


def command(folder, screen, device, folder_host=None):
    device = gpu.validate(device)
    folder_host = folder_host or native.host()
    # A fresh /dev, network, PID namespace and runtime directory. Never mount
    # /run, the user's home, session bus, seat, input devices or KMS nodes.
    cmd = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--dev-bind",
        str(device),
        str(device),
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home",
        "--chdir",
        "/home",
        "--ro-bind",
        str(folder),
        "/input",
        "--ro-bind",
        str(folder_host),
        "/host",
    ]
    for name in ("/lib", "/lib64"):
        if Path(name).is_dir():
            cmd.extend(["--ro-bind", name, name])
    for path in (
        "/sys/devices",
        "/sys/dev/char",
        "/sys/class/drm",
        "/sys/bus/pci",
        "/etc/fonts",
    ):
        if Path(path).is_dir():
            cmd.extend(["--ro-bind", path, path])
    for k, v in {
        "PATH": "/usr/bin",
        "HOME": "/home",
        "LANG": "C.UTF-8",
        "XDG_RUNTIME_DIR": "/tmp/run",
        "XDG_SESSION_TYPE": "wayland",
        "GSETTINGS_BACKEND": "memory",
        "GDK_BACKEND": "wayland",
    }.items():
        cmd.extend(["--setenv", k, v])
    return [
        *cmd,
        "python3",
        "-I",
        "/input/_sandbox.py",
        str(screen.w),
        str(screen.h),
        str(screen.scale),
        str(screen.transform),
        str(device),
    ]


def execute(cmd, timeout, cancel=None):
    with subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={"PATH": "/usr/bin"},
        start_new_session=True,
    ) as proc:
        try:
            deadline = time.monotonic() + timeout
            while True:
                if cancel is not None and cancel.is_set():
                    from concurrent.futures import CancelledError

                    raise CancelledError()
                try:
                    output, log = proc.communicate(
                        timeout=min(0.15, deadline - time.monotonic())
                        if cancel is not None
                        else timeout
                    )
                    break
                except subprocess.TimeoutExpired:
                    if cancel is None or time.monotonic() >= deadline:
                        raise
        except BaseException as exc:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            if isinstance(exc, subprocess.TimeoutExpired):
                raise TimeoutError("Isolated compositor timed out") from exc
            raise
        if proc.returncode:
            raise RuntimeError(
                "Isolated preview failed · "
                + (log.decode(errors="replace").strip() or "child exited").splitlines()[
                    -1
                ][:300]
            )
        return output


def validate_layout(layout):
    if problem := missing():
        raise RuntimeError(problem)
    if not 1 <= len(layout) <= 3:
        raise ValueError("Nested rendering needs one to three enabled outputs")
    if any(
        s.w < 320
        or s.h < 240
        or s.width < 640
        or s.height < 360
        or not 0.5 <= s.scale <= 4
        or max(s.w, s.h) > 3840
        or s.w * s.h > 5200000
        for s in layout
    ):
        raise ValueError("Invalid mode or logical workspace under 640x360")
    if (
        sum(s.w * s.h for s in layout) > 10_000_000
        or sum(s.width * s.height for s in layout) > 12_000_000
    ):
        raise ValueError("Combined virtual output budget exceeded")
    if len(layout) > 1:
        if any(
            abs(s.x) > 16384 or abs(s.y) > 16384 or s.width % 1 or s.height % 1
            for s in layout
        ):
            raise ValueError("Need integral logical coordinates within 16384")
        width, height = extent(layout)
        if max(width, height) > 8192 or width * height > 7_500_000:
            raise ValueError("Excessive combined layout extent")
    return layout[0]


def extent(layout):
    if len(layout) == 1:
        s = layout[0]
        return (s.h, s.w) if s.transform % 2 else (s.w, s.h)
    return (
        round(max(s.x + s.width for s in layout) - min(s.x for s in layout)),
        round(max(s.y + s.height for s in layout) - min(s.y for s in layout)),
    )


def describe(folder, layout):
    if len(layout) > 1:
        (folder / "layout.json").write_text(
            json.dumps([[s.w, s.h, s.scale, s.transform, s.x, s.y] for s in layout])
        )


def check_dimensions(image, layout):
    expected = extent(layout)
    if image.size != expected:
        raise ValueError(f"Unexpected capture dimensions {image.size}")


def prepare(folder, background):
    for name in ("_sandbox.py", "_clients.py", "scene.py"):
        (folder / name).write_bytes(Path(__file__).with_name(name).read_bytes())
    background.save(folder / "wall.png", compress_level=1)


def render(
    settings,
    layout,
    background,
    timeout,
    window_rules=(),
    fullscreen=False,
    gpu_path="",
    selected=None,
    cancel=None,
    animation=None,
):
    from PIL import Image

    screen = validate_layout(layout)
    with tempfile.TemporaryDirectory(prefix="eidolon-scene-", dir=sessions()) as tmp:
        folder = Path(tmp)
        prepare(folder, background)
        describe(folder, layout)
        if fullscreen:
            (folder / "fullscreen").touch()
        text = config(settings, screen, window_rules, layout)
        if animation is not None:
            from .visual import motion

            text += "\n" + motion(animation)
            (folder / "record").touch()
        (folder / "config.lua").write_text(text)
        errors = []
        deadline = time.monotonic() + timeout
        installed = native.host()
        devices = gpu.candidates(gpu_path)[:8]
        for i, device in enumerate(devices):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("GPU probe deadline exceeded")
            try:
                data = execute(
                    command(folder, screen, device, installed),
                    remaining / min(2, len(devices) - i),
                    **({"cancel": cancel} if cancel is not None else {}),
                )
                break
            except (RuntimeError, TimeoutError) as exc:
                errors.append(f"{device} · {exc}")
        else:
            raise RuntimeError("; ".join(errors))

        if animation is not None:
            stream = io.BytesIO(data)
            frames = []
            for _ in range(8):
                header = stream.read(12)
                if len(header) != 12:
                    raise ValueError("Missing animation frames")
                size, elapsed = struct.unpack("!Id", header)
                if (
                    not math.isfinite(elapsed)
                    or elapsed < 0
                    or (frames and elapsed < frames[-1][0])
                ):
                    raise ValueError("Invalid animation timing")
                if not 0 < size <= 5 << 20:
                    raise ValueError("Excessive animation frame")
                with Image.open(
                    io.BytesIO(stream.read(size)), formats=["PNG"]
                ) as frame:
                    if any(
                        abs(2 * actual - full) > 1
                        for actual, full in zip(frame.size, extent(layout))
                    ):
                        raise ValueError("Unexpected animation dimensions")
                    if frame.width * frame.height > 1_000_000:
                        raise ValueError("Excessive animation dimensions")
                    frames.append((elapsed, frame.convert("RGB")))
            if stream.read(1):
                raise ValueError("Unexpected animation data")
            return frames
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            check_dimensions(im, layout)
            if selected is not None and not selected:
                selected.append(device)
            return im.convert("RGB")


class LiveScene:
    """One private process group. Only generated settings cross into /input."""

    def __init__(self, layout, background, options, cancel):
        self.screen = validate_layout(layout)
        self.layout = layout
        self.timeout = options.timeout
        self.cancel = cancel
        self.devices = gpu.candidates(options.gpu)[:8]
        self.proc = None
        self.identity = None
        self.temp = tempfile.TemporaryDirectory(prefix="eidolon-scene-", dir=sessions())
        self.folder = Path(self.temp.name)
        try:
            prepare(self.folder, background)
            describe(self.folder, layout)
        except BaseException:
            self.temp.cleanup()
            raise

    def stop_process(self):
        if self.proc:
            self.proc.stdin.close()
            try:
                self.proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(self.proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.proc.wait()
            self.proc.stdout.close()
            self.proc = None

    def close(self):
        self.stop_process()
        self.temp.cleanup()

    def read(self, size, deadline):
        data = bytearray()
        while len(data) < size:
            remaining = deadline - time.monotonic()
            if self.cancel.is_set():
                from concurrent.futures import CancelledError

                raise CancelledError()
            if remaining <= 0:
                raise TimeoutError("Live capture timed out")
            stream = self.proc.stdout
            if select.select([stream], [], [], min(remaining, 0.1))[0]:
                chunk = os.read(stream.fileno(), min(65536, size - len(data)))
                if not chunk:
                    raise RuntimeError("Private scene exited or rejected update")
                data.extend(chunk)
        return data

    def frame(self, deadline):
        from PIL import Image

        (length,) = struct.unpack("!I", self.read(4, deadline))
        if not 0 < length <= 1024:
            raise ValueError("Invalid frame header")
        header = json.loads(self.read(length, deadline))
        if not isinstance(header, list) or len(header) != 6:
            raise ValueError("Invalid frame header")
        sig, pid, size, *times = header
        if not isinstance(sig, str) or not sig or type(pid) is not int or pid <= 0:
            raise ValueError("Invalid compositor identity")
        if self.identity and self.identity != (sig, pid):
            raise RuntimeError("Private compositor identity changed")
        if type(size) is not int or not 0 < size <= 24 << 20:
            raise ValueError("Invalid capture size")
        if any(type(t) not in (int, float) or not 0 <= t < math.inf for t in times):
            raise ValueError("Invalid frame timings")
        data = self.read(size, deadline)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            check_dimensions(im, self.layout)
            im.verify()
        self.identity = (sig, pid)
        self.timings = dict(zip(("update", "settle", "capture"), times, strict=True))
        return bytes(data)

    def render(self, settings, rules=()):
        text = config(settings, self.screen, rules, self.layout)
        temp = self.folder / "next"
        temp.write_text(text + "\nhl.config({misc={disable_autoreload=true}})\n")
        temp.replace(self.folder / "config.lua")
        deadline = time.monotonic() + self.timeout
        if self.proc:
            os.write(self.proc.stdin.fileno(), b"+")
            return self.frame(deadline)
        for i, device in enumerate(self.devices):
            cmd = command(self.folder, self.screen, device)
            self.proc = subprocess.Popen(
                [*cmd, "live"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/bin"},
                start_new_session=True,
            )
            try:
                now = time.monotonic()
                return self.frame(
                    now + (deadline - now) / min(2, len(self.devices) - i)
                )
            except (RuntimeError, TimeoutError):
                if i == len(self.devices) - 1:
                    raise
                self.stop_process()
                self.identity = None
        raise RuntimeError("No usable render node")
