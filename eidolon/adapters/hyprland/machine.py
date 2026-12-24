"""Read-only Hyprland IPC. Never issue eval, keyword, dispatch or reload."""

import json
import subprocess

from .geometry import mode
from .models import Mode, MonitorInfo


def query(*args):
    try:
        result = subprocess.run(
            ["hyprctl", "-j", *args],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if not result.returncode:
            return json.loads(result.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired, RecursionError):
        return None


def monitors() -> list[MonitorInfo] | None:
    data = query("monitors", "all")
    if not isinstance(data, list):
        return None
    try:
        result = []
        for m in data:
            if not isinstance(m["name"], str):
                return None
            available = []
            for value in m.get("availableModes", []):
                dims = mode(value)
                if dims and dims[2]:
                    available.append(
                        Mode(resolution=f"{dims[0]}x{dims[1]}", refresh_rate=dims[2])
                    )
            active = None
            if m.get("width") and m.get("height"):
                active = Mode(
                    resolution=f"{m['width']}x{m['height']}",
                    refresh_rate=float(m.get("refreshRate", 0)),
                )
            result.append(
                MonitorInfo(
                    name=m["name"], active_mode=active, available_modes=available
                )
            )
        return result
    except (AttributeError, ValueError, KeyError, TypeError, OverflowError):
        return None


def pid():
    """Identify only the active instance belonging to this session."""
    import os

    sig = os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
    if not sig:
        return None
    instances = query("instances")
    if isinstance(instances, list):
        for entry in instances:
            if (
                isinstance(entry, dict)
                and entry.get("instance") == sig
                and isinstance(entry.get("pid"), int)
            ):
                return entry["pid"]


def watched(candidates):
    """Linux inotify provides a hint only. Never infer a root from file order."""
    import os
    from pathlib import Path

    active = pid()
    if not active:
        return None
    proc = Path("/proc") / str(active)
    found = set()
    try:
        if (
            proc.stat().st_uid != os.getuid()
            or (proc / "comm").read_text().strip() != "Hyprland"
        ):
            return None
        hints = {}
        for candidate in candidates:
            info = candidate.stat()
            dev = os.major(info.st_dev) << 20 | os.minor(info.st_dev)
            hints[f"ino:{info.st_ino:x} sdev:{dev:x} "] = candidate
        for desc in (proc / "fd").iterdir():
            try:
                if str(desc.readlink()) != "anon_inode:inotify":
                    continue
                with (proc / "fdinfo" / desc.name).open() as stream:
                    data = stream.read(1 << 20)
                found.update(path for key, path in hints.items() if key in data)
            except OSError:
                continue
    except OSError:
        return None
    if len(found) == 1:
        return found.pop()
