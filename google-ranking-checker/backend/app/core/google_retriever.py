"""Local non-headless Microsoft Edge (primary) and Chrome (configurable) retriever using Playwright.

Strictly observes project rules:
- Uses locally installed Microsoft Edge as default primary browser (headed mode, no stealth).
- Keeps installed Google Chrome available as an explicit configurable alternative.
- Fails clearly if the selected browser executable cannot be found or launched (no silent fallback).
- No CAPTCHA solving, bypass, proxies, or fingerprint spoofing.
- Navigates strictly to allowlisted Google Search hosts only.
- Reuses deterministic url_normalizer and ranking_engine.
"""

import base64
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import threading
import time
from typing import Any
from urllib.parse import urlencode, urlsplit

from app.core.browser_utils import (
    BROWSER_DISPLAY_NAMES,
    AutoRetrievalOutcome,
    BrowserNotAvailableError,
    ChromeNotAvailableError,
    RunCancelledError,
    find_installed_chrome_path,
    find_installed_edge_path,
    resolve_browser_executable,
)
from app.core.evidence_store import EvidenceStore
from app.core.ranking_engine import calculate_ranking
from app.core.url_normalizer import (
    UrlNormalizationError,
    is_hostname_match,
    normalize_url,
)
from app.schemas.ranking import (
    FIXED_LOCATION,
    ProgressStepSummary,
    RankCheckRequest,
    RankCheckResponse,
    ScreenshotEvidence,
    SerpPageInput,
)

logger = logging.getLogger("google_ranking_checker.retriever")

ALLOWED_GOOGLE_HOSTS = frozenset({"www.google.com", "www.google.co.in"})
GOOGLE_UTILITY_HOSTS = frozenset(
    {
        "google.com",
        "www.google.com",
        "google.co.in",
        "www.google.co.in",
        "maps.google.com",
        "maps.google.co.in",
        "accounts.google.com",
        "support.google.com",
        "policies.google.com",
        "translate.google.com",
        "consent.google.com",
        "consent.google.co.in",
        "gstatic.com",
        "www.gstatic.com",
        "googleusercontent.com",
    }
)

_UULE_LEN_TABLE = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_DEFAULT_CANONICAL_LOCATION = "Jaipur,Rajasthan,India"

_DOM_EXTRACT_ORGANIC_SCRIPT = """
() => {
  const root = document.querySelector('#search #rso') || document.querySelector('#search');
  if (!root) return [];

  const isExcluded = (el) => {
    if (!el) return true;
    const excludedSelector = [
      '#tads',
      '#tadsb',
      '[data-text-ad]',
      '[data-ad-slot]',
      '[aria-label="Ads"]',
      '[data-attrid*="ai_overview"]',
      '#m-x-content',
      '[data-mg-cp]',
      '[data-local-attribute]',
      '.VkpGBb',
      '.rllt__details',
      '.related-question-pair',
      '[data-q]',
      'g-scrolling-carousel',
      'g-card',
      '[data-carousel]'
    ].join(', ');
    if (el.closest(excludedSelector)) return true;

    let container = el.closest('[data-hveid]') || el.parentElement;
    while (container && container !== root) {
      const spans = container.querySelectorAll('span, div[role="heading"]');
      for (const sp of spans) {
        const txt = (sp.textContent || '').trim();
        if (txt === 'Sponsored' || txt === 'AI Overview' || txt === 'Places' || txt === 'People also ask') {
          if (sp.contains(el) || container.firstElementChild === sp || txt === 'Sponsored') {
            return true;
          }
        }
      }
      container = container.parentElement;
    }
    return false;
  };

  const results = [];
  const anchors = root.querySelectorAll('a[href]');
  for (const a of anchors) {
    const h3 = a.querySelector('h3');
    if (!h3) continue;
    const rect = h3.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    if (isExcluded(a)) continue;
    const href = a.getAttribute('href') || '';
    const title = (h3.textContent || '').trim();
    results.push({ href, title, top: rect.top });
  }
  return results;
}
"""

_SCROLL_TO_ORGANIC_HREF_SCRIPT = """
(targetHref) => {
  const root = document.querySelector('#search #rso') || document.querySelector('#search') || document.body;
  if (!root) return false;
  const anchors = root.querySelectorAll('a[href]');
  for (const a of anchors) {
    const h3 = a.querySelector('h3');
    if (!h3) continue;
    const rect = h3.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    if (a.getAttribute('href') === targetHref || a.href === targetHref) {
      a.scrollIntoView({ behavior: 'instant', block: 'center' });
      return true;
    }
  }
  return false;
}
"""


def encode_uule(canonical_location: str = _DEFAULT_CANONICAL_LOCATION) -> str:
    """Encode a canonical location string into Google's UULE parameter."""
    cleaned = canonical_location.strip()
    if not cleaned or len(cleaned) >= len(_UULE_LEN_TABLE):
        raise ValueError("Canonical location must be 1-63 characters for UULE encoding.")
    length_key = _UULE_LEN_TABLE[len(cleaned)]
    encoded = base64.b64encode(cleaned.encode("utf-8")).decode("ascii")
    return f"w+CAIQICI{length_key}{encoded}"


def validate_google_search_url(url: str) -> str:
    """Strictly validate that a navigation URL points only to approved Google Search."""
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme != "https" or host not in ALLOWED_GOOGLE_HOSTS or parsed.path != "/search":
        raise ValueError(
            f"Blocked navigation target '{url}': only HTTPS Google Web Search URLs are permitted."
        )
    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise ValueError("Blocked Google Search URL containing credentials.")
    return url.strip()


def build_google_search_url(
    keyword: str,
    *,
    page_number: int = 1,
    location_canonical: str = _DEFAULT_CANONICAL_LOCATION,
    host: str = "www.google.com",
) -> str:
    """Construct an allowlisted Google Search URL targeted cleanly to Jaipur, India."""
    clean_host = host.strip().lower()
    if clean_host not in ALLOWED_GOOGLE_HOSTS:
        raise ValueError(f"Unsupported Google host '{host}'.")
    clean_kw = " ".join(keyword.split())
    if not clean_kw:
        raise ValueError("Keyword cannot be empty.")
    if page_number < 1 or page_number > 10:
        raise ValueError("Page number must be between 1 and 10.")

    params: dict[str, str | int] = {
        "q": clean_kw,
        "hl": "en",
        "gl": "in",
        "pws": "0",
        "uule": encode_uule(location_canonical),
    }
    if page_number > 1:
        params["start"] = (page_number - 1) * 10
    url = f"https://{clean_host}/search?{urlencode(params)}"
    return validate_google_search_url(url)


def detect_google_block_or_consent(
    current_url: str,
    body_text: str,
    *,
    has_recaptcha: bool = False,
    has_consent_gate: bool = False,
) -> str | None:
    """Return a clear block reason if Google presented CAPTCHA, /sorry/, block, or consent gate."""
    parsed = urlsplit(current_url.lower())
    host = parsed.hostname or ""
    if host.startswith("sorry.") or "/sorry" in parsed.path:
        return "Google presented an automated-traffic /sorry/ CAPTCHA page."

    if host.startswith("consent."):
        return "Google redirected to a consent gate preventing organic SERP extraction."

    if has_recaptcha:
        return "Google displayed a CAPTCHA verification challenge."

    lower_body = body_text.lower()
    block_phrases = (
        "unusual traffic from your computer network",
        "our systems have detected unusual traffic",
        "about this page",
        "automated requests",
        "access denied",
    )
    for phrase in block_phrases:
        if phrase in lower_body and "recaptcha" in lower_body or phrase in lower_body and phrase != "about this page":
            return f"Google blocked automated scanning ('{phrase}')."

    if has_consent_gate:
        return "Google consent dialog prevented reading organic search results."

    return None


def _is_google_utility_host(hostname: str) -> bool:
    host = hostname.lower()
    if host in GOOGLE_UTILITY_HOSTS:
        return True
    return host.endswith(".google.com") or host.endswith(".google.co.in")


def extract_organic_candidates_from_dom_items(
    raw_items: list[dict[str, Any]],
) -> list[tuple[str, str]]:
    """Validate, unwrap, filter Google internal links, and deduplicate organic DOM anchors.

    Returns a list of `(canonical_or_raw_url, original_dom_href)` pairs in observed order.
    """
    extracted: list[tuple[str, str]] = []
    seen_canonical: set[str] = set()

    for item in raw_items:
        raw_href = str(item.get("href") or "").strip()
        if not raw_href:
            continue

        candidate = raw_href
        if candidate.startswith("/url?"):
            candidate = f"https://www.google.com{candidate}"

        try:
            norm = normalize_url(
                candidate,
                allow_bare_host=False,
                unwrap_google_redirect=True,
            )
        except UrlNormalizationError:
            continue

        if _is_google_utility_host(norm.hostname):
            continue

        if norm.canonical_url in seen_canonical:
            continue

        seen_canonical.add(norm.canonical_url)
        extracted.append((norm.canonical_url, raw_href))

    return extracted


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_local_browser_search(
    *,
    run_id: str,
    website_url: str,
    target_keyword: str,
    max_pages: int,
    page_timeout_ms: int,
    run_timeout_seconds: int,
    evidence_store: EvidenceStore,
    cancel_event: threading.Event,
    on_progress: Callable[[ProgressStepSummary, int], None],
    browser: str = "edge",
) -> AutoRetrievalOutcome:
    """Execute a bounded local browser (Edge default, Chrome optional) search on a worker thread."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    target_norm = normalize_url(website_url, allow_bare_host=True)
    deadline = time.monotonic() + run_timeout_seconds
    screenshots: list[ScreenshotEvidence] = []
    captured_pages: list[SerpPageInput] = []
    pages_scanned = 0

    def emit(stage: str, message: str, page_number: int | None = None) -> None:
        on_progress(
            ProgressStepSummary(
                timestamp=_now_iso(),
                stage=stage,
                message=message,
                page_number=page_number,
            ),
            pages_scanned,
        )

    def check_cancelled_or_timeout() -> None:
        if cancel_event.is_set():
            raise RunCancelledError("Ranking check was cancelled by user.")
        if time.monotonic() > deadline:
            raise TimeoutError(
                f"Automatic Google check exceeded the {run_timeout_seconds}s time limit."
            )

    browser_handle = None
    context = None

    try:
        executable_path, display_name = resolve_browser_executable(browser)
        emit("starting_browser", f"Starting local {display_name}...")

        with sync_playwright() as p:
            check_cancelled_or_timeout()
            try:
                browser_handle = p.chromium.launch(
                    executable_path=str(executable_path),
                    headless=False,
                )
            except PlaywrightError as exc:
                raise BrowserNotAvailableError(
                    f"Unable to launch installed {display_name} browser: {exc}"
                ) from exc

            context = browser_handle.new_context(
                locale="en-IN",
                viewport={"width": 1366, "height": 840},
            )
            page = context.new_page()
            page.set_default_timeout(page_timeout_ms)

            emit("opening_google", "Opening Google...")
            search_url = build_google_search_url(target_keyword, page_number=1)

            blocked_reason: str | None = None
            matched_found = False

            for page_num in range(1, max_pages + 1):
                check_cancelled_or_timeout()
                pages_scanned = page_num
                emit("scanning_page", f"Scanning results page {page_num}...", page_num)

                if page_num == 1:
                    page.goto(validate_google_search_url(search_url), wait_until="domcontentloaded")
                else:
                    next_link = page.locator("a#pnnext")
                    if next_link.count() == 0:
                        logger.info("No further Google results page after page %d", page_num - 1)
                        pages_scanned = page_num - 1
                        break
                    next_href = next_link.first.get_attribute("href")
                    if next_href:
                        candidate_next = (
                            f"https://www.google.com{next_href}"
                            if next_href.startswith("/")
                            else next_href
                        )
                        validate_google_search_url(candidate_next)
                        next_link.first.click()
                        page.wait_for_load_state("domcontentloaded", timeout=page_timeout_ms)
                    else:
                        next_url = build_google_search_url(target_keyword, page_number=page_num)
                        page.goto(validate_google_search_url(next_url), wait_until="domcontentloaded")

                # Allow JS SERP elements to finish hydrating safely; bail early if blocked.
                try:
                    page.wait_for_selector("#search, iframe[src*='recaptcha'], form#captcha-form", timeout=min(8000, page_timeout_ms))
                except PlaywrightError:
                    pass

                check_cancelled_or_timeout()

                body_text = page.locator("body").inner_text(timeout=3000) if page.locator("body").count() > 0 else ""
                has_recaptcha = (
                    page.locator("iframe[src*='recaptcha'], form#captcha-form, .g-recaptcha, #recaptcha").count() > 0
                )
                has_consent_gate = (
                    page.locator("form[action*='consent.google']").count() > 0
                    and page.locator("#search a h3").count() == 0
                )

                block_msg = detect_google_block_or_consent(
                    page.url,
                    body_text,
                    has_recaptcha=has_recaptcha,
                    has_consent_gate=has_consent_gate,
                )
                if block_msg:
                    blocked_reason = block_msg
                    captured_pages.append(
                        SerpPageInput(page_number=page_num, status="blocked", result_urls=[])
                    )
                    blk_filename = f"page-{page_num}-blocked.png"
                    blk_path = evidence_store.build_screenshot_path(run_id, blk_filename)
                    page.screenshot(path=str(blk_path), full_page=True)
                    screenshots.append(
                        ScreenshotEvidence(
                            filename=blk_filename,
                            kind="blocked",
                            page_number=page_num,
                            url=f"/api/auto-rank-checks/{run_id}/screenshots/{blk_filename}",
                            captured_at=_now_iso(),
                        )
                    )
                    emit("blocked", block_msg, page_num)
                    break

                raw_items = page.evaluate(_DOM_EXTRACT_ORGANIC_SCRIPT)
                cleaned_pairs = extract_organic_candidates_from_dom_items(raw_items or [])
                page_urls = [canon for canon, _ in cleaned_pairs]

                captured_pages.append(
                    SerpPageInput(
                        page_number=page_num,
                        status="captured",
                        result_urls=page_urls,
                    )
                )

                # Check immediately whether target website appears on this page
                matched_dom_href: str | None = None
                for canon_url, orig_href in cleaned_pairs:
                    norm_cand = normalize_url(canon_url, allow_bare_host=False)
                    if is_hostname_match(target_norm.base_host, norm_cand.hostname):
                        matched_dom_href = orig_href
                        break

                if matched_dom_href is not None:
                    matched_found = True
                    emit("website_found", "Website found!", page_num)
                    emit("saving_screenshot", "Saving screenshot...", page_num)

                    page_filename = f"page-{page_num}.png"
                    page_path = evidence_store.build_screenshot_path(run_id, page_filename)
                    page.screenshot(path=str(page_path), full_page=True)
                    screenshots.append(
                        ScreenshotEvidence(
                            filename=page_filename,
                            kind="page",
                            page_number=page_num,
                            url=f"/api/auto-rank-checks/{run_id}/screenshots/{page_filename}",
                            captured_at=_now_iso(),
                        )
                    )

                    # Scroll exact matched organic element into center of viewport and save evidence
                    page.evaluate(_SCROLL_TO_ORGANIC_HREF_SCRIPT, matched_dom_href)
                    found_filename = "ranking-found.png"
                    found_path = evidence_store.build_screenshot_path(run_id, found_filename)
                    page.screenshot(path=str(found_path), full_page=False)
                    screenshots.append(
                        ScreenshotEvidence(
                            filename=found_filename,
                            kind="match_viewport",
                            page_number=page_num,
                            url=f"/api/auto-rank-checks/{run_id}/screenshots/{found_filename}",
                            captured_at=_now_iso(),
                        )
                    )
                    break

                # Capture scanned page evidence before moving to next page
                page_filename = f"page-{page_num}.png"
                page_path = evidence_store.build_screenshot_path(run_id, page_filename)
                page.screenshot(path=str(page_path), full_page=True)
                screenshots.append(
                    ScreenshotEvidence(
                        filename=page_filename,
                        kind="page",
                        page_number=page_num,
                        url=f"/api/auto-rank-checks/{run_id}/screenshots/{page_filename}",
                        captured_at=_now_iso(),
                    )
                )

                if page_num < max_pages:
                    # Brief respectful interval before next page request
                    for _ in range(15):
                        check_cancelled_or_timeout()
                        time.sleep(0.1)

            if not captured_pages:
                raise RuntimeError("No Google results pages could be scanned.")

            calc_request = RankCheckRequest(
                website_url=website_url,
                target_keyword=target_keyword,
                location=FIXED_LOCATION,
                pages=captured_pages,
            )
            ranking_result = calculate_ranking(calc_request)

            if blocked_reason is not None or ranking_result.status == "blocked":
                emit("returning_result", "Returning blocked ranking status...")
                return AutoRetrievalOutcome(
                    state="blocked",
                    pages_scanned=pages_scanned,
                    blocked_reason=blocked_reason or ranking_result.explanation,
                    error_detail=None,
                    screenshots=screenshots,
                    result=ranking_result,
                )

            emit("returning_result", "Returning ranking result...")
            return AutoRetrievalOutcome(
                state="completed",
                pages_scanned=pages_scanned,
                blocked_reason=None,
                error_detail=None,
                screenshots=screenshots,
                result=ranking_result,
            )

    except RunCancelledError as exc:
        logger.info("Automatic Google ranking run cancelled (run_id=%s)", run_id)
        return AutoRetrievalOutcome(
            state="cancelled",
            pages_scanned=pages_scanned,
            blocked_reason=None,
            error_detail=str(exc),
            screenshots=screenshots,
            result=None,
        )
    except Exception as exc:
        logger.warning("Automatic Google ranking run failed (run_id=%s err=%s)", run_id, type(exc).__name__)
        return AutoRetrievalOutcome(
            state="error",
            pages_scanned=pages_scanned,
            blocked_reason=None,
            error_detail=str(exc),
            screenshots=screenshots,
            result=None,
        )
    finally:
        try:
            if context is not None:
                context.close()
        except Exception:
            pass
        try:
            if browser_handle is not None:
                browser_handle.close()
        except Exception:
            pass


def run_local_chrome_search(
    *,
    run_id: str,
    website_url: str,
    target_keyword: str,
    max_pages: int,
    page_timeout_ms: int,
    run_timeout_seconds: int,
    evidence_store: EvidenceStore,
    cancel_event: threading.Event,
    on_progress: Callable[[ProgressStepSummary, int], None],
) -> AutoRetrievalOutcome:
    """Backward-compatible wrapper invoking local Google Chrome specifically."""
    return run_local_browser_search(
        run_id=run_id,
        website_url=website_url,
        target_keyword=target_keyword,
        max_pages=max_pages,
        page_timeout_ms=page_timeout_ms,
        run_timeout_seconds=run_timeout_seconds,
        evidence_store=evidence_store,
        cancel_event=cancel_event,
        on_progress=on_progress,
        browser="chrome",
    )
