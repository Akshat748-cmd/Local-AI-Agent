"""Tests for crawl data quality: main content, canonical/robots, link graph, images, export."""

import asyncio
import csv
import io
import json
from pathlib import Path
import sqlite3

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

from app.config.settings import Settings
from app.core import crawl_enrichment
from app.core.crawl_enrichment import extract_main_text, extract_page_enrichment
from app.core.project_store import ProjectStore
from app.core.website_crawler import WebsiteCrawler, classify_important_page
from app.core.website_store import WebsiteAnalysisStore
from app.database.engine import CURRENT_SCHEMA_VERSION, DatabaseManager
from app.main import create_app
from app.tools.web_fetch import WebPageFetcher

Routes = dict[str, tuple[int, dict[str, str], bytes]]
HTML = {"Content-Type": "text/html"}
FILLER = (
    "This paragraph has enough distinct words to look like a real article body, "
    "describing services, customers, delivery timelines, pricing approach and support. "
)


def _public_dns(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def _page(
    title: str,
    main_html: str,
    *,
    nav: str = "",
    footer: str = "",
    head: str = "",
) -> bytes:
    return (
        f'<!DOCTYPE html><html lang="en"><head><title>{title}</title>{head}</head><body>'
        f"<header><nav>{nav}</nav></header>"
        f"<main><h1>{title}</h1>{main_html}</main>"
        f"<footer>{footer}</footer></body></html>"
    ).encode("utf-8")


def _fetcher(routes: Routes, seen: list[tuple[str, str]] | None = None) -> WebPageFetcher:
    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if seen is not None:
            seen.append((request.method, url))
        if url in routes:
            code, headers, body = routes[url]
            return httpx.Response(code, headers=headers, content=body)
        return httpx.Response(404, headers=HTML, content=b"<html><body>Not found</body></html>")

    return WebPageFetcher(dns_resolver=_public_dns, transport=httpx.MockTransport(_handler))


def _crawl(
    db: DatabaseManager,
    routes: Routes,
    *,
    website_url: str = "https://q.example/",
    max_pages: int = 25,
    own_site: bool = False,
    seen: list[tuple[str, str]] | None = None,
):
    proj_store = ProjectStore(db)
    ws = WebsiteAnalysisStore(db)
    project = proj_store.create_project(
        name="Quality", website_url=website_url, is_own_site=own_site
    )

    async def _no_sleep(_seconds: float) -> None:
        return None

    crawler = WebsiteCrawler(
        website_store=ws,
        project_store=proj_store,
        web_fetcher=_fetcher(routes, seen),
        sleep_fn=_no_sleep,
    )
    sess = ws.create_crawl_session(
        task_id=None,
        project_id=project.project_id,
        seed_url=project.website_url,
        root_domain=project.root_domain,
        max_pages=max_pages,
        max_depth=3,
        status="queued",
    )
    detail = asyncio.run(
        crawler.run_crawl(
            crawl_id=sess.crawl_id,
            project_id=project.project_id,
            max_pages=max_pages,
            max_depth=3,
        )
    )
    return project, detail, ws


def _pages_by_url(ws: WebsiteAnalysisStore, project_id: str, crawl_id: str):
    pages, _ = ws.list_project_crawl_pages(project_id, crawl_id, limit=500)  # type: ignore[misc]
    return {p.canonical_url: p for p in pages}


# ---------------------------------------------------------------- main content


def test_boilerplate_removed_from_main_text_and_fts_uses_main_text(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "bp.db")
    try:
        nav = '<a href="/">Home</a><a href="/a">Navzebra Alpha</a>'
        banner = "<p>Limited offer banner shown on every single page</p>"
        cookie = '<div class="cookie-consent">We use cookies to improve things</div>'
        routes: Routes = {
            "https://q.example/": (
                200,
                HTML,
                _page(
                    "Home",
                    f'<p>Home uniquehomeword {FILLER}</p>{banner}'
                    '<a href="/a">A</a><a href="/b">B</a><a href="/c">C</a>',
                    nav=nav,
                    footer="<p>Copyright Footerword</p>",
                ),
            ),
        }
        for slug in ("a", "b", "c"):
            routes[f"https://q.example/{slug}"] = (
                200,
                HTML,
                _page(
                    f"Page {slug}",
                    f"{cookie}<p>Page {slug} uniqueword{slug} {FILLER}</p>{banner}",
                    nav=nav,
                    footer="<p>Copyright Footerword</p>",
                ),
            )
        project, detail, ws = _crawl(db, routes)
        assert detail.status == "completed"
        by_url = _pages_by_url(ws, project.project_id, detail.crawl_id)
        for url in ("https://q.example/a", "https://q.example/b", "https://q.example/c"):
            page = ws.get_project_crawled_page(project.project_id, by_url[url].page_id)
            assert page is not None
            assert page.main_text
            assert "Limited offer banner" not in page.main_text
            assert "Navzebra" not in page.main_text
            assert "Footerword" not in page.main_text
            assert "cookies" not in page.main_text
            assert "Limited offer banner" in (page.page_text or "")
            assert page.main_word_count == len(page.main_text.split())
            assert page.main_word_count < page.word_count

        if db.fts5_available:
            with db.session_scope() as session:
                nav_hits = session.execute(
                    text("SELECT count(*) FROM crawled_pages_fts WHERE crawled_pages_fts MATCH 'navzebra'")
                ).scalar()
                body_hits = session.execute(
                    text("SELECT count(*) FROM crawled_pages_fts WHERE crawled_pages_fts MATCH 'uniquewordb'")
                ).scalar()
                banner_hits = session.execute(
                    text("SELECT count(*) FROM crawled_pages_fts WHERE crawled_pages_fts MATCH 'banner'")
                ).scalar()
            assert nav_hits == 0
            assert body_hits == 1
            assert banner_hits == 0
    finally:
        db.dispose()


def test_main_text_falls_back_to_rules_when_extractor_returns_too_little(monkeypatch) -> None:
    html = _page("Fallback", f"<p>{FILLER * 3}</p>", nav='<a href="/">Menuword</a>')
    monkeypatch.setattr(crawl_enrichment, "_trafilatura_main_text", lambda *_a, **_k: "too short")
    text_out, method = extract_main_text(html, url="https://q.example/x")
    assert method == "rules"
    assert len(text_out.split()) >= 50
    assert "Menuword" not in text_out


# ------------------------------------------------------- canonical and robots


def _canonical_routes() -> Routes:
    return {
        "https://q.example/": (
            200,
            HTML,
            _page(
                "Home",
                f'<p>{FILLER}</p><a href="/about-old">Old about</a><a href="/nf">No follow page</a>',
            ),
        ),
        "https://q.example/about-old": (
            200,
            HTML,
            _page(
                "About old",
                f"<p>Old about {FILLER}</p>",
                head='<link rel="canonical" href="https://q.example/about">',
            ),
        ),
        "https://q.example/about": (
            200,
            HTML,
            _page("About", f"<p>About us {FILLER}</p>", head='<link rel="canonical" href="/about/">'),
        ),
        "https://q.example/nf": (
            200,
            HTML,
            _page(
                "Nofollow",
                f'<p>Hidden {FILLER}</p><a href="/secret">Secret</a>',
                head='<meta name="robots" content="noindex, nofollow">',
            ),
        ),
        "https://q.example/secret": (200, HTML, _page("Secret", f"<p>Secret {FILLER}</p>")),
    }


def test_canonical_duplicate_not_counted_and_target_enqueued_and_nofollow_respected(
    tmp_path: Path,
) -> None:
    db = DatabaseManager(tmp_path / "canon.db")
    try:
        project, detail, ws = _crawl(db, _canonical_routes())
        by_url = _pages_by_url(ws, project.project_id, detail.crawl_id)
        old = by_url["https://q.example/about-old"]
        assert old.fetch_status == "canonical_duplicate"
        assert old.canonical_url_declared == "https://q.example/about"
        # Self-canonical with a trailing slash is NOT a duplicate
        assert by_url["https://q.example/about"].fetch_status == "success"
        nf = by_url["https://q.example/nf"]
        assert nf.fetch_status == "success"
        assert nf.noindex is True and nf.nofollow is True
        # Non-own site: links from a nofollow page are not followed
        assert "https://q.example/secret" not in by_url
        success = {u for u, p in by_url.items() if p.fetch_status == "success"}
        assert detail.pages_crawled == len(success) == 3
    finally:
        db.dispose()


def test_own_site_follows_links_from_nofollow_pages(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "canon_own.db")
    try:
        project, detail, ws = _crawl(db, _canonical_routes(), own_site=True)
        by_url = _pages_by_url(ws, project.project_id, detail.crawl_id)
        assert by_url["https://q.example/secret"].fetch_status == "success"
        assert by_url["https://q.example/nf"].nofollow is True
    finally:
        db.dispose()


def test_x_robots_tag_header_marks_noindex() -> None:
    enrichment = extract_page_enrichment(
        _page("Header", f"<p>{FILLER}</p>"),
        final_url="https://q.example/h",
        x_robots_tag="googlebot: noindex",
    )
    assert enrichment.noindex is True
    assert enrichment.nofollow is False


# ------------------------------------------------------------- link graph


def test_link_graph_inlinks_exclude_chrome_orphans_and_broken_links(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "links.db")
    try:
        sitemap = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + "".join(
                f"<url><loc>https://q.example{p}</loc></url>"
                for p in ("/", "/about", "/services", "/contact", "/lonely")
            )
            + "</urlset>"
        ).encode("utf-8")
        routes: Routes = {
            "https://q.example/sitemap.xml": (200, {"Content-Type": "application/xml"}, sitemap),
            "https://q.example/": (
                200,
                HTML,
                _page(
                    "Home",
                    f'<p>{FILLER}</p><a href="/services">Our services</a>'
                    '<a href="/gone">Old link</a>',
                    nav='<a href="/about">About</a>',
                    footer='<a href="/contact">Contact</a>',
                ),
            ),
            "https://q.example/about": (
                200,
                HTML,
                _page("About", f'<p>About {FILLER}</p><a href="/services">See services</a>'),
            ),
            "https://q.example/services": (200, HTML, _page("Services", f"<p>Services {FILLER}</p>")),
            "https://q.example/contact": (200, HTML, _page("Contact", f"<p>Contact {FILLER}</p>")),
            "https://q.example/lonely": (200, HTML, _page("Lonely", f"<p>Lonely {FILLER}</p>")),
        }
        project, detail, ws = _crawl(db, routes, max_pages=10)
        assert detail.status == "completed"
        by_url = _pages_by_url(ws, project.project_id, detail.crawl_id)
        # Content links only: home(main) + about(main) -> services
        assert by_url["https://q.example/services"].inlinks_count == 2
        # Only reached through nav/footer chrome -> 0 content inlinks
        assert by_url["https://q.example/about"].inlinks_count == 0
        assert by_url["https://q.example/contact"].inlinks_count == 0
        assert by_url["https://q.example/"].outlinks_count == 2

        links = detail.links_summary
        assert links is not None
        assert "https://q.example/lonely" in links.orphan_pages
        assert "https://q.example/about" not in links.orphan_pages
        assert "https://q.example/contact" not in links.orphan_pages
        broken = {b.url: b for b in links.broken_links}
        assert broken["https://q.example/gone"].http_status == 404
        assert broken["https://q.example/gone"].source_pages == ["https://q.example/"]
        assert links.top_linked_pages[0].url == "https://q.example/services"
        assert "https://q.example/services" in links.pages_without_internal_links
    finally:
        db.dispose()


def test_broken_link_checks_are_capped_at_150_and_use_head(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "cap.db")
    try:
        many_links = "".join(f'<a href="/p{i}">P{i}</a>' for i in range(200))
        routes: Routes = {
            "https://q.example/": (200, HTML, _page("Home", f"<p>{FILLER}</p>{many_links}")),
            "https://q.example/p0": (200, HTML, _page("Fine", f"<p>{FILLER}</p>")),
        }
        seen: list[tuple[str, str]] = []
        project, detail, _ws = _crawl(db, routes, max_pages=1, seen=seen)
        links = detail.links_summary
        assert links is not None
        assert links.targets_checked == 150
        assert links.broken_links_count == 149  # p0 answers 200
        head_requests = [u for m, u in seen if m == "HEAD"]
        assert len(head_requests) == 150
    finally:
        db.dispose()


# ----------------------------------------------------------------- images


def test_images_harvested_filtered_deduped_and_case_study_flagged(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "img.db")
    try:
        images = (
            '<img src="/img/project.jpg" alt="Project screen" width="800" height="600">'
            '<img src="/img/project.jpg" alt="dup">'
            '<img src="/px.gif" width="1" height="1">'
            '<img src="data:image/png;base64,AAAA">'
            '<img src="/icons/arrow.svg">'
            '<img src="/img/tiny.png" width="50" height="50">'
            '<img src="https://www.facebook.com/tr?id=1&ev=PageView">'
            '<img data-src="/img/lazy.webp" alt="Lazy">'
        )
        routes: Routes = {
            "https://q.example/": (
                200,
                HTML,
                _page(
                    "Home",
                    f'<p>{FILLER}</p><a href="/portfolio/alpha">Alpha case study</a>',
                    nav='<img src="/brand/logo.svg" class="site-logo" alt="Acme logo">',
                ),
            ),
            "https://q.example/portfolio/alpha": (
                200,
                HTML,
                _page("Alpha", f"<p>{FILLER}</p>{images}"),
            ),
        }
        project, detail, ws = _crawl(db, routes)
        by_url = _pages_by_url(ws, project.project_id, detail.crawl_id)
        alpha = ws.get_project_crawled_page(
            project.project_id, by_url["https://q.example/portfolio/alpha"].page_id
        )
        assert alpha is not None
        srcs = [img.src for img in alpha.images]
        assert srcs == ["https://q.example/img/project.jpg", "https://q.example/img/lazy.webp"]
        assert all(img.source_page_type == "case_studies" for img in alpha.images)
        assert alpha.images[0].width == 800

        home = ws.get_project_crawled_page(project.project_id, by_url["https://q.example/"].page_id)
        assert home is not None
        logos = [img for img in home.images if img.is_logo]
        assert logos and logos[0].src == "https://q.example/brand/logo.svg"
        assert logos[0].in_main_content is False
    finally:
        db.dispose()


def test_portfolio_pages_classified_as_case_studies() -> None:
    assert classify_important_page("https://q.example/portfolio") == "case_studies"
    assert classify_important_page("https://q.example/portfolio", "About Us") == "case_studies"
    assert classify_important_page("https://q.example/portfolio/bridl") == "case_studies"
    assert classify_important_page("https://q.example/case-studies/x") == "case_studies"
    assert classify_important_page("https://q.example/about-us") == "about"


# -------------------------------------------------- export and pagination API


def test_export_pagination_search_and_project_scoping(tmp_path: Path) -> None:
    routes: Routes = {
        "https://alpha.example/": (
            200,
            HTML,
            _page(
                "Alpha Home",
                f'<p>{FILLER}</p><a href="/pricing">Pricing</a><a href="/team">Team</a>',
            ),
        ),
        "https://alpha.example/pricing": (
            200,
            HTML,
            _page("Alpha Pricing", f'<p>Pricing {FILLER}</p><img src="/img/plan.jpg" width="400">'),
        ),
        "https://alpha.example/team": (200, HTML, _page("Alpha Team", f"<p>Team {FILLER}</p>")),
    }
    app = create_app(
        settings=Settings(
            app_env="test",
            database_path=str(tmp_path / "export.db"),
            workspace_root=str(tmp_path),
        ),
        web_fetcher=_fetcher(routes),
    )
    with TestClient(app) as client:
        pa = client.post(
            "/api/projects", json={"name": "Alpha", "website_url": "https://alpha.example"}
        ).json()
        pb = client.post(
            "/api/projects", json={"name": "Beta", "website_url": "https://beta.example"}
        ).json()

        ws: WebsiteAnalysisStore = app.state.website_store
        proj_store: ProjectStore = app.state.project_store

        async def _no_sleep(_s: float) -> None:
            return None

        crawler = WebsiteCrawler(
            website_store=ws,
            project_store=proj_store,
            web_fetcher=_fetcher(routes),
            sleep_fn=_no_sleep,
        )
        sess = ws.create_crawl_session(
            task_id=None,
            project_id=pa["project_id"],
            seed_url=pa["website_url"],
            root_domain=pa["root_domain"],
            max_pages=10,
            max_depth=3,
            status="queued",
        )
        detail = asyncio.run(
            crawler.run_crawl(
                crawl_id=sess.crawl_id, project_id=pa["project_id"], max_pages=10, max_depth=3
            )
        )
        cid = detail.crawl_id
        base = f"/api/projects/{pa['project_id']}/crawls/{cid}"

        page1 = client.get(f"{base}/pages", params={"limit": 2, "offset": 0}).json()
        page2 = client.get(f"{base}/pages", params={"limit": 2, "offset": 2}).json()
        assert page1["total"] == 3 and page1["limit"] == 2
        assert len(page1["pages"]) == 2 and len(page2["pages"]) == 1
        searched = client.get(f"{base}/pages", params={"q": "pricing"}).json()
        assert searched["total"] == 1
        assert searched["pages"][0]["canonical_url"] == "https://alpha.example/pricing"
        assert "main_word_count" in searched["pages"][0]
        assert client.get(f"{base}/pages", params={"limit": 501}).status_code == 422

        csv_resp = client.get(f"{base}/export", params={"format": "csv", "what": "pages"})
        assert csv_resp.status_code == 200
        assert "attachment" in csv_resp.headers["content-disposition"]
        rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
        assert len(rows) == 3
        assert "main_text" not in rows[0]
        assert {"url", "title", "inlinks", "noindex"} <= set(rows[0].keys())

        json_resp = client.get(f"{base}/export", params={"format": "json", "what": "pages"})
        data = json.loads(json_resp.text)
        assert any(r["main_text"] for r in data)

        links_csv = client.get(f"{base}/export", params={"format": "csv", "what": "links"})
        assert "to_url" in links_csv.text.splitlines()[0]
        images_json = client.get(f"{base}/export", params={"format": "json", "what": "images"}).json()
        assert images_json[0]["src"] == "https://alpha.example/img/plan.jpg"

        # Another project's id cannot read this crawl
        other = client.get(
            f"/api/projects/{pb['project_id']}/crawls/{cid}/export",
            params={"format": "csv", "what": "pages"},
        )
        assert other.status_code == 404
        assert client.get(f"{base}/export", params={"what": "nope"}).status_code == 422


# --------------------------------------------------------------- migration


def test_v6_to_v7_migration_adds_quality_columns_and_keeps_data(tmp_path: Path) -> None:
    if sqlite3.sqlite_version_info < (3, 35, 0):
        pytest.skip("SQLite DROP COLUMN needs 3.35+ to simulate a v6 database")
    db_path = tmp_path / "legacy_v6.db"
    db = DatabaseManager(db_path)
    proj = ProjectStore(db).create_project(name="Legacy", website_url="https://legacy.example")
    ws = WebsiteAnalysisStore(db)
    sess = ws.create_crawl_session(
        task_id=None,
        project_id=proj.project_id,
        seed_url=proj.website_url,
        root_domain=proj.root_domain,
        status="completed",
    )
    ws.save_crawled_page(
        crawl_id=sess.crawl_id,
        project_id=proj.project_id,
        requested_url="https://legacy.example/",
        canonical_url="https://legacy.example/",
        fetch_status="success",
        page_title="Legacy home",
        page_text="Legacy page text",
        word_count=3,
    )
    db.dispose()

    # Strip the v7 additions to look like a v6 database.
    conn = sqlite3.connect(str(db_path))
    try:
        for col in (
            "main_text",
            "main_word_count",
            "canonical_url_declared",
            "robots_meta",
            "noindex",
            "nofollow",
            "inlinks_count",
            "outlinks_count",
            "links_json",
            "images_json",
        ):
            conn.execute(f"ALTER TABLE crawled_pages DROP COLUMN {col}")
        conn.execute("ALTER TABLE crawl_sessions DROP COLUMN links_summary_json")
        conn.execute("DROP TABLE page_links")
        conn.execute("DROP TABLE page_images")
        conn.execute("DELETE FROM schema_migrations WHERE version = 7")
        conn.commit()
    finally:
        conn.close()

    db2 = DatabaseManager(db_path)
    try:
        assert CURRENT_SCHEMA_VERSION == 8
        with db2.session_scope() as session:
            cols = {r[1] for r in session.execute(text("PRAGMA table_info(crawled_pages)")).all()}
            assert {"main_text", "inlinks_count", "links_json", "images_json", "noindex"} <= cols
            cs_cols = {r[1] for r in session.execute(text("PRAGMA table_info(crawl_sessions)")).all()}
            assert "links_summary_json" in cs_cols
            tables = {
                r[0]
                for r in session.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).all()
            }
            assert {"page_links", "page_images"} <= tables
            versions = [
                r[0]
                for r in session.execute(
                    text("SELECT version FROM schema_migrations ORDER BY version")
                ).all()
            ]
            assert versions[-1] == 8
        ws2 = WebsiteAnalysisStore(db2)
        pages, total = ws2.list_project_crawl_pages(proj.project_id, sess.crawl_id)  # type: ignore[misc]
        assert total == 1
        assert pages[0].page_title == "Legacy home"
        assert pages[0].main_word_count == 0
    finally:
        db2.dispose()
