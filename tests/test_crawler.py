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
                    "  <sitemap><loc>https://acme.example/sm-6.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-7.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-8.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-9.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-10.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-11.xml</loc></sitemap>"
                    "  <sitemap><loc>https://acme.example/sm-12.xml</loc></sitemap>"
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
            **{
                f"https://acme.example/sm-{i}.xml": (
                    200,
                    {"Content-Type": "application/xml"},
                    b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"></urlset>',
                )
                for i in range(5, 12)
            },
            # sm-12.xml exceeds MAX_CHILD_SITEMAPS (10 non-.gz children) so should not be fetched
            "https://acme.example/sm-12.xml": (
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
            # Workers run concurrently, so either twin may finish first; exactly one is the duplicate.
            assert {
                by_url2["https://acme.example/alpha"].fetch_status,
                by_url2["https://acme.example/alpha-dup"].fetch_status,
            } == {"success", "duplicate"}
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
        assert CURRENT_SCHEMA_VERSION == 8
        with db.session_scope() as session:
            versions = [
                row.version
                for row in session.scalars(
                    select(SchemaMigrationModel).order_by(SchemaMigrationModel.version.asc())
                ).all()
            ]
            assert versions == [1, 2, 3, 4, 5, 6, 7, 8]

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


def test_crawler_5mb_limit_allows_3mb_rejects_6mb_and_caps_text_at_100kb(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "size_5mb.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        proj_ok = proj_store.create_project(name="Big3MB", website_url="https://big3.example/")
        proj_fail = proj_store.create_project(name="Big6MB", website_url="https://big6.example/")

        # 3 MB HTML page with > 150 KB readable text
        big_text = ("word " * 35_000).strip()
        padding = "<!-- " + ("x" * 2_900_000) + " -->"
        html_3mb = f"<html><head><title>3MB Page</title></head><body>{padding}<p>{big_text}</p></body></html>".encode("utf-8")
        assert 2_500_000 < len(html_3mb) < 5_242_880

        html_6mb = (
            "<html><body>" + ("a" * 6_200_000) + "</body></html>"
        ).encode("utf-8")

        def _handler(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url == "https://big3.example/":
                return httpx.Response(200, headers={"Content-Type": "text/html"}, content=html_3mb)
            if url == "https://big6.example/":
                return httpx.Response(200, headers={"Content-Type": "text/html"}, content=html_6mb)
            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"")

        fetcher = WebPageFetcher(
            dns_resolver=_public_dns,
            max_response_bytes=5 * 1024 * 1024,
            read_timeout_seconds=20.0,
            transport=httpx.MockTransport(_handler),
        )

        async def _no_sleep(_sec: float) -> None:
            return None

        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=fetcher,
            sleep_fn=_no_sleep,
        )

        s1 = ws_store.create_crawl_session(
            task_id=None,
            project_id=proj_ok.project_id,
            seed_url=proj_ok.website_url,
            root_domain=proj_ok.root_domain,
            status="queued",
        )
        d1 = asyncio.run(
            crawler.run_crawl(crawl_id=s1.crawl_id, project_id=proj_ok.project_id)
        )
        assert d1.status == "completed"
        assert d1.pages_crawled == 1
        pages1, _ = ws_store.list_project_crawl_pages(proj_ok.project_id, s1.crawl_id)  # type: ignore[misc]
        detail1 = ws_store.get_project_crawled_page(proj_ok.project_id, pages1[0].page_id)
        assert detail1 is not None and detail1.page_text is not None
        assert len(detail1.page_text.encode("utf-8")) <= 102_400

        # 6 MB seed page fails -> circuit breaker stops crawl as failed
        s2 = ws_store.create_crawl_session(
            task_id=None,
            project_id=proj_fail.project_id,
            seed_url=proj_fail.website_url,
            root_domain=proj_fail.root_domain,
            status="queued",
        )
        d2 = asyncio.run(
            crawler.run_crawl(crawl_id=s2.crawl_id, project_id=proj_fail.project_id)
        )
        assert d2.status == "failed"
        assert d2.pages_crawled == 0
        assert d2.pages_failed == 1
        assert d2.error and "seed" in d2.error.lower()
    finally:
        db.dispose()


def test_circuit_breakers_seed_fail_10_consecutive_and_attempt_cap_and_low_word_count(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "breakers.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)

        async def _no_sleep(_sec: float) -> None:
            return None

        # 1. Seed failure stops immediately without touching 20 sitemap URLs
        p_seed = proj_store.create_project(name="SeedFail", website_url="https://seedfail.example/")
        fetched_urls: list[str] = []

        def _seed_fail_handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            fetched_urls.append(u)
            if u.endswith("/sitemap.xml"):
                urls_xml = "".join(f"<url><loc>https://seedfail.example/p{i}</loc></url>" for i in range(20))
                return httpx.Response(200, headers={"Content-Type": "application/xml"}, content=f"<urlset>{urls_xml}</urlset>".encode())
            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"not found")

        c1 = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=_build_fetcher({}),
            sleep_fn=_no_sleep,
        )
        c1._fetcher = WebPageFetcher(dns_resolver=_public_dns, transport=httpx.MockTransport(_seed_fail_handler))
        sess1 = ws_store.create_crawl_session(task_id=None, project_id=p_seed.project_id, seed_url=p_seed.website_url, root_domain=p_seed.root_domain, status="queued")
        det1 = asyncio.run(c1.run_crawl(crawl_id=sess1.crawl_id, project_id=p_seed.project_id))
        assert det1.status == "failed"
        assert det1.pages_failed == 1
        assert not any("/p0" in u for u in fetched_urls)

        # 2. 10 consecutive failures with 0 successes (when seed was skipped by robots) stops at 10
        p_ten = proj_store.create_project(name="TenFail", website_url="https://tenfail.example/")
        sitemap_30 = "".join(f"<url><loc>https://tenfail.example/item-{i}</loc></url>" for i in range(30))
        routes_ten = {
            "https://tenfail.example/robots.txt": (
                200,
                {"Content-Type": "text/plain"},
                b"User-agent: *\nAllow: /item-\nAllow: /sitemap.xml\nDisallow: /\n",
            ),
            "https://tenfail.example/sitemap.xml": (
                200,
                {"Content-Type": "application/xml"},
                f"<urlset>{sitemap_30}</urlset>".encode(),
            ),
        }
        c2 = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=_build_fetcher(routes_ten),
            sleep_fn=_no_sleep,
        )
        sess2 = ws_store.create_crawl_session(task_id=None, project_id=p_ten.project_id, seed_url=p_ten.website_url, root_domain=p_ten.root_domain, max_pages=15, status="queued")
        det2 = asyncio.run(c2.run_crawl(crawl_id=sess2.crawl_id, project_id=p_ten.project_id, max_pages=15))
        assert det2.status == "failed"
        assert det2.pages_failed == 10
        assert det2.error and "10 consecutive" in det2.error

        # 3. Attempt cap max_pages * 3 (with max_pages=2 -> cap=6 attempts) + low word count warning
        p_cap = proj_store.create_project(name="CapTest", website_url="https://cap.example/")
        # Home succeeds with < 50 words, then 10 pages fail (404) -> stops at attempt_cap = 6
        routes_cap = {
            "https://cap.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Tiny", "<p>Hi there</p>", links=[(f"/fail-{i}", f"F{i}") for i in range(10)]).encode(),
            )
        }
        c3 = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=_build_fetcher(routes_cap),
            sleep_fn=_no_sleep,
        )
        sess3 = ws_store.create_crawl_session(task_id=None, project_id=p_cap.project_id, seed_url=p_cap.website_url, root_domain=p_cap.root_domain, max_pages=2, status="queued")
        det3 = asyncio.run(c3.run_crawl(crawl_id=sess3.crawl_id, project_id=p_cap.project_id, max_pages=2))
        assert det3.status == "completed"
        assert det3.pages_crawled == 1
        assert det3.pages_failed == 5  # 1 home + 5 fails = 6 = max_pages * 3
        assert det3.error and "attempt cap" in det3.error.lower()
        assert det3.summary is not None
        assert any("JavaScript" in w for w in det3.summary.warnings)
    finally:
        db.dispose()


def test_tiered_priority_crawls_nav_contact_pricing_before_long_sitemap_slugs(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "tiers.db")
    try:
        long_sitemap_urls = "".join(
            f"<url><loc>https://tiered.example/adaptive-ai-development-company-{i}</loc></url>"
            for i in range(200)
        ) + "<url><loc>https://tiered.example/contact-us/contact-bg</loc></url>"

        routes = {
            "https://tiered.example/sitemap.xml": (
                200,
                {"Content-Type": "application/xml"},
                f"<urlset>{long_sitemap_urls}</urlset>".encode(),
            ),
            "https://tiered.example/": (
                200,
                {"Content-Type": "text/html"},
                (
                    "<!DOCTYPE html><html><head><title>Home</title></head><body>"
                    "<header><nav><a href='/about'>About</a><a href='/pricing'>Pricing</a></nav></header>"
                    "<main><h1>Home</h1><p>Welcome</p></main>"
                    "<footer><a href='/contact'>Contact</a></footer>"
                    "</body></html>"
                ).encode("utf-8"),
            ),
            "https://tiered.example/about": (
                200,
                {"Content-Type": "text/html"},
                _html_page("About", "<p>About us</p>").encode("utf-8"),
            ),
            "https://tiered.example/pricing": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Pricing", "<p>Plans</p>").encode("utf-8"),
            ),
            "https://tiered.example/contact": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Contact", "<p>Contact us</p>").encode("utf-8"),
            ),
            "https://tiered.example/adaptive-ai-development-company-0": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Adaptive AI", "<p>SEO page</p>").encode("utf-8"),
            ),
            "https://tiered.example/contact-us/contact-bg": (
                200,
                {"Content-Type": "text/html"},
                _html_page("contact-bg", "<p>Attachment page</p>").encode("utf-8"),
            ),
        }

        project, detail, ws_store = _run_sync_crawl(
            db, routes, website_url="https://tiered.example/", max_pages=5
        )
        pages, _ = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        crawled_urls = {p.canonical_url for p in pages if p.fetch_status == "success"}
        assert "https://tiered.example/" in crawled_urls
        assert "https://tiered.example/about" in crawled_urls
        assert "https://tiered.example/pricing" in crawled_urls
        assert "https://tiered.example/contact" in crawled_urls

        from app.core.website_crawler import classify_important_page

        assert classify_important_page("https://tiered.example/adaptive-ai-development-company") is None
        assert classify_important_page("https://tiered.example/contact-us/contact-bg") is None
    finally:
        db.dispose()


def test_retry_once_on_timeout_and_5xx(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "retry.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        proj = proj_store.create_project(name="Retry", website_url="https://retry.example/")

        attempts: dict[str, int] = {}

        def _handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            attempts[u] = attempts.get(u, 0) + 1
            if u == "https://retry.example/":
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/html"},
                    content=_html_page(
                        "Home",
                        "<p>Home</p>",
                        links=[("/flaky-timeout", "Flaky"), ("/always-timeout", "Always"), ("/flaky-503", "503")],
                    ).encode("utf-8"),
                )
            if u == "https://retry.example/flaky-timeout":
                if attempts[u] == 1:
                    raise httpx.ReadTimeout("first timeout")
                return httpx.Response(200, headers={"Content-Type": "text/html"}, content=_html_page("Recovered", "<p>Recovered after timeout</p>").encode("utf-8"))
            if u == "https://retry.example/always-timeout":
                raise httpx.ReadTimeout("persistent timeout")
            if u == "https://retry.example/flaky-503":
                if attempts[u] == 1:
                    return httpx.Response(503, headers={"Content-Type": "text/html"}, content=b"busy")
                return httpx.Response(200, headers={"Content-Type": "text/html"}, content=_html_page("Recovered 503", "<p>Recovered after 503</p>").encode("utf-8"))
            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"")

        sleep_calls: list[float] = []

        async def _spy_sleep(sec: float) -> None:
            sleep_calls.append(sec)

        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=WebPageFetcher(dns_resolver=_public_dns, transport=httpx.MockTransport(_handler)),
            sleep_fn=_spy_sleep,
        )
        sess = ws_store.create_crawl_session(
            task_id=None,
            project_id=proj.project_id,
            seed_url=proj.website_url,
            root_domain=proj.root_domain,
            max_pages=10,
            status="queued",
        )
        det = asyncio.run(crawler.run_crawl(crawl_id=sess.crawl_id, project_id=proj.project_id, max_pages=10))
        assert det.status == "completed"
        assert det.pages_crawled == 3
        assert det.pages_failed == 1
        assert attempts["https://retry.example/flaky-timeout"] == 2
        assert attempts["https://retry.example/always-timeout"] == 2
        assert attempts["https://retry.example/flaky-503"] == 2
        assert 2.0 in sleep_calls
    finally:
        db.dispose()


def test_concurrency_exact_max_pages_and_priority_order_with_8_workers(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "conc.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        project = proj_store.create_project(
            name="OwnConc",
            website_url="https://conc.example/",
            is_own_site=True,
        )

        # Tier 3 noise links are first in DOM/sitemap, core Tier 1 links should still win
        noise_links = [(f"/long-marketing-keyword-landing-page-{i}", f"Noise {i}") for i in range(40)]
        core_links = [
            ("/about", "About Us"),
            ("/pricing", "Pricing"),
            ("/contact", "Contact Us"),
            ("/services", "Services"),
        ]
        all_routes: dict[str, tuple[int, dict[str, str], bytes]] = {
            "https://conc.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Home", "<p>Home welcome</p>", links=noise_links + core_links).encode(),
            )
        }
        for path, label in core_links + noise_links:
            all_routes[f"https://conc.example{path}"] = (
                200,
                {"Content-Type": "text/html"},
                _html_page(label, f"<p>Unique content for {label} page</p>").encode(),
            )

        requested_order: list[str] = []

        class _AsyncDelayTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
                u = str(request.url)
                if (
                    request.method == "GET"
                    and not u.endswith("/robots.txt")
                    and "sitemap" not in u
                ):
                    requested_order.append(u)
                    await asyncio.sleep(0.01)
                if u in all_routes:
                    sc, hdrs, body = all_routes[u]
                    return httpx.Response(sc, headers=hdrs, content=body)
                return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"")

        fetcher = WebPageFetcher(
            dns_resolver=_public_dns,
            transport=_AsyncDelayTransport(),
        )
        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=fetcher,
        )
        sess = ws_store.create_crawl_session(
            task_id=None,
            project_id=project.project_id,
            seed_url=project.website_url,
            root_domain=project.root_domain,
            max_pages=5,
            max_depth=3,
            status="queued",
        )
        detail = asyncio.run(
            crawler.run_crawl(
                crawl_id=sess.crawl_id,
                project_id=project.project_id,
                max_pages=5,
                max_depth=3,
            )
        )
        assert detail.status == "completed"
        # No off-by-one overshoot even with 8 workers!
        assert detail.pages_crawled == 5
        pages, total = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        assert total == 5
        crawled_urls = {p.canonical_url for p in pages if p.fetch_status == "success"}
        assert crawled_urls == {
            "https://conc.example/",
            "https://conc.example/about",
            "https://conc.example/pricing",
            "https://conc.example/contact",
            "https://conc.example/services",
        }
        assert not any("long-marketing-keyword" in u for u in requested_order)
        assert detail.timings is not None
        assert detail.timings.total_seconds > 0
    finally:
        db.dispose()


def test_aimd_429_halves_concurrency_honours_retry_after_and_recovers(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "aimd.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        project = proj_store.create_project(
            name="AimdOwn",
            website_url="https://aimd.example/",
            is_own_site=True,
        )

        # Home + 25 pages -> hit 429 with Retry-After: 4 on /p0 once (8 -> 4),
        # then 20+ successes recover 4 -> 5!
        links = [(f"/p{i}", f"Page {i}") for i in range(25)]
        attempts: dict[str, int] = {}

        def _handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            attempts[u] = attempts.get(u, 0) + 1
            if u == "https://aimd.example/":
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/html"},
                    content=_html_page("Home", "<p>Home page</p>", links=links).encode(),
                )
            if u == "https://aimd.example/p0" and attempts[u] == 1:
                return httpx.Response(
                    429,
                    headers={"Content-Type": "text/html", "Retry-After": "4"},
                    content=b"rate limited",
                )
            if "/p" in u:
                idx = u.rsplit("/p", 1)[-1]
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/html"},
                    content=_html_page(f"Page {idx}", f"<p>Unique body content {idx}</p>").encode(),
                )
            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"")

        sleeps: list[float] = []

        async def _fake_sleep(sec: float) -> None:
            sleeps.append(sec)

        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=WebPageFetcher(dns_resolver=_public_dns, transport=httpx.MockTransport(_handler)),
            sleep_fn=_fake_sleep,
        )
        sess = ws_store.create_crawl_session(
            task_id=None,
            project_id=project.project_id,
            seed_url=project.website_url,
            root_domain=project.root_domain,
            max_pages=26,
            max_depth=3,
            status="queued",
        )
        detail = asyncio.run(
            crawler.run_crawl(
                crawl_id=sess.crawl_id,
                project_id=project.project_id,
                max_pages=26,
                max_depth=3,
            )
        )
        assert detail.status == "completed"
        assert detail.pages_crawled == 26
        assert 4.0 in sleeps
        assert detail.timings is not None
        assert detail.timings.http_429_count >= 1
        assert detail.timings.throttle_events >= 1
        # Halved from 8 -> 4 on 429, then recovered +1 -> 5 after 20 consecutive successes
        assert detail.current_concurrency == 5
    finally:
        db.dispose()


def test_one_async_client_single_dns_lookup_and_private_redirect_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = DatabaseManager(tmp_path / "conn_dns.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        project = proj_store.create_project(
            name="ConnDns",
            website_url="https://conndns.example/",
            is_own_site=True,
        )

        client_creations = 0
        real_async_client = httpx.AsyncClient

        class _CountingAsyncClient(real_async_client):
            def __init__(self, *args, **kwargs):
                nonlocal client_creations
                client_creations += 1
                super().__init__(*args, **kwargs)

        monkeypatch.setattr("app.tools.web_fetch.httpx.AsyncClient", _CountingAsyncClient)

        dns_calls: dict[str, int] = {}

        def _counting_dns(host: str, port: int) -> list[str]:
            dns_calls[host] = dns_calls.get(host, 0) + 1
            if host == "evil-private.example":
                return ["10.0.0.5"]
            return ["93.184.216.34"]

        routes = {
            "https://conndns.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page(
                    "Home",
                    "<p>Main body</p>",
                    links=[("/p1", "P1"), ("/p2", "P2"), ("/p3", "P3"), ("/evil-redir", "Evil")],
                ).encode(),
            ),
            "https://conndns.example/p1": (200, {"Content-Type": "text/html"}, _html_page("P1", "<p>Body 1</p>").encode()),
            "https://conndns.example/p2": (200, {"Content-Type": "text/html"}, _html_page("P2", "<p>Body 2</p>").encode()),
            "https://conndns.example/p3": (200, {"Content-Type": "text/html"}, _html_page("P3", "<p>Body 3</p>").encode()),
            "https://conndns.example/evil-redir": (
                302,
                {"Location": "http://evil-private.example/secret"},
                b"",
            ),
        }

        def _handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            if u in routes:
                sc, hdrs, body = routes[u]
                return httpx.Response(sc, headers=hdrs, content=body)
            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"")

        fetcher = WebPageFetcher(
            dns_resolver=_counting_dns,
            transport=httpx.MockTransport(_handler),
        )
        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=fetcher,
        )
        sess = ws_store.create_crawl_session(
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
                crawl_id=sess.crawl_id,
                project_id=project.project_id,
                max_pages=10,
                max_depth=2,
            )
        )
        assert detail.status == "completed"
        assert client_creations == 1
        assert dns_calls["conndns.example"] == 1
        assert dns_calls["evil-private.example"] == 1
        pages, _ = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        by_url = {p.canonical_url: p for p in pages}
        assert by_url["https://conndns.example/evil-redir"].fetch_status == "failed"
        assert "non-public" in (by_url["https://conndns.example/evil-redir"].error or "").lower()
    finally:
        db.dispose()


def test_own_site_ignores_crawl_delay_but_respects_disallow(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "own_vs_other.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        routes = {
            "https://site.example/robots.txt": (
                200,
                {"Content-Type": "text/plain"},
                b"User-agent: *\nDisallow: /secret\nCrawl-delay: 4\n",
            ),
            "https://site.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Home", "<p>Home</p>", links=[("/about", "About"), ("/secret", "Secret")]).encode(),
            ),
            "https://site.example/about": (
                200,
                {"Content-Type": "text/html"},
                _html_page("About", "<p>About page</p>").encode(),
            ),
        }

        own_sleeps: list[float] = []
        p_own = proj_store.create_project(name="Own", website_url="https://site.example/", is_own_site=True)

        async def _own_sleep(sec: float) -> None:
            own_sleeps.append(sec)

        c_own = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=_build_fetcher(routes),
            sleep_fn=_own_sleep,
        )
        s_own = ws_store.create_crawl_session(
            task_id=None,
            project_id=p_own.project_id,
            seed_url=p_own.website_url,
            root_domain=p_own.root_domain,
            max_pages=10,
            status="queued",
        )
        d_own = asyncio.run(c_own.run_crawl(crawl_id=s_own.crawl_id, project_id=p_own.project_id, max_pages=10))
        assert d_own.pages_crawled == 2
        assert d_own.pages_skipped == 1
        assert own_sleeps == []  # Crawl-delay ignored in Own site mode!

        # Archive own project so another active project can test non-own mode on same domain
        proj_store.archive_project(p_own.project_id)

        other_sleeps: list[float] = []
        p_other = proj_store.create_project(name="Other", website_url="https://site.example/", is_own_site=False)

        async def _other_sleep(sec: float) -> None:
            other_sleeps.append(sec)

        c_other = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=_build_fetcher(routes),
            sleep_fn=_other_sleep,
        )
        s_other = ws_store.create_crawl_session(
            task_id=None,
            project_id=p_other.project_id,
            seed_url=p_other.website_url,
            root_domain=p_other.root_domain,
            max_pages=10,
            status="queued",
        )
        d_other = asyncio.run(c_other.run_crawl(crawl_id=s_other.crawl_id, project_id=p_other.project_id, max_pages=10))
        assert d_other.pages_crawled == 2
        assert d_other.pages_skipped == 1
        assert other_sleeps == [4.0]
    finally:
        db.dispose()


def test_sitemap_first_seeding_and_5000_url_cap(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "sitemap_5000.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        project = proj_store.create_project(
            name="LargeSitemap",
            website_url="https://largemap.example/",
            is_own_site=True,
        )

        # Build 5,050 URLs in sitemap to test 5,000 cap
        sitemap_entries_xml = "".join(
            f"<url><loc>https://largemap.example/deep-post-{i}</loc></url>"
            for i in range(5050)
        )
        routes: dict[str, tuple[int, dict[str, str], bytes]] = {
            "https://largemap.example/sitemap.xml": (
                200,
                {"Content-Type": "application/xml"},
                f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{sitemap_entries_xml}</urlset>'.encode(),
            ),
            "https://largemap.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Home", "<p>Welcome home</p>").encode(),
            ),
        }
        # Tier 3 sitemap page contains a link already in sitemap AND one orphan link NOT in sitemap
        routes["https://largemap.example/deep-post-0"] = (
            200,
            {"Content-Type": "text/html"},
            (
                "<!DOCTYPE html><html><head><title>Post 0</title></head><body>"
                "<h1>Post 0</h1><p>Body for deep post 0</p>"
                "<a href='/deep-post-4999'>In sitemap</a>"
                "<a href='/orphan-not-in-sitemap'>Orphan link</a>"
                "</body></html>"
            ).encode(),
        )
        routes["https://largemap.example/orphan-not-in-sitemap"] = (
            200,
            {"Content-Type": "text/html"},
            _html_page("Orphan", "<p>Orphan unique text</p>").encode(),
        )
        for i in range(1, 65):
            routes[f"https://largemap.example/deep-post-{i}"] = (
                200,
                {"Content-Type": "text/html"},
                _html_page(f"Post {i}", f"<p>Unique post body {i}</p>").encode(),
            )

        async def _no_sleep(_s: float) -> None:
            return None

        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=_build_fetcher(routes),
            sleep_fn=_no_sleep,
        )
        sess = ws_store.create_crawl_session(
            task_id=None,
            project_id=project.project_id,
            seed_url=project.website_url,
            root_domain=project.root_domain,
            max_pages=60,
            max_depth=3,
            status="queued",
        )
        detail = asyncio.run(
            crawler.run_crawl(
                crawl_id=sess.crawl_id,
                project_id=project.project_id,
                max_pages=60,
                max_depth=3,
            )
        )
        assert detail.status == "completed"
        assert detail.pages_crawled == 60
        # 5,000 sitemap URLs + 1 seed + 1 non-sitemap orphan link discovered
        assert detail.urls_discovered == 5002
    finally:
        db.dispose()


def test_batched_writes_save_pages_on_mid_batch_cancel_and_fts_matches(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "batch_cancel.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        project = proj_store.create_project(
            name="BatchCancel",
            website_url="https://batch.example/",
            is_own_site=True,
        )

        links = [(f"/item-{i}", f"Item {i}") for i in range(30)]
        routes: dict[str, tuple[int, dict[str, str], bytes]] = {
            "https://batch.example/": (
                200,
                {"Content-Type": "text/html"},
                _html_page("Batch Home", "<p>Batchword root</p>", links=links).encode(),
            ),
        }
        for i in range(30):
            routes[f"https://batch.example/item-{i}"] = (
                200,
                {"Content-Type": "text/html"},
                _html_page(f"Item {i}", f"<p>Batchword item number {i}</p>").encode(),
            )

        cancel_event = asyncio.Event()
        seen_count = 0

        def _handler(req: httpx.Request) -> httpx.Response:
            nonlocal seen_count
            u = str(req.url)
            if "/item-" in u:
                seen_count += 1
                if seen_count >= 5:
                    cancel_event.set()
            if u in routes:
                sc, hdrs, body = routes[u]
                return httpx.Response(sc, headers=hdrs, content=body)
            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"")

        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=WebPageFetcher(dns_resolver=_public_dns, transport=httpx.MockTransport(_handler)),
        )
        sess = ws_store.create_crawl_session(
            task_id=None,
            project_id=project.project_id,
            seed_url=project.website_url,
            root_domain=project.root_domain,
            max_pages=30,
            max_depth=2,
            status="queued",
        )
        detail = asyncio.run(
            crawler.run_crawl(
                crawl_id=sess.crawl_id,
                project_id=project.project_id,
                max_pages=30,
                max_depth=2,
                cancel_event=cancel_event,
            )
        )
        assert detail.status == "cancelled"
        assert 1 <= detail.pages_crawled < 20
        pages, total = ws_store.list_project_crawl_pages(project.project_id, detail.crawl_id)  # type: ignore[misc]
        assert total == detail.pages_crawled
        if db.fts5_available:
            with db.session_scope() as session:
                fts_rows = session.execute(
                    text(
                        "SELECT page_id FROM crawled_pages_fts "
                        "WHERE crawled_pages_fts MATCH 'Batchword'"
                    )
                ).all()
                assert len(fts_rows) == total
    finally:
        db.dispose()


def test_incremental_changed_only_mode(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "incremental.db")
    try:
        proj_store = ProjectStore(db)
        ws_store = WebsiteAnalysisStore(db)
        project = proj_store.create_project(
            name="Incremental",
            website_url="https://inc.example/",
            is_own_site=True,
        )

        requested_urls_phase2: list[str] = []
        phase = 1

        def _handler(req: httpx.Request) -> httpx.Response:
            u = str(req.url)
            if phase == 2 and not u.endswith("/robots.txt") and "sitemap" not in u:
                requested_urls_phase2.append(u)

            if u == "https://inc.example/sitemap.xml":
                new_url_xml = (
                    "<url><loc>https://inc.example/new-page</loc><lastmod>2026-12-09</lastmod></url>"
                    if phase == 2
                    else ""
                )
                xml = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    "  <url><loc>https://inc.example/about</loc><lastmod>2026-12-01</lastmod></url>"
                    f"  {new_url_xml}"
                    "</urlset>"
                )
                return httpx.Response(200, headers={"Content-Type": "application/xml"}, content=xml.encode())

            if u == "https://inc.example/":
                if phase == 2 and req.headers.get("if-none-match") == '"home-etag-1"':
                    return httpx.Response(304, headers={"ETag": '"home-etag-1"'})
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/html", "ETag": '"home-etag-1"', "Last-Modified": "Mon, 01 Dec 2026 00:00:00 GMT"},
                    content=_html_page("Inc Home", "<p>Home body</p>", links=[("/about", "About")]).encode(),
                )

            if u == "https://inc.example/about":
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/html"},
                    content=_html_page("Inc About", "<p>About body</p>").encode(),
                )

            if u == "https://inc.example/new-page" and phase == 2:
                return httpx.Response(
                    200,
                    headers={"Content-Type": "text/html", "ETag": '"new-1"'},
                    content=_html_page("New Page", "<p>Brand new page added</p>").encode(),
                )

            return httpx.Response(404, headers={"Content-Type": "text/html"}, content=b"")

        crawler = WebsiteCrawler(
            website_store=ws_store,
            project_store=proj_store,
            web_fetcher=WebPageFetcher(dns_resolver=_public_dns, transport=httpx.MockTransport(_handler)),
        )

        # Crawl 1: Full
        s1 = ws_store.create_crawl_session(
            task_id=None,
            project_id=project.project_id,
            seed_url=project.website_url,
            root_domain=project.root_domain,
            max_pages=20,
            crawl_mode="full",
            status="queued",
        )
        d1 = asyncio.run(crawler.run_crawl(crawl_id=s1.crawl_id, project_id=project.project_id, max_pages=20, mode="full"))
        assert d1.status == "completed"
        assert d1.pages_crawled == 2
        pages1, _ = ws_store.list_project_crawl_pages(project.project_id, d1.crawl_id)  # type: ignore[misc]
        home_p1 = [p for p in pages1 if p.canonical_url == "https://inc.example/"][0]
        full_home1 = ws_store.get_project_crawled_page(project.project_id, home_p1.page_id)
        assert full_home1 is not None
        assert full_home1.etag == '"home-etag-1"'

        # Crawl 2: changed_only
        phase = 2
        s2 = ws_store.create_crawl_session(
            task_id=None,
            project_id=project.project_id,
            seed_url=project.website_url,
            root_domain=project.root_domain,
            max_pages=20,
            crawl_mode="changed_only",
            status="queued",
        )
        d2 = asyncio.run(
            crawler.run_crawl(
                crawl_id=s2.crawl_id,
                project_id=project.project_id,
                max_pages=20,
                mode="changed_only",
            )
        )
        assert d2.status == "completed"
        assert d2.pages_crawled == 1  # only /new-page
        assert d2.pages_unchanged == 2  # / (304) + /about (lastmod unchanged)
        # /about must NOT have been fetched over HTTP in phase 2
        assert "https://inc.example/about" not in requested_urls_phase2
        assert "https://inc.example/" in requested_urls_phase2
        assert "https://inc.example/new-page" in requested_urls_phase2

        pages2, total2 = ws_store.list_project_crawl_pages(project.project_id, d2.crawl_id)  # type: ignore[misc]
        assert total2 == 3
        by_url2 = {p.canonical_url: p for p in pages2}
        assert by_url2["https://inc.example/"].fetch_status == "unchanged"
        assert by_url2["https://inc.example/"].http_status == 304
        assert by_url2["https://inc.example/about"].fetch_status == "unchanged"
        assert by_url2["https://inc.example/new-page"].fetch_status == "success"
    finally:
        db.dispose()


def test_v5_to_v6_migration_upgrades_existing_database(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy_v5.db"
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE schema_migrations (
                version INTEGER PRIMARY KEY,
                name VARCHAR(120) NOT NULL,
                applied_at DATETIME NOT NULL
            );
            CREATE TABLE tasks (
                task_id VARCHAR(64) PRIMARY KEY,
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
            );
            CREATE TABLE crawled_pages (
                page_id VARCHAR(64) PRIMARY KEY,
                crawl_id VARCHAR(64) NOT NULL REFERENCES crawl_sessions(crawl_id) ON DELETE CASCADE,
                project_id VARCHAR(64) REFERENCES projects(project_id) ON DELETE CASCADE,
                requested_url VARCHAR(2048) NOT NULL,
                canonical_url VARCHAR(2048) NOT NULL,
                final_url VARCHAR(2048),
                depth INTEGER NOT NULL DEFAULT 0,
                discovery_source VARCHAR(32) NOT NULL DEFAULT 'seed',
                http_status INTEGER,
                fetch_status VARCHAR(32) NOT NULL,
                error TEXT,
                page_title VARCHAR(500),
                meta_description TEXT,
                word_count INTEGER NOT NULL DEFAULT 0,
                language VARCHAR(32),
                page_text TEXT,
                extracted_data_json TEXT,
                seo_metrics_json TEXT,
                content_hash VARCHAR(128),
                fetched_at DATETIME NOT NULL
            );
            """
        )
        for ver, name in (
            (1, "initial_sqlite_persistence_schema"),
            (2, "website_intelligence_reports_schema"),
            (3, "website_intelligence_crawler_and_profiles_schema"),
            (4, "projects_and_project_scoping_schema"),
            (5, "multi_page_crawler_and_fts_schema"),
        ):
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (ver, name, now_iso),
            )
        conn.execute(
            "INSERT INTO projects (project_id, name, website_url, root_domain, status, created_at, updated_at) "
            "VALUES ('p-v5', 'V5 Corp', 'https://v5.example/', 'v5.example', 'active', ?, ?)",
            (now_iso, now_iso),
        )
        conn.execute(
            "INSERT INTO crawl_sessions (crawl_id, project_id, seed_url, root_domain, status, started_at) "
            "VALUES ('c-v5', 'p-v5', 'https://v5.example/', 'v5.example', 'completed', ?)",
            (now_iso,),
        )
        conn.execute(
            "INSERT INTO crawled_pages (page_id, crawl_id, project_id, requested_url, canonical_url, fetch_status, page_title, fetched_at) "
            "VALUES ('pg-v5', 'c-v5', 'p-v5', 'https://v5.example/', 'https://v5.example/', 'success', 'V5 Home', ?)",
            (now_iso,),
        )
        conn.commit()
    finally:
        conn.close()

    db = DatabaseManager(db_path)
    try:
        assert CURRENT_SCHEMA_VERSION == 8
        proj = ProjectStore(db).get_project("p-v5")
        assert proj is not None
        assert proj.is_own_site is False

        ws = WebsiteAnalysisStore(db)
        detail = ws.get_project_crawl_session("p-v5", "c-v5")
        assert detail is not None
        assert detail.crawl_mode == "full"
        assert detail.current_concurrency == 1
        assert detail.pages_unchanged == 0
        assert detail.timings is None

        page = ws.get_project_crawled_page("p-v5", "pg-v5")
        assert page is not None
        assert page.page_title == "V5 Home"
        assert page.etag is None
        assert page.last_modified is None
        assert page.sitemap_lastmod is None
    finally:
        db.dispose()
