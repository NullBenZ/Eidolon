"""Optional pinned, signed Arch Linux build inputs. Only setup --arch-bundle uses the network."""

import hashlib
import platform
import shutil
import subprocess
from pathlib import Path

from .paths import base, cache

PACKAGES = {
    "wlroots0.20": (
        "0.20.2-1",
        "8b1da3fbf29cc45908d8de771bd22a5813b298a9049462df5b8952f23c3ffb8f",
        "262A58EC6C51F7EA395B2E2DFDC3040B92ACA748",
    ),
    "libliftoff": (
        "0.5.0-1",
        "59cf08c21500673a14287b83b89b6db5389134cc24c97d9222c7cddefa639ccf",
        "95220BE99CE6FF778AE0DC670F65C7D881506130",
    ),
}
KEYRING = Path("/etc/pacman.d/gnupg/pubring.gpg")


def requirements():
    if (
        platform.machine() != "x86_64"
        or platform.freedesktop_os_release().get("ID") != "arch"
    ):
        raise ValueError("The private package option requires Arch Linux x86_64")
    if not KEYRING.is_file() or not all(shutil.which(t) for t in ("bsdtar", "gpgv")):
        raise ValueError("Need bsdtar, gpgv and an initialized Arch keyring")


def fetch(url, dest):
    import urllib.request

    with urllib.request.urlopen(url, timeout=20) as response:
        data = response.read(2**21)
    if len(data) == 2**21:
        raise ValueError("Arch download too large")
    dest.write_bytes(data)


def extract(tmp, dest):
    requirements()
    for name, (version, digest, signer) in PACKAGES.items():
        package = tmp / f"{name}-{version}-x86_64.pkg.tar.zst"
        url = f"https://archive.archlinux.org/packages/{name[0]}/{name}/{package.name}"
        sig = package.with_suffix(".zst.sig")
        stash = cache("builds")
        for file, suffix in [(package, ""), (sig, ".sig")]:
            local = stash / file.name
            if not local.exists():
                local = base("CACHE_HOME", ".cache") / "eidolon/builds" / file.name
            if local.is_file() and not local.is_symlink() and local.stat().st_size < 2**21:
                shutil.copyfile(local, file)
            else:
                fetch(url + suffix, file)
        if hashlib.sha256(package.read_bytes()).hexdigest() != digest:
            raise ValueError(f"Checksum mismatch for {name}")

        check = subprocess.run(
            [
                "gpgv",
                "--keyring",
                str(KEYRING),
                "--status-fd",
                "1",
                str(sig),
                str(package),
            ],
            timeout=15,
            check=False,
            capture_output=True,
            text=True,
        )
        if (
            check.returncode
            or f"[GNUPG:] VALIDSIG {signer} " not in check.stdout
            or any(tag in check.stdout for tag in ("REVKEYSIG", "EXPKEYSIG", "EXPSIG"))
        ):
            raise ValueError(
                f"Cannot verify pinned Arch signature for {name}. Check the pacman keyring."
            )
        for file in (package, sig):
            local = stash / file.name
            if not local.exists() and not local.is_symlink():
                try:
                    with local.open("xb") as stream:
                        stream.write(file.read_bytes())
                except FileExistsError:
                    pass
        subprocess.run(
            ["bsdtar", "-xf", str(package), "-C", str(tmp), "usr"],
            check=True,
            timeout=15,
        )
        shutil.copyfile(
            tmp / "usr/share/licenses" / name / "LICENSE", dest / ("LICENSE." + name)
        )
    for lib in ("libwlroots-0.20.so", "libliftoff.so.0"):
        shutil.copyfile(tmp / "usr/lib" / lib, dest / lib)
    return tmp / "usr"
