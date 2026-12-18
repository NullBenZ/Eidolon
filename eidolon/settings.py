import os
from pathlib import Path

try:
    import tomllib
except ImportError:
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
    backend: Literal["auto", "simulated", "isolated"] = "auto"
    open_image: bool = False


class Settings(Section):
    ai: AI = AI()
    editor: Editor = Editor()
    preview: Preview = Preview()


def load_settings(**overrides) -> Settings:
    path = (
        Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
        / "eidolon/config.toml"
    )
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
