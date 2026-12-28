"""Option metadata. Never persist IPC's 'current' fields or plugin options."""

import json
import re
from functools import lru_cache
from pathlib import Path

from eidolon.paths import base

BUNDLE = Path(__file__).parents[2] / "schema/hyprland-0.57.2.json"


@lru_cache
def bundled(legacy=False):
    path = BUNDLE.with_name("hyprland-0.54.0.json") if legacy else BUNDLE
    return json.loads(path.read_text())


def stub():
    for root in (
        base("DATA_HOME", ".local/share"),
        Path("/usr/local/share"),
        Path("/usr/share"),
    ):
        path = root / "hypr/stubs/hl.meta.lua"
        if path.is_file():
            return path


@lru_cache(maxsize=4)
def _types(path, identity):
    try:
        if path:
            return dict(
                re.findall(
                    r"^---@field \['([\w.-]+)'\] (\S+)", path.read_text(), re.MULTILINE
                )
            )
    except (OSError, UnicodeError):
        pass
    return {}


def stub_version():
    path = stub()
    if path:
        try:
            info = path.stat()
        except OSError:
            return None, None
        return path, (info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns)
    return None, None


def installed_types():
    return _types(*stub_version())


def schema(version="", runtime=None, *, legacy=False):
    from eidolon.visual import NESTED

    legacy = legacy or version.startswith("0.54.")
    offline = bundled(legacy)
    local = (
        {} if legacy or version and version != offline["version"] else installed_types()
    )
    use_fallback = legacy or not version or version == offline["version"]
    if legacy and not version.startswith("0.54."):
        runtime = None
    source = offline["version"] + " snapshot"
    live = {
        entry["name"].replace(":", "."): entry
        for entry in runtime or []
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
    }
    types = {**(offline["types"] if use_fallback else {}), **local}
    options = {}
    for key in types.keys() | live.keys():
        metadata = dict(offline["bounds"].get(key, {}) if use_fallback else {})
        metadata.update(live.get(key, {}))
        opts = metadata.get("map") or []
        choices = {
            k: v for row in opts if isinstance(row, dict) for k, v in row.items()
        }
        options[key] = {
            "name": key,
            "category": key.split(".")[0],
            "type": types.get(key),
            "languages": ["Hyprlang"] if legacy else ["Lua"],
            "introduced": None,
            "deprecated": None,
            "replacement": None,
            "default": metadata.get("default"),
            "minimum": metadata.get("min"),
            "maximum": metadata.get("max"),
            "allowed": choices,
            "runtime": key in live if isinstance(runtime, list) else None,
            "preview": key in NESTED,
            "type_source": "installed stub"
            if key in local
            else source
            if key in types
            else None,
            "bounds_source": "hyprctl descriptions"
            if key in live
            else source
            if metadata
            else None,
        }
    return options


@lru_cache(maxsize=1)
def dispatchers():
    result = set()
    for group, fields in bundled()["classes"].items():
        if group.startswith("Dsp"):
            prefix = group[3:-9].lower()
            result.update(
                (prefix + "." if prefix else "") + k
                for k, v in fields.items()
                if v.startswith("fun(")
            )
    return frozenset(result)


@lru_cache(maxsize=2)
def _reference(legacy, stub_key):
    # Same lifetime as the parsed stub. Never cache compositor metadata.
    return schema(legacy=legacy)


def attach(config, version=None, runtime=None):
    config.schema_version = version or ""
    legacy = config.root.endswith(".conf")
    if not version and runtime is None:
        config.options = _reference(legacy, None if legacy else stub_version())
    else:
        config.options = schema(config.schema_version, runtime, legacy=legacy)
    config.schema_reference = (
        "0.54.0"
        if legacy or config.schema_version.startswith("0.54.")
        else config.schema_version or bundled()["version"]
    )


def inherit(config, original):
    config.options = original.options
    config.schema_version = original.schema_version
    config.schema_reference = original.schema_reference


def current():
    from . import machine

    version = machine.query("version")
    if isinstance(version, dict) and version.get("version"):
        details = machine.query("descriptions")
        return version["version"], details if isinstance(details, list) else None
    return "", None


def availability(key, cfg):
    if key.startswith("plugin."):
        return "plugin"
    if key in cfg.options:
        return "supported"
    if cfg.schema_reference == "0.54.0" and key in bundled()["types"]:
        return "only in newer snapshot"
    if cfg.schema_reference == "0.57.2" and key in bundled(True)["types"]:
        return "only in older snapshot"
    return "unknown"
