"""Deterministic unit and API lifecycle tests for local Chrome Google retrieval."""

from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient
import pytest

from app.config import AppConfig, get_config
from app.core.evidence_store import EvidencePathError, EvidenceStore
from app.core.google_retriever import (
    AutoRetrievalOutcome,
    BrowserNotAvailableError,
    build_google_search_url,
    detect_google_block_or_consent,
    encode_uule,
    extract_organic_candidates_from_dom_items,
    find_installed_chrome_path,
    find_installed_edge_path,
    resolve_browser_executable,
    validate_google_search_url,
)
from app.core.ranking_engine import calculate_ranking
from app.core.run_manager import AutoRankRunManager
from app.main import create_app
from app.schemas.ranking import (
    FIXED_LOCATION,
    ProgressStepSummary,
    RankCheckRequest,
    ScreenshotEvidence,
    SerpPageInput,
)


def test_uule_and_google_search_url_strict_allowlist() -> None:
    uule = encode_uule("Jaipur,Rajasthan,India")
    assert uule.startswith("w+CAIQICI")

    url_p1 = build_google_search_url("brass handicrafts jaipur", page_number=1)
    assert url_p1.startswith("https://www.google.com/search?")
    assert "hl=en" in url_p1
    assert "gl=in" in url_p1
    assert "uule=" in url_p1
    assert "start=" not in url_p1

    url_p2 = build_google_search_url("brass handicrafts jaipur", page_number=2)
    assert "start=10" in url_p2

    for bad in [
        "http://www.google.com/search?q=seo",
        "https://evil.example/search?q=seo",
        "https://www.google.com/url?q=https://example.com",
        "https://user:pass@www.google.com/search?q=seo",
    ]:
        with pytest.raises(ValueError):
            validate_google_search_url(bad)


def test_extract_organic_candidates_filters_google_and_deduplicates() -> None:
    raw = [
        {"href": "https://accounts.google.com/ServiceLogin"},
        {"href": "https://maps.google.com/maps?q=jaipur"},
        {"href": "/url?q=https://shop.jaipurcraft.in/brass&sa=U"},
        {"href": "https://shop.jaipurcraft.in/brass#top"},  # canonical duplicate
        {"href": "https://competitor.example/crafts/"},
        {"href": "javascript:alert(1)"},
    ]
    extracted = extract_organic_candidates_from_dom_items(raw)
    assert [u for u, _ in extracted] == [
        "https://shop.jaipurcraft.in/brass",
        "https://competitor.example/crafts",
    ]


def test_detect_google_block_or_consent_gates() -> None:
    assert (
        detect_google_block_or_consent(
            "https://www.google.com/sorry/index?continue=...", ""
        )
        is not None
    )
    assert (
        detect_google_block_or_consent("https://consent.google.com/m?continue=...", "")
        is not None
    )
    assert (
        detect_google_block_or_consent(
            "https://www.google.com/search?q=seo",
            "Our systems have detected unusual traffic from your computer network.",
            has_recaptcha=True,
        )
        is not None
    )
    assert (
        detect_google_block_or_consent(
            "https://www.google.com/search?q=seo",
            "About 1,230,000 results",
            has_recaptcha=False,
        )
        is None
    )


def test_evidence_store_path_traversal_blocked(tmp_path: Path) -> None:
    store = EvidenceStore(tmp_path / "ranking-reports")
    _, run_id, _ = store.create_run_dir()

    valid_png = store.build_screenshot_path(run_id, "ranking-found.png")
    valid_png.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    assert store.resolve_existing_screenshot(run_id, "ranking-found.png") == valid_png

    with pytest.raises(EvidencePathError):
        store.build_screenshot_path(run_id, "../escape.png")
    with pytest.raises(EvidencePathError):
        store.build_screenshot_path(run_id, "not-an-image.txt")
    assert store.resolve_existing_screenshot("../bad-run", "ranking-found.png") is None


def test_auto_rank_api_background_lifecycle_screenshots_concurrency_and_blocked(
    tmp_path: Path,
) -> None:
    gate_release = threading.Event()

    def fake_retriever(
        *,
        run_id: str,
        website_url: str,
        target_keyword: str,
        max_pages: int,
        page_timeout_ms: int,
        run_timeout_seconds: int,
        evidence_store: EvidenceStore,
        cancel_event: threading.Event,
        on_progress,
    ) -> AutoRetrievalOutcome:
        on_progress(
            ProgressStepSummary(
                timestamp="2026-12-02T10:00:00Z",
                stage="starting_chrome",
                message="Starting local Chrome...",
            ),
            0,
        )
        gate_release.wait(timeout=3.0)
        if cancel_event.is_set():
            return AutoRetrievalOutcome(
                state="cancelled",
                pages_scanned=0,
                blocked_reason=None,
                error_detail="Cancelled by user.",
                screenshots=[],
                result=None,
            )

        if "blocked" in target_keyword:
            return AutoRetrievalOutcome(
                state="blocked",
                pages_scanned=1,
                blocked_reason="Google displayed a CAPTCHA verification challenge.",
                error_detail=None,
                screenshots=[],
                result=calculate_ranking(
                    RankCheckRequest(
                        website_url=website_url,
                        target_keyword=target_keyword,
                        location=FIXED_LOCATION,
                        pages=[
                            SerpPageInput(page_number=1, status="blocked", result_urls=[])
                        ],
                    )
                ),
            )

        on_progress(
            ProgressStepSummary(
                timestamp="2026-12-02T10:00:01Z",
                stage="scanning_page",
                message="Scanning results page 1...",
                page_number=1,
            ),
            1,
        )
        png_path = evidence_store.build_screenshot_path(run_id, "ranking-found.png")
        png_path.write_bytes(b"\x89PNG\r\n\x1a\n")
        shot = ScreenshotEvidence(
            filename="ranking-found.png",
            kind="match_viewport",
            page_number=1,
            url=f"/api/auto-rank-checks/{run_id}/screenshots/ranking-found.png",
            captured_at="2026-12-02T10:00:02Z",
        )
        calc = calculate_ranking(
            RankCheckRequest(
                website_url=website_url,
                target_keyword=target_keyword,
                location=FIXED_LOCATION,
                pages=[
                    SerpPageInput(
                        page_number=1,
                        status="captured",
                        result_urls=[
                            "https://comp1.in/",
                            "https://shop.jaipurcraft.in/brass",
                        ],
                    )
                ],
            )
        )
        return AutoRetrievalOutcome(
            state="completed",
            pages_scanned=1,
            blocked_reason=None,
            error_detail=None,
            screenshots=[shot],
            result=calc,
        )

    cfg = AppConfig(reports_dir=tmp_path / "ranking-reports")
    manager = AutoRankRunManager(cfg, retriever_fn=fake_retriever)
    app = create_app(config=cfg, run_manager=manager)

    with TestClient(app) as client:
        # 1. Start automated run
        start_res = client.post(
            "/api/auto-rank-checks",
            json={
                "website_url": "https://jaipurcraft.in",
                "target_keyword": "handicrafts jaipur",
                "location": "Jaipur, Rajasthan, India",
                "max_pages": 3,
            },
        )
        assert start_res.status_code == 202
        run_id = start_res.json()["run_id"]

        # 2. Second concurrent run must be rejected cleanly with 409 Conflict
        concurrent_res = client.post(
            "/api/auto-rank-checks",
            json={
                "website_url": "https://jaipurcraft.in",
                "target_keyword": "second run",
            },
        )
        assert concurrent_res.status_code == 409

        # Release background thread and poll completion
        gate_release.set()
        final_body = None
        for _ in range(30):
            poll = client.get(f"/api/auto-rank-checks/{run_id}")
            assert poll.status_code == 200
            if poll.json()["state"] == "completed":
                final_body = poll.json()
                break
            time.sleep(0.05)

        assert final_body is not None
        assert final_body["result"]["status"] == "success"
        assert final_body["result"]["absolute_position"] == 2
        assert len(final_body["screenshots"]) == 1

        # 3. Screenshot endpoint serves PNG & rejects traversal safely
        shot_res = client.get(final_body["screenshots"][0]["url"])
        assert shot_res.status_code == 200
        assert shot_res.headers["content-type"] == "image/png"

        bad_shot = client.get(f"/api/auto-rank-checks/{run_id}/screenshots/bad.txt")
        assert bad_shot.status_code == 400

        # 4. Blocked state reports blocked without inventing not_found
        blocked_start = client.post(
            "/api/auto-rank-checks",
            json={
                "website_url": "https://jaipurcraft.in",
                "target_keyword": "blocked keyword",
            },
        )
        assert blocked_start.status_code == 202
        blk_id = blocked_start.json()["run_id"]
        blk_body = None
        for _ in range(30):
            poll_blk = client.get(f"/api/auto-rank-checks/{blk_id}")
            if poll_blk.json()["state"] == "blocked":
                blk_body = poll_blk.json()
                break
            time.sleep(0.05)
        assert blk_body is not None
        assert blk_body["result"]["status"] == "blocked"
        assert "CAPTCHA" in blk_body["blocked_reason"]


def test_edge_default_browser_selection_and_no_silent_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_edge = tmp_path / "msedge.exe"
    fake_chrome = tmp_path / "chrome.exe"
    fake_edge.write_bytes(b"mz")
    fake_chrome.write_bytes(b"mz")

    resolved_path, display = resolve_browser_executable(
        "edge",
        edge_finder=lambda: fake_edge,
        chrome_finder=lambda: fake_chrome,
    )
    assert resolved_path == fake_edge
    assert display == "Microsoft Edge"

    # When Edge is missing, must raise clear error and NEVER silently fall back to Chrome
    with pytest.raises(BrowserNotAvailableError, match="msedge.exe"):
        resolve_browser_executable(
            "edge",
            edge_finder=lambda: None,
            chrome_finder=lambda: fake_chrome,
        )

    # Chrome remains available explicitly as configurable alternative
    chrome_path, chrome_display = resolve_browser_executable(
        "chrome",
        edge_finder=lambda: fake_edge,
        chrome_finder=lambda: fake_chrome,
    )
    assert chrome_path == fake_chrome
    assert chrome_display == "Google Chrome"

    # Config defaults to "edge" and validates invalid AUTO_BROWSER
    monkeypatch.delenv("AUTO_BROWSER", raising=False)
    assert get_config(env_file=None).auto_browser == "edge"
    monkeypatch.setenv("AUTO_BROWSER", "safari")
    with pytest.raises(ValueError, match="AUTO_BROWSER"):
        get_config(env_file=None)

    # Installed Windows Edge path resolves cleanly on this machine
    installed_edge = find_installed_edge_path()
    assert installed_edge is not None
    assert installed_edge.name.lower() == "msedge.exe"

    # RunManager records browser choice cleanly ("Microsoft Edge" default, "Google Chrome" override)
    captured_browsers: list[str] = []

    def tracking_retriever(
        *,
        run_id: str,
        website_url: str,
        target_keyword: str,
        max_pages: int,
        page_timeout_ms: int,
        run_timeout_seconds: int,
        evidence_store: EvidenceStore,
        cancel_event: threading.Event,
        on_progress,
        browser: str = "edge",
    ) -> AutoRetrievalOutcome:
        captured_browsers.append(browser)
        return AutoRetrievalOutcome(
            state="error",
            pages_scanned=0,
            blocked_reason=None,
            error_detail="mock stop",
            screenshots=[],
            result=None,
        )

    cfg = AppConfig(reports_dir=tmp_path / "reports")
    mgr = AutoRankRunManager(cfg, retriever_fn=tracking_retriever)
    app = create_app(config=cfg, run_manager=mgr)
    with TestClient(app) as client:
        r_default = client.post(
            "/api/auto-rank-checks",
            json={"website_url": "https://acme.in", "target_keyword": "edge default"},
        )
        assert r_default.status_code == 202
        assert r_default.json()["browser_name"] == "Microsoft Edge"
        for _ in range(20):
            if client.get(f"/api/auto-rank-checks/{r_default.json()['run_id']}").json()["state"] != "running":
                break
            time.sleep(0.02)

        r_chrome = client.post(
            "/api/auto-rank-checks",
            json={
                "website_url": "https://acme.in",
                "target_keyword": "chrome override",
                "browser": "chrome",
            },
        )
        assert r_chrome.status_code == 202
        assert r_chrome.json()["browser_name"] == "Google Chrome"
        for _ in range(20):
            if client.get(f"/api/auto-rank-checks/{r_chrome.json()['run_id']}").json()["state"] != "running":
                break
            time.sleep(0.02)

    assert captured_browsers == ["edge", "chrome"]
