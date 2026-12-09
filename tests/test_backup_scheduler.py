"""Tests for automatic SQLite BackupScheduler and /api/backups endpoints."""

from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
import threading
import time

from fastapi.testclient import TestClient

from app.config.settings import Settings
from app.core.backup_scheduler import BackupScheduler
from app.database.engine import DatabaseManager
from app.main import create_app


def _make_dev_settings(tmp_path: Path, **overrides) -> Settings:
    db_path = tmp_path / "agent.db"
    backup_dir = tmp_path / "backups"
    params = {
        "app_env": "development",
        "database_path": str(db_path),
        "workspace_root": str(tmp_path),
        "backup_enabled": True,
        "backup_dir": str(backup_dir),
        "backup_interval_days": 7,
        "backup_keep_count": 8,
        "backup_copy_dir": "",
    }
    params.update(overrides)
    return Settings(**params)


def test_backs_up_when_none_exists_and_copies_to_copy_dir(tmp_path: Path) -> None:
    copy_dir = tmp_path / "cloud_mirror"
    settings = _make_dev_settings(tmp_path, backup_copy_dir=str(copy_dir))
    db = DatabaseManager(settings.resolve_database_path())
    try:
        scheduler = BackupScheduler(db, settings)
        result = scheduler.ensure_backup_if_due()
        assert result is not None
        assert result.status == "ok"
        assert result.copy_warning is None
        assert result.backup.filename.startswith("agent-")
        assert result.backup.filename.endswith(".db")

        backup_file = Path(settings.backup_dir) / result.backup.filename
        assert backup_file.exists()
        assert (copy_dir / result.backup.filename).exists()

        status = scheduler.get_status()
        assert status.last_status == "ok"
        assert status.last_backup_file == result.backup.filename
        assert status.next_scheduled_backup_at is not None
        assert len(status.backups) == 1
    finally:
        db.dispose()


def test_skips_when_newest_is_younger_and_backs_up_when_older(tmp_path: Path) -> None:
    settings = _make_dev_settings(tmp_path, backup_interval_days=7)
    db = DatabaseManager(settings.resolve_database_path())
    try:
        bdir = Path(settings.backup_dir)
        bdir.mkdir(parents=True, exist_ok=True)

        # Create a 2-day-old backup -> younger than 7 days -> should skip
        young_stamp = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y%m%d-%H%M%S")
        young_path = bdir / f"agent-{young_stamp}.db"
        db.backup_to(young_path)
        young_ts = (datetime.now(timezone.utc) - timedelta(days=2)).timestamp()
        os.utime(young_path, (young_ts, young_ts))

        scheduler = BackupScheduler(db, settings)
        assert scheduler.ensure_backup_if_due() is None
        assert len(scheduler.list_backup_files()) == 1

        # Replace with a 10-day-old backup -> older than 7 days -> should create a new backup
        young_path.unlink()
        old_stamp = (datetime.now(timezone.utc) - timedelta(days=10)).strftime("%Y%m%d-%H%M%S")
        old_path = bdir / f"agent-{old_stamp}.db"
        db.backup_to(old_path)
        old_ts = (datetime.now(timezone.utc) - timedelta(days=10)).timestamp()
        os.utime(old_path, (old_ts, old_ts))

        res = scheduler.ensure_backup_if_due()
        assert res is not None
        assert res.status == "ok"
        assert len(scheduler.list_backup_files()) == 2
    finally:
        db.dispose()


def test_retention_keeps_only_backup_keep_count(tmp_path: Path) -> None:
    settings = _make_dev_settings(tmp_path, backup_keep_count=3)
    db = DatabaseManager(settings.resolve_database_path())
    try:
        bdir = Path(settings.backup_dir)
        bdir.mkdir(parents=True, exist_ok=True)

        # Seed 4 older backups
        for days_ago in (40, 30, 20, 10):
            dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
            p = bdir / f"agent-{dt.strftime('%Y%m%d-%H%M%S')}.db"
            db.backup_to(p)
            os.utime(p, (dt.timestamp(), dt.timestamp()))

        scheduler = BackupScheduler(db, settings)
        res = scheduler.run_backup_sync()
        assert res.status == "ok"

        remaining = scheduler.list_backup_files()
        assert len(remaining) == 3
        assert remaining[0].filename == res.backup.filename
    finally:
        db.dispose()


def test_bad_integrity_check_deletes_file(tmp_path: Path) -> None:
    settings = _make_dev_settings(tmp_path)
    db = DatabaseManager(settings.resolve_database_path())
    try:
        scheduler = BackupScheduler(
            db,
            settings,
            integrity_checker=lambda _path: "database disk image is malformed",
        )
        # ensure_backup_if_due swallows exception after recording failure and deleting file
        res = scheduler.ensure_backup_if_due()
        assert res is None

        assert scheduler.list_backup_files() == []
        status = scheduler.get_status()
        assert status.last_status == "failed"
        assert status.last_error and "integrity check failed" in status.last_error.lower()
    finally:
        db.dispose()


def test_copy_dir_failure_does_not_crash(tmp_path: Path) -> None:
    # Point backup_copy_dir to a regular file so mkdir/copy2 fails
    blocking_file = tmp_path / "not-a-directory"
    blocking_file.write_text("occupied", encoding="utf-8")

    settings = _make_dev_settings(tmp_path, backup_copy_dir=str(blocking_file))
    db = DatabaseManager(settings.resolve_database_path())
    try:
        scheduler = BackupScheduler(db, settings)
        res = scheduler.run_backup_sync()
        assert res.status == "ok"
        assert res.copy_warning is not None
        assert (Path(settings.backup_dir) / res.backup.filename).exists()
    finally:
        db.dispose()


def test_never_backs_up_memory_or_test_database(tmp_path: Path) -> None:
    # 1. :memory: database
    mem_settings = _make_dev_settings(tmp_path, database_path=":memory:")
    mem_db = DatabaseManager(":memory:")
    try:
        sched_mem = BackupScheduler(mem_db, mem_settings)
        assert sched_mem.ensure_backup_if_due() is None
        assert not Path(mem_settings.backup_dir).exists()
    finally:
        mem_db.dispose()

    # 2. app_env == "test" even with file path
    test_settings = _make_dev_settings(tmp_path, app_env="test")
    file_db = DatabaseManager(tmp_path / "test_only.db")
    try:
        sched_test = BackupScheduler(file_db, test_settings)
        assert sched_test.ensure_backup_if_due() is None
        assert not Path(test_settings.backup_dir).exists()
    finally:
        file_db.dispose()


def test_api_backups_list_trigger_and_409_when_running(tmp_path: Path) -> None:
    # Pre-seed a recent backup so lifespan startup check skips creating an immediate duplicate
    settings = _make_dev_settings(tmp_path)
    seed_db = DatabaseManager(settings.resolve_database_path())
    try:
        bdir = Path(settings.backup_dir)
        bdir.mkdir(parents=True, exist_ok=True)
        seed_dt = datetime.now(timezone.utc) - timedelta(hours=1)
        seed_file = bdir / f"agent-{seed_dt.strftime('%Y%m%d-%H%M%S')}.db"
        seed_db.backup_to(seed_file)
        os.utime(seed_file, (seed_dt.timestamp(), seed_dt.timestamp()))
    finally:
        seed_db.dispose()

    app = create_app(settings=settings)
    with TestClient(app) as client:
        # GET /api/backups returns list, next scheduled, last status
        get_res = client.get("/api/backups")
        assert get_res.status_code == 200
        payload = get_res.json()
        assert len(payload["backups"]) == 1
        assert payload["next_scheduled_backup_at"] is not None
        assert payload["last_status"] == "ok"

        # Restore endpoint must NOT exist
        assert client.post("/api/backups/restore").status_code in {404, 405}

        # Block integrity check using an Event so POST /api/backups holds _running=True
        entered = threading.Event()
        release = threading.Event()

        def _slow_integrity(_path: Path) -> str:
            entered.set()
            release.wait(timeout=5.0)
            return "ok"

        app.state.backup_scheduler._integrity_checker = _slow_integrity

        first_result: list[int] = []

        def _run_first() -> None:
            resp = client.post("/api/backups")
            first_result.append(resp.status_code)

        t = threading.Thread(target=_run_first)
        t.start()
        assert entered.wait(timeout=3.0)

        # Second concurrent POST /api/backups must return 409
        conflict_res = client.post("/api/backups")
        assert conflict_res.status_code == 409

        release.set()
        t.join(timeout=5.0)
        assert first_result == [201]

        # Verify new backup appears in GET /api/backups
        final_list = client.get("/api/backups").json()["backups"]
        assert len(final_list) == 2
        # Verify backup file passes real SQLite integrity_check
        newest_path = Path(settings.backup_dir) / final_list[0]["filename"]
        conn = sqlite3.connect(str(newest_path))
        try:
            assert conn.execute("PRAGMA integrity_check;").fetchone()[0] == "ok"
        finally:
            conn.close()
