"""Typed application configuration backed by environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[3]
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class Settings(BaseSettings):
    """Runtime settings with safe local-first defaults."""

    model_config = SettingsConfigDict(
        env_file=str(PROJECT_ROOT / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="Local AI Agent")
    app_version: str = Field(default="0.1.0")
    app_env: Literal["development", "test", "production"] = Field(default="development")
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = Field(
        default="INFO"
    )

    backend_host: str = Field(default="127.0.0.1")
    backend_port: int = Field(default=8000, ge=1, le=65535)

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://127.0.0.1:3000", "http://localhost:3000"]
    )
    data_dir: str = Field(default=str(PROJECT_ROOT / "data"))
    database_path: str = Field(default=str(PROJECT_ROOT / "data" / "agent.db"))
    sqlite_busy_timeout_ms: int = Field(default=5000, ge=100, le=60000)

    backup_enabled: bool = Field(default=True)
    backup_dir: str = Field(default=str(PROJECT_ROOT / "data" / "backups"))
    backup_interval_days: int = Field(default=7, ge=1, le=365)
    backup_keep_count: int = Field(default=8, ge=1, le=100)
    backup_copy_dir: str = Field(default="")

    workspace_root: str = Field(default=str(PROJECT_ROOT))
    workspace_list_max_entries: int = Field(default=200, ge=1, le=2000)
    workspace_read_max_bytes: int = Field(default=131072, ge=1024, le=2097152)
    notes_subdir: str = Field(default="data/notes")
    notes_max_bytes: int = Field(default=65536, ge=256, le=524288)

    ollama_base_url: str = Field(default="http://127.0.0.1:11434")
    ollama_model: str = Field(default="qwen3:1.7b", min_length=1, max_length=128)
    ollama_connect_timeout_seconds: float = Field(default=5.0, ge=0.5, le=30.0)
    ollama_response_timeout_seconds: float = Field(default=120.0, ge=5.0, le=600.0)

    chat_max_message_length: int = Field(default=4000, ge=1, le=32000)
    chat_context_max_messages: int = Field(default=10, ge=0, le=50)
    chat_context_max_chars: int = Field(default=12000, ge=500, le=64000)
    max_request_body_bytes: int = Field(default=32768, ge=1024, le=1048576)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors_origins(cls, value: object) -> list[str]:
        """Accept either a comma-separated string or a list of origin URLs."""
        if isinstance(value, str):
            return [item.strip() for item in value.split(",") if item.strip()]
        if isinstance(value, list):
            return [str(item).strip() for item in value if str(item).strip()]
        raise ValueError("cors_origins must be a list or comma-separated string")

    @field_validator("backup_copy_dir", mode="before")
    @classmethod
    def normalize_backup_copy_dir(cls, value: object) -> str:
        """Trim whitespace on optional secondary backup directory."""
        if value is None:
            return ""
        return str(value).strip()

    @field_validator("ollama_base_url")
    @classmethod
    def validate_local_ollama_url(cls, value: str) -> str:
        """Restrict Ollama base URL strictly to local loopback HTTP."""
        normalized = value.strip().rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme != "http" or (parsed.hostname or "").lower() not in _LOOPBACK_HOSTS:
            raise ValueError(
                "ollama_base_url must use http:// on a loopback host (127.0.0.1, localhost, or ::1)"
            )
        return normalized

    def resolve_database_path(self) -> str:
        """Return configured SQLite path, defaulting to <repo_root>/data/agent.db (or :memory: in test env)."""
        if self.app_env == "test" and "database_path" not in self.model_fields_set:
            return ":memory:"
        configured = self.database_path.strip()
        if configured:
            return configured
        return str(PROJECT_ROOT / "data" / "agent.db")


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
