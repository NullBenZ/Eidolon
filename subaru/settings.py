"""Strict scalar settings shared by the CLI, TUI and renderer."""

import os
import re
import shlex
import sys
from dataclasses import dataclass, field, fields, replace
from typing import Literal, get_args

from .paths import settings_path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib


@dataclass(kw_only=True)
class Section:
    def __post_init__(self):
        # Settings contain only scalars and string choices. No TOML coercion.
        for option in fields(self):
            value = getattr(self, option.name)
            choices = get_args(option.type)
            if choices:
                valid = value in choices
            elif option.type is float:
                valid = type(value) in (float, int)
            else:
                valid = type(value) is option.type
            if not valid:
                raise ValueError(f"Invalid setting {option.name}")

    def model_copy(self, *, update=None):
        return replace(self, **(update or {}))


@dataclass(kw_only=True)
class AI(Section):
    enabled: bool = False
    provider: Literal[
        "openai-compatible",
        "openai",
        "responses",
        "anthropic",
        "gemini",
        "openrouter",
        "ollama",
    ] = "openai-compatible"
    model: str = ""
    base_url: str = ""
    api_key_env: str = "SUBARU_API_KEY"
    timeout: float = 20

    def __post_init__(self):
        super().__post_init__()
        if not 0 < self.timeout <= 180 or not re.fullmatch(
            r"[A-Za-z_]\w*", self.api_key_env
        ):
            raise ValueError("Invalid AI timeout or key variable")


@dataclass(kw_only=True)
class Editor(Section):
    command: str = ""


@dataclass(kw_only=True)
class Preview(Section):
    debounce_ms: int = 80
    live_window: bool = False
    backend: Literal["auto", "nested", "simulated", "isolated"] = "auto"
    open_image: bool = False
    enabled: bool = True
    auto_preview: bool = True
    keep_images: bool = False
    display: Literal["auto", "inline", "viewer", "text"] = "auto"
    comparison: Literal["side", "slider", "before", "after"] = "slider"
    timeout: float = 15
    wallpaper: str = ""
    gpu: str = ""

    def __post_init__(self):
        super().__post_init__()
        if not 50 <= self.debounce_ms <= 2000 or not 1 <= self.timeout <= 60:
            raise ValueError("Invalid preview debounce or timeout")


@dataclass(kw_only=True)
class UI(Section):
    root: str = ""
    startup: Literal["home", "check", "composer"] = "home"
    confirm_exit: bool = False
    mascot: bool = True
    artwork: Literal["pixel", "ascii", "off"] = "pixel"
    interface: Literal["standard", "minimal"] = "standard"
    background: Literal["terminal", "charcoal", "adaptive"] = "terminal"
    constellation: bool = True
    animations: bool = True
    color: Literal["auto", "truecolor", "256", "ansi", "mono"] = "auto"
    detail: Literal["compact", "detailed"] = "compact"
    group: bool = True
    show_acknowledged: bool = False
    theme: Literal["tokyo-night", "native", "light", "mono", "subaru"] = "subaru"
    compact: bool = True
    show_existing_issues: bool = False


@dataclass(kw_only=True)
class Recovery(Section):
    timeout: int = 15
    limit: int = 100
    days: int = 90

    def __post_init__(self):
        super().__post_init__()
        if (
            not 5 <= self.timeout <= 120
            or not 1 <= self.limit <= 10000
            or not 1 <= self.days <= 3650
        ):
            raise ValueError("Invalid recovery timeout or retention")


@dataclass(kw_only=True)
class Settings:
    recovery: Recovery = field(default_factory=Recovery)
    ai: AI = field(default_factory=AI)
    editor: Editor = field(default_factory=Editor)
    preview: Preview = field(default_factory=Preview)
    ui: UI = field(default_factory=UI)

    def __post_init__(self):
        for section in fields(self):
            value = getattr(self, section.name)
            if isinstance(value, dict):
                setattr(self, section.name, section.type(**value))
            elif not isinstance(value, section.type):
                raise TypeError(f"Invalid settings section {section.name}")

    @classmethod
    def model_validate(cls, data):
        return cls(**data)


def editor_command(command=""):
    argv = shlex.split(command or os.getenv("VISUAL") or os.getenv("EDITOR") or "nano")
    if not argv:
        raise ValueError("Specify an editor command")
    return argv


def load_settings(**overrides) -> Settings:
    path = settings_path()
    try:
        data = tomllib.loads(path.read_text()) if path.is_file() else {}
        ai = data.setdefault("ai", {})
        if not isinstance(ai, dict):
            raise TypeError("Expected an AI settings table")
        if path.parent.name == "eidolon":
            ai.setdefault("api_key_env", "EIDOLON_API_KEY")
        ai.update({k: v for k, v in overrides.items() if v is not None})
        return Settings.model_validate(data)
    except (ValueError, TypeError):
        raise ValueError(
            f"Invalid Subaru settings or AI overrides. Check {path}"
        ) from None
