"""Read-through compatibility and opt-in, create-only preference migration."""

import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from . import paths, storage
from .diagnostics import redact
from .settings import Settings, tomllib


def private_file(path: Path):
    for p in (path.parent, path):
        info = p.lstat()
        if p.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("Unsafe migration path")
    if info.st_nlink != 1 or not info.st_mode & 0o400:
        raise ValueError("Unsafe preference file")
    return storage.read_config(path)


def preferences(path, data):
    if path.name == "acknowledged":
        if any(not re.fullmatch(rb"[a-f0-9]{64}", v) for v in data.splitlines()):
            raise ValueError("Unrecognized acknowledgement")
        return data
    # Never copy comments, unknown fields, environment contents or endpoint secrets.
    config = tomllib.loads(data.decode())
    settings = Settings.model_validate(config)
    url = urlsplit(settings.ai.base_url)
    if url.username or url.password or url.query or url.fragment:
        raise ValueError("Review provider URL")
    config.setdefault("ai", {}).setdefault("api_key_env", "EIDOLON_API_KEY")
    lines = ["# Subaru migration v1"]
    for section, values in config.items():
        lines.append(f"[{section}]")
        for key, value in values.items():
            if isinstance(value, str) and (
                redact(value) != value or not value.isprintable()
            ):
                raise ValueError("Review preference privately")
            lines.append(f"{key} = {json.dumps(value, ensure_ascii=False)}")
    result = "\n".join(lines) + "\n"
    Settings.model_validate(tomllib.loads(result))
    return result.encode()


def plan():
    state = paths.base("STATE_HOME", ".local/state")
    for root, name in ((paths.config_home(), "config.toml"), (state, "acknowledged")):
        old, new = (root / app / name for app in ("eidolon", "subaru"))
        if not os.path.lexists(old):
            continue
        try:
            data = preferences(old, private_file(old))
            action = "copy"
            if os.path.lexists(new):
                action = "identical" if private_file(new) == data else "conflict"
            elif new.parent.is_symlink():
                action = "conflict"
            yield new, action, data
        except (TypeError, ValueError, OSError):
            yield new, "manual review", b""


def migrate(apply=False, as_json=False):
    pending = os.path.lexists(storage.journal())
    copies = list(plan())
    rows = {dest.name: action for dest, action, data in copies}
    blocked = pending or any(a in {"conflict", "manual review"} for a in rows.values())
    if apply and not blocked and "copy" in rows.values():
        with storage._transaction():
            if copies != list(plan()):
                raise ValueError("Legacy preferences changed. Review again.")
            for dest, action, data in copies:
                if action != "copy":
                    continue
                dest.parent.mkdir(mode=0o700, exist_ok=True)
                info = dest.parent.lstat()
                if (
                    dest.parent.is_symlink()
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o022
                ):
                    raise ValueError("Unsafe migration destination")
                with tempfile.NamedTemporaryFile(dir=dest.parent) as f:
                    storage._write(f, data)
                    os.link(f.name, dest)
                storage._sync(dest.parent)
                if private_file(dest) != data:
                    raise ValueError("Migration verification failed")
                rows[dest.name] = "verified"
    for directory, label in (
        (storage.journal().with_name("history.json"), "trial history"),
        (paths.base("DATA_HOME", ".local/share") / "eidolon/native", "native"),
        (paths.base("CACHE_HOME", ".cache") / "eidolon/builds", "dependencies"),
    ):
        if directory.exists():
            rows[label] = "shared in place"
    if pending:
        rows["transaction"] = "pending · use subaru status first"
    if as_json:
        print(json.dumps({"version": 1, "blocked": blocked, "items": rows}))
    else:
        print(
            "Migration v1 ·", "blocked" if blocked else "apply" if apply else "preview"
        )
        for key, value in rows.items():
            print(f"  {key:<18} {value}")
        print("Backups stay beside their sources. Originals are preserved.")
    return int(blocked)
