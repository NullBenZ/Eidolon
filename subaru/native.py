"""Build in isolation, verify eager symbol resolution, then switch a single symlink."""

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path

from . import arch
from .paths import base, cache, native_dir

SOURCE = Path(__file__).with_name("host.c")
WLR = "wlroots-0.20"
MARKER = "subaru-build.json"
FILES = {
    "host",
    "libwlroots-0.20.so",
    "libliftoff.so.0",
    "LICENSE.wlroots0.20",
    "LICENSE.libliftoff",
}


def host():
    legacy = base("DATA_HOME", ".local/share") / "eidolon/native"
    for root in (native_dir(), legacy):
        current = root / "current"
        if current.is_symlink():
            name = os.readlink(current)
            if re.fullmatch("build-[a-f0-9]{32}", name) and owned(root / name):
                return root / name
            break
        if current.exists():
            break
    folder = Path(sys.prefix) / "libexec"
    return folder / (
        "eidolon"
        if not (folder / "subaru").exists() and (folder / "eidolon").exists()
        else "subaru"
    )


def managed(folder):
    return any((folder / name).is_file() for name in (MARKER, "eidolon-build.json"))


def run(*args, env=None):
    result = subprocess.run(
        args, timeout=40, check=False, capture_output=True, text=True, env=env
    )
    if result.returncode:
        raise ValueError(
            f"{args[0]} failed: {(result.stderr or result.stdout).strip()[:900]}"
        )
    return result.stdout.strip()


def pkg(*args):
    return run("pkg-config", *args)


def tools(private=False):
    compiler = os.environ.get("CC") or next(
        (n for n in ("cc", "gcc", "clang") if shutil.which(n)), "cc"
    )
    missing = [
        n for n in (compiler, "wayland-scanner", "pkg-config") if not shutil.which(n)
    ]
    if missing:
        raise ValueError("Missing native build tools: " + ", ".join(missing))
    if private:
        arch.requirements()
    dependencies = [
        "wayland-server",
        "wayland-protocols",
        "pixman-1",
        "libdrm",
        "egl",
        "glesv2",
    ]
    if not private:
        dependencies.append(WLR)
    versions = {}
    for dep in dependencies:
        try:
            versions[dep] = pkg("--modversion", dep)
        except ValueError as exc:
            raise ValueError(
                f"Install development files for {dep} with pkg-config metadata. On Arch x86_64 see --arch-bundle. {exc}"
            ) from exc
    if not private and not versions[WLR].startswith("0.20."):
        raise ValueError(f"Unsupported wlroots ABI {versions[WLR]}. Need 0.20.x")
    xml = (
        Path(pkg("--variable=pkgdatadir", "wayland-protocols"))
        / "stable/xdg-shell/xdg-shell.xml"
    )
    if not xml.is_file():
        raise ValueError(
            "Missing stable/xdg-shell/xdg-shell.xml from wayland-protocols"
        )
    return compiler, xml, versions


def verify(folder):
    return run(
        str(folder / "host"),
        "--check",
        env={"LD_BIND_NOW": "1", "LD_LIBRARY_PATH": str(folder)},
    )


def hashes(folder):
    return {
        n: hashlib.sha256((folder / n).read_bytes()).hexdigest()
        for n in FILES
        if (folder / n).is_file()
    }


def owned(folder):
    if folder.is_symlink() or not re.fullmatch("build-[a-f0-9]{32}", folder.name):
        return
    try:
        marker = MARKER if (folder / MARKER).exists() else "eidolon-build.json"
        data = json.loads((folder / marker).read_text())
        if (
            isinstance(data, dict)
            and data.get("id") == folder.name
            and not any(p.is_symlink() or not p.is_file() for p in folder.iterdir())
            and {p.name for p in folder.iterdir()} == set(data["files"]) | {marker}
            and data["files"] == hashes(folder)
            and "host" in data["files"]
        ):
            return data
    except (OSError, KeyError, TypeError, ValueError):
        pass


def clean():
    root = native_dir()
    current = root / "current"
    for folder in root.glob("build-*"):
        if (folder / MARKER).is_file() and (data := owned(folder)):
            if current.is_symlink() and os.readlink(current) == folder.name:
                current.unlink()
            for name in [*data["files"], MARKER]:
                (folder / name).unlink()
            folder.rmdir()
    return f"Cleaned verified Subaru builds under {root}"


def build(private=False, rebuild=False, check=False):
    root = native_dir()
    current = root / "current"
    source = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
    if current.is_symlink():
        target = os.readlink(current)
        if not re.fullmatch("build-[a-f0-9]{32}", target) or not (
            data := owned(root / target)
        ):
            raise ValueError(
                f"Refusing to replace unmanaged or modified installation at {current}"
            )
        if (
            not rebuild
            and data.get("source") == source
            and (not private or data.get("private"))
        ):
            return f"Already installed · {verify(root / target)} · {current}"
    elif current.exists():
        raise ValueError(f"Refusing to replace {current}")
    cc, xml, versions = tools(private)
    if check:
        packages = " · ".join(f"{k} {v}" for k, v in versions.items())
        return f"Build prerequisites detected · {cc} · {packages}" + (
            " · signatures checked during build" if private else ""
        )
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    tag = uuid.uuid4().hex
    final = root / ("build-" + tag)
    with (
        tempfile.TemporaryDirectory(dir=cache("builds")) as work,
        tempfile.TemporaryDirectory(dir=root) as stage,
    ):
        tmp, dest = Path(work), Path(stage)
        run(
            "wayland-scanner",
            "server-header",
            str(xml),
            str(tmp / "xdg-shell-protocol.h"),
        )
        flags = shlex.split(
            pkg(
                "--cflags",
                "--libs",
                "wayland-server",
                "pixman-1",
                "libdrm",
                "egl",
                "glesv2",
            )
        )
        if private:
            prefix = arch.extract(tmp, dest)
            flags += [
                f"-I{prefix}/include/wlroots-0.20",
                f"-L{prefix}/lib",
                f"-Wl,-rpath-link,{prefix}/lib",
                "-lwlroots-0.20",
            ]
        else:
            flags += shlex.split(pkg("--cflags", "--libs", WLR))
        run(
            cc,
            "-O2",
            "-Wall",
            "-Wextra",
            "-Wconversion",
            "-Werror=implicit-function-declaration",
            f"-I{tmp}",
            str(SOURCE),
            *flags,
            "-o",
            str(dest / "host"),
        )
        version = verify(dest)
        (dest / MARKER).write_text(
            json.dumps(
                {
                    "id": final.name,
                    "files": hashes(dest),
                    "source": source,
                    "private": private,
                    "versions": versions,
                    "abi": version,
                }
            )
        )
        dest.rename(final)
        link = root / ("link-" + tag)
        link.symlink_to(final.name)
        link.replace(current)
    return f"Installed · {version} · {current}"
