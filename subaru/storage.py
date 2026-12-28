"""File operations shared by editing, undo and include snapshots."""

import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

MAX_FILE = 4 * 1024 * 1024


def read_config(path: Path) -> bytes:
    # The loader resolves intentional links first. Check the opened inode too,
    # so a replacement FIFO cannot block the watcher between stat and read.
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"Expected a regular file at {path}")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOCTTY)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise ValueError(f"Conflict opening {path}")
        data = stream.read(min(info.st_size, MAX_FILE) + 1)
        if len(data) != info.st_size:
            raise ValueError(f"Size changed or file exceeds 4 MiB at {path}")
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


def _sync(folder):
    fd = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def _stage(path, data):
    info = check_writable(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".subaru-")
    try:
        with os.fdopen(fd, "wb") as f:
            os.fchown(fd, -1, info.st_gid)
            os.fchmod(fd, stat.S_IMODE(info.st_mode) & 0o777)
            _write(f, data)
        yield info, Path(tmp)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _unchanged(path, info, original):
    current = check_writable(path)
    if (
        not os.path.samestat(info, current)
        or current.st_mode != info.st_mode
        or current.st_gid != info.st_gid
        or read_config(path) != original
    ):
        raise ValueError(f"Conflict. File changed during save: {path}")


def _publish(tmp, staged, data, path, info, original):
    """Use the same final conflict checks on apply, undo and recovery."""
    staged_info = tmp.lstat()
    if (
        staged_info.st_nlink != 1
        or staged_info.st_uid != info.st_uid
        or staged_info.st_gid != info.st_gid
        or stat.S_IMODE(staged_info.st_mode) != (info.st_mode & 0o777)
        or identity(tmp) != staged
        or read_config(tmp) != data
    ):
        raise ValueError("Staged file changed")
    _unchanged(path, info, original)
    os.replace(tmp, path)


def journal():
    from .paths import base

    return (
        base("STATE_HOME", ".local/state") / "eidolon" / "transaction.json"
    )  # Shared flock with existing watchdogs


@contextmanager
def _transaction(*, recovery=False):
    path = journal()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        info = os.fstat(fd)
        if info.st_uid != os.geteuid() or info.st_mode & 0o022:
            raise PermissionError("Unsafe transaction directory")
        if not recovery and (path.exists() or path.is_symlink()):
            raise ValueError(f"Pending recovery · {path} · use /recover")
        yield path
    finally:
        os.close(fd)


def replace(
    path: Path,
    data: bytes,
    original: bytes,
    validate: Callable,
    suffix="bak",
    context=None,
) -> Path:
    with _transaction():
        from . import checkpoints

        backup = _replace(path, data, original, validate, suffix)
        checkpoints.record({path: (original, data)}, [backup], context)
        return backup


def _replace(
    path: Path,
    data: bytes,
    original: bytes,
    validate: Callable,
    suffix="bak",
    context=None,
) -> Path:
    """Stage and sync the reviewed bytes in the target directory before committing."""
    with _stage(path, data) as (info, tmp):
        staged = identity(tmp)
        validate()
        backup = backup_file(path, suffix, original)
        try:
            _sync(path.parent)
            if read_config(backup) != original:
                raise ValueError("Backup changed")
            _publish(tmp, staged, data, path, info, original)
        except Exception:
            backup.unlink(missing_ok=True)
            raise
        _sync(path.parent)
        return backup


def backups(path: Path, suffix="bak"):
    if path.name.endswith(".bak"):
        raise ValueError("Pass the original file path")
    pattern = re.compile(
        re.escape(path.name) + r"\.(\d{1,20}(?:_\d{1,20}){0,2})\." + re.escape(suffix)
    )
    candidates = {
        tuple(map(int, m[1].split("_"))): f
        for f in path.parent.iterdir()
        if (m := pattern.fullmatch(f.name)) and not f.is_symlink() and f.is_file()
    }
    return [candidates[key] for key in sorted(candidates, reverse=True)]


@_transaction()
def undo(link: Path, selected=None, reviewed=None, validate=None, context=None) -> Path:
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

    from . import checkpoints

    saved = _replace(path, previous, original, verify, "pre-undo")
    checkpoints.record({path: (original, previous)}, [saved], context, kind="restore")
    latest.rename(restored)
    _sync(path.parent)
    return latest


def identity(path):
    info = path.lstat()
    return [info.st_dev, info.st_ino]


def _recover(path, entries, remove=True):
    # A crash may occur between rename and recording progress. The staged
    # inode and hash together identify our writes, including that last one.
    results = []
    unresolved = False
    for row in reversed(entries):
        dest, backup = Path(row["target"]), Path(row["backup"])
        try:
            if dest.resolve() != dest or backup.parent != dest.parent:
                raise ValueError("Recovery path changed")
            current = read_config(dest)
            if digest(current) == row["old"]:
                results.append(f"Original present · {dest}")
                continue

            def verify(dest=dest, backup=backup, current=current, row=row):
                info = check_writable(dest)
                if (
                    dest.resolve() != dest
                    or identity(dest) != row["staged"]
                    or info.st_mode != row.get("mode", info.st_mode)
                    or info.st_gid != row.get("gid", info.st_gid)
                    or digest(current) != row["new"]
                    or backup not in backups(dest)
                    or get_file_hash(backup) != row["old"]
                ):
                    raise ValueError("Unrelated change or backup mismatch")

            verify()
            original = read_config(backup)
            if digest(original) != row["old"]:
                raise ValueError("Backup changed")
            with _stage(dest, original) as (info, tmp):
                staged = identity(tmp)
                verify()
                _publish(tmp, staged, original, dest, info, current)
                _sync(dest.parent)
            results.append(f"Restored · {dest}")
        except (ValueError, OSError) as exc:
            unresolved = True
            results.append(f"Unresolved · {dest} · {exc}")
    if not unresolved and remove:
        path.unlink()
        _sync(path.parent)
    return results


def save_record(path, data, *, create=False):
    encoded = json.dumps(data).encode()
    if len(encoded) > MAX_FILE:
        raise ValueError("Recovery record too large")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            _write(stream, encoded)
            if create:
                os.link(tmp, path)
            else:
                os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)
    _sync(path.parent)


def read_journal():
    path = journal()
    info = path.lstat()
    if (
        info.st_uid != os.geteuid()
        or info.st_nlink != 1
        or info.st_mode & 0o077
        or not stat.S_ISREG(info.st_mode)
    ):
        raise PermissionError("Unsafe recovery record")
    return read_config(path)


def validate_entries(entries):
    if not isinstance(entries, list) or not entries:
        raise ValueError("Invalid recovery record")
    targets = set()
    for row in entries:
        if (
            not isinstance(row, dict)
            or not all(
                isinstance(row.get(k), str) for k in ("target", "backup", "old", "new")
            )
            or row["target"] in targets
            or not all(re.fullmatch("[a-f0-9]{64}", row[key]) for key in ("old", "new"))
            or Path(row["target"]).parent != Path(row["backup"]).parent
            or row["backup"] == row["target"]
            or not Path(row["target"]).is_absolute()
            or not Path(row["backup"]).is_absolute()
            or not isinstance(row.get("staged"), list)
            or len(row["staged"]) != 2
            or any(type(n) is not int for n in row["staged"])
        ):
            raise ValueError("Invalid recovery entry")
        targets.add(row["target"])


def recover(reviewed):
    with _transaction(recovery=True) as path:
        if read_journal() != reviewed:
            raise ValueError("Recovery record changed")
        entries = json.loads(reviewed)
        validate_entries(entries)
        return _recover(path, entries)


def replace_many(writes, validate, trial=None, *, context=None):
    """Stage all files before the first rename. Roll back only known writes."""
    from contextlib import ExitStack

    with _transaction() as record, ExitStack() as stack:
        writes = dict(writes)
        if not writes:
            return []
        validate()
        stages = {}
        for dest, (old, new) in writes.items():
            info, tmp = stack.enter_context(_stage(dest, new))
            _unchanged(dest, info, old)
            stages[dest] = info, tmp
        rows = []
        for dest, (old, new) in writes.items():
            backup = backup_file(dest, data=old)
            _sync(dest.parent)
            rows.append(
                {
                    "target": str(dest),
                    "mode": stages[dest][0].st_mode,
                    "gid": stages[dest][0].st_gid,
                    "backup": str(backup),
                    "old": digest(old),
                    "new": digest(new),
                    "staged": identity(stages[dest][1]),
                }
            )
        validate()
        for row in rows:
            backup = Path(row["backup"])
            if backup.is_symlink() or get_file_hash(backup) != row["old"]:
                raise ValueError("Backup changed")
        applied = []
        if trial is None:
            save_record(record, rows, create=True)
        else:
            trial.prepare(record, rows)
        try:
            if trial is not None:
                trial.arm(record)
            for row in rows:
                dest = Path(row["target"])
                if dest.resolve() != dest:
                    raise ValueError("Target path changed")
                info, tmp = stages[dest]
                if get_file_hash(Path(row["backup"])) != row["old"]:
                    raise ValueError("Backup changed")
                old, new = writes[dest]
                _publish(tmp, row["staged"], new, dest, info, old)
                applied.append(str(dest))
                _sync(dest.parent)
            if trial is not None:
                return trial.pending(record)
        except Exception as exc:
            results = _recover(record, rows)
            if trial is not None and applied and not record.exists():
                results.append(trial.restored())
            raise RuntimeError(
                "\n".join([f"{exc} · applied {applied}", *results])
            ) from exc
        record.unlink()
        _sync(record.parent)
        from . import checkpoints

        backups_written = [Path(row["backup"]) for row in rows]
        checkpoints.record(writes, backups_written, context)
        return backups_written
