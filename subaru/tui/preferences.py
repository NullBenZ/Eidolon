"""Validated edits to the existing TOML file and hash-only acknowledgements."""

import os
import tempfile
from pathlib import Path
from typing import get_args
from urllib.parse import urlsplit

from ..diagnostics import redact
from ..paths import base, preference, settings_path
from ..settings import Settings, editor_command, load_settings

SECTIONS = {
    "General": ["editor.command", "ui.root", "ui.startup", "ui.confirm_exit"],
    "Appearance": [
        "ui.theme",
        "ui.color",
        "ui.background",
        "ui.artwork",
        "ui.interface",
        "ui.constellation",
        "ui.animations",
        "ui.compact",
        "ui.mascot",
    ],
    "Preview": [
        "preview.enabled",
        "preview.debounce_ms",
        "preview.live_window",
        "preview.auto_preview",
        "preview.backend",
        "preview.gpu",
        "preview.wallpaper",
        "preview.display",
        "preview.comparison",
        "preview.keep_images",
        "preview.timeout",
    ],
    "AI": [
        "ai.enabled",
        "ai.provider",
        "ai.model",
        "ai.base_url",
        "ai.api_key_env",
        "ai.timeout",
    ],
    "Recovery": ["recovery.timeout", "recovery.limit", "recovery.days"],
    "Diagnostics": [
        "ui.group",
        "ui.show_existing_issues",
        "ui.show_acknowledged",
        "ui.detail",
    ],
}


def options(settings, key):
    section, name = key.split(".")
    obj = getattr(settings, section)
    cls = type(obj)
    return getattr(obj, name), getattr(cls, name), get_args(cls.__annotations__[name])


def write(path, text, expected):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
            if (
                path.is_symlink()
                or (path.read_text() if path.exists() else "") != expected
            ):
                raise ValueError(
                    "Settings changed externally or linked. Reload before editing."
                )
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def save(settings, key, value):
    import tomlkit

    path = settings_path()
    original = path.read_text() if path.exists() else ""
    if load_settings() != settings:
        raise ValueError("Settings changed externally. Restart to reload.")
    doc = tomlkit.parse(original)
    section, name = key.split(".")
    if section not in doc:
        doc[section] = tomlkit.table()
    try:
        if isinstance(value, str) and (
            redact(value) != value or not value.isprintable() and value
        ):
            raise ValueError()
        if key == "editor.command":
            editor_command(value)
        if key == "ui.root" and value and not Path(value).expanduser().is_file():
            raise ValueError()
        if key == "ai.base_url" and value:
            url = urlsplit(value)
            if (
                url.scheme not in ("http", "https")
                or not url.hostname
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise ValueError()
        if section == "recovery" or name == "debounce_ms":
            value = int(value)
        elif name == "timeout":
            value = float(value)
        doc[section][name] = value
        data = doc.unwrap()
        if path.parent.name == "eidolon":
            data.setdefault("ai", {}).setdefault("api_key_env", "EIDOLON_API_KEY")
        updated = Settings.model_validate(data)
    except (TypeError, ValueError):
        raise ValueError(
            "Invalid setting. Use an environment variable for credentials."
        ) from None
    write(path, tomlkit.dumps(doc), original)
    return updated


def acknowledgements(key=None, remove=False):
    path = preference(base("STATE_HOME", ".local/state"), "acknowledged")
    old = path.read_text() if path.exists() else ""
    values = set(old.splitlines())
    if key:
        (values.discard if remove else values.add)(key)
        write(path, "".join(v + "\n" for v in sorted(values)), old)
    return values
