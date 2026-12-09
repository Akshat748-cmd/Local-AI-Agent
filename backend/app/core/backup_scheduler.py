"""Automatic weekly SQLite backup scheduler with integrity verification and retention."""

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import shutil
import sqlite3
from threading import Lock
import time

from app.config.settings import Settings
from app.core.logging import get_logger
from app.database.backup import create_sqlite_backup
from app.database.engine import DatabaseManager
from app.schemas.backups import (
    BackupFileInfo,
    BackupLastStatus,
    BackupListResponse,
    BackupTriggerResponse,
)

logger = get_logger(__name__)

_BACKUP_FILENAME_RE = re.compile(r"^agent-(\d{8})-(\d{6})\.db$")
_RECHECK_INTERVAL_SECONDS = 6 * 3600


class BackupSchedulerError(Exception):
    """Error raised when a backup operation fails or is unsupported."""

    def __init__(self, message: str, *, status_code: int = 500) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class BackupConflictError(BackupSchedulerError):
    """Raised when a backup is already running."""

    def __init__(self) -> None:
        super().__init__("A database backup is already running.", status_code=409)


def default_integrity_check(db_file: Path) -> str:
    """Run SQLite PRAGMA integrity_check on a backup file and return the result string."""
    conn = sqlite3.connect(str(db_file))
    try:
        row = conn.execute("PRAGMA integrity_check;").fetchone()
        return str(row[0]).strip() if row and row[0] is not None else "error"
    finally:
        conn.close()


def _parse_backup_timestamp(path: Path) -> datetime:
    """Infer backup creation UTC timestamp from filename and mtime."""
    stat_dt = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
    match = _BACKUP_FILENAME_RE.match(path.name)
    if match:
        try:
            name_dt = datetime.strptime(
                f"{match.group(1)}-{match.group(2)}", "%Y%m%d-%H%M%S"
            ).replace(tzinfo=timezone.utc)
            return min(name_dt, stat_dt)
        except ValueError:
            pass
    return stat_dt


class BackupScheduler:
    """Schedules and executes WAL-safe SQLite backups with integrity checks and pruning."""

    def __init__(
        self,
        db: DatabaseManager,
        settings: Settings,
        *,
        integrity_checker: Callable[[Path], str] = default_integrity_check,
        recheck_interval_seconds: float = _RECHECK_INTERVAL_SECONDS,
    ) -> None:
        self._db = db
        self._settings = settings
        self._integrity_checker = integrity_checker
        self._recheck_interval_seconds = recheck_interval_seconds

        self._state_lock = Lock()
        self._running = False
        self._last_backup_at: datetime | None = None
        self._last_backup_file: str | None = None
        self._last_backup_size_mb: float | None = None
        self._last_status: BackupLastStatus = "never"
        self._last_error: str | None = None

        self._startup_task: asyncio.Task[None] | None = None
        self._periodic_task: asyncio.Task[None] | None = None

    @property
    def backup_dir(self) -> Path:
        return Path(self._settings.backup_dir).resolve()

    def _is_backup_supported(self) -> bool:
        return self._db.database_path is not None and self._settings.app_env != "test"

    def list_backup_files(self) -> list[BackupFileInfo]:
        """Return backup files in backup_dir sorted newest first."""
        bdir = self.backup_dir
        if not bdir.exists() or not bdir.is_dir():
            return []

        items: list[BackupFileInfo] = []
        for entry in bdir.iterdir():
            if not entry.is_file() or not _BACKUP_FILENAME_RE.match(entry.name):
                continue
            stat = entry.stat()
            created_at = _parse_backup_timestamp(entry)
            size_bytes = stat.st_size
            size_mb = round(size_bytes / (1024 * 1024), 4)
            items.append(
                BackupFileInfo(
                    filename=entry.name,
                    created_at=created_at,
                    size_bytes=size_bytes,
                    size_mb=size_mb,
                )
            )
        items.sort(key=lambda item: (item.created_at, item.filename), reverse=True)
        return items

    def _prune_old_backups(self) -> int:
        keep_count = max(1, self._settings.backup_keep_count)
        files = self.list_backup_files()
        deleted = 0
        for old in files[keep_count:]:
            try:
                (self.backup_dir / old.filename).unlink(missing_ok=True)
                deleted += 1
            except OSError as exc:
                logger.warning(
                    "Failed to delete expired SQLite backup",
                    extra={"filename": old.filename, "error": str(exc)},
                )
        return deleted

    def _copy_to_secondary_dir(self, backup_path: Path) -> str | None:
        copy_dir_raw = self._settings.backup_copy_dir.strip()
        if not copy_dir_raw:
            return None
        try:
            target_dir = Path(copy_dir_raw).expanduser().resolve()
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(backup_path, target_dir / backup_path.name)
            return None
        except Exception as exc:
            warning_msg = f"Failed to copy backup to '{copy_dir_raw}': {exc}"
            logger.warning(
                "Secondary backup copy failed",
                extra={"copy_dir": copy_dir_raw, "backup_file": backup_path.name, "error": str(exc)},
            )
            return warning_msg

    def run_backup_sync(self) -> BackupTriggerResponse:
        """Create, verify, prune, and optionally copy a SQLite backup synchronously."""
        if not self._is_backup_supported():
            raise BackupSchedulerError(
                "Backups are disabled for in-memory or test databases.",
                status_code=400,
            )

        with self._state_lock:
            if self._running:
                raise BackupConflictError()
            self._running = True

        try:
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            now = datetime.now(timezone.utc)
            dest = self.backup_dir / f"agent-{now.strftime('%Y%m%d-%H%M%S')}.db"
            if dest.exists():
                time.sleep(1.05)
                now = datetime.now(timezone.utc)
                dest = self.backup_dir / f"agent-{now.strftime('%Y%m%d-%H%M%S')}.db"

            created_path = create_sqlite_backup(self._db, dest)

            try:
                integrity_result = self._integrity_checker(created_path)
            except Exception as exc:
                integrity_result = f"error: {exc}"

            if integrity_result.lower() != "ok":
                created_path.unlink(missing_ok=True)
                err_msg = f"Backup integrity check failed: {integrity_result}"
                logger.error(
                    "SQLite backup integrity check failed; deleted corrupt backup",
                    extra={"backup_file": created_path.name, "integrity_result": integrity_result},
                )
                with self._state_lock:
                    self._last_backup_at = now
                    self._last_backup_file = None
                    self._last_backup_size_mb = None
                    self._last_status = "failed"
                    self._last_error = err_msg
                raise BackupSchedulerError(err_msg, status_code=500)

            self._prune_old_backups()
            copy_warning = self._copy_to_secondary_dir(created_path)

            stat = created_path.stat()
            size_bytes = stat.st_size
            size_mb = round(size_bytes / (1024 * 1024), 4)
            info = BackupFileInfo(
                filename=created_path.name,
                created_at=now,
                size_bytes=size_bytes,
                size_mb=size_mb,
            )

            with self._state_lock:
                self._last_backup_at = now
                self._last_backup_file = info.filename
                self._last_backup_size_mb = size_mb
                self._last_status = "ok"
                self._last_error = copy_warning

            logger.info(
                "SQLite backup completed and verified",
                extra={
                    "backup_file": info.filename,
                    "size_bytes": size_bytes,
                    "copy_warning": copy_warning,
                },
            )
            return BackupTriggerResponse(
                status="ok",
                backup=info,
                copy_warning=copy_warning,
            )
        except BackupSchedulerError:
            raise
        except Exception as exc:
            err_msg = f"SQLite backup failed: {exc}"
            logger.error("SQLite backup failed", extra={"error": str(exc)})
            with self._state_lock:
                self._last_backup_at = datetime.now(timezone.utc)
                self._last_status = "failed"
                self._last_error = err_msg
            raise BackupSchedulerError(err_msg, status_code=500) from exc
        finally:
            with self._state_lock:
                self._running = False

    def ensure_backup_if_due(self) -> BackupTriggerResponse | None:
        """Create a backup if enabled, supported, and no recent backup exists within interval."""
        if not self._settings.backup_enabled or not self._is_backup_supported():
            with self._state_lock:
                if self._last_status == "never":
                    self._last_status = "skipped"
            return None

        existing = self.list_backup_files()
        if existing:
            newest = existing[0]
            age = datetime.now(timezone.utc) - newest.created_at
            if age < timedelta(days=self._settings.backup_interval_days):
                logger.info(
                    "Skipping scheduled SQLite backup; newest backup is within interval",
                    extra={
                        "newest_backup": newest.filename,
                        "interval_days": self._settings.backup_interval_days,
                    },
                )
                return None

        try:
            return self.run_backup_sync()
        except BackupConflictError:
            return None
        except BackupSchedulerError:
            return None

    async def trigger_backup_now(self) -> BackupTriggerResponse:
        """Trigger a manual backup on a worker thread (409 if one is already running)."""
        if not self._is_backup_supported():
            raise BackupSchedulerError(
                "Backups are disabled for in-memory or test databases.",
                status_code=400,
            )
        with self._state_lock:
            if self._running:
                raise BackupConflictError()
        return await asyncio.to_thread(self.run_backup_sync)

    def get_status(self) -> BackupListResponse:
        """Return backup configuration, current status, next scheduled time, and backup list."""
        files = self.list_backup_files()
        with self._state_lock:
            is_running = self._running
            last_backup_at = self._last_backup_at
            last_backup_file = self._last_backup_file
            last_backup_size_mb = self._last_backup_size_mb
            last_status = self._last_status
            last_error = self._last_error

        if last_backup_at is None and files:
            last_backup_at = files[0].created_at
            last_backup_file = files[0].filename
            last_backup_size_mb = files[0].size_mb
            if last_status == "never":
                last_status = "ok"

        next_scheduled: datetime | None = None
        if self._settings.backup_enabled and self._is_backup_supported():
            if files:
                next_scheduled = files[0].created_at + timedelta(
                    days=self._settings.backup_interval_days
                )
            else:
                next_scheduled = datetime.now(timezone.utc)

        copy_dir = self._settings.backup_copy_dir.strip() or None
        return BackupListResponse(
            enabled=self._settings.backup_enabled,
            backup_dir=str(self.backup_dir),
            interval_days=self._settings.backup_interval_days,
            keep_count=self._settings.backup_keep_count,
            copy_dir=copy_dir,
            is_running=is_running,
            last_backup_at=last_backup_at,
            last_backup_file=last_backup_file,
            last_backup_size_mb=last_backup_size_mb,
            last_status=last_status,
            last_error=last_error,
            next_scheduled_backup_at=next_scheduled,
            backups=files,
        )

    def start_background_scheduler(self) -> None:
        """Schedule non-blocking startup backup check and 6-hour periodic re-check loop."""
        if not self._settings.backup_enabled or not self._is_backup_supported():
            return

        async def _startup_check() -> None:
            await asyncio.to_thread(self.ensure_backup_if_due)

        async def _periodic_loop() -> None:
            while True:
                await asyncio.sleep(self._recheck_interval_seconds)
                await asyncio.to_thread(self.ensure_backup_if_due)

        self._startup_task = asyncio.create_task(_startup_check())
        self._periodic_task = asyncio.create_task(_periodic_loop())

    async def stop_background_scheduler(self) -> None:
        """Cancel startup and periodic backup tasks cleanly on shutdown."""
        tasks = [
            task
            for task in (self._startup_task, self._periodic_task)
            if task is not None and not task.done()
        ]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._startup_task = None
        self._periodic_task = None
