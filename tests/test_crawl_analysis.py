"""Tests for Phase 2.5 analysis: brand kit, marketing tech detection, keyword/topic map."""

import asyncio
import json
from pathlib import Path
import sqlite3
import time

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

from app.config.settings import Settings
from app.core.brand_kit import (
    build_brand_kit,
    extract_style_stats,
    find_colours,
    is_neutral,
    parse_google_font_families,
)
from app.core.keyword_map import build_keyword_map
from app.core.project_store import ProjectStore
from app.core.tech_detect import detect_tech
from app.core.website_crawler import WebsiteCrawler
from app.core.website_store import WebsiteAnalysisStore
from app.database.engine import CURRENT_SCHEMA_VERSION, DatabaseManager
from app.main import create_app
from app.tools.web_fetch import WebPageFetcher

HTML = {"Content-Type": "text/html"}
Routes = dict[str, tuple[int, dict[str, str], bytes]]


def _public_dns(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def _fetcher(routes: Routes) -> WebPageFetcher:
    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url in routes:
            code, headers, body = routes[url]
            return httpx.Response(code, headers=headers, content=body)
        return httpx.Response(404, headers=HTML, content=b"<html><body>404</body></html>")

    return WebPageFetcher(dns_resolver=_public_dns, transport=httpx.MockTransport(_handler))


# ------------------------------------------------------------------ brand kit


def test_colour_parsing_hex_rgb_hsl_and_alpha() -> None:
    assert find_colours("#ABC; rgb(255, 0, 0); hsl(120, 100%, 25%); #11223344") == [
        "#aabbcc",
        "#ff0000",
        "#008000",
    ]
    assert find_colours("rgba(0,0,0,0.1)") == []
    assert is_neutral("#ffffff") and is_neutral("#222222") and is_neutral("#7a7a7c")
    assert not is_neutral("#0a66c2")


def test_style_stats_and_brand_kit_ranking_neutrals_vars_fonts() -> None:
    css = (
        ":root{--brand-primary:#0a66c2;--surface:#f4f4f4}"
        ".a{color:#e85d24}.b{color:#e85d24}.c{color:#e85d24}"
        ".btn{background:#0A66C2}"
        "body{color:#222;background:#fff;font-family:'Poppins', Arial, sans-serif}"
        "p{font:400 16px/1.5 \"Inter\", system-ui}"
        "@font-face{font-family:'BrandFace';src:url(x.woff2)}"
        "code{font-family:monospace}"
    )
    stats = extract_style_stats([css], ["color:#e85d24"])
    assert stats["colours"]["#e85d24"]["count"] == 4
    assert "style_attr" in stats["colours"]["#e85d24"]["sources"]
    assert stats["var_colours"]["#0a66c2"] == ["--brand-primary"]
    assert stats["fonts"] == {"Poppins": 1, "Inter": 1, "BrandFace": 1}
    assert stats["font_faces"] == ["BrandFace"]

    kit = build_brand_kit(
        [
            {
                "url": "https://b.example/",
                "depth": 0,
                "head_assets": {
                    "style_stats": stats,
                    "links": [
                        {"rel": "icon", "href": "/favicon.png"},
                        {"rel": "apple-touch-icon", "href": "/touch.png"},
                        {
                            "rel": "stylesheet",
                            "href": "https://fonts.googleapis.com/css2?family=Poppins:wght@400;700&family=Open+Sans",
                        },
                    ],
                    "metas": [{"name": "theme-color", "content": "#0a66c2"}],
                },
            }
        ],
        logo_images=[],
        summary_logo_url="https://b.example/logo.png",
    )
    brand = [c["hex"] for c in kit["brand_colours"]]
    # Theme colour + --brand-primary weighting beats the more frequent orange
    assert brand[0] == "#0a66c2"
    assert "#e85d24" in brand
    assert all(not is_neutral(h) for h in brand)
    assert {c["hex"] for c in kit["neutral_colours"]} <= {"#222222", "#ffffff", "#f4f4f4"}
    assert kit["theme_color"] == "#0a66c2"
    assert kit["favicon_url"] == "https://b.example/favicon.png"
    assert kit["apple_touch_icon_url"] == "https://b.example/touch.png"
    fonts = [f["family"] for f in kit["fonts"]]
    assert fonts[0] == "Poppins" and "Open Sans" in fonts
    assert "monospace" not in fonts and "system-ui" not in fonts
    assert kit["logo_url"] == "https://b.example/logo.png"
    assert "external CSS" in kit["confidence_note"]


def test_google_fonts_css_and_css2_parsing() -> None:
    assert parse_google_font_families(
        "https://fonts.googleapis.com/css?family=Roboto:400,700|Open+Sans:300"
    ) == ["Roboto", "Open Sans"]
    assert parse_google_font_families(
        "https://fonts.googleapis.com/css2?family=Inter:wght@400&family=DM+Serif+Display&display=swap"
    ) == ["Inter", "DM Serif Display"]
    assert parse_google_font_families("https://example.com/css?family=Nope") == []


# ----------------------------------------------------------------------- tech


def _assets(**kw):
    base = {"links": [], "metas": [], "script_src": [], "script_ids": [], "inline_scripts": [], "url_flags": [], "body_class": ""}
    base.update(kw)
    return base


def test_tech_detection_ids_and_missing_pixel_insight() -> None:
    pages = [
        {
            "url": "https://t.example/",
            "head_assets": _assets(
                script_src=[
                    "https://www.googletagmanager.com/gtag/js?id=G-ABC123XYZ",
                    "https://t.example/wp-includes/js/jquery.js",
                ],
                inline_scripts=["(function(w,d){})(window,document,'script','dataLayer','GTM-KX9Q2LP');"],
                metas=[{"name": "generator", "content": "WordPress 6.4"}],
            ),
            "external_links": ["https://wa.me/919999999999"],
        },
        {
            "url": "https://t.example/shop",
            "head_assets": _assets(
                script_src=["https://cdn.shopify.com/s/files/theme.js", "https://static.parastorage.com/x.js"],
            ),
            "external_links": [],
        },
    ]
    result = detect_tech(pages)
    by_name = {d["name"]: d for d in result["detections"]}
    assert by_name["Google Analytics 4"]["ids"] == ["G-ABC123XYZ"]
    assert by_name["Google Tag Manager"]["ids"] == ["GTM-KX9Q2LP"]
    assert "WordPress" in by_name and "Shopify" in by_name and "Wix" in by_name
    assert by_name["WhatsApp"]["category"] == "engagement"
    assert "https://t.example/" in by_name["Google Analytics 4"]["pages"]
    assert len(by_name["Google Analytics 4"]["evidence"]) <= 100
    texts = " ".join(i["text"] for i in result["insights"])
    assert "No Meta Pixel" in texts
    assert "No analytics detected" not in texts

    with_pixel = detect_tech(
        [
            {
                "url": "https://p.example/",
                "head_assets": _assets(
                    inline_scripts=["!function(f,b,e){}(window,document,'script','https://connect.facebook.net/en_US/fbevents.js');fbq('init', '123456789012345');"]
                ),
                "external_links": [],
            }
        ]
    )
    pixel = {d["name"]: d for d in with_pixel["detections"]}["Meta Pixel"]
    assert pixel["ids"] == ["123456789012345"]
    assert "No analytics detected" in " ".join(i["text"] for i in with_pixel["insights"])


# ------------------------------------------------------------------- keywords


def _kp(i, url, title, h1, body, *, page_text=None, h2=None, meta=""):
    return {
        "page_id": str(i),
        "url": url,
        "title": title,
        "meta_description": meta,
        "headings": {"h1": [h1] if h1 else [], "h2": h2 or []},
        "main_text": body,
        "page_text": page_text if page_text is not None else body,
    }


def test_keyword_map_ranking_primary_plural_cannibalisation_and_null_volume() -> None:
    boiler = " zebramenu zebramenu zebramenu" * 20
    pages = [
        _kp(1, "https://k.example/", "Dental Hospital in Jaipur", "Dental Hospital",
            "We provide dental implants and teeth whitening for the whole family.",
            page_text="We provide dental implants and teeth whitening." + boiler,
            meta="Dental implants in Jaipur"),
        _kp(2, "https://k.example/implants", "Dental Implants Jaipur", "Dental Implants",
            "A dental implant replaces a missing tooth. Dental implants last for years.",
            page_text="Dental implants." + boiler),
        _kp(3, "https://k.example/implant-cost", "Dental Implant Cost", "Dental Implants",
            "The dental implant cost depends on the case.", page_text="x" + boiler),
        _kp(4, "https://k.example/whitening", "Teeth Whitening", "Teeth Whitening",
            "Teeth whitening removes stains from teeth.", page_text="y" + boiler),
    ]
    result = build_keyword_map(pages, place_names=["12 MI Road, Jaipur, Rajasthan"])
    phrases = [k["phrase"] for k in result["site_keywords"]]
    keys = [k["key"] for k in result["site_keywords"]]
    # main_text is used: navigation boilerplate in page_text never ranks
    assert not any("zebramenu" in p for p in phrases)
    # Stopword-edge phrases are dropped
    assert not any(p.split()[0] in {"the", "and", "for", "a"} or p.split()[-1] in {"the", "and", "for", "a"} for p in phrases)
    # Plural merge: "dental implant" and "dental implants" share one key
    assert keys.count("dental implant") == 1
    assert "dental implants" not in keys
    assert all(k["search_volume"] is None for k in result["site_keywords"])
    assert result["search_volume_connected"] is False
    assert "Search Console" in result["search_volume_note"]

    primaries = {p["url"]: p["primary_keyword"] for p in result["page_keywords"]}
    assert primaries["https://k.example/whitening"] == "teeth whitening"
    assert primaries["https://k.example/implants"] in {"dental implants", "dental implant", "dental implants jaipur"}
    assert all(kw["search_volume"] is None for p in result["page_keywords"] for kw in p["keywords"])

    cannibal = {c["keyword"]: c["pages"] for c in result["cannibalisation"]}
    assert any(len(urls) >= 2 for urls in cannibal.values())
    assert any("jaipur" in t["phrase"] for t in result["local_terms"])
    assert 1 <= len(result["topics"]) <= 8


def test_title_and_h1_weighting_changes_ranking() -> None:
    body = "cloud migration and data backup services. data backup and cloud migration."
    a = build_keyword_map(
        [
            _kp(1, "https://w.example/a", "Cloud Migration", "Cloud Migration", body),
            _kp(2, "https://w.example/b", "Other", "Other", body),
        ]
    )
    b = build_keyword_map(
        [
            _kp(1, "https://w.example/a", "Data Backup", "Data Backup", body),
            _kp(2, "https://w.example/b", "Other", "Other", body),
        ]
    )
    assert a["site_keywords"][0]["phrase"] == "cloud migration"
    assert b["site_keywords"][0]["phrase"] == "data backup"


def test_keyword_map_handles_500_pages_quickly() -> None:
    body = "dental implants teeth whitening root canal braces aligners clinic jaipur expert care " * 300
    pages = [_kp(i, f"https://f.example/p{i}", f"Service {i} dental care", f"Topic {i}", body) for i in range(500)]
    started = time.monotonic()
    result = build_keyword_map(pages)
    assert time.monotonic() - started < 30
    assert result["pages_analyzed"] == 500


# ------------------------------------------------------------ crawl + API flow


def _site_routes(lastmod: str = "2026-12-01") -> Routes:
    head = (
        '<meta name="theme-color" content="#0a66c2">'
        '<meta name="generator" content="WordPress 6.4">'
        '<link rel="icon" href="/favicon.png">'
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;700">'
        "<style>:root{--primary:#0a66c2}.btn{background:#0a66c2;color:#fff}body{font-family:'Poppins',sans-serif}</style>"
        '<script async src="https://www.googletagmanager.com/gtag/js?id=G-TEST12345"></script>'
        "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments)}gtag('config','G-TEST12345');</script>"
    )
    filler = "Acme builds dental clinic software for appointment booking and patient reminders. " * 6

    def page(title: str, h1: str, extra: str = "") -> bytes:
        return (
            f"<!DOCTYPE html><html lang='en'><head><title>{title}</title>{head}</head><body>"
            f"<header><img src='/brand/logo.svg' class='logo' alt='Acme logo'><nav><a href='/'>Home</a></nav></header>"
            f"<main><h1>{h1}</h1><p>{filler}</p>{extra}</main></body></html>"
        ).encode("utf-8")

    sitemap = (
        '<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"<url><loc>https://acme.example/</loc><lastmod>{lastmod}</lastmod></url>"
        f"<url><loc>https://acme.example/booking</loc><lastmod>{lastmod}</lastmod></url>"
        "</urlset>"
    ).encode()
    return {
        "https://acme.example/sitemap.xml": (200, {"Content-Type": "application/xml"}, sitemap),
        "https://acme.example/": (
            200,
            HTML,
            page("Dental Clinic Software", "Dental Clinic Software", "<a href='/booking'>Booking</a>"),
        ),
        "https://acme.example/booking": (
            200,
            HTML,
            page("Appointment Booking", "Appointment Booking", "<a href='https://wa.me/911234567890'>WhatsApp</a>"),
        ),
    }


def _run(ws, proj_store, project, routes, mode="full"):
    async def _no_sleep(_s: float) -> None:
        return None

    crawler = WebsiteCrawler(
        website_store=ws, project_store=proj_store, web_fetcher=_fetcher(routes), sleep_fn=_no_sleep
    )
    sess = ws.create_crawl_session(
        task_id=None,
        project_id=project["project_id"] if isinstance(project, dict) else project.project_id,
        seed_url=project["website_url"] if isinstance(project, dict) else project.website_url,
        root_domain=project["root_domain"] if isinstance(project, dict) else project.root_domain,
        max_pages=10,
        max_depth=3,
        status="queued",
    )
    pid = project["project_id"] if isinstance(project, dict) else project.project_id
    return asyncio.run(
        crawler.run_crawl(crawl_id=sess.crawl_id, project_id=pid, max_pages=10, max_depth=3, mode=mode)
    )


def test_crawl_runs_analysis_and_endpoints_are_project_scoped(tmp_path: Path) -> None:
    routes = _site_routes()
    app = create_app(
        settings=Settings(app_env="test", database_path=str(tmp_path / "a.db"), workspace_root=str(tmp_path)),
        web_fetcher=_fetcher(routes),
    )
    with TestClient(app) as client:
        pa = client.post("/api/projects", json={"name": "Acme", "website_url": "https://acme.example"}).json()
        pb = client.post("/api/projects", json={"name": "Other", "website_url": "https://other.example"}).json()
        ws: WebsiteAnalysisStore = app.state.website_store
        detail = _run(ws, app.state.project_store, pa, routes)
        assert detail.status == "completed"
        base = f"/api/projects/{pa['project_id']}/crawls/{detail.crawl_id}"

        kit = client.get(f"{base}/brand-kit").json()
        assert kit["brand_colours"][0]["hex"] == "#0a66c2"
        assert kit["theme_color"] == "#0a66c2"
        assert kit["logo_url"] == "https://acme.example/brand/logo.svg"
        assert kit["favicon_url"] == "https://acme.example/favicon.png"
        assert kit["fonts"][0]["family"] == "Poppins"

        tech = client.get(f"{base}/tech").json()
        names = {d["name"] for d in tech["detections"]}
        assert {"Google Analytics 4", "WordPress", "WhatsApp"} <= names
        ga = next(d for d in tech["detections"] if d["name"] == "Google Analytics 4")
        assert "G-TEST12345" in ga["ids"]

        kw = client.get(f"{base}/keywords").json()
        assert kw["site_keywords"] and kw["site_keywords"][0]["search_volume"] is None
        primaries = {p["url"]: p["primary_keyword"] for p in kw["page_keywords"]}
        assert primaries["https://acme.example/booking"] == "appointment booking"

        rerun = client.post(f"{base}/analyze")
        assert rerun.status_code == 200
        assert set(rerun.json()) == {"brand_kit", "tech", "keywords"}

        # Progress detail now carries per-status counts
        crawl_detail = client.get(base).json()
        assert crawl_detail["status_counts"]["success"] == 2

        # Isolation: another project cannot read this crawl's analysis
        other = f"/api/projects/{pb['project_id']}/crawls/{detail.crawl_id}"
        for suffix in ("brand-kit", "tech", "keywords"):
            assert client.get(f"{other}/{suffix}").status_code == 404
        assert client.post(f"{other}/analyze").status_code == 404

        # A running crawl cannot be analyzed
        running = ws.create_crawl_session(
            task_id=None,
            project_id=pa["project_id"],
            seed_url=pa["website_url"],
            root_domain=pa["root_domain"],
            status="running",
        )
        assert client.post(f"/api/projects/{pa['project_id']}/crawls/{running.crawl_id}/analyze").status_code == 409
        assert client.get(f"/api/projects/{pa['project_id']}/crawls/{running.crawl_id}/tech").status_code == 404


def test_head_assets_copied_for_unchanged_pages_in_changed_only_mode(tmp_path: Path) -> None:
    db = DatabaseManager(tmp_path / "inc.db")
    try:
        proj_store = ProjectStore(db)
        ws = WebsiteAnalysisStore(db)
        project = proj_store.create_project(name="Acme", website_url="https://acme.example")
        routes = _site_routes()
        first = _run(ws, proj_store, project, routes)
        assert first.status == "completed"
        second = _run(ws, proj_store, project, routes, mode="changed_only")
        assert second.pages_unchanged == 2
        with db.session_scope() as session:
            rows = session.execute(
                text(
                    "SELECT fetch_status, head_assets_json FROM crawled_pages WHERE crawl_id = :cid"
                ),
                {"cid": second.crawl_id},
            ).all()
        assert rows and all(r[0] == "unchanged" for r in rows)
        assert all(r[1] and "style_stats" in json.loads(r[1]) for r in rows)
        kit = ws.get_crawl_analysis(project.project_id, second.crawl_id, "brand_kit")
        assert kit is not None and kit[1] is not None
        assert kit[1]["brand_colours"][0]["hex"] == "#0a66c2"
    finally:
        db.dispose()


# ------------------------------------------------------------------ migration


def test_v7_to_v8_migration_adds_analysis_columns(tmp_path: Path) -> None:
    if sqlite3.sqlite_version_info < (3, 35, 0):
        pytest.skip("SQLite DROP COLUMN needs 3.35+")
    db_path = tmp_path / "v7.db"
    DatabaseManager(db_path).dispose()
    conn = sqlite3.connect(str(db_path))
    try:
        for col in ("brand_kit_json", "tech_json", "keywords_json"):
            conn.execute(f"ALTER TABLE crawl_sessions DROP COLUMN {col}")
        conn.execute("ALTER TABLE crawled_pages DROP COLUMN head_assets_json")
        conn.execute("DELETE FROM schema_migrations WHERE version = 8")
        conn.commit()
    finally:
        conn.close()
    db = DatabaseManager(db_path)
    try:
        assert CURRENT_SCHEMA_VERSION == 8
        with db.session_scope() as session:
            cs = {r[1] for r in session.execute(text("PRAGMA table_info(crawl_sessions)")).all()}
            cp = {r[1] for r in session.execute(text("PRAGMA table_info(crawled_pages)")).all()}
            versions = [r[0] for r in session.execute(text("SELECT version FROM schema_migrations")).all()]
        assert {"brand_kit_json", "tech_json", "keywords_json"} <= cs
        assert "head_assets_json" in cp
        assert 8 in versions
    finally:
        db.dispose()
