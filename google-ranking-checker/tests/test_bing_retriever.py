"""Deterministic tests for Microsoft Bing retriever, Edge usage, /ck/a decoding, and no Google navigation."""

import base64
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
import pytest

from app.config import AppConfig
from app.core.bing_retriever import (
    BING_LOCATION_NOTICE,
    BING_MARKET_PARAMS,
    build_bing_search_url,
    detect_bing_block_or_error,
    extract_bing_organic_candidates_from_dom_items,
    run_local_bing_search,
    validate_bing_search_url,
)
from app.core.browser_utils import BrowserNotAvailableError
from app.core.evidence_store import EvidenceStore
from app.core.run_manager import AutoRankRunManager
from app.core.url_normalizer import decode_bing_redirect_url, normalize_url
from app.main import create_app


def _make_bing_ck_url(target_url: str) -> str:
    encoded = base64.urlsafe_b64encode(target_url.encode("utf-8")).decode("ascii").rstrip("=")
    return f"https://www.bing.com/ck/a?!&&p=123&u=a1{encoded}&ntb=1"


def test_bing_search_url_builder_preserves_keyword_and_blocks_google() -> None:
    url_p1 = build_bing_search_url("brass handicrafts", page_number=1)
    parsed1 = urlsplit(url_p1)
    qs1 = parse_qs(parsed1.query)

    assert parsed1.scheme == "https"
    assert parsed1.hostname == "www.bing.com"
    assert parsed1.path == "/search"
    # Keyword must NOT have "jaipur" appended silently
    assert qs1["q"] == ["brass handicrafts"]
    assert qs1["mkt"] == [BING_MARKET_PARAMS["mkt"]]
    assert qs1["cc"] == [BING_MARKET_PARAMS["cc"]]
    assert qs1["setlang"] == [BING_MARKET_PARAMS["setlang"]]
    assert "first" not in qs1

    url_p2 = build_bing_search_url("brass handicrafts", page_number=2)
    assert parse_qs(urlsplit(url_p2).query)["first"] == ["11"]

    url_p3 = build_bing_search_url("brass handicrafts", page_number=3)
    assert parse_qs(urlsplit(url_p3).query)["first"] == ["21"]

    for forbidden in [
        "https://www.google.com/search?q=seo",
        "https://www.google.co.in/search?q=seo",
        "http://www.bing.com/search?q=seo",
        "https://www.bing.com/ck/a?u=a1aHR0cHM6Ly9leGFtcGxlLmNvbQ",
        "https://user:pass@www.bing.com/search?q=seo",
        "https://evil.example/search?q=seo",
    ]:
        with pytest.raises(ValueError):
            validate_bing_search_url(forbidden)


def test_decode_bing_redirect_and_organic_candidate_extraction() -> None:
    ck_target = "https://shop.jaipurcraft.in/brass-items?ref=bing#top"
    ck_url = _make_bing_ck_url(ck_target)
    rel_ck = ck_url.replace("https://www.bing.com", "")

    assert decode_bing_redirect_url(ck_url) == ck_target
    assert decode_bing_redirect_url(rel_ck) == ck_target
    assert decode_bing_redirect_url("https://www.bing.com/ck/a?u=a1javascript:alert(1)") is None
    assert decode_bing_redirect_url("https://www.bing.com/ck/a?u=a1%%%bad%%%") is None

    # normalize_url with unwrap_bing_redirect=True resolves /ck/a directly too
    norm_ck = normalize_url(ck_url, unwrap_bing_redirect=True)
    assert norm_ck.canonical_url == "https://shop.jaipurcraft.in/brass-items?ref=bing"

    raw_items = [
        {"href": "/images/search?q=brass", "title": "Images"},
        {"href": "https://go.microsoft.com/fwlink/?LinkId=123", "title": "Microsoft Redirect"},
        {"href": ck_url, "title": "  Jaipur Craft   Brass Store  "},
        # Exact canonical duplicate via direct URL + fragment should be deduplicated
        {"href": "https://shop.jaipurcraft.in/brass-items?ref=bing#bottom", "title": "Duplicate"},
        {"href": "https://competitor.example/crafts/", "title": "Competitor Crafts"},
        {"href": "https://jaipurcraft.in.fake.com/", "title": "Lookalike Domain"},
        {"href": "javascript:void(0)", "title": "Unsafe"},
    ]
    extracted = extract_bing_organic_candidates_from_dom_items(raw_items)
    assert [(u, t) for u, _, t in extracted] == [
        ("https://shop.jaipurcraft.in/brass-items?ref=bing", "Jaipur Craft Brass Store"),
        ("https://competitor.example/crafts", "Competitor Crafts"),
        ("https://jaipurcraft.in.fake.com/", "Lookalike Domain"),
    ]


def test_detect_bing_block_or_error_states() -> None:
    assert (
        detect_bing_block_or_error("https://www.bing.com/ck/captcha?q=test", "")
        is not None
    )
    assert (
        detect_bing_block_or_error(
            "https://www.bing.com/search?q=test",
            "One last step: verify you are human to continue.",
            has_captcha_widget=True,
        )
        is not None
    )
    assert (
        detect_bing_block_or_error(
            "https://www.bing.com/search?q=obscure",
            "There are no results for obscure",
            has_results_container=False,
        )
        is None
    )
    assert (
        detect_bing_block_or_error(
            "https://www.bing.com/search?q=test",
            "normal results body",
            has_results_container=True,
        )
        is None
    )


def test_run_local_bing_search_navigates_only_bing_in_edge_and_matches_page2(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sys
    import types

    visited_urls: list[str] = []
    launched_executables: list[tuple[str, bool]] = []

    class FakeLocator:
        def __init__(self, page: "FakePage", selector: str) -> None:
            self._page = page
            self._selector = selector

        @property
        def first(self) -> "FakeLocator":
            return self

        def count(self) -> int:
            if "sb_pagN" in self._selector:
                return 1 if self._page.current_page_num == 1 else 0
            if "#b_results" in self._selector:
                return 1
            if "body" in self._selector:
                return 1
            return 0

        def get_attribute(self, name: str) -> str | None:
            if name == "href" and "sb_pagN" in self._selector:
                return "/search?q=brass+crafts&mkt=en-IN&cc=IN&setlang=en&first=11"
            return None

        def click(self) -> None:
            self._page.goto(
                "https://www.bing.com/search?q=brass+crafts&mkt=en-IN&cc=IN&setlang=en&first=11"
            )

        def inner_text(self, timeout: int = 3000) -> str:
            return "Search results"

    class FakePage:
        def __init__(self) -> None:
            self.url = ""
            self.current_page_num = 1

        def set_default_timeout(self, timeout_ms: int) -> None:
            pass

        def goto(self, url: str, wait_until: str = "domcontentloaded") -> None:
            visited_urls.append(url)
            self.url = url
            self.current_page_num = 2 if "first=11" in url else 1

        def wait_for_load_state(self, state: str, timeout: int = 10000) -> None:
            pass

        def wait_for_selector(self, selector: str, timeout: int = 8000) -> None:
            pass

        def wait_for_timeout(self, timeout_ms: int) -> None:
            pass

        def locator(self, selector: str) -> FakeLocator:
            return FakeLocator(self, selector)

        def evaluate(self, script: str, arg: Any = None) -> Any:
            if "querySelectorAll('li.b_algo')" in script and arg is None:
                if self.current_page_num == 1:
                    return [
                        {"href": "https://other1.example/a", "title": "Other 1"},
                        {"href": "https://other2.example/b", "title": "Other 2"},
                    ]
                return [
                    {"href": "https://other3.example/c", "title": "Other 3"},
                    {
                        "href": _make_bing_ck_url("https://shop.jaipurcraft.in/brass"),
                        "title": "Jaipur Craft Official Page",
                    },
                ]
            return True

        def screenshot(self, path: str, full_page: bool = False) -> None:
            Path(path).write_bytes(b"\x89PNG\r\n\x1a\nfake-shot")

    class FakeContext:
        def new_page(self) -> FakePage:
            return FakePage()

        def close(self) -> None:
            pass

    class FakeBrowser:
        def new_context(self, **kwargs: Any) -> FakeContext:
            return FakeContext()

        def close(self) -> None:
            pass

    class FakeChromium:
        def launch(self, *, executable_path: str, headless: bool) -> FakeBrowser:
            launched_executables.append((executable_path, headless))
            return FakeBrowser()

    class FakePlaywrightCM:
        def __enter__(self) -> Any:
            return types.SimpleNamespace(chromium=FakeChromium())

        def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
            pass

    fake_sync_api = types.ModuleType("playwright.sync_api")
    fake_sync_api.Error = RuntimeError  # type: ignore[attr-defined]
    fake_sync_api.sync_playwright = lambda: FakePlaywrightCM()  # type: ignore[attr-defined]
    fake_pw_pkg = types.ModuleType("playwright")
    fake_pw_pkg.sync_api = fake_sync_api  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "playwright", fake_pw_pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_sync_api)

    store = EvidenceStore(tmp_path / "ranking-reports")
    _, run_id, _ = store.create_run_dir()
    cancel_ev = threading.Event()
    progress_msgs: list[str] = []

    outcome = run_local_bing_search(
        run_id=run_id,
        website_url="https://jaipurcraft.in",
        target_keyword="brass crafts",
        max_pages=3,
        page_timeout_ms=10000,
        run_timeout_seconds=30,
        evidence_store=store,
        cancel_event=cancel_ev,
        on_progress=lambda step, _scanned: progress_msgs.append(step.message),
        browser="edge",
    )

    assert outcome.state == "completed"
    assert outcome.search_engine == "Microsoft Bing"
    assert outcome.matched_title == "Jaipur Craft Official Page"
    assert outcome.market_params == BING_MARKET_PARAMS
    assert outcome.location_notice == BING_LOCATION_NOTICE
    assert outcome.result is not None
    assert outcome.result.status == "success"
    assert outcome.result.absolute_position == 4
    assert outcome.result.matched_page == 2
    assert outcome.result.position_on_page == 2
    assert outcome.result.matching_url == "https://shop.jaipurcraft.in/brass"

    # Verify Microsoft Edge launched in visible (non-headless) mode
    assert len(launched_executables) == 1
    assert launched_executables[0][0].lower().endswith("msedge.exe")
    assert launched_executables[0][1] is False

    # Critical guarantee: NEVER opens Google anywhere in automatic Bing workflow
    assert len(visited_urls) >= 2
    assert all(urlsplit(u).hostname == "www.bing.com" for u in visited_urls)
    assert not any("google" in u.lower() for u in visited_urls)

    # Non-edge browser option must fail explicitly without silent switch
    with pytest.raises(BrowserNotAvailableError):
        run_local_bing_search(
            run_id=run_id,
            website_url="https://jaipurcraft.in",
            target_keyword="brass crafts",
            max_pages=1,
            page_timeout_ms=5000,
            run_timeout_seconds=15,
            evidence_store=store,
            cancel_event=cancel_ev,
            on_progress=lambda *_args: None,
            browser="chrome",
        )


def test_run_manager_defaults_to_bing_and_persists_bing_fields(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.core.run_manager.run_local_bing_search",
        lambda **kwargs: __import__("app.core.browser_utils", fromlist=["AutoRetrievalOutcome"]).AutoRetrievalOutcome(
            state="completed",
            pages_scanned=1,
            blocked_reason=None,
            error_detail=None,
            screenshots=[],
            result=None,
            search_engine="Microsoft Bing",
            matched_title="Test Matched Title",
            search_url="https://www.bing.com/search?q=test&mkt=en-IN&cc=IN&setlang=en",
            market_params=dict(BING_MARKET_PARAMS),
            location_notice=BING_LOCATION_NOTICE,
        ),
    )
    cfg = AppConfig(reports_dir=tmp_path / "reports")
    # Force AutoRankRunManager default param evaluation cleanly by importing fresh constructor default or explicit pass
    mgr = AutoRankRunManager(cfg, retriever_fn=__import__("app.core.run_manager", fromlist=["run_local_bing_search"]).run_local_bing_search)
    app = create_app(config=cfg, run_manager=mgr)

    with TestClient(app) as client:
        start = client.post(
            "/api/auto-rank-checks",
            json={"website_url": "https://acme.in", "target_keyword": "test"},
        )
        assert start.status_code == 202
        body = start.json()
        assert body["search_engine"] == "Microsoft Bing"
        assert body["browser_name"] == "Microsoft Edge"
        assert body["market_params"] == BING_MARKET_PARAMS

        for _ in range(30):
            polled = client.get(f"/api/auto-rank-checks/{body['run_id']}").json()
            if polled["state"] != "running":
                assert polled["matched_title"] == "Test Matched Title"
                assert polled["search_engine"] == "Microsoft Bing"
                assert "bing.com/search" in (polled["search_url"] or "")
                break
            time.sleep(0.02)
