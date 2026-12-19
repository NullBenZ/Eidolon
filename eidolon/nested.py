"""Render one isolated state per PID namespace. The only output is grim's stdout."""

import io
import os
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image

from .visual import config

HOST = Path(sys.prefix) / "libexec/eidolon"
DEVICE = Path("/dev/dri/renderD128")


def missing():
    for name in ("bwrap", "Hyprland", "hyprctl", "grim", "python"):
        if not os.access("/usr/bin/" + name, os.X_OK):
            return f"Install {name} in /usr/bin for nested rendering"
    if not os.access(HOST / "host", os.X_OK):
        return "Build the private wlroots host with tools/build-host.sh"
    if not DEVICE.is_char_device() or not os.access(DEVICE, os.R_OK | os.W_OK):
        return "No accessible GPU render node at /dev/dri/renderD128"
    dev = DEVICE.stat()
    if not stat.S_ISCHR(dev.st_mode) or (
        os.major(dev.st_rdev),
        os.minor(dev.st_rdev),
    ) != (226, 128):
        return "Refusing unexpected GPU device"


def command(folder, screen):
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
        "usr/lib",
        "/lib64",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/bin",
        "/bin",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--dev-bind",
        str(DEVICE),
        str(DEVICE),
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
        str(HOST),
        "/host",
    ]
    for path in (
        "/sys/devices",
        "/sys/dev/char",
        "/sys/class/drm",
        "/sys/bus/pci",
        "/etc/fonts",
    ):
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
        "python",
        "-I",
        "/input/_sandbox.py",
        str(screen.w),
        str(screen.h),
        str(screen.scale),
        str(screen.transform),
    ]


def execute(cmd, timeout):
    with subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={"PATH": "/usr/bin"},
        start_new_session=True,
    ) as proc:
        try:
            output, log = proc.communicate(timeout=timeout)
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


def render(settings, layout, background, timeout, window_rules=(), fullscreen=False):
    if problem := missing():
        raise RuntimeError(problem)
    if len(layout) != 1:
        raise ValueError("Nested rendering needs one enabled display")
    screen = layout[0]
    if screen.width < 640 or screen.height < 360:
        raise ValueError("Need a logical workspace of at least 640x360")
    with tempfile.TemporaryDirectory(prefix="eidolon-scene-") as tmp:
        folder = Path(tmp)
        for name in ("_sandbox.py", "_clients.py", "scene.py"):
            (folder / name).write_bytes(Path(__file__).with_name(name).read_bytes())
        if fullscreen:
            (folder / "fullscreen").touch()
        (folder / "config.lua").write_text(config(settings, screen, window_rules))
        background.save(folder / "wall.png")
        data = execute(command(folder, screen), timeout)
        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            if im.size != (
                (screen.h, screen.w) if screen.transform % 2 else (screen.w, screen.h)
            ):
                raise ValueError(f"Unexpected capture dimensions {im.size}")
            return im.convert("RGB")
