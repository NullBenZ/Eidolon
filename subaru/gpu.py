"""Linux DRM render nodes only. Vendor and PCI metadata are advisory."""

import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

from .adapters.hyprland import machine

DRM = Path("/sys/class/drm")
DEV = Path("/dev/dri")


@dataclass
class GPU:
    path: str
    pci: str = ""
    driver: str = ""
    vendor: str = ""
    manufacturer: str = ""
    device: str = ""
    active: bool = False
    boot: bool = False
    problem: str = ""
    access: str = ""


def active_devices():
    pid = machine.pid()
    paths = set()
    if pid:
        try:
            for link in (Path("/proc") / str(pid) / "fd").iterdir():
                try:
                    target = link.readlink()
                    if target.parent == DEV:
                        paths.add((DRM / target.name / "device").resolve(strict=True))
                except OSError:
                    continue
        except OSError:
            pass
    return paths


def validate(path):
    match = re.fullmatch(r"/dev/dri/renderD(1[2-8][0-9]|19[01])", str(path))
    if not match or int(match[1]) < 128:
        raise ValueError("Expected a canonical DRM render node /dev/dri/renderD…")
    return Path(path)


def inspect(path, active):
    path = validate(path)
    node = GPU(str(path))
    sys = DRM / path.name
    device = sys / "device"
    try:
        values = dict(
            line.split("=", 1)
            for line in (device / "uevent").read_text().splitlines()
            if "=" in line
        )
        node.pci = values.get("PCI_SLOT_NAME", "")
        node.driver = values.get("DRIVER", "")
        node.vendor, _, node.device = values.get("PCI_ID", "").partition(":")
        node.manufacturer = {"8086": "Intel", "1002": "AMD", "10DE": "NVIDIA"}.get(
            node.vendor.upper(), "unknown"
        )
        node.active = device.resolve() in active
        node.boot = (device / "boot_vga").read_text().strip() == "1"
    except OSError:
        pass
    try:
        info = path.lstat()
        node.access = f"{info.st_uid}:{info.st_gid} {stat.filemode(info.st_mode)}"
        minor = int(path.name[7:])
        if (
            not stat.S_ISCHR(info.st_mode)
            or info.st_rdev != os.makedev(226, minor)
            or (sys / "dev").read_text().strip() != f"226:{minor}"
        ):
            node.problem = (
                "Device identity mismatch (symlinks and primary nodes refused)"
            )
        elif not os.access(path, os.R_OK | os.W_OK):
            node.problem = "No read/write permission"
    except OSError as e:
        node.problem = f"Unavailable DRM device or sysfs identity ({e.strerror})"
    return node


def discover(override="", *, prefer_active=True):
    paths = [validate(override)] if override else DEV.glob("renderD*")
    active = active_devices() if prefer_active else set()
    nodes = []
    for path in paths:
        try:
            nodes.append(inspect(path, active))
        except ValueError:
            continue
    return sorted(
        nodes, key=lambda n: (bool(n.problem), not n.active, not n.boot, n.pci, n.path)
    )


def candidates(override=""):
    nodes = discover(override)
    available = [n.path for n in nodes if not n.problem]
    if not available:
        reason = "; ".join(n.path + " " + n.problem for n in nodes)
        raise RuntimeError(
            "No accessible GPU render node. "
            + (reason or "Check /dev/dri and session access or use simulation.")
        )
    return available
