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
                    refresh_rate=m.get("refreshRate", 0),
                )
            result.append(
                MonitorInfo(
                    name=m["name"], active_mode=active, available_modes=available
                )
            )
        return result
    except (AttributeError, ValueError, KeyError, TypeError):
        return None
