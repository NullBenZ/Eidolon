"""Acceptance test from the checkout. All installs, native data and images are disposable."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]


def verify(folder, native, bundle):
    env = dict(
        os.environ,
        HOME=str(folder),
        XDG_DATA_HOME=str(folder / "data"),
        XDG_CONFIG_HOME=str(folder / ".config"),
        XDG_CACHE_HOME=str(folder / ".cache"),
        XDG_STATE_HOME=str(folder / ".state"),
        XDG_RUNTIME_DIR=str(folder),
    )
    for k in (
        "VIRTUAL_ENV",
        "PYTHONHOME",
        "PYTHONPATH",
        "LD_LIBRARY_PATH",
        "HYPRLAND_INSTANCE_SIGNATURE",
    ):
        env.pop(k, None)
    exe = folder / ".local/bin/eidolon"
    sentinel = folder / "data/eidolon/native/unrelated"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text("keep")
    cfg = folder / "sample.conf"
    cfg.write_text("general { gaps_in = 4 }\n")

    def run(*args):
        return subprocess.run(
            args,
            cwd=folder,
            env=env,
            capture_output=True,
            text=True,
            check=True,
            timeout=240,
        ).stdout

    # Delete only environments allocated by this script. Keep the XDG data between installs.
    for attempt in range(2):
        install = PROJECT / "install.sh"
        run(install, "minimal", "--non-interactive")
        assert "Already installed from these sources" in run(
            install, "minimal", "--non-interactive"
        )
        assert (
            json.loads(run(exe, "coverage", cfg, "--json"))["totals"]["recognized"] == 1
        )
        run(exe, "check", cfg)
        run(
            exe,
            "preview",
            cfg,
            "--backend",
            "simulated",
            "--output",
            folder / f"view-{attempt}.png",
        )
        data = json.loads(run(exe, "doctor", "--json"))
        assert data["AI"]["httpx"] == "missing"
        if native:
            flags = ["--arch-bundle"] if bundle else []
            if attempt == 0:
                run(exe, "setup", "native", "--check", *flags)
                run(exe, "setup", "native", *flags)
                run(exe, "setup", "native", "--rebuild", *flags)
                host = (sentinel.parent / "current/host").resolve(strict=True)
            assert (sentinel.parent / "current/host").resolve(strict=True) == host
            probe = json.loads(run(exe, "doctor", "--gpu", "--json"))
            assert probe["Preview"]["Nested"].startswith("COMPOSITOR RENDERED")
        if attempt == 0:
            # Remove the old environment before the next installation.
            shutil.rmtree(folder / "data/eidolon/venv")
    if native:
        run(exe, "setup", "native", "--clean")
        run(exe, "setup", "native", "--clean")
        assert not host.exists()
    assert sentinel.read_text() == "keep"
    print(
        "Two clean minimal installs and repeats passed"
        + (" with native rebuild, reuse, capture and cleanup" if native else "")
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true")
    parser.add_argument(
        "--arch-bundle",
        action="store_true",
        help="Enable native checks and download the pinned Arch dependencies",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="eidolon-install-") as tmp:
        try:
            verify(Path(tmp), args.native or args.arch_bundle, args.arch_bundle)
        except subprocess.CalledProcessError as exc:
            print(exc.stdout[-1500:], exc.stderr[-1500:])
            raise
