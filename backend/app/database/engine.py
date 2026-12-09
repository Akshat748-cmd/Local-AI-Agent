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

CURRENT_SCHEMA_VERSION = 8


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

        self._fts5_available = False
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
    def fts5_available(self) -> bool:
        """Return True if SQLite FTS5 virtual table support is active."""
        return self._fts5_available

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
            self._rebuild_crawl_sessions_nullable_task_if_needed()
            with self.session_scope() as session:
                self._migrate_website_analyses_v3(session)
                self._migrate_projects_v4(session)
                self._migrate_crawls_v5(session)
                self._migrate_fast_crawler_v6(session)
                self._migrate_crawl_quality_v7(session)
                self._migrate_crawl_analysis_v8(session)
                migrations = [
                    (1, "initial_sqlite_persistence_schema"),
                    (2, "website_intelligence_reports_schema"),
                    (3, "website_intelligence_crawler_and_profiles_schema"),
                    (4, "projects_and_project_scoping_schema"),
                    (5, "multi_page_crawler_and_fts_schema"),
                    (6, "fast_concurrent_incremental_crawler_schema"),
                    (7, "crawl_data_quality_links_images_schema"),
                    (8, "crawl_brand_kit_tech_keywords_schema"),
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

    def _rebuild_crawl_sessions_nullable_task_if_needed(self) -> None:
        """Ensure crawl_sessions.task_id is nullable on databases created before v5."""
        raw_conn = self._engine.raw_connection()
        try:
            cursor = raw_conn.cursor()
            try:
                cursor.execute("PRAGMA table_info(crawl_sessions)")
                cols_info = cursor.fetchall()
                task_col = next((row for row in cols_info if str(row[1]) == "task_id"), None)
                if task_col is None or int(task_col[3]) == 0:
                    return

                existing_names = {str(row[1]) for row in cols_info}
                has_project_id = "project_id" in existing_names
                has_summary = "summary_json" in existing_names

                cursor.execute("PRAGMA foreign_keys=OFF")
                cursor.execute("BEGIN")
                cursor.execute(
                    """
                    CREATE TABLE crawl_sessions_v5 (
                        crawl_id VARCHAR(64) PRIMARY KEY,
                        task_id VARCHAR(64) REFERENCES tasks(task_id) ON DELETE CASCADE,
                        project_id VARCHAR(64) REFERENCES projects(project_id) ON DELETE CASCADE,
                        seed_url VARCHAR(2048) NOT NULL,
                        root_domain VARCHAR(255) NOT NULL,
                        status VARCHAR(32) NOT NULL,
                        max_pages INTEGER NOT NULL DEFAULT 10,
                        max_depth INTEGER NOT NULL DEFAULT 2,
                        use_sitemap BOOLEAN NOT NULL DEFAULT 1,
                        sitemap_found BOOLEAN NOT NULL DEFAULT 0,
                        urls_discovered INTEGER NOT NULL DEFAULT 0,
                        pages_crawled INTEGER NOT NULL DEFAULT 0,
                        pages_failed INTEGER NOT NULL DEFAULT 0,
                        pages_skipped INTEGER NOT NULL DEFAULT 0,
                        total_bytes_fetched INTEGER NOT NULL DEFAULT 0,
                        summary_json TEXT,
                        error TEXT,
                        started_at DATETIME NOT NULL,
                        completed_at DATETIME
                    )
                    """
                )
                proj_expr = "project_id" if has_project_id else "NULL"
                summary_expr = "summary_json" if has_summary else "NULL"
                cursor.execute(
                    f"""
                    INSERT INTO crawl_sessions_v5 (
                        crawl_id, task_id, project_id, seed_url, root_domain, status,
                        max_pages, max_depth, use_sitemap, sitemap_found,
                        urls_discovered, pages_crawled, pages_failed, pages_skipped,
                        total_bytes_fetched, summary_json, error, started_at, completed_at
                    )
                    SELECT
                        crawl_id, task_id, {proj_expr}, seed_url, root_domain, status,
                        max_pages, max_depth, use_sitemap, sitemap_found,
                        urls_discovered, pages_crawled, pages_failed, pages_skipped,
                        total_bytes_fetched, {summary_expr}, error, started_at, completed_at
                    FROM crawl_sessions
                    """
                )
                cursor.execute("DROP TABLE crawl_sessions")
                cursor.execute("ALTER TABLE crawl_sessions_v5 RENAME TO crawl_sessions")
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS ix_crawl_sessions_task_id ON crawl_sessions (task_id)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS ix_crawl_sessions_project_id ON crawl_sessions (project_id)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS ix_crawl_sessions_root_domain ON crawl_sessions (root_domain)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS ix_crawl_sessions_status ON crawl_sessions (status)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS ix_crawl_sessions_started_at ON crawl_sessions (started_at)"
                )
                cursor.execute(
                    "CREATE INDEX IF NOT EXISTS ix_crawl_sessions_domain_started ON crawl_sessions (root_domain, started_at)"
                )
                raw_conn.commit()
            except Exception:
                raw_conn.rollback()
                raise
            finally:
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()
        finally:
            raw_conn.close()

    def _migrate_crawls_v5(self, session: Session) -> None:
        """Idempotently add crawler summary, page metadata/text columns, and FTS5 table."""
        cs_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawl_sessions)")).all()
        }
        if "summary_json" not in cs_cols:
            session.execute(text("ALTER TABLE crawl_sessions ADD COLUMN summary_json TEXT"))

        cp_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawled_pages)")).all()
        }
        if "project_id" not in cp_cols:
            session.execute(
                text(
                    "ALTER TABLE crawled_pages ADD COLUMN project_id VARCHAR(64) "
                    "REFERENCES projects(project_id) ON DELETE CASCADE"
                )
            )
        if "meta_description" not in cp_cols:
            session.execute(text("ALTER TABLE crawled_pages ADD COLUMN meta_description TEXT"))
        if "word_count" not in cp_cols:
            session.execute(
                text(
                    "ALTER TABLE crawled_pages ADD COLUMN word_count INTEGER NOT NULL DEFAULT 0"
                )
            )
        if "language" not in cp_cols:
            session.execute(text("ALTER TABLE crawled_pages ADD COLUMN language VARCHAR(32)"))
        if "page_text" not in cp_cols:
            session.execute(text("ALTER TABLE crawled_pages ADD COLUMN page_text TEXT"))

        session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_crawled_pages_project_id "
                "ON crawled_pages (project_id)"
            )
        )

        try:
            session.execute(
                text(
                    "CREATE VIRTUAL TABLE IF NOT EXISTS crawled_pages_fts "
                    "USING fts5(page_id UNINDEXED, project_id UNINDEXED, title, page_text)"
                )
            )
            self._fts5_available = True
        except Exception as exc:
            self._fts5_available = False
            logger.warning(
                "SQLite FTS5 unavailable; continuing without crawled_pages_fts",
                extra={"error": str(exc)},
            )

    @staticmethod
    def _migrate_fast_crawler_v6(session: Session) -> None:
        """Idempotently add own-site mode, crawl timings/concurrency, and incremental HTTP cache columns."""
        proj_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(projects)")).all()
        }
        if "is_own_site" not in proj_cols:
            session.execute(
                text(
                    "ALTER TABLE projects ADD COLUMN is_own_site BOOLEAN NOT NULL DEFAULT 0"
                )
            )

        cs_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawl_sessions)")).all()
        }
        if "crawl_mode" not in cs_cols:
            session.execute(
                text(
                    "ALTER TABLE crawl_sessions ADD COLUMN crawl_mode VARCHAR(32) NOT NULL DEFAULT 'full'"
                )
            )
        if "current_concurrency" not in cs_cols:
            session.execute(
                text(
                    "ALTER TABLE crawl_sessions ADD COLUMN current_concurrency INTEGER NOT NULL DEFAULT 1"
                )
            )
        if "pages_unchanged" not in cs_cols:
            session.execute(
                text(
                    "ALTER TABLE crawl_sessions ADD COLUMN pages_unchanged INTEGER NOT NULL DEFAULT 0"
                )
            )
        if "timings_json" not in cs_cols:
            session.execute(text("ALTER TABLE crawl_sessions ADD COLUMN timings_json TEXT"))

        cp_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawled_pages)")).all()
        }
        if "etag" not in cp_cols:
            session.execute(text("ALTER TABLE crawled_pages ADD COLUMN etag VARCHAR(512)"))
        if "last_modified" not in cp_cols:
            session.execute(
                text("ALTER TABLE crawled_pages ADD COLUMN last_modified VARCHAR(512)")
            )
        if "sitemap_lastmod" not in cp_cols:
            session.execute(
                text("ALTER TABLE crawled_pages ADD COLUMN sitemap_lastmod VARCHAR(128)")
            )

    @staticmethod
    def _migrate_crawl_quality_v7(session: Session) -> None:
        """Idempotently add main-content, robots/canonical, link-graph and image columns."""
        cs_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawl_sessions)")).all()
        }
        if "links_summary_json" not in cs_cols:
            session.execute(text("ALTER TABLE crawl_sessions ADD COLUMN links_summary_json TEXT"))

        cp_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawled_pages)")).all()
        }
        additions = [
            ("main_text", "TEXT"),
            ("main_word_count", "INTEGER NOT NULL DEFAULT 0"),
            ("canonical_url_declared", "VARCHAR(2048)"),
            ("robots_meta", "VARCHAR(256)"),
            ("noindex", "BOOLEAN NOT NULL DEFAULT 0"),
            ("nofollow", "BOOLEAN NOT NULL DEFAULT 0"),
            ("inlinks_count", "INTEGER NOT NULL DEFAULT 0"),
            ("outlinks_count", "INTEGER NOT NULL DEFAULT 0"),
            ("links_json", "TEXT"),
            ("images_json", "TEXT"),
        ]
        for col_name, ddl in additions:
            if col_name not in cp_cols:
                session.execute(text(f"ALTER TABLE crawled_pages ADD COLUMN {col_name} {ddl}"))

    @staticmethod
    def _migrate_crawl_analysis_v8(session: Session) -> None:
        """Idempotently add brand kit / tech / keyword analysis columns and page head assets."""
        cs_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawl_sessions)")).all()
        }
        for col_name in ("brand_kit_json", "tech_json", "keywords_json"):
            if col_name not in cs_cols:
                session.execute(text(f"ALTER TABLE crawl_sessions ADD COLUMN {col_name} TEXT"))
        cp_cols = {
            str(row[1])
            for row in session.execute(text("PRAGMA table_info(crawled_pages)")).all()
        }
        if "head_assets_json" not in cp_cols:
            session.execute(text("ALTER TABLE crawled_pages ADD COLUMN head_assets_json TEXT"))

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
