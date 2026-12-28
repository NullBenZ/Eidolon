"""Cheap inventory by default. Only explicit probes start a private compositor."""

import importlib.metadata
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

from . import gpu, native, nested, viewer
from .adapters.hyprland import machine
from .paths import config_home
from .report import say


def roots():
    home = config_home() / "hypr"
    return [home / n for n in ("hyprland.lua", "hyprland.conf") if (home / n).is_file()]


def root():
    choices = roots()
    if len(choices) == 1:
        return choices[0]
    if len(choices) > 1 and (watched := machine.watched(choices)):
        return watched
    raise ValueError(
        (
            "Multiple configuration roots: " + ", ".join(map(str, choices))
            if choices
            else "No Hyprland root found"
        )
        + ". Specify PATH or --root FILE."
    )


def package(name):
    try:
        dist = importlib.metadata.distribution(name)
        return f"{dist.version} · {dist.locate_file('')}"
    except importlib.metadata.PackageNotFoundError:
        return "missing"


def tool(name):
    path = shutil.which(name)
    if not path:
        return "missing"
    if name in {"bwrap", "kitten", "cc", "pkg-config", "wayland-scanner"}:
        try:
            result = subprocess.run(
                [path, "--version"],
                check=False,
                capture_output=True,
                text=True,
                timeout=1,
            )
            if result.returncode == 0:
                return (
                    path
                    + " · "
                    + (result.stdout or result.stderr).splitlines()[0][:100]
                )
        except (OSError, IndexError, subprocess.TimeoutExpired):
            pass
    return path


def system_packages():
    if shutil.which("pacman"):
        try:
            result = subprocess.run(
                [
                    "pacman",
                    "-Q",
                    "hyprland",
                    "hyprlang",
                    "aquamarine",
                    "mesa",
                    "kitty",
                    "grim",
                    "bubblewrap",
                    "caelestia-shell",
                    "gtk-layer-shell",
                ],
                capture_output=True,
                check=False,
                text=True,
                timeout=1,
            )
            return {
                n: v
                for n, v in (
                    line.split(maxsplit=1)
                    for line in result.stdout.splitlines()
                    if " " in line
                )
            }
        except (OSError, subprocess.TimeoutExpired):
            pass
    return {}


def render_node_problem(override):
    """Check local device identity and access without IPC or compositor startup."""
    try:
        nodes = gpu.discover(override, prefer_active=False)
    except ValueError as exc:
        return str(exc)
    if not any(not node.problem for node in nodes):
        return nodes[0].problem if nodes else "No DRM render nodes"
    return None


def inventory(settings):
    version = machine.query("version") or {}
    outputs = machine.monitors()
    folder = native.host()
    try:
        build = native.build(check=True)
    except (ValueError, OSError, subprocess.SubprocessError) as e:
        build = str(e)
    runtime = nested.missing()
    bindings = "unavailable"
    if not runtime:
        try:
            native.run(
                "/usr/bin/python3",
                "-I",
                "-c",
                "import gi,cairo,PIL;gi.require_version('Gtk','3.0');gi.require_version('GtkLayerShell','0.1');from gi.repository import Gtk,GtkLayerShell",
            )
            bindings = "system Python · GTK 3, GtkLayerShell, Cairo, Pillow imported"
        except (ValueError, OSError, subprocess.TimeoutExpired):
            runtime = "Check system Python 3 PyGObject, GTK 3, GtkLayerShell, Cairo and Pillow"
    if not runtime and native.managed(folder):
        try:
            abi = native.verify(folder)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            runtime = str(exc)
        else:
            abi += " · linkage verified"
    else:
        abi = "legacy host" if not runtime else "unavailable"
    candidates = roots()
    watched = machine.watched(candidates) if candidates else None
    editor = shlex.split(
        settings.editor.command or os.getenv("VISUAL") or os.getenv("EDITOR") or "nano"
    )
    try:
        system = platform.freedesktop_os_release().get("PRETTY_NAME")
    except OSError:
        system = "unknown distribution"
    return {
        "System": {
            "Linux": f"{platform.release()} · {platform.machine()} · {system}",
            "Python": f"{sys.version.split()[0]} · {sys.executable}",
            "Config candidates": list(map(str, candidates)),
            "Watched root": str(watched) if watched else "unconfirmed",
        },
        "System packages": system_packages(),
        "Analysis": {
            n: package(n)
            for n in (
                "subaru-hyprland",
                "rich",
                "pydantic",
                "tree-sitter",
                "tree-sitter-lua",
            )
        },
        "Desktop": {
            "IPC": version.get("version", "unavailable")
            if isinstance(version, dict)
            else "unknown",
            "Monitors": [m.name for m in outputs or []],
            "Editor": tool(editor[0]) if editor else "invalid editor",
            **{n: tool(n) for n in ("Hyprland", "hyprctl")},
        },
        "Native build": {
            "Prerequisites": build,
            **{n: tool(n) for n in ("cc", "pkg-config", "wayland-scanner")},
        },
        "Preview": {
            "Clients": bindings,
            "Host": str(folder),
            "ABI": abi if not runtime else "unavailable",
            "Nested": runtime
            or render_node_problem(settings.preview.gpu)
            or "not tested · use doctor --preview",
            "Simulation (Pillow)": package("pillow"),
            **{n: tool(n) for n in ("bwrap", "grim", "kitten", "xdg-open")},
            "Kitty graphics": "detected"
            if viewer.kitty()
            else "unavailable on this terminal",
            "Offline viewer": Path(viewer.__file__).with_name("viewer.html").is_file(),
        },
        "Integrations": {"Language server": package("pygls")},
        "AI": {
            "Provider": settings.ai.provider,
            "Enabled": settings.ai.enabled,
            "httpx": package("httpx"),
        },
    }


def probe(device, timeout):
    from PIL import Image

    from .adapters.hyprland.geometry import screen

    nested.render(
        {},
        [screen("", "1280x800", "0x0", "1")],
        Image.new("RGB", (1280, 800)),
        timeout,
        gpu_path=device,
    )


def inventory_lines(report, verbose=False):
    def display(value):
        if isinstance(value, (tuple, list)):
            return ", ".join(map(display, value)) or "none detected"
        if isinstance(value, dict):
            return (
                " · ".join(f"{k} {display(v)}" for k, v in value.items())
                or "none detected"
            )
        if isinstance(value, bool):
            return "yes" if value else "no"
        text = str(value).replace(str(Path.home()) + "/", "~/")
        if not verbose and " · /" in text:
            return text.partition(" · /")[0]
        return text

    for title, items in report.items():
        if not verbose and title in {"System packages", "Native build", "Analysis"}:
            continue
        yield title
        for name, value in items.items():
            if (
                not verbose
                and title == "Preview"
                and name in {"Host", "Clients", "bwrap", "grim", "xdg-open", "kitten"}
            ):
                continue
            yield f"  {name:<21} {display(value)}"


def doctor(
    settings,
    test_preview=False,
    test_gpu=False,
    as_json=False,
    test_ai=False,
    verbose=False,
):
    report = inventory(settings)
    success = False
    probe_error = None
    if test_gpu or test_preview:
        nodes = gpu.discover(settings.preview.gpu)
        report["GPU"] = {n.path: asdict(n) for n in nodes}
        for n in nodes[:8]:
            if n.problem:
                continue
            try:
                probe(n.path, min(10, settings.preview.timeout))
            except (
                ValueError,
                RuntimeError,
                OSError,
                subprocess.SubprocessError,
            ) as exc:
                report["GPU"][n.path]["probe"] = str(exc)
                probe_error = str(exc)
            else:
                report["GPU"][n.path]["probe"] = "COMPOSITOR RENDERED"
                if not success:
                    report["Preview"]["Nested"] = "COMPOSITOR RENDERED · " + n.path
                success = True
                if not test_gpu:
                    break
        if not success:
            if probe_error is not None:
                report["Preview"]["Nested"] = "Probe failed · " + probe_error
            else:
                reason = (
                    nodes[0].problem
                    if nodes
                    else "No DRM render nodes. Use --backend simulated."
                )
                report["Preview"]["Nested"] = "Unavailable · " + reason
    failed = (test_preview or test_gpu) and not success
    if test_ai:
        from . import ai

        ok, msg = ai.get_provider(settings.ai).test_connection()
        report["AI"]["Connection"] = msg
        failed |= not ok
    if as_json:
        print(json.dumps(report))
    else:
        for line in inventory_lines(report, verbose):
            say(line, "text" if line.startswith(" ") else "heading")
    return int(failed)
