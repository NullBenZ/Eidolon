"""Render one isolated state per PID namespace. The only output is grim's stdout."""

import io
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from PIL import Image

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
):
    if problem := missing():
        raise RuntimeError(problem)
    if len(layout) != 1:
        raise ValueError("Nested rendering needs one enabled display")
    screen = layout[0]
    if screen.width < 640 or screen.height < 360:
        raise ValueError("Need a logical workspace of at least 640x360")
    with tempfile.TemporaryDirectory(prefix="eidolon-scene-", dir=sessions()) as tmp:
        folder = Path(tmp)
        for name in ("_sandbox.py", "_clients.py", "scene.py"):
            (folder / name).write_bytes(Path(__file__).with_name(name).read_bytes())
        if fullscreen:
            (folder / "fullscreen").touch()
        (folder / "config.lua").write_text(config(settings, screen, window_rules))
        background.save(folder / "wall.png")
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

        with Image.open(io.BytesIO(data), formats=["PNG"]) as im:
            if im.size != (
                (screen.h, screen.w) if screen.transform % 2 else (screen.w, screen.h)
            ):
                raise ValueError(f"Unexpected capture dimensions {im.size}")
            if selected is not None and not selected:
                selected.append(device)
            return im.convert("RGB")
