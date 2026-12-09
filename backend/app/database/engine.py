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

CURRENT_SCHEMA_VERSION = 4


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
                self._migrate_projects_v4(session)
                migrations = [
                    (1, "initial_sqlite_persistence_schema"),
                    (2, "website_intelligence_reports_schema"),
                    (3, "website_intelligence_crawler_and_profiles_schema"),
                    (4, "projects_and_project_scoping_schema"),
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

    @staticmethod
    def _migrate_projects_v4(session: Session) -> None:
        """Idempotently add project_id scoping columns and update business_profiles uniqueness."""
        # 1. website_analyses.project_id
        wa_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(website_analyses)")).all()
        }
        if "project_id" not in wa_cols:
            session.execute(
                text(
                    "ALTER TABLE website_analyses ADD COLUMN project_id VARCHAR(64) "
                    "REFERENCES projects(project_id) ON DELETE CASCADE"
                )
            )
        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_website_analyses_project_id "
                "ON website_analyses (project_id)"
            )
        )

        # 2. crawl_sessions.project_id
        cs_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawl_sessions)")).all()
        }
        if "project_id" not in cs_cols:
            session.execute(
                text(
                    "ALTER TABLE crawl_sessions ADD COLUMN project_id VARCHAR(64) "
                    "REFERENCES projects(project_id) ON DELETE CASCADE"
                )
            )
        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_crawl_sessions_project_id "
                "ON crawl_sessions (project_id)"
            )
        )

        # 3. business_profiles: add project_id and replace UNIQUE(root_domain) with UNIQUE(project_id, root_domain)
        bp_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(business_profiles)")).all()
        }
        if "project_id" not in bp_cols:
            session.execute(
                text(
                    """
                    CREATE TABLE business_profiles_v4 (
                        profile_id VARCHAR(64) PRIMARY KEY,
                        project_id VARCHAR(64) REFERENCES projects(project_id) ON DELETE CASCADE,
                        root_domain VARCHAR(255) NOT NULL,
                        canonical_url VARCHAR(2048) NOT NULL,
                        company_name VARCHAR(255),
                        industry VARCHAR(255),
                        target_audience TEXT,
                        positioning_summary TEXT,
                        usps_json TEXT NOT NULL,
                        products_services_json TEXT NOT NULL,
                        brand_identity_json TEXT NOT NULL,
                        contacts_json TEXT NOT NULL,
                        social_links_json TEXT NOT NULL,
                        tech_stack_json TEXT NOT NULL,
                        latest_analysis_id VARCHAR(64) REFERENCES website_analyses(analysis_id) ON DELETE SET NULL,
                        created_at DATETIME NOT NULL,
                        updated_at DATETIME NOT NULL,
                        CONSTRAINT uq_business_profile_project_domain UNIQUE (project_id, root_domain)
                    )
                    """
                )
            )
            session.execute(
                text(
                    """
                    INSERT INTO business_profiles_v4 (
                        profile_id, project_id, root_domain, canonical_url,
                        company_name, industry, target_audience, positioning_summary,
                        usps_json, products_services_json, brand_identity_json,
                        contacts_json, social_links_json, tech_stack_json,
                        latest_analysis_id, created_at, updated_at
                    )
                    SELECT
                        profile_id, NULL, root_domain, canonical_url,
                        company_name, industry, target_audience, positioning_summary,
                        usps_json, products_services_json, brand_identity_json,
                        contacts_json, social_links_json, tech_stack_json,
                        latest_analysis_id, created_at, updated_at
                    FROM business_profiles
                    """
                )
            )
            session.execute(text("DROP TABLE business_profiles"))
            session.execute(text("ALTER TABLE business_profiles_v4 RENAME TO business_profiles"))

        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_business_profiles_project_id "
                "ON business_profiles (project_id)"
            )
        )
        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_business_profiles_root_domain "
                "ON business_profiles (root_domain)"
            )
        )
        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_business_profiles_latest_analysis_id "
                "ON business_profiles (latest_analysis_id)"
            )
        )
        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_business_profiles_updated_at "
                "ON business_profiles (updated_at)"
            )
        )

        # 4. Ensure active root_domain uniqueness index exists on projects
        session.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_projects_active_root_domain "
                "ON projects (root_domain) WHERE status = 'active'"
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
