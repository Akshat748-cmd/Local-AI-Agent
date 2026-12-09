"""Tests for Projects persistence, v3->v4 migration, API endpoints, and strict isolation."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text

from app.config.settings import Settings
from app.core.business_profile_store import BusinessProfileStore
from app.core.project_store import ProjectStore
from app.core.website_analyzer import WebsiteAnalysisOutcome
from app.core.website_store import WebsiteAnalysisStore
from app.database.engine import CURRENT_SCHEMA_VERSION, DatabaseManager
from app.database.models import SchemaMigrationModel, TaskModel
from app.main import create_app
from app.schemas.website import WebsiteSeoMetrics
from app.tools.web_fetch import WebFetchHeadings, WebFetchResult


def _make_client(tmp_path: Path, name: str = "projects.db") -> TestClient:
    app = create_app(
        settings=Settings(
            app_env="test",
            database_path=str(tmp_path / name),
            workspace_root=str(tmp_path),
        )
    )
    return TestClient(app)


def _sample_fetch_result(url: str) -> WebFetchResult:
    return WebFetchResult(
        requested_url=url,
        final_url=url,
        http_status=200,
        page_title="Sample Page",
        meta_description="Sample description",
        headings=WebFetchHeadings(h1=["Sample"]),
        readable_text="Sample readable text",
        extracted_at=datetime.now(timezone.utc),
        content_length=128,
    )


def _sample_outcome() -> WebsiteAnalysisOutcome:
    return WebsiteAnalysisOutcome(
        seo_metrics=WebsiteSeoMetrics(
            seo_title="Sample Page",
            meta_description="Sample description",
            h1_headings=["Sample"],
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


def _seed_task(db: DatabaseManager, task_id: str) -> None:
    now = datetime.now(timezone.utc)
    with db.session_scope() as session:
        session.add(
            TaskModel(
                task_id=task_id,
                current_plan_version=1,
                current_plan_hash=f"hash-{task_id}",
                user_instruction="Analyze site",
                objective="Analyze site",
                risk_classification="medium",
                status="COMPLETED",
                approval_status="APPROVED",
                created_at=now,
                updated_at=now,
            )
        )


def test_project_crud_and_archive_lifecycle(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # Create
        create_res = client.post(
            "/api/projects",
            json={
                "name": "  Acme Software  ",
                "website_url": "https://WWW.Acme.COM/about?utm_source=test#top",
                "description": "  B2B cloud platform  ",
            },
        )
        assert create_res.status_code == 201
        created = create_res.json()
        project_id = created["project_id"]
        assert created["name"] == "Acme Software"
        assert created["website_url"] == "https://www.acme.com/about"
        assert created["root_domain"] == "acme.com"
        assert created["description"] == "B2B cloud platform"
        assert created["status"] == "active"
        assert created["created_at"]
        assert created["updated_at"]

        # Second active project to verify newest-first ordering and status filter
        second_res = client.post(
            "/api/projects",
            json={"name": "Beta Retail", "website_url": "https://beta.example"},
        )
        assert second_res.status_code == 201
        second_id = second_res.json()["project_id"]

        list_res = client.get("/api/projects?status=active")
        assert list_res.status_code == 200
        listed = list_res.json()["projects"]
        assert [p["project_id"] for p in listed] == [second_id, project_id]

        # Get single + 404
        get_res = client.get(f"/api/projects/{project_id}")
        assert get_res.status_code == 200
        assert get_res.json()["name"] == "Acme Software"
        assert client.get("/api/projects/nonexistent-id").status_code == 404

        # Update name, description, status (must bump updated_at)
        patch_res = client.patch(
            f"/api/projects/{project_id}",
            json={"name": "Acme Corp", "description": ""},
        )
        assert patch_res.status_code == 200
        patched = patch_res.json()
        assert patched["name"] == "Acme Corp"
        assert patched["description"] is None
        assert patched["updated_at"] >= created["updated_at"]

        # Archive (soft delete -> 204)
        del_res = client.delete(f"/api/projects/{project_id}")
        assert del_res.status_code == 204

        archived_get = client.get(f"/api/projects/{project_id}")
        assert archived_get.status_code == 200
        assert archived_get.json()["status"] == "archived"

        active_only = client.get("/api/projects?status=active").json()["projects"]
        assert [p["project_id"] for p in active_only] == [second_id]

        archived_only = client.get("/api/projects?status=archived").json()["projects"]
        assert [p["project_id"] for p in archived_only] == [project_id]

        assert client.delete("/api/projects/missing-id").status_code == 404


def test_duplicate_active_domain_returns_409_and_archived_allows_recreate(
    tmp_path: Path,
) -> None:
    with _make_client(tmp_path) as client:
        r1 = client.post(
            "/api/projects",
            json={"name": "Acme One", "website_url": "https://acme.example/home"},
        )
        assert r1.status_code == 201
        p1_id = r1.json()["project_id"]

        # Same root_domain (even via www. prefix) must return 409
        dup = client.post(
            "/api/projects",
            json={"name": "Acme Two", "website_url": "https://www.acme.example/pricing"},
        )
        assert dup.status_code == 409
        assert "acme.example" in dup.json()["detail"].lower()

        # Archiving p1 frees the domain for a new active project
        assert client.delete(f"/api/projects/{p1_id}").status_code == 204
        r2 = client.post(
            "/api/projects",
            json={"name": "Acme Reborn", "website_url": "https://acme.example"},
        )
        assert r2.status_code == 201

        # Re-activating p1 while r2 is active must also return 409
        reactivate = client.patch(
            f"/api/projects/{p1_id}",
            json={"status": "active"},
        )
        assert reactivate.status_code == 409


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "not-a-url",
        "ftp://example.com",
        "javascript:alert(1)",
        "http://localhost",
        "https://localhost:8000/test",
        "http://app.localhost",
        "http://printer.local",
        "http://metadata.google.internal",
        "http://127.0.0.1",
        "http://10.0.0.5",
        "http://172.16.0.10",
        "http://192.168.1.25",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]",
        "https://8.8.8.8",
    ],
)
def test_invalid_localhost_private_and_ip_literal_urls_rejected_422(
    tmp_path: Path,
    bad_url: str,
) -> None:
    with _make_client(tmp_path) as client:
        res = client.post(
            "/api/projects",
            json={"name": "Valid Name", "website_url": bad_url},
        )
        assert res.status_code == 422


def test_website_url_cannot_be_changed_after_creation_returns_400(
    tmp_path: Path,
) -> None:
    with _make_client(tmp_path) as client:
        res = client.post(
            "/api/projects",
            json={"name": "Immutable URL", "website_url": "https://immutable.example"},
        )
        assert res.status_code == 201
        project_id = res.json()["project_id"]

        patch_res = client.patch(
            f"/api/projects/{project_id}",
            json={"website_url": "https://other.example"},
        )
        assert patch_res.status_code == 400
        assert "website_url" in patch_res.json()["detail"]

        # Verify original URL remained intact
        get_res = client.get(f"/api/projects/{project_id}")
        assert get_res.json()["website_url"] == "https://immutable.example/"


def test_v3_to_v4_migration_preserves_existing_business_profiles_and_data(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "legacy_v3.db"
    now_iso = datetime.now(timezone.utc).isoformat()
    extracted_payload = json.dumps(
        _sample_fetch_result("https://legacy.example").model_dump(mode="json")
    )
    seo_payload = json.dumps(_sample_outcome().seo_metrics.model_dump(mode="json"))

    # Construct a genuine v3 SQLite DB (before projects table or project_id columns existed)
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
            CREATE TABLE crawl_sessions (
                crawl_id VARCHAR(64) PRIMARY KEY,
                task_id VARCHAR(64) NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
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
                error TEXT,
                started_at DATETIME NOT NULL,
                completed_at DATETIME
            );
            CREATE TABLE website_analyses (
                analysis_id VARCHAR(64) PRIMARY KEY,
                task_id VARCHAR(64) NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
                crawl_id VARCHAR(64) REFERENCES crawl_sessions(crawl_id) ON DELETE SET NULL,
                business_profile_id VARCHAR(64),
                analysis_scope VARCHAR(32) NOT NULL DEFAULT 'single_page',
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
            CREATE TABLE business_profiles (
                profile_id VARCHAR(64) PRIMARY KEY,
                root_domain VARCHAR(255) NOT NULL UNIQUE,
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
                updated_at DATETIME NOT NULL
            );
            """
        )
        for ver, mig_name in [
            (1, "initial_sqlite_persistence_schema"),
            (2, "website_intelligence_reports_schema"),
            (3, "website_intelligence_crawler_and_profiles_schema"),
        ]:
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (ver, mig_name, now_iso),
            )
        conn.execute(
            """
            INSERT INTO tasks (
                task_id, current_plan_version, current_plan_hash, user_instruction,
                objective, risk_classification, status, approval_status, created_at, updated_at
            ) VALUES ('legacy-task-1', 1, 'h1', 'Analyze legacy', 'Legacy', 'medium', 'COMPLETED', 'APPROVED', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO crawl_sessions (
                crawl_id, task_id, seed_url, root_domain, status, started_at
            ) VALUES ('legacy-crawl-1', 'legacy-task-1', 'https://legacy.example', 'legacy.example', 'COMPLETED', ?)
            """,
            (now_iso,),
        )
        conn.execute(
            """
            INSERT INTO website_analyses (
                analysis_id, task_id, crawl_id, business_profile_id, analysis_scope,
                requested_url, final_url, http_status, model_used,
                extraction_completeness, ai_analysis_status, analysis_partial,
                extracted_data_json, seo_metrics_json, created_at
            ) VALUES ('legacy-an-1', 'legacy-task-1', 'legacy-crawl-1', 'legacy-prof-1', 'single_page',
                      'https://legacy.example', 'https://legacy.example', 200, 'qwen3:1.7b',
                      'complete', 'completed', 0, ?, ?, ?)
            """,
            (extracted_payload, seo_payload, now_iso),
        )
        conn.execute(
            """
            INSERT INTO business_profiles (
                profile_id, root_domain, canonical_url, company_name,
                usps_json, products_services_json, brand_identity_json,
                contacts_json, social_links_json, tech_stack_json,
                latest_analysis_id, created_at, updated_at
            ) VALUES ('legacy-prof-1', 'legacy.example', 'https://legacy.example/', 'Legacy Inc',
                      '[]', '{}', '{}', '[]', '[]', '[]', 'legacy-an-1', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.commit()
    finally:
        conn.close()

    # Open via DatabaseManager -> runs v4+ migrations idempotently
    db = DatabaseManager(db_path)
    try:
        db.initialize_schema()
        assert CURRENT_SCHEMA_VERSION == 8

        with db.session_scope() as session:
            versions = [
                row.version
                for row in session.scalars(
                    select(SchemaMigrationModel).order_by(SchemaMigrationModel.version.asc())
                ).all()
            ]
            assert versions == [1, 2, 3, 4, 5, 6, 7, 8]

            for table in ("business_profiles", "crawl_sessions", "website_analyses"):
                cols = {
                    row[1]
                    for row in session.execute(text(f"PRAGMA table_info({table})")).all()
                }
                assert "project_id" in cols

        # Old rows preserved with project_id = None
        bp_store = BusinessProfileStore(db)
        ws_store = WebsiteAnalysisStore(db)
        old_prof = bp_store.get_by_id("legacy-prof-1")
        assert old_prof is not None
        assert old_prof.company_name == "Legacy Inc"
        assert old_prof.project_id is None

        old_crawl = ws_store.get_crawl_session("legacy-crawl-1")
        assert old_crawl is not None
        assert old_crawl.project_id is None

        old_analysis = ws_store.get_analysis("legacy-an-1")
        assert old_analysis is not None
        assert old_analysis.project_id is None

        # Composite uniqueness (project_id, root_domain): two distinct projects can own profiles for same domain
        proj_store = ProjectStore(db)
        proj_a = proj_store.create_project(
            name="Proj A", website_url="https://shared.example"
        )
        proj_store.archive_project(proj_a.project_id)
        proj_b = proj_store.create_project(
            name="Proj B", website_url="https://shared.example"
        )
        prof_a = bp_store.upsert_profile(
            project_id=proj_a.project_id,
            root_domain="shared.example",
            canonical_url="https://shared.example/",
            company_name="Shared A",
        )
        prof_b = bp_store.upsert_profile(
            project_id=proj_b.project_id,
            root_domain="shared.example",
            canonical_url="https://shared.example/",
            company_name="Shared B",
        )
        assert prof_a.profile_id != prof_b.profile_id
    finally:
        db.dispose()


def test_project_isolation_prevents_cross_project_reads(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "isolation.db")
    try:
        _seed_task(db, "task-a")
        _seed_task(db, "task-b")
        _seed_task(db, "task-legacy")

        proj_store = ProjectStore(db)
        bp_store = BusinessProfileStore(db)
        ws_store = WebsiteAnalysisStore(db)

        proj_a = proj_store.create_project(name="Alpha", website_url="https://alpha.example")
        proj_b = proj_store.create_project(name="Beta", website_url="https://beta.example")

        # Seed Project A data
        bp_a = bp_store.upsert_profile(
            project_id=proj_a.project_id,
            root_domain="alpha.example",
            canonical_url="https://alpha.example/",
            company_name="Alpha Co",
        )
        crawl_a = ws_store.create_crawl_session(
            task_id="task-a",
            project_id=proj_a.project_id,
            seed_url="https://alpha.example",
            root_domain="alpha.example",
        )
        an_a = ws_store.save_report(
            task_id="task-a",
            project_id=proj_a.project_id,
            crawl_id=crawl_a.crawl_id,
            business_profile_id=bp_a.profile_id,
            extracted=_sample_fetch_result("https://alpha.example"),
            outcome=_sample_outcome(),
        )

        # Seed Project B data
        bp_b = bp_store.upsert_profile(
            project_id=proj_b.project_id,
            root_domain="beta.example",
            canonical_url="https://beta.example/",
            company_name="Beta Co",
        )
        crawl_b = ws_store.create_crawl_session(
            task_id="task-b",
            project_id=proj_b.project_id,
            seed_url="https://beta.example",
            root_domain="beta.example",
        )
        an_b = ws_store.save_report(
            task_id="task-b",
            project_id=proj_b.project_id,
            crawl_id=crawl_b.crawl_id,
            business_profile_id=bp_b.profile_id,
            extracted=_sample_fetch_result("https://beta.example"),
            outcome=_sample_outcome(),
        )

        # Seed legacy (NULL project_id) data
        bp_store.upsert_profile(
            project_id=None,
            root_domain="legacy.example",
            canonical_url="https://legacy.example/",
            company_name="Legacy Co",
        )
        ws_store.create_crawl_session(
            task_id="task-legacy",
            project_id=None,
            seed_url="https://legacy.example",
            root_domain="legacy.example",
        )
        ws_store.save_report(
            task_id="task-legacy",
            project_id=None,
            extracted=_sample_fetch_result("https://legacy.example"),
            outcome=_sample_outcome(),
        )

        # Project A must only see Project A rows (no Project B, no NULL legacy rows)
        res_a = proj_store.get_project_resources(proj_a.project_id)
        assert [p.profile_id for p in res_a.business_profiles] == [bp_a.profile_id]
        assert [c.crawl_id for c in res_a.crawl_sessions] == [crawl_a.crawl_id]
        assert [a.analysis_id for a in res_a.website_analyses] == [an_a.analysis_id]

        # Project B must only see Project B rows
        res_b = proj_store.get_project_resources(proj_b.project_id)
        assert [p.profile_id for p in res_b.business_profiles] == [bp_b.profile_id]
        assert [c.crawl_id for c in res_b.crawl_sessions] == [crawl_b.crawl_id]
        assert [a.analysis_id for a in res_b.website_analyses] == [an_b.analysis_id]
    finally:
        db.dispose()
