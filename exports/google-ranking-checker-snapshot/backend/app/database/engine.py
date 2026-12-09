"""SQLite engine, PRAGMA enforcement, controlled migrations, and WAL-safe backup."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from threading import RLock

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.logging import get_logger
from app.database.models import Base, SchemaMigrationModel

logger = get_logger(__name__)

CURRENT_SCHEMA_VERSION = 3


class DatabaseManager:
    """Manages SQLite connections, transactions, migrations, and hot backups."""

    def __init__(
        self,
        database_path: str | Path = ":memory:",
        *,
        busy_timeout_ms: int = 5000,
    ) -> None:
        raw_path = str(database_path).strip()
        self._is_memory = raw_path == ":memory:"
        self._db_path: Path | None = None if self._is_memory else Path(raw_path).resolve()
        self._busy_timeout_ms = busy_timeout_ms
        self._lock = RLock()

        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            url = f"sqlite+pysqlite:///{self._db_path.as_posix()}"
            self._engine: Engine = create_engine(
                url,
                connect_args={
                    "timeout": max(1.0, busy_timeout_ms / 1000.0),
                    "check_same_thread": False,
                },
                future=True,
            )
        else:
            self._engine = create_engine(
                "sqlite+pysqlite:///:memory:",
                connect_args={"check_same_thread": False},
                poolclass=StaticPool,
                future=True,
            )

        self._configure_sqlite_pragmas()
        self._session_factory = sessionmaker(
            bind=self._engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
            class_=Session,
        )
        self.initialize_schema()

    @property
    def engine(self) -> Engine:
        """Return underlying SQLAlchemy Engine."""
        return self._engine

    @property
    def database_path(self) -> Path | None:
        """Return resolved filesystem path or None for :memory:."""
        return self._db_path

    def _configure_sqlite_pragmas(self) -> None:
        is_memory = self._is_memory
        busy_ms = self._busy_timeout_ms

        @event.listens_for(self._engine, "connect")
        def _on_connect(dbapi_conn, _connection_record) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute(f"PRAGMA busy_timeout={busy_ms};")
            if not is_memory:
                cursor.execute("PRAGMA journal_mode=WAL;")
                cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.close()

    def initialize_schema(self) -> None:
        """Create missing tables and apply controlled, idempotent migrations without data loss."""
        with self._lock:
            Base.metadata.create_all(self._engine)
            with self.session_scope() as session:
                self._migrate_website_analyses_v3(session)
                migrations = [
                    (1, "initial_sqlite_persistence_schema"),
                    (2, "website_intelligence_reports_schema"),
                    (3, "website_intelligence_crawler_and_profiles_schema"),
                ]
                for ver, mig_name in migrations:
                    existing = session.scalar(
                        select(SchemaMigrationModel).where(
                            SchemaMigrationModel.version == ver
                        )
                    )
                    if existing is None:
                        session.add(
                            SchemaMigrationModel(
                                version=ver,
                                name=mig_name,
                                applied_at=datetime.now(timezone.utc),
                            )
                        )

    @staticmethod
    def _migrate_website_analyses_v3(session: Session) -> None:
        """Idempotently add multi-page/profile columns to existing website_analyses tables."""
        cols_rows = session.execute(text("PRAGMA table_info(website_analyses)")).all()
        existing_cols = {str(row[1]) for row in cols_rows}

        if "crawl_id" not in existing_cols:
            session.execute(
                text(
                    "ALTER TABLE website_analyses ADD COLUMN crawl_id VARCHAR(64) "
                    "REFERENCES crawl_sessions(crawl_id) ON DELETE SET NULL"
                )
            )
        if "business_profile_id" not in existing_cols:
            session.execute(
                text(
                    "ALTER TABLE website_analyses ADD COLUMN business_profile_id VARCHAR(64)"
                )
            )
        if "analysis_scope" not in existing_cols:
            session.execute(
                text(
                    "ALTER TABLE website_analyses ADD COLUMN analysis_scope VARCHAR(32) "
                    "NOT NULL DEFAULT 'single_page'"
                )
            )

        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_website_analyses_crawl_id "
                "ON website_analyses (crawl_id)"
            )
        )
        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_website_analyses_business_profile_id "
                "ON website_analyses (business_profile_id)"
            )
        )

    @contextmanager
    def session_scope(self) -> Generator[Session, None, None]:
        """Provide a transactional SQLAlchemy session with automatic rollback on error."""
        session = self._session_factory()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def backup_to(self, destination_path: str | Path) -> Path:
        """Create a transactionally consistent hot backup using SQLite's online backup API."""
        if self._db_path is None:
            raise ValueError("Cannot create file backup of an in-memory SQLite database.")

        dest = Path(destination_path).resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest == self._db_path:
            raise ValueError("Backup destination must differ from the active database path.")

        with self._lock:
            src_conn = sqlite3.connect(str(self._db_path))
            dst_conn = sqlite3.connect(str(dest))
            try:
                src_conn.backup(dst_conn)
            finally:
                dst_conn.close()
                src_conn.close()

        logger.info("SQLite database backup created", extra={"backup_path": str(dest)})
        return dest

    def dispose(self) -> None:
        """Dispose file-backed engine connection pool cleanly (preserve :memory: StaticPool)."""
        if not self._is_memory:
            self._engine.dispose()


def restore_database(backup_path: str | Path, target_path: str | Path) -> Path:
    """Restore a SQLite backup file safely onto target_path using SQLite backup API."""
    src = Path(backup_path).resolve()
    dst = Path(target_path).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Backup file not found: {src}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    src_conn = sqlite3.connect(str(src))
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()
    return dst
