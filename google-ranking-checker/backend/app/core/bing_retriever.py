"""Local non-headless Microsoft Edge retriever for Microsoft Bing Search using Playwright.

Strictly observes project rules:
- Uses Microsoft Bing Search (https://www.bing.com/search) exclusively.
- Never opens Google Search anywhere in the automatic ranking workflow.
- Uses locally installed Microsoft Edge as default browser (headed mode, no stealth).
- Fails clearly if Microsoft Edge executable cannot be found or launched (no silent fallback).
- No CAPTCHA solving, bypass, proxies, or fingerprint spoofing.
- Reuses deterministic url_normalizer and ranking_engine.
"""

from collections.abc import Callable
from datetime import datetime, timezone
import logging
import threading
import time
from typing import Any
from urllib.parse import urlencode, urlsplit

from app.core.browser_utils import (
    AutoRetrievalOutcome,
    BrowserNotAvailableError,
    RunCancelledError,
    resolve_browser_executable,
)
from app.core.evidence_store import EvidenceStore
from app.core.ranking_engine import calculate_ranking
from app.core.url_normalizer import (
    UrlNormalizationError,
    decode_bing_redirect_url,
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

logger = logging.getLogger("google_ranking_checker.bing_retriever")

ALLOWED_BING_HOSTS = frozenset({"www.bing.com", "bing.com"})
BING_UTILITY_HOSTS = frozenset(
    {
        "bing.com",
        "www.bing.com",
        "cn.bing.com",
        "r.bing.com",
        "go.microsoft.com",
        "login.live.com",
        "signup.live.com",
        "account.microsoft.com",
        "privacy.microsoft.com",
    }
)

BING_MARKET_PARAMS: dict[str, str] = {
    "mkt": "en-IN",
    "cc": "IN",
    "setlang": "en",
}

BING_LOCATION_NOTICE = (
    "Microsoft Bing search executed with India market parameters (mkt=en-IN, cc=IN, setlang=en) "
    "in your local Microsoft Edge browser. Bing Web Search URL parameters do not guarantee "
    "city-level Jaipur localization."
)

BING_DISCLAIMER = (
    "Calculated deterministically from local Microsoft Edge Bing Search organic results "
    "(mkt=en-IN, cc=IN, setlang=en). Bing URL parameters do not guarantee city-level Jaipur localization."
)

_DOM_EXTRACT_BING_ORGANIC_SCRIPT = """
() => {
  const root = document.querySelector('#b_results');
  if (!root) return [];

  const items = root.querySelectorAll('li.b_algo');
  const results = [];
  for (const li of items) {
    if (
      li.closest(
        'li.b_ad, .b_ad, .b_adTop, .b_adBottom, .sb_add, li.b_ans, .b_ans, li.b_rs, .b_rc, #b_context, #b_pole, [aria-label*="Ads" i], [aria-label*="Sponsored" i]'
      )
    ) {
      continue;
    }
    if (li.classList.contains('b_ad') || li.classList.contains('b_ans') || li.querySelector('.b_adSlug')) {
      continue;
    }

    const badges = li.querySelectorAll('span, div');
    let hasAdBadge = false;
    for (const badge of badges) {
      if (badge.closest('h2')) continue;
      const txt = (badge.textContent || '').trim();
      if (txt === 'Ad' || txt === 'Sponsored') {
        hasAdBadge = true;
        break;
      }
    }
    if (hasAdBadge) continue;

    const a = li.querySelector('h2 a[href]');
    if (!a) continue;
    const rect = a.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;

    const href = a.getAttribute('href') || '';
    const title = (a.textContent || '').trim();
    const citeEl = li.querySelector('.b_attribution cite, cite');
    const cite = citeEl ? (citeEl.textContent || '').trim() : '';
    results.push({ href, title, cite, top: rect.top });
  }
  return results;
}
"""

_SCROLL_TO_BING_HREF_SCRIPT = """
(targetHref) => {
  const root = document.querySelector('#b_results') || document.body;
  if (!root) return false;
  const items = root.querySelectorAll('li.b_algo');
  for (const li of items) {
    const a = li.querySelector('h2 a[href]');
    if (!a) continue;
    const rect = a.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    if (a.getAttribute('href') === targetHref || a.href === targetHref) {
      li.scrollIntoView({ behavior: 'instant', block: 'center' });
      return true;
    }
  }
  return false;
}
"""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_bing_search_url(url: str) -> str:
    """Strictly validate that a navigation URL points only to approved Bing Search."""
    parsed = urlsplit(url.strip())
    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    if scheme != "https":
        raise ValueError(f"Only HTTPS Bing search URLs are allowed (got {scheme!r}).")
    if host not in ALLOWED_BING_HOSTS:
        raise ValueError(f"Disallowed browser navigation host {host!r}; only Microsoft Bing Search is permitted.")
    if parsed.username or parsed.password:
        raise ValueError("Credentials in Bing search URL are not permitted.")
    if parsed.path not in {"/search", "/search/"}:
        raise ValueError("Navigation is restricted strictly to /search on Microsoft Bing.")
    return url.strip()


def build_bing_search_url(keyword: str, page_number: int = 1) -> str:
    """Build deterministic Microsoft Bing Web Search URL preserving the exact user keyword."""
    cleaned_keyword = " ".join(keyword.split())
    if not cleaned_keyword:
        raise ValueError("Target keyword cannot be empty.")
    if page_number < 1:
        raise ValueError("Page number must be >= 1.")

    params: list[tuple[str, str]] = [
        ("q", cleaned_keyword),
        ("mkt", BING_MARKET_PARAMS["mkt"]),
        ("cc", BING_MARKET_PARAMS["cc"]),
        ("setlang", BING_MARKET_PARAMS["setlang"]),
    ]
    if page_number > 1:
        # Bing result offsets start at 1 (page 1), 11 (page 2), 21 (page 3), etc.
        params.append(("first", str((page_number - 1) * 10 + 1)))

    search_url = f"https://www.bing.com/search?{urlencode(params)}"
    return validate_bing_search_url(search_url)


def detect_bing_block_or_error(
    current_url: str,
    body_text: str,
    *,
    has_captcha_widget: bool = False,
    has_results_container: bool = True,
) -> str | None:
    """Detect whether Bing responded with a CAPTCHA, verification gate, or automated block."""
    parsed = urlsplit(current_url)
    host = (parsed.hostname or "").lower()
    path = parsed.path.lower()
    text_lower = (body_text or "").lower()

    if "/ck/captcha" in path or "/challenge" in path or "captcha" in host:
        return "Microsoft Bing presented a CAPTCHA or challenge page. Automated retrieval halted cleanly."

    if "challenges.cloudflare.com" in host or "login.live.com" in host:
        return "Microsoft Bing redirected to a verification or sign-in gate. Automated retrieval halted."

    if has_captcha_widget:
        return "Microsoft Bing displayed a human verification / CAPTCHA widget. Automated retrieval halted."

    block_phrases = (
        "verify you are human",
        "are you a robot",
        "solve the puzzle",
        "complete the security check",
        "one last step",
        "unusual traffic",
        "too many requests",
        "automated requests",
        "access denied",
        "enable javascript and cookies to continue",
    )
    if any(phrase in text_lower for phrase in block_phrases):
        return "Microsoft Bing temporarily blocked automated queries with a verification check."

    if not has_results_container:
        if "there are no results for" in text_lower or "no results found for" in text_lower:
            return None
        return "Microsoft Bing did not render the organic results container (#b_results)."

    return None


def extract_bing_organic_candidates_from_dom_items(
    items: list[dict[str, Any]],
) -> list[tuple[str, str, str]]:
    """Filter Bing utility links, decode /ck/a redirects, normalize URLs, and deduplicate exact canonical URLs."""
    candidates: list[tuple[str, str, str]] = []
    seen_canonical: set[str] = set()

    for item in items:
        raw_href = str(item.get("href") or "").strip()
        raw_title = " ".join(str(item.get("title") or "").split())
        if not raw_href:
            continue

        resolved_href = raw_href
        if resolved_href.startswith("/ck/a"):
            decoded = decode_bing_redirect_url(resolved_href)
            if decoded is None:
                continue
            resolved_href = decoded
        elif resolved_href.startswith("/"):
            # Relative non-/ck/a Bing navigation URL (images/videos/search/etc.)
            continue
        else:
            parsed_raw = urlsplit(resolved_href)
            raw_host = (parsed_raw.hostname or "").lower()
            if raw_host in BING_UTILITY_HOSTS:
                if parsed_raw.path == "/ck/a":
                    decoded = decode_bing_redirect_url(resolved_href)
                    if decoded is None:
                        continue
                    resolved_href = decoded
                else:
                    continue

        try:
            norm = normalize_url(resolved_href, allow_bare_host=False, unwrap_bing_redirect=True)
        except UrlNormalizationError:
            continue

        if norm.hostname in BING_UTILITY_HOSTS:
            continue

        if norm.canonical_url in seen_canonical:
            continue
        seen_canonical.add(norm.canonical_url)

        title = raw_title or norm.canonical_url
        candidates.append((norm.canonical_url, raw_href, title))

    return candidates


def _build_bing_explanation(result: RankCheckResponse) -> str:
    """Produce truthful Microsoft Bing wording matching calculated ranking status."""
    market_note = (
        f"Microsoft Bing ({BING_MARKET_PARAMS['mkt']}, {BING_MARKET_PARAMS['cc']}) "
        f"[requested context: {result.location}; Bing URL parameters apply India market targeting without guaranteed city-level override]"
    )
    if result.matched and result.absolute_position_known and result.absolute_position is not None:
        return (
            f"Matched '{result.normalized_target_host}' at overall organic position #{result.absolute_position} "
            f"(Bing Page {result.matched_page}, position {result.position_on_page} within page) for "
            f"'{result.target_keyword}' on {market_note}."
        )
    if result.status == "not_found":
        return (
            f"Target hostname '{result.normalized_target_host}' was not found across {result.total_pages_submitted} "
            f"captured Bing page(s) ({result.total_urls_evaluated} extracted organic result URL(s)) for "
            f"'{result.target_keyword}' on {market_note}."
        )
    return result.explanation


def run_local_bing_search(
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
    """Execute a bounded local Microsoft Edge search on Microsoft Bing on a worker thread."""
    from playwright.sync_api import Error as PlaywrightError
    from playwright.sync_api import sync_playwright

    if browser.strip().lower() != "edge":
        raise BrowserNotAvailableError(
            "Bing Ranking Checker requires installed Microsoft Edge ('edge'). Refusing to switch browsers silently."
        )

    target_norm = normalize_url(website_url, allow_bare_host=True)
    deadline = time.monotonic() + run_timeout_seconds
    screenshots: list[ScreenshotEvidence] = []
    captured_pages: list[SerpPageInput] = []
    pages_scanned = 0
    matched_title: str | None = None
    first_search_url: str | None = None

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
                f"Automatic Bing check exceeded the {run_timeout_seconds}s time limit."
            )

    browser_handle = None
    context = None

    try:
        target_norm = normalize_url(website_url, allow_bare_host=True)
        first_search_url = build_bing_search_url(target_keyword, page_number=1)
        executable_path, display_name = resolve_browser_executable("edge")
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

            emit("opening_bing", "Opening Microsoft Bing (mkt=en-IN, cc=IN)...")

            blocked_reason: str | None = None
            seen_canonical_across_pages: set[str] = set()

            for page_num in range(1, max_pages + 1):
                check_cancelled_or_timeout()
                pages_scanned = page_num
                emit("scanning_page", f"Scanning Bing results page {page_num}...", page_num)

                if page_num == 1:
                    page.goto(validate_bing_search_url(first_search_url), wait_until="domcontentloaded")
                else:
                    next_link = page.locator("a.sb_pagN, a[title='Next page'], a[aria-label='Next page']")
                    if next_link.count() == 0:
                        logger.info("No further Bing results page after page %d", page_num - 1)
                        pages_scanned = page_num - 1
                        break
                    next_href = next_link.first.get_attribute("href")
                    if next_href:
                        candidate_next = (
                            f"https://www.bing.com{next_href}"
                            if next_href.startswith("/")
                            else next_href
                        )
                        validate_bing_search_url(candidate_next)
                        next_link.first.click()
                        page.wait_for_load_state("domcontentloaded", timeout=page_timeout_ms)
                    else:
                        next_url = build_bing_search_url(target_keyword, page_number=page_num)
                        page.goto(validate_bing_search_url(next_url), wait_until="domcontentloaded")

                try:
                    page.wait_for_selector(
                        "#b_results li.b_algo, #b_captcha, .b_captcha, iframe[src*='captcha']",
                        timeout=min(8000, page_timeout_ms),
                    )
                except PlaywrightError:
                    pass
                page.wait_for_timeout(400)

                check_cancelled_or_timeout()

                body_text = page.locator("body").inner_text(timeout=3000) if page.locator("body").count() > 0 else ""
                has_captcha_widget = (
                    page.locator(
                        "#b_captcha, .b_captcha, iframe[src*='captcha'], iframe[src*='turnstile'], iframe[src*='arkoselabs']"
                    ).count()
                    > 0
                )
                has_results_container = page.locator("#b_results").count() > 0

                block_msg = detect_bing_block_or_error(
                    page.url,
                    body_text,
                    has_captcha_widget=has_captcha_widget,
                    has_results_container=has_results_container,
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

                raw_items = page.evaluate(_DOM_EXTRACT_BING_ORGANIC_SCRIPT)
                cleaned_triples = extract_bing_organic_candidates_from_dom_items(raw_items or [])

                deduped_page_triples: list[tuple[str, str, str]] = []
                for canon_url, orig_href, cand_title in cleaned_triples:
                    if canon_url in seen_canonical_across_pages:
                        continue
                    seen_canonical_across_pages.add(canon_url)
                    deduped_page_triples.append((canon_url, orig_href, cand_title))

                page_urls = [canon for canon, _, _ in deduped_page_triples]
                captured_pages.append(
                    SerpPageInput(
                        page_number=page_num,
                        status="captured",
                        result_urls=page_urls,
                    )
                )

                matched_dom_href: str | None = None
                for canon_url, orig_href, cand_title in deduped_page_triples:
                    norm_cand = normalize_url(canon_url, allow_bare_host=False)
                    if is_hostname_match(target_norm.base_host, norm_cand.hostname):
                        matched_dom_href = orig_href
                        matched_title = cand_title
                        break

                if matched_dom_href is not None:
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

                    page.evaluate(_SCROLL_TO_BING_HREF_SCRIPT, matched_dom_href)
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
                    for _ in range(12):
                        check_cancelled_or_timeout()
                        time.sleep(0.1)

            if not captured_pages:
                raise RuntimeError("No Microsoft Bing results pages could be scanned.")

            calc_request = RankCheckRequest(
                website_url=website_url,
                target_keyword=target_keyword,
                location=FIXED_LOCATION,
                pages=captured_pages,
            )
            ranking_result = calculate_ranking(calc_request)
            ranking_result = ranking_result.model_copy(
                update={
                    "explanation": _build_bing_explanation(ranking_result),
                    "manual_capture_disclaimer": BING_DISCLAIMER,
                }
            )

            if blocked_reason is not None or ranking_result.status == "blocked":
                emit("returning_result", "Returning blocked ranking status...")
                return AutoRetrievalOutcome(
                    state="blocked",
                    pages_scanned=pages_scanned,
                    blocked_reason=blocked_reason or ranking_result.explanation,
                    error_detail=None,
                    screenshots=screenshots,
                    result=ranking_result,
                    search_engine="Microsoft Bing",
                    matched_title=matched_title,
                    search_url=first_search_url,
                    market_params=dict(BING_MARKET_PARAMS),
                    location_notice=BING_LOCATION_NOTICE,
                )

            emit("returning_result", "Returning ranking result...")
            return AutoRetrievalOutcome(
                state="completed",
                pages_scanned=pages_scanned,
                blocked_reason=None,
                error_detail=None,
                screenshots=screenshots,
                result=ranking_result,
                search_engine="Microsoft Bing",
                matched_title=matched_title,
                search_url=first_search_url,
                market_params=dict(BING_MARKET_PARAMS),
                location_notice=BING_LOCATION_NOTICE,
            )

    except RunCancelledError as exc:
        logger.info("Automatic Bing ranking run cancelled (run_id=%s)", run_id)
        return AutoRetrievalOutcome(
            state="cancelled",
            pages_scanned=pages_scanned,
            blocked_reason=None,
            error_detail=str(exc),
            screenshots=screenshots,
            result=None,
            search_engine="Microsoft Bing",
            matched_title=matched_title,
            search_url=first_search_url,
            market_params=dict(BING_MARKET_PARAMS),
            location_notice=BING_LOCATION_NOTICE,
        )
    except Exception as exc:
        logger.warning("Automatic Bing ranking run failed (run_id=%s err=%s)", run_id, type(exc).__name__)
        return AutoRetrievalOutcome(
            state="error",
            pages_scanned=pages_scanned,
            blocked_reason=None,
            error_detail=str(exc),
            screenshots=screenshots,
            result=None,
            search_engine="Microsoft Bing",
            matched_title=matched_title,
            search_url=first_search_url,
            market_params=dict(BING_MARKET_PARAMS),
            location_notice=BING_LOCATION_NOTICE,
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
