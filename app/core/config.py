from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=ROOT / ".env",
        env_file_encoding="utf-8",
        hide_input_in_errors=True,
        env_ignore_empty=True,
    )
    gemini_api_key: SecretStr | None = None
    gemini_base_url: str | None = Field(default=None, pattern=r"^https?://[^\s]+$")
    gemini_model: str = Field(default="gemini-2.5-flash", pattern=r"^[a-zA-Z0-9._:/-]+$")
    gemini_fallback_model: str | None = Field(
        default=None, pattern=r"^[a-zA-Z0-9._:/-]+$"
    )
    gemini_read_timeout: float = Field(default=50, ge=10, le=90)
    openalex_api_key: SecretStr | None = None
    database_path: Path = Path("data/risetra.sqlite3")
    log_level: Literal["INFO", "WARNING", "ERROR", "DEBUG"] = "INFO"
    port: int = Field(default=8000, ge=1, le=65535)

    @property
    def gemini_agent_timeout(self) -> float:
        # Allow up to two attempts, with connection overhead and retry delay.
        base = 2 * (self.gemini_read_timeout + 10) + 5
        # OpenAI-compatible streaming models (e.g. reasoning) use idle read timeouts.
        return max(240.0, base) if self.gemini_base_url else base

    @property
    def db_file(self) -> Path:
        return ROOT / self.database_path
