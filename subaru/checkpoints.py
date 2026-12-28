"""Versioned history. The transaction lock serializes publication and retention."""

import json
import os
import re
import stat
import sys
import tempfile
import time
import uuid
from pathlib import Path

from . import paths, storage
from .diagnostics import redact, safe_text

ID = re.compile("[a-f0-9]{32}")
HASH = re.compile("[a-f0-9]{64}")


def directory(create=False):
    base = paths.base("STATE_HOME", ".local/state") / "subaru"
    root = base / "checkpoints"
    for folder in (base, root):
        if create:
            folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        if os.path.lexists(folder):
            private(folder, True)
    return root


def private(path, folder=False):
    st = path.lstat()
    if (
        st.st_uid != os.getuid()
        or st.st_mode & (0o022 if folder else 0o077)
        or not (
            stat.S_ISDIR(st.st_mode)
            if folder
            else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
        )
    ):
        raise ValueError("Unsafe checkpoint permissions or link")
    return st


def checksum(data):
    return storage.digest(json.dumps(data, sort_keys=True).encode())


def load(token):
    if not ID.fullmatch(token):
        raise ValueError("Expected the full checkpoint ID")
    folder = directory() / token
    private(folder, True)
    meta = folder / "record.json"
    private(meta)
    try:
        record = json.loads(storage.read_config(meta))
        if (
            record.pop("checksum") != checksum(record)
            or record["version"] != 1
            or record["id"] != token
            or record["kind"] not in {"apply", "restore", "manual", "trial"}
            or type(record["number"]) is not int
            or record["number"] < 1
            or type(record["time"]) is not int
            or not 0 < record["time"] < 2**63
            or type(record["pinned"]) is not bool
            or record["parent"] is not None
            and not ID.fullmatch(record["parent"])
            or not isinstance(record["graph"], dict)
            or not Path(record["root"]).is_absolute()
            or not record["files"]
            or not isinstance(record["summary"], str)
            or not isinstance(record["files"], list)
            or len(record["files"]) > 512
        ):
            raise ValueError("Invalid checkpoint")
        for link, (real, digest) in record["graph"].items():
            if not (
                Path(link).is_absolute()
                and Path(real).is_absolute()
                and HASH.fullmatch(digest)
            ):
                raise ValueError("Invalid dependency")
        seen = set()
        for row in record["files"]:
            target = Path(row["target"])
            if (
                not target.is_absolute()
                or target in seen
                or not HASH.fullmatch(row["old"])
                or not HASH.fullmatch(row["new"])
                or not isinstance(row["backup"], str)
                or type(row["mode"]) is not int
                or not 0 <= row["mode"] <= 0o777
                or not isinstance(row["cut"], list)
                or any(type(n) is not int or n < 0 for n in row["cut"])
                or len(row["cut"]) != 2
                or not row["cut"][0] <= row["cut"][1] <= storage.MAX_FILE
            ):
                raise ValueError("Invalid checkpoint file")
            seen.add(target)
        return record
    except (AttributeError, KeyError, ValueError, TypeError, RecursionError) as exc:
        raise ValueError("Corrupt or unsupported checkpoint") from exc


def history(query="", root=None):
    result = []
    for folder in directory().glob("?" * 32):
        if not ID.fullmatch(folder.name):
            continue
        try:
            record = load(folder.name)
        except (OSError, ValueError):
            result.append(
                {
                    "id": folder.name,
                    "kind": "damaged",
                    "number": 0,
                    "time": 0,
                    "summary": "Damaged record · recovery unavailable",
                    "files": [],
                    "root": "",
                }
            )
            continue
        if root and record["root"] != str(root):
            continue
        if query and query.casefold() not in search_text(record).casefold():
            continue
        result.append(record)
    return sorted(result, key=lambda r: r["number"], reverse=True)


def search_text(record):
    return " ".join(
        [
            record["root"],
            record["kind"],
            record["summary"],
            *(r["target"] for r in record["files"]),
        ]
    )


def splice(old, new):
    # Store just the changed interval. Offsets apply only to the verified old bytes.
    left = len(os.path.commonprefix([old, new]))
    right = len(os.path.commonprefix([old[left:][::-1], new[left:][::-1]]))
    return [left, len(old) - right], new[left : len(new) - right]


def publish(
    root,
    writes,
    backups,
    kind,
    *,
    graph=None,
    parent=None,
    label="",
    token=None,
    pinned=False,
):
    """Caller holds the journal directory flock. No metadata is a write authority."""
    folder = directory(True)
    token = token or uuid.uuid4().hex
    if not ID.fullmatch(token):
        raise ValueError("Invalid transaction identifier")
    if (folder / token).exists():
        return load(token)
    previous = history()
    record = {
        "version": 1,
        "id": token,
        "number": 1 + max((r["number"] for r in previous), default=0),
        "time": time.time_ns(),
        "kind": kind,
        "root": str(root),
        "files": [],
        "parent": parent,
        "pinned": pinned,
        "summary": label or kind.capitalize(),
        "graph": graph or {},
    }
    with tempfile.TemporaryDirectory(dir=folder, prefix=".pending-") as temp:
        stage = Path(temp)
        for i, ((path, (before, after)), backup) in enumerate(
            zip(writes.items(), backups, strict=True)
        ):
            if kind == "manual":
                cut, content = [0, 0], before
            else:
                if storage.read_config(backup) != before:
                    raise ValueError("Backup changed")
                cut, content = splice(before, after)
            data = stage / f"{i}.part"
            with data.open("xb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                storage._write(stream, content)
            record["files"].append(
                {
                    "target": str(path),
                    "backup": str(backup) if backup else "",
                    "old": storage.digest(before),
                    "new": storage.digest(after),
                    "cut": cut,
                    "mode": path.lstat().st_mode & 0o777,
                }
            )
        storage.save_record(
            stage / "record.json", {**record, "checksum": checksum(record)}, create=True
        )
        stage.rename(folder / token)
        storage._sync(folder)
    return record


def graph(cfg):
    return {k: [real, h] for k, (real, h) in cfg.files.items()}


def record(writes, backups, context=None, *, kind="apply", token=None):
    """An index failure must never turn a completed write into a retry."""
    if not writes or all(a == b for a, b in writes.values()):
        return
    try:
        root = next(iter(writes))
        options = {}
        if context:
            old, new, parent = context
            root = old.root
            options = {"graph": graph(old), "parent": parent}
            if parent:
                kind = "restore"
            keys = [
                k
                for k in sorted(old.effective.keys() | new.effective.keys())
                if old.effective.get(k) != new.effective.get(k)
            ]
            if keys:
                from .visual import NESTED

                key = keys[0]
                label = key
                if key in NESTED:
                    label += f"   {old.effective.get(key, 'default')} → {new.effective.get(key, 'default')}"
                options["label"] = redact(safe_text(label))[:90] + (
                    f"   +{len(keys) - 1}" if len(keys) > 1 else ""
                )
        publish(root, writes, backups, kind, token=token, **options)
    except Exception:  # noqa: BLE001 - index errors must not invite retrying a completed write
        print(
            "Change saved. Checkpoint indexing failed. Keep the original backups.",
            file=sys.stderr,
        )


def manual(root, label="", pinned=True):
    from .workspace import Workspace

    if len(label) > 100 or not label.isprintable() or redact(label) != label:
        raise ValueError("Use a short description without sensitive information")
    work = Workspace(root, root)
    with work.temp, storage._transaction():
        cfg = work.base.cfg
        if work.base.coverage["missing_sources"]:
            raise ValueError(
                "Missing sources · resolve the graph before taking a checkpoint"
            )
        work.verify()
        writes = {p: (f.original, f.original) for p, f in work.files.items()}
        return publish(
            work.root,
            writes,
            [None] * len(writes),
            "manual",
            graph=graph(cfg),
            label=label or "Manual checkpoint",
            pinned=pinned,
        )


def material(record):
    """Verify backup, part and reconstructed applied content before offering a draft."""
    record = load(record["id"])
    folder = directory() / record["id"]
    result = {}
    total = 0
    for i, row in enumerate(record["files"]):
        path = Path(row["target"])
        part = folder / f"{i}.part"
        if private(part).st_size > storage.MAX_FILE:
            raise ValueError("Invalid checkpoint size")
        # A UTF-8 character can straddle the common prefix. Decode only after joining.
        with os.fdopen(
            os.open(part, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as f:
            delta = f.read(storage.MAX_FILE + 1)
        if record["kind"] == "manual":
            old = new = delta
        else:
            backup = Path(row["backup"])
            if not os.path.lexists(backup) and backup.suffix == ".bak":
                backup = backup.with_suffix(".restored")
            if backup.suffix not in {
                ".bak",
                ".restored",
                ".pre-undo",
            } or backup not in storage.backups(path, backup.suffix[1:]):
                raise ValueError("Missing or unrelated backup")
            private(backup)
            old = storage.read_config(backup)
            start, end = row["cut"]
            new = old[:start] + delta + old[end:]
        total += len(old) + len(new)
        if (
            total > 64 << 20
            or storage.digest(old) != row["old"]
            or storage.digest(new) != row["new"]
        ):
            raise ValueError("Checkpoint content mismatch")
        result[path] = (old, new)
    return result


def prune(settings, apply=False):
    """Only private sidecars. Never remove adjacent backups, active journals or pins."""
    from contextlib import nullcontext

    with storage._transaction() if apply else nullcontext():
        root = directory()
        cutoff = time.time_ns() - settings.days * 86400 * 10**9
        protected = set()
        candidates = []
        total = 0
        for i, r in enumerate(history()):
            if not r["files"]:
                continue
            folder = root / r["id"]
            expected = {"record.json", *(f"{n}.part" for n in range(len(r["files"])))}
            if {p.name for p in folder.iterdir()} != expected:
                continue
            total += sum(private(p).st_size for p in folder.iterdir())
            if r["root"] not in protected:
                try:
                    material(r)
                except (ValueError, OSError):
                    continue
                protected.add(r["root"])
                continue
            if r["pinned"] or (i < settings.limit and r["time"] >= cutoff):
                continue
            candidates.append(r["id"])
            if apply:
                material(r)
                tomb = root / (".retired-" + r["id"])
                folder.rename(tomb)
                storage._sync(root)
                for name in expected:
                    (tomb / name).unlink()
                tomb.rmdir()
                storage._sync(root)
        return {
            "private_bytes_before": total,
            "eligible": candidates,
            "removed": len(candidates) if apply else 0,
        }


def confirmed(tx):
    """A durable confirmed journal can be revisited. Reuse its transaction ID."""
    try:
        if (directory() / tx["id"]).exists():
            return
        writes = {}
        backups = []
        for row in tx["entries"]:
            path, backup = Path(row["target"]), Path(row["backup"])
            old, new = storage.read_config(backup), storage.read_config(path)
            if (storage.digest(old), storage.digest(new)) != (row["old"], row["new"]):
                raise ValueError("Trial material changed")
            writes[path] = old, new
            backups.append(backup)
        files = {k: v[:2] for k, v in tx["files"].items()}
        publish(
            tx["root"],
            writes,
            backups,
            "trial",
            token=tx["id"],
            graph=files,
            label="Confirmed trial",
        )
    except Exception:  # noqa: BLE001 - index errors must not invite retrying a completed write
        print(
            "Trial retained. Checkpoint unavailable. Keep the trial backups.",
            file=sys.stderr,
        )
