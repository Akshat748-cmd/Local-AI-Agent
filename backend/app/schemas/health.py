"""Health and system status response schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    """Typed status payload returned by GET /api/health."""

    status: Literal["ok"] = Field(default="ok")
    app_name: str
    version: str
    environment: str
    timestamp: datetime


class BackendStatusInfo(BaseModel):
    """Live backend server status."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    app_name: str
    version: str
    environment: str
    host: str
    port: int


class OllamaStatusInfo(BaseModel):
    """Live Ollama connectivity and model status."""

    model_config = ConfigDict(extra="forbid")

    reachable: bool
    model: str
    model_available: bool
    status: Literal["ready", "model_missing", "unavailable", "error"]
    detail: str


class DatabaseStatusInfo(BaseModel):
    """Live SQLite persistence status."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "error"]
    path: str
    wal_mode: bool
    foreign_keys: bool
    detail: str


class WorkspaceStatusInfo(BaseModel):
    """Configured workspace directory availability."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "unavailable", "error"]
    workspace_root: str
    notes_subdir: str
    detail: str


class SystemStatusResponse(BaseModel):
    """Aggregated real-time local system health for Overview and Settings."""

    model_config = ConfigDict(extra="forbid")

    backend: BackendStatusInfo
    ollama: OllamaStatusInfo
    database: DatabaseStatusInfo
    workspace: WorkspaceStatusInfo
    timestamp: datetime
