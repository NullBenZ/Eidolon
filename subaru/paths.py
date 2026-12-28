"""Only persistent, user-owned data belongs under XDG_DATA_HOME."""

import os
from pathlib import Path


def base(name, fallback):
    value = Path(os.getenv("XDG_" + name, ""))
    return value if value.is_absolute() else Path.home() / fallback


def config_home():
    return base("CONFIG_HOME", ".config")


def preference(root, filename):
    current = root / "subaru" / filename
    old = root / "eidolon" / filename
    if not os.path.lexists(current) and old.is_file():
        return old
    return current


def settings_path():
    return preference(config_home(), "config.toml")


def native_dir():
    return base("DATA_HOME", ".local/share") / "subaru/native"


def cache(name):
    path = base("CACHE_HOME", ".cache") / "subaru" / name
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def sessions():
    root = Path(os.getenv("XDG_RUNTIME_DIR", ""))
    try:
        if (
            root.is_absolute()
            and root.stat().st_uid == os.getuid()
            and not root.stat().st_mode & 0o077
        ):
            path = root / "subaru/sessions"
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            return path if os.access(path, os.W_OK) else None
    except OSError:
        pass
    return None  # tempfile creates a private directory even without a session
