"""File operations shared by editing, undo and include snapshots."""

import hashlib
import os
import re
import stat
import tempfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

MAX_FILE = 4 * 1024 * 1024


def read_config(path: Path) -> bytes:
    if not stat.S_ISREG(path.stat().st_mode):
        raise ValueError(f"Expected a regular file at {path}")
    with path.open("rb") as stream:
        data = stream.read(MAX_FILE + 1)
    if len(data) > MAX_FILE or b"\0" in data:
        raise ValueError(f"Expected UTF-8 text up to 4 MiB at {path}")
    data.decode("utf-8")
    return data


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def get_file_hash(path: Path) -> str:
    return digest(read_config(path)) if path.exists() else ""


def check_writable(path: Path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(
            f"Refusing to replace a non-regular file or hard link at {path}"
        )
    if (
        info.st_uid != os.geteuid()
        or not info.st_mode & 0o222
        or not os.access(path, os.W_OK)
    ):
        raise PermissionError(
            f"{path} is not writable by its owner. Check permissions."
        )
    return info


def _write(stream, data: bytes):
    if stream.write(data) != len(data):
        raise OSError("Incomplete write")
    stream.flush()
    os.fsync(stream.fileno())


def backup_file(path: Path, suffix="bak", data: bytes | None = None) -> Path:
    path = path.resolve(strict=True)
    if data is None:
        data = read_config(path)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    counter = 0
    while True:
        name = f"{path.name}.{stamp}" + (f"_{counter}" if counter else "")
        dest = path.with_name(f"{name}.{suffix}")
        counter += 1
        if dest.with_suffix(".restored").exists():
            continue
        try:
            fd = os.open(dest, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            continue
        try:
            with os.fdopen(fd, "wb") as f:
                _write(f, data)
            return dest
        except BaseException:
            dest.unlink(missing_ok=True)
            raise


def replace(
    path: Path, data: bytes, original: bytes, validate: Callable, suffix="bak"
) -> Path:
    """Stage and sync the reviewed bytes in the target directory before committing."""
    info = check_writable(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".eidolon-")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchown(fd, -1, info.st_gid)
            os.fchmod(fd, stat.S_IMODE(info.st_mode) & 0o777)
            _write(f, data)
        validate()
        backup = backup_file(path, suffix, original)
        try:
            current = check_writable(path)
            if (not os.path.samestat(info,current) or current.st_mode!=info.st_mode
                or current.st_gid!=info.st_gid or get_file_hash(path)!=digest(original)) :
                raise ValueError("Conflict. File changed during save.")
            os.replace(tmp, path)
        except Exception:
            backup.unlink(missing_ok=True)
            raise
        dir_fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
        return backup
    finally:
        Path(tmp).unlink(missing_ok=True)


def backups(path: Path, suffix="bak"):
    if path.name.endswith(".bak"):
        raise ValueError("Pass the original file path")
    pattern = re.compile(re.escape(path.name) + r"\.(\d{1,20}(?:_\d{1,20}){0,2})\." + re.escape(suffix))
    candidates = {
        tuple(map(int, m[1].split("_"))): f
        for f in path.parent.iterdir()
        if (m := pattern.fullmatch(f.name)) and not f.is_symlink() and f.is_file()
    }
    return [candidates[key] for key in sorted(candidates, reverse=True)]


def undo(link: Path, selected=None, reviewed=None, validate=None) -> Path:
    path = link.resolve(strict=True)
    check_writable(path)
    candidates = backups(path)
    if not candidates:
        raise ValueError("Nothing left to undo")
    latest = selected or candidates[0]
    if latest not in candidates:
        raise ValueError("Conflict. Backup unavailable.")
    restored = latest.with_suffix(".restored")
    if restored.exists() or restored.is_symlink():
        raise ValueError(f"Restore history conflict at {restored}")
    original = read_config(path)
    previous = read_config(latest)

    if reviewed is not None and reviewed != (path, original, previous):
        raise ValueError("Conflict. Reviewed files changed.")

    def verify():
        if validate:
            validate()
        if (
            link.resolve(strict=True) != path
            or latest.is_symlink()
            or read_config(latest) != previous
        ):
            raise ValueError("Conflict. Target or backup changed during undo.")

    replace(path, previous, original, verify, "pre-undo")
    latest.rename(restored)
    return latest
