import sys

from .paths import settings_path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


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
    api_key_env: str = Field(default="EIDOLON_API_KEY", pattern=r"^[A-Za-z_]\w*$")
    timeout: float = Field(default=20, gt=0, le=180)


class Editor(Section):
    command: str = ""


class Preview(Section):
    debounce_ms: int = Field(default=130, ge=50, le=2000)
    live_window: bool = True
    backend: Literal["auto", "nested", "simulated", "isolated"] = "auto"
    open_image: bool = False
    enabled: bool = True
    auto_preview: bool = True
    keep_images: bool = False
    display: Literal["auto", "inline", "viewer", "text"] = "auto"
    comparison: Literal["side", "slider", "before", "after"] = "slider"
    timeout: float = Field(default=15, ge=1, le=60)
    wallpaper: str = ""
    gpu: str = ""


class UI(Section):
    root: str = ""
    startup: Literal["home", "check", "composer"] = "home"
    confirm_exit: bool = False
    mascot: bool = True
    animations: bool = True
    color: Literal["auto", "truecolor", "256", "ansi", "mono"] = "auto"
    detail: Literal["compact", "detailed"] = "compact"
    group: bool = True
    show_acknowledged: bool = False
    theme: Literal["tokyo-night", "native", "light", "mono"] = "tokyo-night"
    compact: bool = True
    show_existing_issues: bool = False


class Settings(Section):
    ai: AI = AI()
    editor: Editor = Editor()
    preview: Preview = Preview()
    ui: UI = UI()


def load_settings(**overrides) -> Settings:
    path = settings_path()
    try:
        data = tomllib.loads(path.read_text()) if path.is_file() else {}
        ai = data.setdefault("ai", {})
        if not isinstance(ai, dict):
            raise TypeError("Expected an AI settings table")
        ai.update({k: v for k, v in overrides.items() if v is not None})
        return Settings.model_validate(data)
    except (ValidationError, ValueError, TypeError):
        raise ValueError(
            f"Invalid Eidolon settings or AI overrides. Check {path}"
        ) from None
