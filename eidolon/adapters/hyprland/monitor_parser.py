import re

from .geometry import mode
from .models import Mode, MonitorInfo


def parse_mode(value: str) -> Mode | None:
    """Decode a reported mode with an explicit refresh rate."""
    dims = mode(value)
    if dims and dims[2]:
        return Mode(resolution=f"{dims[0]}x{dims[1]}", refresh_rate=dims[2])
    return None


def parse_hyprctl_monitors(output: str) -> list[MonitorInfo]:
    """Parse human-readable hyprctl output, ignoring unrecognized mode tokens."""
    monitors: list[MonitorInfo] = []
    for line in output.splitlines():
        line = line.strip()
        header = re.fullmatch(r"Monitor\s+(.+)\s+\(ID \d+\):", line)
        if header:
            monitors.append(MonitorInfo(name=header[1]))
        elif not monitors:
            continue
        elif line.startswith("availableModes:"):
            for token in line.removeprefix("availableModes:").split():
                if available := parse_mode(token):
                    monitors[-1].available_modes.append(available)
        elif " at " in line and (active := parse_mode(line.partition(" at ")[0])):
            monitors[-1].active_mode = active
    return monitors
