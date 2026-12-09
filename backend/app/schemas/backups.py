"""Pydantic schemas for SQLite backup listing and manual backup trigger."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

BackupLastStatus = Literal["ok", "failed", "skipped", "never"]


class BackupFileInfo(BaseModel):
    """Metadata for a single SQLite backup file."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    created_at: datetime
    size_bytes: int
    size_mb: float


class BackupListResponse(BaseModel):
    """Status and list of available SQLite database backups."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    backup_dir: str
    interval_days: int
    keep_count: int
    copy_dir: str | None = None
    is_running: bool
    last_backup_at: datetime | None = None
    last_backup_file: str | None = None
    last_backup_size_mb: float | None = None
    last_status: BackupLastStatus
    last_error: str | None = None
    next_scheduled_backup_at: datetime | None = None
    backups: list[BackupFileInfo]


class BackupTriggerResponse(BaseModel):
    """Result returned after triggering a manual database backup."""

    model_config = ConfigDict(extra="forbid")

    status: BackupLastStatus
    backup: BackupFileInfo
    copy_warning: str | None = None
