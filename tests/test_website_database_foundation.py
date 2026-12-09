"""Stage 1 tests for Website Intelligence database models, v2->v3 migration, and stores."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.config.settings import Settings
from app.core.business_profile_store import BusinessProfileStore
from app.core.website_analyzer import WebsiteAnalysisOutcome
from app.core.website_store import WebsiteAnalysisStore
from app.database.engine import CURRENT_SCHEMA_VERSION, DatabaseManager, restore_database
from app.database.models import (
    CrawledPageModel,
    CrawlSessionModel,
    SchemaMigrationModel,
    TaskModel,
    WebsiteFindingModel,
)
from app.main import create_app
from app.schemas.website import WebsiteFindingCreate, WebsiteSeoMetrics
from app.tools.web_fetch import WebFetchHeadings, WebFetchResult


def _sample_fetch_result(url: str = "https://acme.example") -> WebFetchResult:
    return WebFetchResult(
        requested_url=url,
        final_url=url,
        http_status=200,
        page_title="Acme Home",
        meta_description="Acme platform",
        headings=WebFetchHeadings(h1=["Acme"]),
        readable_text="Acme builds cloud telemetry.",
        extracted_at=datetime.now(timezone.utc),
        content_length=256,
    )


def _sample_outcome() -> WebsiteAnalysisOutcome:
    return WebsiteAnalysisOutcome(
        seo_metrics=WebsiteSeoMetrics(
            seo_title="Acme Home",
            meta_description="Acme platform",
            h1_headings=["Acme"],
            h1_count=1,
            missing_title=False,
            missing_description=False,
            missing_h1=False,
            multiple_h1=False,
            image_alt_count=0,
        ),
        extraction_completeness="complete",
        analysis_partial=False,
        truncation_disclosure="Single-page fetch analysis only.",
        ai_analysis_status="completed",
        ai_error=None,
        ai_analysis=None,
        model_used="qwen3:1.7b",
    )


def _seed_task(db: DatabaseManager, task_id: str = "task-1") -> None:
    now = datetime.now(timezone.utc)
    with db.session_scope() as session:
        session.add(
            TaskModel(
                task_id=task_id,
                current_plan_version=1,
                current_plan_hash="hash-1",
                user_instruction="Analyze https://acme.example",
                objective="Analyze https://acme.example",
                risk_classification="medium",
                status="COMPLETED",
                approval_status="APPROVED",
                created_at=now,
                updated_at=now,
            )
        )


def test_new_tables_created_and_schema_version_is_8(tmp_path: Path) -> None:
    db_path = tmp_path / "fresh_v6.db"
    db = DatabaseManager(db_path)
    try:
        assert CURRENT_SCHEMA_VERSION == 8
        with db.session_scope() as session:
            tables = {
                row[0]
                for row in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).all()
            }
            assert {
                "projects",
                "business_profiles",
                "crawl_sessions",
                "crawled_pages",
                "website_findings",
                "website_analyses",
            }.issubset(tables)

            versions = [
                row.version
                for row in session.scalars(
                    select(SchemaMigrationModel).order_by(SchemaMigrationModel.version.asc())
                ).all()
            ]
            assert versions == [1, 2, 3, 4, 5, 6, 7, 8]
    finally:
        db.dispose()


def test_v2_to_v3_migration_is_idempotent_and_preserves_existing_records(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy_v2.db"
    now_iso = datetime.now(timezone.utc).isoformat()
    extracted_payload = json.dumps(_sample_fetch_result("https://legacy.example").model_dump(mode="json"))
    seo_payload = json.dumps(_sample_outcome().seo_metrics.model_dump(mode="json"))

    # Construct a genuine v2 SQLite database before v3 columns/tables existed
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            PRAGMA foreign_keys=ON;
            CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                name VARCHAR(128) NOT NULL,
                applied_at DATETIME NOT NULL
            );
            CREATE TABLE tasks (
                task_id VARCHAR(64) PRIMARY KEY,
                conversation_id VARCHAR(128),
                current_plan_version INTEGER NOT NULL,
                current_plan_hash VARCHAR(128) NOT NULL,
                user_instruction TEXT NOT NULL,
                objective TEXT NOT NULL,
                risk_classification VARCHAR(16) NOT NULL,
                status VARCHAR(32) NOT NULL,
                approval_status VARCHAR(32) NOT NULL,
                decision_comment TEXT,
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            );
            CREATE TABLE website_analyses (
                analysis_id VARCHAR(64) PRIMARY KEY,
                task_id VARCHAR(64) NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                requested_url VARCHAR(2048) NOT NULL,
                final_url VARCHAR(2048) NOT NULL,
                http_status INTEGER NOT NULL,
                model_used VARCHAR(128) NOT NULL,
                extraction_completeness VARCHAR(32) NOT NULL,
                ai_analysis_status VARCHAR(32) NOT NULL,
                ai_error TEXT,
                analysis_partial BOOLEAN NOT NULL DEFAULT 0,
                truncation_disclosure TEXT,
                extracted_data_json TEXT NOT NULL,
                seo_metrics_json TEXT NOT NULL,
                ai_analysis_json TEXT,
                created_at DATETIME NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (1, 'initial_sqlite_persistence_schema', ?)",
            (now_iso,),
        )
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (2, 'website_intelligence_reports_schema', ?)",
            (now_iso,),
        )
        conn.execute(
            """
            INSERT INTO tasks (
                task_id, current_plan_version, current_plan_hash, user_instruction,
                objective, risk_classification, status, approval_status, created_at, updated_at
            ) VALUES ('legacy-task-1', 1, 'h1', 'Analyze https://legacy.example', 'Legacy', 'medium', 'COMPLETED', 'APPROVED', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO website_analyses (
                analysis_id, task_id, requested_url, final_url, http_status, model_used,
                extraction_completeness, ai_analysis_status, analysis_partial,
                extracted_data_json, seo_metrics_json, created_at
            ) VALUES ('legacy-an-1', 'legacy-task-1', 'https://legacy.example', 'https://legacy.example', 200, 'qwen3:1.7b', 'complete', 'completed', 0, ?, ?, ?)
            """,
            (extracted_payload, seo_payload, now_iso),
        )
        conn.commit()
    finally:
        conn.close()

    # Open via DatabaseManager -> migrates v2 -> v3
    db = DatabaseManager(db_path)
    try:
        # Calling initialize_schema again must remain idempotent
        db.initialize_schema()

        with db.session_scope() as session:
            cols = {
                row[1]
                for row in session.execute(text("PRAGMA table_info(website_analyses)")).all()
            }
            assert {"crawl_id", "business_profile_id", "analysis_scope"}.issubset(cols)
            migrations = [
                row.version
                for row in session.scalars(
                    select(SchemaMigrationModel).order_by(SchemaMigrationModel.version.asc())
                ).all()
            ]
            assert migrations == [1, 2, 3, 4, 5, 6, 7, 8]

        store = WebsiteAnalysisStore(db)
        reloaded = store.get_analysis("legacy-an-1")
        assert reloaded is not None
        assert reloaded.analysis_id == "legacy-an-1"
        assert reloaded.requested_url == "https://legacy.example"
        assert reloaded.analysis_scope == "single_page"
        assert reloaded.crawl_id is None
        assert reloaded.business_profile_id is None

        items = store.list_analyses()
        assert len(items) == 1
        assert items[0].analysis_id == "legacy-an-1"
    finally:
        db.dispose()


def test_foreign_keys_and_duplicate_canonical_page_rejection(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "fk_test.db")
    try:
        now = datetime.now(timezone.utc)
        # Orphan crawl session without existing task rejected
        with pytest.raises(IntegrityError):
            with db.session_scope() as session:
                session.add(
                    CrawlSessionModel(
                        crawl_id="orphan-crawl",
                        task_id="missing-task",
                        seed_url="https://acme.example",
                        root_domain="acme.example",
                        status="RUNNING",
                        started_at=now,
                    )
                )

        # Orphan crawled page without crawl session rejected
        with pytest.raises(IntegrityError):
            with db.session_scope() as session:
                session.add(
                    CrawledPageModel(
                        page_id="orphan-page",
                        crawl_id="missing-crawl",
                        requested_url="https://acme.example",
                        canonical_url="https://acme.example/",
                        depth=0,
                        discovery_source="seed",
                        fetch_status="COMPLETED",
                        fetched_at=now,
                    )
                )

        # Orphan finding without website_analysis rejected
        with pytest.raises(IntegrityError):
            with db.session_scope() as session:
                session.add(
                    WebsiteFindingModel(
                        finding_id="orphan-finding",
                        analysis_id="missing-analysis",
                        section="overview",
                        category="summary",
                        finding="Orphan",
                        confidence="high",
                        basis="observed",
                        created_at=now,
                    )
                )

        _seed_task(db, "task-fk")
        store = WebsiteAnalysisStore(db)
        crawl = store.create_crawl_session(
            task_id="task-fk",
            seed_url="https://acme.example",
            root_domain="acme.example",
        )
        store.save_crawled_page(
            crawl_id=crawl.crawl_id,
            requested_url="https://acme.example",
            canonical_url="https://acme.example/",
            extracted_data=_sample_fetch_result("https://acme.example"),
            seo_metrics=_sample_outcome().seo_metrics,
        )
        # Duplicate (crawl_id, canonical_url) rejected by unique constraint
        with pytest.raises(IntegrityError):
            store.save_crawled_page(
                crawl_id=crawl.crawl_id,
                requested_url="https://acme.example?utm_source=test",
                canonical_url="https://acme.example/",
            )
    finally:
        db.dispose()


def test_business_profile_crawl_pages_findings_restart_and_backup_restore(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "intel_v3.db"
    backup_path = tmp_path / "backups" / "intel_v3_backup.db"
    restored_path = tmp_path / "restored_v3.db"

    db1 = DatabaseManager(db_path)
    try:
        _seed_task(db1, "task-1")
        _seed_task(db1, "task-2")
        ws_store = WebsiteAnalysisStore(db1)
        bp_store = BusinessProfileStore(db1)

        # Crawl session 1 + pages
        crawl1 = ws_store.create_crawl_session(
            task_id="task-1",
            seed_url="https://acme.example",
            root_domain="acme.example",
            max_pages=5,
            max_depth=2,
            use_sitemap=True,
        )
        page1 = ws_store.save_crawled_page(
            crawl_id=crawl1.crawl_id,
            requested_url="https://acme.example",
            canonical_url="https://acme.example/",
            final_url="https://acme.example/",
            depth=0,
            discovery_source="seed",
            http_status=200,
            fetch_status="COMPLETED",
            extracted_data=_sample_fetch_result("https://acme.example"),
            seo_metrics=_sample_outcome().seo_metrics,
            content_hash="sha256-home",
        )
        page2 = ws_store.save_crawled_page(
            crawl_id=crawl1.crawl_id,
            requested_url="https://acme.example/pricing",
            canonical_url="https://acme.example/pricing",
            final_url="https://acme.example/pricing",
            depth=1,
            discovery_source="internal_link",
            http_status=200,
            fetch_status="COMPLETED",
            page_title="Acme Pricing",
            content_hash="sha256-pricing",
        )
        ws_store.update_crawl_session(
            crawl1.crawl_id,
            status="COMPLETED",
            sitemap_found=True,
            urls_discovered=2,
            pages_crawled=2,
            total_bytes_fetched=1024,
            completed_at=datetime.now(timezone.utc),
        )

        # Save analysis 1 + source-linked findings + create BusinessProfile
        report1 = ws_store.save_report(
            task_id="task-1",
            extracted=_sample_fetch_result("https://acme.example"),
            outcome=_sample_outcome(),
            crawl_id=crawl1.crawl_id,
            analysis_scope="multi_page",
        )
        ws_store.save_findings(
            report1.analysis_id,
            [
                WebsiteFindingCreate(
                    crawl_id=crawl1.crawl_id,
                    page_id=page1.page_id,
                    source_url="https://acme.example/",
                    section="company_information",
                    category="about",
                    finding="Acme builds cloud telemetry.",
                    evidence="Acme builds cloud telemetry.",
                    confidence="high",
                    basis="observed",
                ),
                WebsiteFindingCreate(
                    crawl_id=crawl1.crawl_id,
                    page_id=page2.page_id,
                    source_url="https://acme.example/pricing",
                    section="products_and_services",
                    category="pricing",
                    finding="Pro plan $49/month",
                    evidence="$49/month",
                    confidence="high",
                    basis="observed",
                ),
            ],
        )

        profile1 = bp_store.upsert_profile(
            root_domain="acme.example",
            canonical_url="https://acme.example/",
            company_name="Acme Corp",
            industry="Cloud Observability",
            usps=["Real-time telemetry"],
            latest_analysis_id=report1.analysis_id,
        )

        # Second analysis updates profile WITHOUT losing first analysis
        report2 = ws_store.save_report(
            task_id="task-2",
            extracted=_sample_fetch_result("https://acme.example"),
            outcome=_sample_outcome(),
            business_profile_id=profile1.profile_id,
            analysis_scope="multi_page",
        )
        profile2 = bp_store.upsert_profile(
            root_domain="acme.example",
            canonical_url="https://acme.example/",
            company_name="Acme Corporation",
            industry="Developer Observability",
            usps=["Real-time telemetry", "Zero-config agents"],
            latest_analysis_id=report2.analysis_id,
        )
        assert profile2.profile_id == profile1.profile_id
        assert profile2.latest_analysis_id == report2.analysis_id

        db1.backup_to(backup_path)
    finally:
        db1.dispose()

    # Restart persistence check against the same SQLite DB
    db2 = DatabaseManager(db_path)
    try:
        ws_reloaded = WebsiteAnalysisStore(db2)
        bp_reloaded = BusinessProfileStore(db2)

        prof = bp_reloaded.get_by_domain("acme.example")
        assert prof is not None
        assert prof.company_name == "Acme Corporation"
        assert prof.latest_analysis_id == report2.analysis_id
        assert len(prof.usps) == 2

        history = bp_reloaded.list_profile_analyses(prof.profile_id)
        assert [item.analysis_id for item in history] == [
            report2.analysis_id,
            report1.analysis_id,
        ]

        crawl_loaded = ws_reloaded.get_crawl_session(crawl1.crawl_id)
        assert crawl_loaded is not None
        assert crawl_loaded.pages_crawled == 2
        assert crawl_loaded.sitemap_found is True

        pages_loaded = ws_reloaded.list_crawled_pages(crawl1.crawl_id)
        assert len(pages_loaded) == 2
        assert pages_loaded[0].canonical_url == "https://acme.example/"
        assert pages_loaded[1].canonical_url == "https://acme.example/pricing"

        findings_loaded = ws_reloaded.list_findings(report1.analysis_id)
        assert len(findings_loaded) == 2
        assert findings_loaded[0].page_id == page1.page_id
        assert findings_loaded[1].source_url == "https://acme.example/pricing"
    finally:
        db2.dispose()

    # Backup & restore compatibility check
    restore_database(backup_path, restored_path)
    app_restored = create_app(
        settings=Settings(
            app_env="test",
            database_path=str(restored_path),
            workspace_root=str(tmp_path),
        )
    )
    with TestClient(app_restored) as client:
        analyses = client.get("/api/website-analyzer/analyses").json()["analyses"]
        assert len(analyses) == 2
        prof_restored = app_restored.state.business_profile_store.get_by_domain("acme.example")
        assert prof_restored is not None
        assert prof_restored.company_name == "Acme Corporation"
