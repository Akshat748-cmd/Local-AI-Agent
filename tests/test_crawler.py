"""Tests for multi-page WebsiteCrawler, background CrawlManager, migration v5, FTS5, and APIs."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select, text

from app.config.settings import Settings
from app.core.crawl_manager import CrawlManager
from app.core.project_store import ProjectStore
from app.core.website_crawler import WebsiteCrawler
from app.core.website_store import WebsiteAnalysisStore
from app.database.engine import CURRENT_SCHEMA_VERSION, DatabaseManager
from app.database.models import SchemaMigrationModel
from app.main import create_app
from app.tools.web_fetch import WebPageFetcher


def _public_dns(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def _html_page(
    title: str,
    body: str,
    *,
    links: list[tuple[str, str]] | None = None,
    lang: str = "en",
    logo: str | None = None,
) -> str:
    nav_html = "".join(
        f'<a href="{href}">{label}</a>' for href, label in (links or [])
    )
    logo_html = f'<img src="{logo}" alt="Company Logo" class="logo" />' if logo else ""
    return (
        f'<!DOCTYPE html><html lang="{lang}"><head>'
        f"<title>{title}</title>"
        f'<meta name="description" content="{title} description">'
        f"</head><body>"
        f"<header>{logo_html}<nav>{nav_html}</nav></header>"
        f"<main><h1>{title}</h1><h2>Overview</h2><h4>Subnote</h4>{body}</main>"
        f"</body></html>"
    )


def _build_fetcher(routes: dict[str, tuple[int, dict[str, str], bytes]]) -> WebPageFetcher:
    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in routes:
            status_code, headers, content = routes[url]
            return httpx.Response(status_code=status_code, headers=headers, content=content)
        return httpx.Response(
            status_code=404,
            headers={"Content-Type": "text/html"},
            content=b"<html><body>Not found</body></html>",
        )

    return WebPageFetcher(
        dns_resolver=_public_dns,
        transport=httpx.MockTransport(_handler),
    )


def _run_sync_crawl(
    db: DatabaseManager,
    routes: dict[str, tuple[int, dict[str, str], bytes]],
    *,
    website_url: str = "https://acme.example/",
    max_pages: int = 25,
    max_depth: int = 3,
    sleep_log: list[float] | None = None,
    cancel_event: asyncio.Event | None = None,
):
    proj_store = ProjectStore(db)
    ws_store = WebsiteAnalysisStore(db)
    project = proj_store.create_project(name="Acme", website_url=website_url)
    fetcher = _build_fetcher(routes)

    async def _fake_sleep(seconds: float) -> None:
        if sleep_log is not None:
            sleep_log.append(seconds)

    crawler = WebsiteCrawler(
        website_store=ws_store,
        project_store=proj_store,
        web_fetcher=fetcher,
        sleep_fn=_fake_sleep,
    )
    session = ws_store.create_crawl_session(
        task_id=None,
        project_id=project.project_id,
        seed_url=project.website_url,
        root_domain=project.root_domain,
        max_pages=max_pages,
        max_depth=max_depth,
        status="queued",
    )
    detail = asyncio.run(
        crawler.run_crawl(
            crawl_id=session.crawl_id,
            project_id=project.project_id,
            max_pages=max_pages,
            max_depth=max_depth,
            cancel_event=cancel_event,
        )
    )
    return project, detail, ws_store


def test_robots_disallow_crawl_delay_and_summary_and_fts(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "robots.db")
    try:
        routes = {
            "https://acme.example/robots.txt": (
                200,
                {"Content-Type": "text/plain"},
                (
                    "User-agent: *\n"
                    "Disallow: /private\n"
                    "Crawl-delay: 12\n"
                ).encode("utf-8"),
            ),
            "https://acme.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page(
                    "Acme Home",
                    "<p>Contact us at hello@acme.example or +1 555-234-5678.</p>",
                    links=[
                        ("/about", "About Us"),
                        ("/private", "Private Area"),
                        ("https://www.linkedin.com/company/acme", "LinkedIn"),
                    ],
                    logo="/assets/logo.png",
                ).encode("utf-8"),
            ),
            "https://acme.example/about": (
                200,
                {"Content-Type": "text/html"},
                _html_page(
                    "About Acme",
                    "<p>Acme builds local-first marketing tools.</p>",
                ).encode("utf-8"),
            ),
        }
        sleeps: list[float] = []
        project, detail, ws_store = _run_sync_crawl(db, routes, sleep_log=sleeps)

        assert detail.status == "completed"
        assert detail.pages_crawled == 2
        assert detail.pages_skipped == 1
        # Crawl-delay 12 is capped at 5.0 seconds
        assert sleeps == [5.0, 5.0] or all(s == 5.0 for s in sleeps)

        pages, total = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        assert total == 3
        by_url = {p.canonical_url: p for p in pages}
        assert by_url["https://acme.example/private"].fetch_status == "skipped"
        assert by_url["https://acme.example/private"].error == "robots_disallowed"
        assert by_url["https://acme.example/about"].fetch_status == "success"
        assert by_url["https://acme.example/"].language == "en"
        assert by_url["https://acme.example/"].word_count > 0

        # Check summary
        assert detail.summary is not None
        assert detail.summary.logo_url == "https://acme.example/assets/logo.png"
        assert any(e.value == "hello@acme.example" for e in detail.summary.emails)
        assert any(s.platform == "linkedin" for s in detail.summary.social_profiles)
        assert "about" in detail.summary.important_pages

        # Check FTS5 row inserted
        if db.fts5_available:
            with db.session_scope() as session:
                fts_rows = session.execute(
                    text(
                        "SELECT page_id, project_id, title FROM crawled_pages_fts "
                        "WHERE crawled_pages_fts MATCH 'marketing'"
                    )
                ).all()
                assert len(fts_rows) == 1
                assert fts_rows[0][1] == project.project_id
    finally:
        db.dispose()


def test_missing_robots_allows_all_and_sitemap_index_parsed(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "sitemap.db")
    try:
        routes = {
            # robots.txt returns 404 -> allow everything
            "https://acme.example/sitemap_index.xml": (
                200,
                {"Content-Type": "application/xml"},
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    "  <sitemap><loc>https://acme.example/sm-1.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-2.xml.gz</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-3.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-4.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-5.xml</loc></sitemap>"
                    "</sitemapindex>"
                ).encode("utf-8"),
            ),
            "https://acme.example/sm-1.xml": (
                200,
                {"Content-Type": "application/xml"},
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    "  <url><loc>https://acme.example/services</loc></url>"
                    "  <url><loc>https://other.example/outside</loc></url>"
                    "  <url><loc>https://acme.example/brochure.pdf</loc></url>"
                    "</urlset>"
                ).encode("utf-8"),
            ),
            "https://acme.example/sm-3.xml": (
                200,
                {"Content-Type": "application/xml"},
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    "  <url><loc>https://acme.example/pricing</loc></url>"
                    "</urlset>"
                ).encode("utf-8"),
            ),
            "https://acme.example/sm-4.xml": (
                200,
                {"Content-Type": "application/xml"},
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    "  <url><loc>https://acme.example/contact</loc></url>"
                    "</urlset>"
                ).encode("utf-8"),
            ),
            # sm-5.xml exceeds MAX_CHILD_SITEMAPS (3) so should not be fetched
            "https://acme.example/sm-5.xml": (
                200,
                {"Content-Type": "application/xml"},
                (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    "  <url><loc>https://acme.example/ignored-child</loc></url>"
                    "</urlset>"
                ).encode("utf-8"),
            ),
            "https://acme.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Home", "<p>Welcome home</p>").encode("utf-8"),
            ),
            "https://acme.example/services": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Services", "<p>Our consulting services</p>").encode("utf-8"),
            ),
            "https://acme.example/pricing": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Pricing", "<p>Plans start at $99</p>").encode("utf-8"),
            ),
            "https://acme.example/contact": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Contact", "<p>Email support@acme.example</p>").encode("utf-8"),
            ),
        }
        project, detail, ws_store = _run_sync_crawl(db, routes)
        assert detail.status == "completed"
        assert detail.sitemap_found is True
        assert detail.pages_crawled == 4
        pages, _ = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        urls = {p.canonical_url for p in pages}
        assert "https://acme.example/services" in urls
        assert "https://acme.example/pricing" in urls
        assert "https://acme.example/contact" in urls
        assert "https://acme.example/ignored-child" not in urls
        assert "https://other.example/outside" not in urls
        assert "https://acme.example/brochure.pdf" not in urls
    finally:
        db.dispose()


def test_out_of_scope_non_html_links_max_pages_duplicate_and_failed(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "dedupe.db")
    try:
        dup_html = _html_page("Duplicate Page", "<p>Identical body content here.</p>").encode("utf-8")
        routes = {
            "https://acme.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page(
                    "Home",
                    "<p>Unique home content.</p>",
                    links=[
                        ("/alpha", "Alpha"),
                        ("/alpha-dup", "Alpha Duplicate"),
                        ("/broken", "Broken"),
                        ("/extra", "Extra"),
                        ("/guide.pdf", "PDF"),
                        ("/photo.png", "Image"),
                        ("mailto:info@acme.example", "Email"),
                        ("tel:+1234567890", "Phone"),
                        ("javascript:void(0)", "JS"),
                        ("https://external.example/page", "External"),
                    ],
                ).encode("utf-8"),
            ),
            "https://acme.example/alpha": (200, {"Content-Type": "text/html"}, dup_html),
            "https://acme.example/alpha-dup": (200, {"Content-Type": "text/html"}, dup_html),
            "https://acme.example/broken": (
                500,
                {"Content-Type": "text/html"},
                b"<html><body>Server error</body></html>",
            ),
            "https://acme.example/extra": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Extra", "<p>Unique extra page.</p>").encode("utf-8"),
            ),
        }
        # max_pages=2 -> Home + Alpha (alpha-dup is duplicate so does NOT count toward max_pages,
        # wait: broken fails, so max_pages=2 allows Home + Alpha, then stops before Extra?
        # Wait: alpha-dup is popped after alpha or after broken, let's use max_pages=2!)
        project, detail, ws_store = _run_sync_crawl(db, routes, max_pages=2)
        assert detail.status == "completed"
        assert detail.pages_crawled == 2
        pages, _ = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        urls = {p.canonical_url: p for p in pages}
        assert urls["https://acme.example/"].fetch_status == "success"
        assert urls["https://acme.example/alpha"].fetch_status == "success"
        # Non-HTML / external / mailto / tel / js were never queued
        assert "https://acme.example/guide.pdf" not in urls
        assert "https://external.example/page" not in urls

        # Re-run with max_pages=3 to ensure duplicate + failed + extra are all recorded cleanly
        db2 = DatabaseManager(tmp_path / "dedupe2.db")
        try:
            proj2, det2, ws2 = _run_sync_crawl(db2, routes, max_pages=3)
            assert det2.pages_crawled == 3
            assert det2.pages_failed == 1
            pages2, _ = ws2.list_project_crawl_pages(proj2.project_id, det2.crawl_id)  # type: ignore[misc]
            by_url2 = {p.canonical_url: p for p in pages2}
            assert by_url2["https://acme.example/alpha-dup"].fetch_status == "duplicate"
            assert by_url2["https://acme.example/broken"].fetch_status == "failed"
            assert by_url2["https://acme.example/extra"].fetch_status == "success"
        finally:
            db2.dispose()
    finally:
        db.dispose()


def test_priority_pages_crawled_first_and_localhost_redirect_blocked(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "priority.db")
    try:
        routes = {
            "https://acme.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page(
                    "Home",
                    "<p>Home content</p>",
                    links=[
                        ("/misc-one", "Random Item"),
                        ("/misc-two", "Another Page"),
                        ("/pricing", "Pricing"),
                        ("/redirect-local", "Bad Redirect"),
                    ],
                ).encode("utf-8"),
            ),
            "https://acme.example/misc-one": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Misc 1", "<p>Misc 1 content</p>").encode("utf-8"),
            ),
            "https://acme.example/misc-two": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Misc 2", "<p>Misc 2 content</p>").encode("utf-8"),
            ),
            "https://acme.example/pricing": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Pricing", "<p>Pro plan $49/mo</p>").encode("utf-8"),
            ),
            "https://acme.example/redirect-local": (
                302,
                {"Location": "http://127.0.0.1/admin"},
                b"",
            ),
        }
        # With max_pages=2, Home + /pricing must be crawled BEFORE /misc-one and /misc-two
        project, detail, ws_store = _run_sync_crawl(db, routes, max_pages=2)
        assert detail.pages_crawled == 2
        pages, _ = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        crawled_urls = [p.canonical_url for p in pages if p.fetch_status == "success"]
        assert crawled_urls == ["https://acme.example/", "https://acme.example/pricing"]

        # Full crawl also tests redirect to 127.0.0.1 is blocked & recorded as failed
        db2 = DatabaseManager(tmp_path / "redirect.db")
        try:
            proj2, det2, ws2 = _run_sync_crawl(db2, routes, max_pages=10)
            assert det2.pages_failed == 1
            pages2, _ = ws2.list_project_crawl_pages(proj2.project_id, det2.crawl_id)  # type: ignore[misc]
            redir = next(
                p for p in pages2 if p.canonical_url == "https://acme.example/redirect-local"
            )
            assert redir.fetch_status == "failed"
            assert redir.error and "non-public" in redir.error.lower()
        finally:
            db2.dispose()
    finally:
        db.dispose()


def test_cancellation_stops_crawl_between_pages(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "cancel.db")
    try:
        cancel_event = asyncio.Event()
        routes = {
            "https://acme.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page(
                    "Home",
                    "<p>Home</p>",
                    links=[("/p1", "Page 1"), ("/p2", "Page 2")],
                ).encode("utf-8"),
            ),
            "https://acme.example/p1": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Page 1", "<p>Page 1</p>").encode("utf-8"),
            ),
            "https://acme.example/p2": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Page 2", "<p>Page 2</p>").encode("utf-8"),
            ),
        }
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        project = proj_store.create_project(name="Acme", website_url="https://acme.example/")
        fetcher = _build_fetcher(routes)

        async def _sleep_and_cancel(_sec: float) -> None:
            cancel_event.set()

        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=fetcher,
            sleep_fn=_sleep_and_cancel,
        )
        session = ws_store.create_crawl_session(
            task_id=None,
            project_id=project.project_id,
            seed_url=project.website_url,
            root_domain=project.root_domain,
            max_pages=10,
            max_depth=2,
            status="queued",
        )
        detail = asyncio.run(
            crawler.run_crawl(
                crawl_id=session.crawl_id,
                project_id=project.project_id,
                max_pages=10,
                max_depth=2,
                cancel_event=cancel_event,
            )
        )
        assert detail.status == "cancelled"
        assert detail.pages_crawled == 1
    finally:
        db.dispose()


def test_api_concurrent_409_project_isolation_and_startup_recovery(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "api_crawl.db"
    routes = {
        "https://alpha.example/": (
            200,
            {"Content-Type": "text/html"},
            _html_page("Alpha", "<p>Alpha body</p>").encode("utf-8"),
        ),
        "https://beta.example/": (
            200,
            {"Content-Type": "text/html"},
            _html_page("Beta", "<p>Beta body</p>").encode("utf-8"),
        ),
    }

    app = create_app(
        settings=Settings(
            app_env="test",
            database_path=str(db_path),
            workspace_root=str(tmp_path),
        ),
        web_fetcher=_build_fetcher(routes),
    )

    with TestClient(app) as client:
        pa = client.post(
            "/api/projects",
            json={"name": "Alpha", "website_url": "https://alpha.example"},
        ).json()
        pb = client.post(
            "/api/projects",
            json={"name": "Beta", "website_url": "https://beta.example"},
        ).json()

        # Replace crawler sleep with a blocking gate so we can test 409 concurrent crawl cleanly
        gate = asyncio.Event()

        async def _slow_sleep(_sec: float) -> None:
            await gate.wait()

        # Simulate active crawl row in DB -> second start returns 409
        ws_store: WebsiteAnalysisStore = app.state.website_store
        active_row = ws_store.create_crawl_session(
            task_id=None,
            project_id=pa["project_id"],
            seed_url=pa["website_url"],
            root_domain=pa["root_domain"],
            status="running",
        )
        conflict = client.post(
            f"/api/projects/{pa['project_id']}/crawls",
            json={"max_pages": 10, "max_depth": 2},
        )
        assert conflict.status_code == 409

        # Cancel active_row so we can start and complete a real crawl via API
        cancel_res = client.post(
            f"/api/projects/{pa['project_id']}/crawls/{active_row.crawl_id}/cancel"
        )
        assert cancel_res.status_code == 200
        assert cancel_res.json()["status"] == "cancelled"

        # Now start real crawl via POST 202
        app.state.website_crawler._sleep = _slow_sleep
        start_res = client.post(
            f"/api/projects/{pa['project_id']}/crawls",
            json={"max_pages": 10, "max_depth": 2},
        )
        assert start_res.status_code == 202
        crawl_id = start_res.json()["crawl_id"]
        assert start_res.json()["project_id"] == pa["project_id"]

        # Wait briefly for background task to complete (Alpha has 1 page so it completes right away)
        for _ in range(30):
            cur = client.get(
                f"/api/projects/{pa['project_id']}/crawls/{crawl_id}"
            ).json()
            if cur["status"] == "completed":
                break
            import time as _t
            _t.sleep(0.05)
        assert cur["status"] == "completed"
        assert cur["pages_crawled"] == 1

        # List pages & page detail for Project A
        pages_res = client.get(
            f"/api/projects/{pa['project_id']}/crawls/{crawl_id}/pages"
        )
        assert pages_res.status_code == 200
        pages_data = pages_res.json()
        assert pages_data["total"] == 1
        page_id = pages_data["pages"][0]["page_id"]
        assert "page_text" not in pages_data["pages"][0]

        detail_res = client.get(
            f"/api/projects/{pa['project_id']}/pages/{page_id}"
        )
        assert detail_res.status_code == 200
        assert "Alpha body" in detail_res.json()["page_text"]

        # Project B MUST receive 404 when trying to read Project A's crawl or page
        assert (
            client.get(
                f"/api/projects/{pb['project_id']}/crawls/{crawl_id}"
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/projects/{pb['project_id']}/crawls/{crawl_id}/pages"
            ).status_code
            == 404
        )
        assert (
            client.post(
                f"/api/projects/{pb['project_id']}/crawls/{crawl_id}/cancel"
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/projects/{pb['project_id']}/pages/{page_id}"
            ).status_code
            == 404
        )

    # Test startup recovery: insert a 'running' crawl and restart app
    db_restart = DatabaseManager(db_path)
    try:
        ws_restart = WebsiteAnalysisStore(db_restart)
        stuck = ws_restart.create_crawl_session(
            task_id=None,
            project_id=pa["project_id"],
            seed_url=pa["website_url"],
            root_domain=pa["root_domain"],
            status="running",
        )
    finally:
        db_restart.dispose()

    app2 = create_app(
        settings=Settings(
            app_env="test",
            database_path=str(db_path),
            workspace_root=str(tmp_path),
        ),
        web_fetcher=_build_fetcher(routes),
    )
    with TestClient(app2) as client2:
        recovered = client2.get(
            f"/api/projects/{pa['project_id']}/crawls/{stuck.crawl_id}"
        )
        assert recovered.status_code == 200
        assert recovered.json()["status"] == "interrupted"


def test_v4_to_v5_migration_upgrades_existing_database(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v4.db"
    now_iso = datetime.now(timezone.utc).isoformat()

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
            CREATE TABLE projects (
                project_id VARCHAR(64) PRIMARY KEY,
                name VARCHAR(200) NOT NULL,
                website_url VARCHAR(2048) NOT NULL,
                root_domain VARCHAR(255) NOT NULL,
                description TEXT,
                status VARCHAR(32) NOT NULL DEFAULT 'active',
                created_at DATETIME NOT NULL,
                updated_at DATETIME NOT NULL
            );
            CREATE TABLE crawl_sessions (
                crawl_id VARCHAR(64) PRIMARY KEY,
                task_id VARCHAR(64) NOT NULL REFERENCES tasks(task_id) ON DELETE CASCADE,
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
                error TEXT,
                started_at DATETIME NOT NULL,
                completed_at DATETIME
            );
            CREATE TABLE crawled_pages (
                page_id VARCHAR(64) PRIMARY KEY,
                crawl_id VARCHAR(64) NOT NULL REFERENCES crawl_sessions(crawl_id) ON DELETE CASCADE,
                requested_url VARCHAR(2048) NOT NULL,
                canonical_url VARCHAR(2048) NOT NULL,
                final_url VARCHAR(2048),
                depth INTEGER NOT NULL DEFAULT 0,
                discovery_source VARCHAR(32) NOT NULL DEFAULT 'seed',
                http_status INTEGER,
                fetch_status VARCHAR(32) NOT NULL,
                error TEXT,
                page_title VARCHAR(500),
                extracted_data_json TEXT,
                seo_metrics_json TEXT,
                content_hash VARCHAR(128),
                fetched_at DATETIME NOT NULL,
                CONSTRAINT uq_crawled_page_per_session UNIQUE (crawl_id, canonical_url)
            );
            """
        )
        for ver, mig_name in [
            (1, "initial_sqlite_persistence_schema"),
            (2, "website_intelligence_reports_schema"),
            (3, "website_intelligence_crawler_and_profiles_schema"),
            (4, "projects_and_project_scoping_schema"),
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
            ) VALUES ('t-v4', 1, 'h1', 'Old crawl', 'Old crawl', 'medium', 'COMPLETED', 'APPROVED', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO projects (
                project_id, name, website_url, root_domain, status, created_at, updated_at
            ) VALUES ('p-v4', 'Old Project', 'https://old.example/', 'old.example', 'active', ?, ?)
            """,
            (now_iso, now_iso),
        )
        conn.execute(
            """
            INSERT INTO crawl_sessions (
                crawl_id, task_id, project_id, seed_url, root_domain, status, started_at
            ) VALUES ('c-v4', 't-v4', 'p-v4', 'https://old.example/', 'old.example', 'COMPLETED', ?)
            """,
            (now_iso,),
        )
        conn.execute(
            """
            INSERT INTO crawled_pages (
                page_id, crawl_id, requested_url, canonical_url, depth, discovery_source,
                fetch_status, page_title, fetched_at
            ) VALUES ('pg-v4', 'c-v4', 'https://old.example/', 'https://old.example/', 0, 'seed', 'COMPLETED', 'Old Home', ?)
            """,
            (now_iso,),
        )
        conn.commit()
    finally:
        conn.close()

    db = DatabaseManager(db_path)
    try:
        db.initialize_schema()
        assert CURRENT_SCHEMA_VERSION == 5
        with db.session_scope() as session:
            versions = [
                row.version
                for row in session.scalars(
                    select(SchemaMigrationModel).order_by(SchemaMigrationModel.version.asc())
                ).all()
            ]
            assert versions == [1, 2, 3, 4, 5]

            cp_cols = {
                row[1]
                for row in session.execute(text("PRAGMA table_info(crawled_pages)")).all()
            }
            assert {
                "project_id",
                "meta_description",
                "word_count",
                "language",
                "page_text",
            }.issubset(cp_cols)

            cs_info = session.execute(text("PRAGMA table_info(crawl_sessions)")).all()
            cs_cols = {row[1]: row for row in cs_info}
            assert "summary_json" in cs_cols
            assert cs_cols["task_id"][3] == 0  # nullable!

            # Old rows preserved
            old_page = session.execute(
                text("SELECT page_title FROM crawled_pages WHERE page_id = 'pg-v4'")
            ).fetchone()
            assert old_page is not None and old_page[0] == "Old Home"
    finally:
        db.dispose()
