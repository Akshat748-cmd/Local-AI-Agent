"""Multi-page website crawler for data collection scoped to an active Project."""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import heapq
import json
import posixpath
import re
import time
from typing import Any
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from lxml import etree

from app.core.crawl_analysis import run_crawl_analysis
from app.core.crawl_enrichment import (
    CHROME_POSITIONS,
    extract_page_enrichment,
    find_boilerplate_lines,
    strip_boilerplate,
)
from app.core.logging import get_logger
from app.core.project_store import ProjectStore
from app.core.url_scope import (
    DomainScopePolicy,
    UrlScopeError,
    canonicalize_url_parts,
)
from app.core.website_analyzer import compute_seo_metrics
from app.core.website_extractors import canonicalize_social_profile_url
from app.core.website_store import WebsiteAnalysisStore
from app.schemas.crawls import (
    CrawlDiscoverySource,
    CrawlMode,
    CrawlSessionDetail,
    CrawlSiteSummary,
    CrawlTimings,
    ImportantPageItem,
    SummaryAddressItem,
    SummaryContactItem,
    SummarySocialItem,
)
from app.tools.web_fetch import (
    ALLOWED_CONTENT_TYPES,
    CrawlHttpSession,
    RawFetchResult,
    WebFetchContentTypeError,
    WebFetchError,
    WebFetchHttpError,
    WebFetchResult,
    WebFetchTimeoutError,
    WebPageFetcher,
    extract_html_crawl_bundle,
)

logger = get_logger(__name__)

MAX_CRAWL_PAGES_CAP = 500
MAX_CRAWL_DEPTH_CAP = 5
MAX_SITEMAP_URLS = 5000
MAX_CHILD_SITEMAPS = 10
SHORT_CRAWL_DURATION_SECONDS = 600.0
LARGE_CRAWL_DURATION_SECONDS = 3600.0
MAX_CRAWL_DURATION_SECONDS = LARGE_CRAWL_DURATION_SECONDS
OWN_SITE_CONCURRENCY = 8
OWN_SITE_DELAY_SECONDS = 0.0
OTHER_SITE_CONCURRENCY = 3
OTHER_SITE_DELAY_SECONDS = 0.5
DEFAULT_REQUEST_DELAY_SECONDS = OTHER_SITE_DELAY_SECONDS
MAX_ROBOTS_CRAWL_DELAY_SECONDS = 5.0
MAX_RETRY_AFTER_SECONDS = 30.0
MAX_PAGE_TEXT_BYTES = 102_400

CRAWLER_MAX_RESPONSE_BYTES = 5 * 1024 * 1024  # 5 MB for JS-heavy HTML pages
CRAWLER_READ_TIMEOUT_SECONDS = 20.0
RETRY_DELAY_SECONDS = 2.0
MAX_CONSECUTIVE_FAILURES = 10
MAX_IMPORTANT_PAGES_PER_TYPE = 2
LOW_WORD_COUNT_THRESHOLD = 50
DB_BATCH_SIZE = 20
PROGRESS_FLUSH_INTERVAL_SECONDS = 2.0
PARSE_THREAD_POOL_WORKERS = 4
AIMD_RECOVERY_SUCCESS_STREAK = 20
TIMEOUT_WINDOW_SIZE = 10
TIMEOUT_WINDOW_THRESHOLD = 3
MAX_BROKEN_LINK_CHECKS = 150
MAX_ORPHANS_LISTED = 100
MAX_SOURCE_PAGES_PER_BROKEN_LINK = 5

_ROBOTS_CONTENT_TYPES = frozenset(
    {"text/plain", "text/html", "application/octet-stream", ""}
)
_SITEMAP_CONTENT_TYPES = frozenset(
    {"application/xml", "text/xml", "text/plain", "application/xhtml+xml"}
)

_NON_HTML_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".svg",
        ".webp",
        ".zip",
        ".mp4",
        ".mp3",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".css",
        ".js",
        ".xml",
        ".json",
        ".ico",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
    }
)
_ALLOWED_PAGE_EXTENSIONS = frozenset({"", ".html", ".htm", ".php", ".asp", ".aspx"})

_CORE_FIRST_SEGMENTS = frozenset(
    {
        "about",
        "about-us",
        "company",
        "who-we-are",
        "services",
        "our-services",
        "products",
        "pricing",
        "plans",
        "packages",
        "contact",
        "contact-us",
        "faq",
        "faqs",
        "team",
        "our-team",
        "testimonials",
        "reviews",
        "case-studies",
        "portfolio",
        "work",
        "clients",
        "careers",
    }
)

_CORE_SLUG_TOKENS = frozenset(
    {
        "about",
        "company",
        "services",
        "service",
        "products",
        "product",
        "pricing",
        "plans",
        "packages",
        "contact",
        "faq",
        "faqs",
        "team",
        "testimonials",
        "testimonial",
        "reviews",
        "portfolio",
        "work",
        "clients",
        "careers",
    }
)

_MEDIA_ATTACHMENT_TOKENS = frozenset(
    {"bg", "img", "image", "banner", "icon", "logo", "attachment"}
)

_IMPORTANT_PAGE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("about", ("about", "about-us", "company", "who-we-are", "our-story")),
    ("services", ("service", "services", "our-services", "solutions", "capabilities")),
    ("products", ("product", "products", "platform", "features", "offerings")),
    ("pricing", ("pricing", "price", "plans", "packages")),
    ("contact", ("contact", "contact-us", "get-in-touch", "reach-us")),
    ("team", ("team", "our-team", "people", "leadership", "founders")),
    ("faq", ("faq", "faqs", "frequently-asked-questions")),
    ("blog", ("blog", "news", "insights", "articles", "resources", "journal")),
    ("case_studies", ("case-studies", "case-study", "case_studies", "portfolio", "work")),
    ("testimonials", ("testimonial", "testimonials", "reviews", "customers")),
    ("clients", ("clients",)),
    ("careers", ("careers", "jobs")),
)

_SITEMAP_DIRECTIVE_RE = re.compile(r"^\s*sitemap\s*:\s*(\S+)", re.IGNORECASE)
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")


@dataclass(order=True)
class _CrawlQueueItem:
    tier: int
    sub_rank: int
    depth: int
    path_len: int
    seq: int
    url: str
    discovery_source: CrawlDiscoverySource
    link_text: str = ""


def _is_non_html_url(url: str) -> bool:
    parsed = urlsplit(url)
    ext = posixpath.splitext(parsed.path.lower())[1]
    return ext in _NON_HTML_EXTENSIONS


def _is_media_or_attachment_path(url: str) -> bool:
    parsed = urlsplit(url)
    if "attachment_id" in parse_qs(parsed.query):
        return True
    segments = [seg for seg in parsed.path.strip("/").lower().split("/") if seg]
    if not segments:
        return False
    last_seg = segments[-1]
    ext = posixpath.splitext(last_seg)[1]
    if ext and ext not in _ALLOWED_PAGE_EXTENSIONS:
        return True
    last_tokens = {tok for tok in _TOKEN_SPLIT_RE.split(last_seg) if tok}
    return bool(last_tokens & _MEDIA_ATTACHMENT_TOKENS)


def _is_core_url(url: str) -> bool:
    parsed = urlsplit(url)
    path_clean = parsed.path.strip("/").lower()
    if not path_clean:
        return True
    segments = [seg for seg in path_clean.split("/") if seg]
    if segments[0] in _CORE_FIRST_SEGMENTS:
        return True
    slug_tokens = [tok for tok in _TOKEN_SPLIT_RE.split(path_clean) if tok]
    if len(segments) <= 2 and len(slug_tokens) <= 3:
        if any(tok in _CORE_SLUG_TOKENS for tok in slug_tokens):
            return True
    return False


def classify_important_page(url: str, link_text: str = "") -> str | None:
    """Match important marketing page types while ignoring SEO-slug noise and media subpages."""
    parsed = urlsplit(url)
    path_clean = parsed.path.strip("/").lower()
    if not path_clean:
        return "home"

    if _is_media_or_attachment_path(url):
        return None

    segments = [seg for seg in path_clean.split("/") if seg]
    last_seg = segments[-1]
    slug_tokens = [tok for tok in _TOKEN_SPLIT_RE.split(path_clean) if tok]
    core_match = _is_core_url(url)

    # Reject long SEO landing pages ending in -company, -services, or -solutions unless core
    if not core_match and (
        last_seg.endswith("-company")
        or last_seg.endswith("-services")
        or last_seg.endswith("-solutions")
    ):
        return None

    # Only match non-core URLs when the path has <= 4 slug tokens (or exact core match)
    if not core_match and len(slug_tokens) > 4:
        return None

    path_token_set = set(slug_tokens)
    text_token_set = {tok for tok in _TOKEN_SPLIT_RE.split(link_text.lower()) if tok}
    path_hyphen = path_clean.replace("/", " ")
    text_low = link_text.lower()

    # The first path segment decides first (/portfolio/x -> case_studies, never "about").
    first_seg = segments[0]
    first_tokens = {tok for tok in _TOKEN_SPLIT_RE.split(first_seg) if tok}
    for page_type, keywords in _IMPORTANT_PAGE_RULES:
        for kw in keywords:
            if kw == first_seg or ("-" not in kw and "_" not in kw and kw in first_tokens):
                if len(segments) > 1 and page_type == "services" and not core_match:
                    return None
                return page_type

    # Then the whole path; link text is only a last resort for core URLs.
    for page_type, keywords in _IMPORTANT_PAGE_RULES:
        for kw in keywords:
            if "-" in kw or "_" in kw:
                if kw in path_hyphen:
                    return page_type
            elif kw in path_token_set:
                return page_type
    if core_match:
        for page_type, keywords in _IMPORTANT_PAGE_RULES:
            for kw in keywords:
                if "-" in kw or "_" in kw:
                    if kw.replace("-", " ") in text_low:
                        return page_type
                elif kw in text_token_set:
                    return page_type
    return None


def _compute_queue_priority(
    url: str,
    *,
    depth: int,
    from_home_chrome: bool,
    link_text: str = "",
) -> tuple[int, int]:
    """Compute (tier, sub_rank) for priority-ordered BFS."""
    if depth == 0:
        return 0, 0
    if _is_media_or_attachment_path(url):
        return 3, 1

    core_match = _is_core_url(url)
    if from_home_chrome or core_match:
        return 1, (0 if core_match else 1)

    parsed = urlsplit(url)
    path_clean = parsed.path.strip("/").lower()
    slug_tokens = [tok for tok in _TOKEN_SPLIT_RE.split(path_clean) if tok]
    if len(slug_tokens) <= 4 and classify_important_page(url, link_text) is not None:
        return 2, 0

    return 3, 0


def _loose_url_key(url: str) -> str:
    """Comparison key ignoring scheme, leading www., letter case of host and trailing slash."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    path = parsed.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{host}{path}{query}"


def _canonical_duplicate_target(
    page_url: str,
    final_url: str | None,
    declared: str | None,
    scope_policy: DomainScopePolicy,
) -> str | None:
    """Return the in-scope canonical URL when a page declares a DIFFERENT canonical page."""
    if not declared:
        return None
    try:
        parts = canonicalize_url_parts(declared)
    except UrlScopeError:
        return None
    if not scope_policy.is_hostname_in_scope(parts.hostname):
        return None
    target_key = _loose_url_key(parts.canonical_url)
    if target_key == _loose_url_key(page_url):
        return None
    if final_url and target_key == _loose_url_key(final_url):
        return None
    if _is_non_html_url(parts.canonical_url):
        return None
    return parts.canonical_url


def _compute_content_hash(page_text: str) -> str:
    normalized = " ".join(page_text.split()).lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _enrichment_fields(parsed: dict[str, Any], page_type: str | None) -> dict[str, Any]:
    """Subset of parsed-page data persisted as data-quality columns."""
    return {
        "main_text": parsed.get("main_text"),
        "main_word_count": parsed.get("main_word_count", 0),
        "canonical_url_declared": parsed.get("canonical_declared"),
        "robots_meta": parsed.get("robots_meta"),
        "noindex": bool(parsed.get("noindex")),
        "nofollow": bool(parsed.get("nofollow")),
        "links_json": parsed.get("links_json"),
        "images_json": parsed.get("images_json"),
        "head_assets_json": parsed.get("head_assets_json"),
        "page_type": page_type,
    }


def _parse_sitemap_entries(xml_bytes: bytes) -> tuple[str, list[tuple[str, str | None]]]:
    """Safely parse sitemap XML returning (kind, [(loc, lastmod), ...])."""
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        recover=False,
    )
    root = etree.fromstring(xml_bytes, parser=parser)
    tag_name = etree.QName(root).localname.lower()
    entries: list[tuple[str, str | None]] = []

    if tag_name == "sitemapindex":
        for loc_el in root.xpath(".//*[local-name()='sitemap']/*[local-name()='loc']"):
            if loc_el.text and loc_el.text.strip():
                entries.append((loc_el.text.strip(), None))
        return "sitemapindex", entries

    if tag_name == "urlset":
        for url_el in root.xpath(".//*[local-name()='url']"):
            loc_els = url_el.xpath("./*[local-name()='loc']")
            if not loc_els or not loc_els[0].text or not loc_els[0].text.strip():
                continue
            loc_val = loc_els[0].text.strip()
            lastmod_val: str | None = None
            lm_els = url_el.xpath("./*[local-name()='lastmod']")
            if lm_els and lm_els[0].text and lm_els[0].text.strip():
                lastmod_val = lm_els[0].text.strip()[:128]
            entries.append((loc_val, lastmod_val))
        return "urlset", entries

    return tag_name, []


def _parse_sitemap_xml(xml_bytes: bytes) -> tuple[str, list[str]]:
    """Safely parse sitemap XML with entity/network resolution disabled."""
    kind, entries = _parse_sitemap_entries(xml_bytes)
    return kind, [loc for loc, _ in entries]


def _parse_and_prepare_page(
    raw_body: bytes,
    *,
    requested_url: str,
    final_url: str,
    http_status: int,
    x_robots_tag: str | None = None,
) -> dict[str, Any]:
    """CPU-bound HTML parsing, SEO metric calculation, hashing, and JSON serialization."""
    fetched_result, page_text, language, chrome_links = extract_html_crawl_bundle(
        raw_body,
        requested_url=requested_url,
        final_url=final_url,
        http_status=http_status,
        max_readable_chars=MAX_PAGE_TEXT_BYTES,
        max_page_text_bytes=MAX_PAGE_TEXT_BYTES,
    )
    seo_metrics = compute_seo_metrics(fetched_result)
    word_count = len(page_text.split()) if page_text else 0
    content_hash = _compute_content_hash(page_text)
    extracted_json = json.dumps(
        fetched_result.model_dump(mode="json"), separators=(",", ":")
    )
    seo_json = json.dumps(
        seo_metrics.model_dump(mode="json"), separators=(",", ":")
    )
    enrichment = extract_page_enrichment(
        raw_body, final_url=final_url, x_robots_tag=x_robots_tag
    )
    return {
        "main_text": enrichment.main_text,
        "main_word_count": enrichment.main_word_count,
        "canonical_declared": enrichment.canonical_declared,
        "robots_meta": enrichment.robots_meta,
        "noindex": enrichment.noindex,
        "nofollow": enrichment.nofollow,
        "links_json": json.dumps(enrichment.links, separators=(",", ":")),
        "images_json": json.dumps(enrichment.images, separators=(",", ":")),
        "head_assets_json": json.dumps(enrichment.head_assets, separators=(",", ":")),
        "fetched_result": fetched_result,
        "page_text": page_text,
        "language": language,
        "chrome_links": chrome_links,
        "seo_metrics": seo_metrics,
        "word_count": word_count,
        "content_hash": content_hash,
        "extracted_json": extracted_json,
        "seo_json": seo_json,
    }


class _SummaryAccumulator:
    """Collects deduplicated site-level contacts, socials, important pages, and logo."""

    def __init__(self) -> None:
        self._emails: dict[str, SummaryContactItem] = {}
        self._phones: dict[str, SummaryContactItem] = {}
        self._addresses: dict[str, SummaryAddressItem] = {}
        self._socials: dict[str, SummarySocialItem] = {}
        self._important_pages: dict[str, list[ImportantPageItem]] = {}
        self._important_seen: set[tuple[str, str]] = set()
        self._logo_url: str | None = None
        self._warnings: list[str] = []

    def add_warning(self, message: str) -> None:
        if message and message not in self._warnings:
            self._warnings.append(message)

    def observe_page(
        self,
        *,
        canonical_url: str,
        page_type: str | None,
        fetched: WebFetchResult,
        is_seed: bool,
    ) -> None:
        if page_type is not None:
            existing_list = self._important_pages.setdefault(page_type, [])
            key = (page_type, canonical_url)
            if (
                key not in self._important_seen
                and len(existing_list) < MAX_IMPORTANT_PAGES_PER_TYPE
            ):
                self._important_seen.add(key)
                existing_list.append(
                    ImportantPageItem(
                        page_type=page_type,
                        url=canonical_url,
                        title=fetched.page_title,
                    )
                )

        intel = fetched.structured_intelligence
        if intel is None:
            return

        for contact in intel.contacts:
            val = contact.value.strip()
            if not val:
                continue
            if contact.contact_type == "email":
                k = val.lower()
                if k not in self._emails:
                    self._emails[k] = SummaryContactItem(
                        value=val,
                        label=contact.label,
                        source_url=canonical_url,
                    )
            elif contact.contact_type == "phone":
                k = re.sub(r"\s+", "", val)
                if k not in self._phones:
                    self._phones[k] = SummaryContactItem(
                        value=val,
                        label=contact.label,
                        source_url=canonical_url,
                    )
            elif contact.contact_type == "address":
                k = " ".join(val.split()).lower()
                if k not in self._addresses:
                    self._addresses[k] = SummaryAddressItem(
                        value=val,
                        source_url=canonical_url,
                    )

        for addr in intel.business_data.addresses:
            val = addr.formatted.strip()
            if val:
                k = " ".join(val.split()).lower()
                if k not in self._addresses:
                    self._addresses[k] = SummaryAddressItem(
                        value=val,
                        source_url=canonical_url,
                    )

        for social in intel.social_profiles:
            normalized = canonicalize_social_profile_url(
                social.url, base_url=canonical_url
            )
            if normalized is None:
                continue
            platform, norm_url = normalized
            if norm_url not in self._socials:
                self._socials[norm_url] = SummarySocialItem(
                    platform=platform,
                    url=norm_url,
                    source_url=canonical_url,
                )

        for asset in intel.brand_assets:
            if asset.asset_type == "logo" and asset.value.strip():
                if is_seed or self._logo_url is None:
                    self._logo_url = asset.value.strip()
                    break

    def build(self) -> CrawlSiteSummary:
        return CrawlSiteSummary(
            emails=list(self._emails.values()),
            phones=list(self._phones.values()),
            addresses=list(self._addresses.values()),
            social_profiles=list(self._socials.values()),
            important_pages={
                k: v for k, v in self._important_pages.items() if v
            },
            logo_url=self._logo_url,
            warnings=list(self._warnings),
        )


@dataclass
class _AimdThrottleState:
    """Adaptive concurrency controller using AIMD backoff and cooldowns."""

    max_concurrency: int
    current_concurrency: int
    consecutive_successes: int = 0
    throttle_events: int = 0
    http_429_count: int = 0
    http_503_count: int = 0
    cooldown_until: float = 0.0
    recent_timeouts: deque[bool] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.recent_timeouts is None:
            self.recent_timeouts = deque(maxlen=TIMEOUT_WINDOW_SIZE)

    def _halve(self, reason: str, *, crawl_id: str) -> None:
        prev = self.current_concurrency
        self.current_concurrency = max(1, self.current_concurrency // 2)
        self.consecutive_successes = 0
        self.throttle_events += 1
        logger.warning(
            "Crawler AIMD backoff triggered",
            extra={
                "crawl_id": crawl_id,
                "reason": reason,
                "prev_concurrency": prev,
                "new_concurrency": self.current_concurrency,
                "throttle_events": self.throttle_events,
            },
        )

    def on_http_throttle(
        self,
        *,
        status_code: int,
        crawl_id: str,
    ) -> None:
        if status_code == 429:
            self.http_429_count += 1
        elif status_code == 503:
            self.http_503_count += 1
        self._halve(f"HTTP {status_code}", crawl_id=crawl_id)

    def on_timeout(self, *, crawl_id: str) -> None:
        self.recent_timeouts.append(True)
        self.consecutive_successes = 0
        if sum(self.recent_timeouts) >= TIMEOUT_WINDOW_THRESHOLD:
            self.recent_timeouts.clear()
            self._halve(
                f"{TIMEOUT_WINDOW_THRESHOLD} timeouts in window",
                crawl_id=crawl_id,
            )

    def on_success(self, *, crawl_id: str) -> bool:
        """Record a non-timeout response and return True if concurrency increased."""
        self.recent_timeouts.append(False)
        self.consecutive_successes += 1
        if (
            self.consecutive_successes >= AIMD_RECOVERY_SUCCESS_STREAK
            and self.current_concurrency < self.max_concurrency
        ):
            prev = self.current_concurrency
            self.current_concurrency = min(
                self.max_concurrency, self.current_concurrency + 1
            )
            self.consecutive_successes = 0
            logger.info(
                "Crawler AIMD concurrency increased",
                extra={
                    "crawl_id": crawl_id,
                    "prev_concurrency": prev,
                    "new_concurrency": self.current_concurrency,
                },
            )
            return True
        return False


class WebsiteCrawler:
    """Data-collection-only multi-page website crawler bound to a single Project."""

    def __init__(
        self,
        *,
        website_store: WebsiteAnalysisStore,
        project_store: ProjectStore,
        web_fetcher: WebPageFetcher | None = None,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        time_fn: Callable[[], float] = time.monotonic,
        max_duration_seconds: float | None = None,
    ) -> None:
        self._website_store = website_store
        self._project_store = project_store
        self._fetcher = web_fetcher or WebPageFetcher(
            max_response_bytes=CRAWLER_MAX_RESPONSE_BYTES,
            read_timeout_seconds=CRAWLER_READ_TIMEOUT_SECONDS,
        )
        self._sleep = sleep_fn
        self._time = time_fn
        self._max_duration_override = max_duration_seconds

    async def _sleep_recorded(self, seconds: float, wait_acc: list[float]) -> None:
        if seconds <= 0:
            return
        t0 = self._time()
        await self._sleep(seconds)
        elapsed = self._time() - t0
        wait_acc[0] += elapsed if elapsed > 0 else seconds

    async def _fetch_robots(
        self,
        seed_url: str,
        *,
        is_own_site: bool,
        crawl_session: CrawlHttpSession,
    ) -> tuple[RobotFileParser | None, list[str], float]:
        """Fetch and parse /robots.txt through shared session. Returns (parser, sitemaps, delay)."""
        parsed = urlsplit(seed_url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        default_delay = OWN_SITE_DELAY_SECONDS if is_own_site else OTHER_SITE_DELAY_SECONDS
        delay = default_delay

        try:
            raw = await self._fetcher.fetch_raw(
                robots_url,
                allowed_content_types=_ROBOTS_CONTENT_TYPES,
                accept_header="text/plain,*/*;q=0.1",
                client=crawl_session.client,
                dns_resolver=crawl_session.dns_resolver,
            )
        except WebFetchHttpError as exc:
            if exc.status_code in {404, 410}:
                return None, [], delay
            logger.info(
                "robots.txt unavailable; allowing crawl with mode delay",
                extra={"robots_url": robots_url, "error": exc.message},
            )
            return None, [], delay
        except WebFetchError as exc:
            logger.info(
                "robots.txt fetch skipped due to fetch guard",
                extra={"robots_url": robots_url, "error": exc.message},
            )
            return None, [], delay

        text_content = raw.body_bytes.decode("utf-8", errors="replace")
        lines = text_content.splitlines()
        rp = RobotFileParser()
        rp.parse(lines)

        if not is_own_site:
            crawl_delay = rp.crawl_delay(self._fetcher.USER_AGENT)
            if crawl_delay is not None:
                try:
                    capped = min(float(crawl_delay), MAX_ROBOTS_CRAWL_DELAY_SECONDS)
                    delay = max(OTHER_SITE_DELAY_SECONDS, capped)
                except (TypeError, ValueError):
                    pass

        sitemap_urls: list[str] = []
        for line in lines:
            match = _SITEMAP_DIRECTIVE_RE.match(line)
            if match:
                cand = urljoin(robots_url, match.group(1).strip())
                if cand not in sitemap_urls:
                    sitemap_urls.append(cand)

        return rp, sitemap_urls, delay

    async def _discover_sitemaps(
        self,
        *,
        seed_url: str,
        robots_sitemaps: list[str],
        scope_policy: DomainScopePolicy,
        crawl_session: CrawlHttpSession,
    ) -> tuple[bool, list[tuple[str, str | None]]]:
        """Discover up to MAX_SITEMAP_URLS in-scope HTML URLs and lastmods from sitemaps."""
        parsed = urlsplit(seed_url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        candidates = (
            list(robots_sitemaps)
            if robots_sitemaps
            else [f"{origin}/sitemap.xml", f"{origin}/sitemap_index.xml"]
        )

        sitemap_found = False
        collected: list[tuple[str, str | None]] = []
        seen_collected: set[str] = set()
        seen_sitemaps: set[str] = set()

        async def _process_sitemap(sitemap_url: str, *, allow_index: bool) -> None:
            nonlocal sitemap_found
            if len(collected) >= MAX_SITEMAP_URLS:
                return
            if sitemap_url in seen_sitemaps or sitemap_url.lower().endswith(".gz"):
                return
            seen_sitemaps.add(sitemap_url)

            try:
                raw = await self._fetcher.fetch_raw(
                    sitemap_url,
                    allowed_content_types=_SITEMAP_CONTENT_TYPES,
                    accept_header="application/xml,text/xml,*/*;q=0.1",
                    client=crawl_session.client,
                    dns_resolver=crawl_session.dns_resolver,
                )
            except WebFetchError:
                return

            try:
                kind, entries = _parse_sitemap_entries(raw.body_bytes)
            except Exception:
                return

            if kind == "sitemapindex":
                sitemap_found = True
                if not allow_index:
                    return
                child_count = 0
                for child_url, _ in entries:
                    if child_count >= MAX_CHILD_SITEMAPS or len(collected) >= MAX_SITEMAP_URLS:
                        break
                    resolved_child = urljoin(sitemap_url, child_url)
                    if resolved_child.lower().endswith(".gz"):
                        continue
                    child_count += 1
                    await _process_sitemap(resolved_child, allow_index=False)
                return

            if kind == "urlset":
                sitemap_found = True
                for loc_url, lastmod_val in entries:
                    if len(collected) >= MAX_SITEMAP_URLS:
                        break
                    try:
                        parts = canonicalize_url_parts(loc_url, base_url=sitemap_url)
                    except UrlScopeError:
                        continue
                    if not scope_policy.is_hostname_in_scope(parts.hostname):
                        continue
                    if _is_non_html_url(parts.canonical_url):
                        continue
                    if parts.canonical_url not in seen_collected:
                        seen_collected.add(parts.canonical_url)
                        collected.append((parts.canonical_url, lastmod_val))

        for sm_url in candidates:
            if len(collected) >= MAX_SITEMAP_URLS:
                break
            await _process_sitemap(sm_url, allow_index=True)

        return sitemap_found, collected

    async def _fetch_page_with_retry(
        self,
        url: str,
        *,
        crawl_id: str,
        crawl_session: CrawlHttpSession,
        aimd: _AimdThrottleState,
        wait_acc: list[float],
        if_none_match: str | None = None,
        if_modified_since: str | None = None,
    ) -> RawFetchResult:
        """Fetch an HTML page via shared session with AIMD backoff and one retry."""
        for attempt in range(2):
            try:
                raw = await self._fetcher.fetch_raw(
                    url,
                    allowed_content_types=ALLOWED_CONTENT_TYPES,
                    client=crawl_session.client,
                    dns_resolver=crawl_session.dns_resolver,
                    if_none_match=if_none_match,
                    if_modified_since=if_modified_since,
                )
                aimd.on_success(crawl_id=crawl_id)
                return raw
            except WebFetchTimeoutError:
                aimd.on_timeout(crawl_id=crawl_id)
                if attempt == 0:
                    await self._sleep_recorded(RETRY_DELAY_SECONDS, wait_acc)
                    continue
                raise
            except WebFetchHttpError as exc:
                status_code = exc.status_code
                is_throttle = status_code in {429, 503}
                is_5xx = status_code is not None and 500 <= status_code < 600
                if is_throttle:
                    aimd.on_http_throttle(
                        status_code=status_code,  # type: ignore[arg-type]
                        crawl_id=crawl_id,
                    )
                if attempt == 0 and (is_5xx or status_code == 429):
                    retry_wait = (
                        min(exc.retry_after_seconds, MAX_RETRY_AFTER_SECONDS)
                        if exc.retry_after_seconds is not None
                        else RETRY_DELAY_SECONDS
                    )
                    if is_throttle and retry_wait > 0:
                        t_now = self._time()
                        aimd.cooldown_until = max(aimd.cooldown_until, t_now + retry_wait)
                        await self._sleep_recorded(retry_wait, wait_acc)
                        if self._time() <= t_now + 1e-6:
                            aimd.cooldown_until = 0.0
                    else:
                        await self._sleep_recorded(retry_wait, wait_acc)
                    continue
                raise

        raise WebFetchHttpError(f"Failed to fetch '{url}'.")

    async def run_crawl(
        self,
        *,
        crawl_id: str,
        project_id: str,
        max_pages: int = 25,
        max_depth: int = 3,
        mode: CrawlMode = "full",
        cancel_event: asyncio.Event | None = None,
    ) -> CrawlSessionDetail:
        """Execute a bounded, concurrent, SSRF-safe crawl for an active project."""
        project = self._project_store.get_project(project_id)
        if project is None:
            raise ValueError(f"Project '{project_id}' was not found.")

        bounded_max_pages = min(max(1, max_pages), MAX_CRAWL_PAGES_CAP)
        bounded_max_depth = min(max(1, max_depth), MAX_CRAWL_DEPTH_CAP)
        attempt_cap = bounded_max_pages * 3
        max_duration_seconds = (
            self._max_duration_override
            if self._max_duration_override is not None
            else (
                LARGE_CRAWL_DURATION_SECONDS
                if bounded_max_pages > 50
                else SHORT_CRAWL_DURATION_SECONDS
            )
        )

        is_own_site = bool(getattr(project, "is_own_site", False))
        max_concurrency = OWN_SITE_CONCURRENCY if is_own_site else OTHER_SITE_CONCURRENCY
        aimd = _AimdThrottleState(
            max_concurrency=max_concurrency,
            current_concurrency=max_concurrency,
        )

        start_time = self._time()
        self._website_store.update_crawl_session(
            crawl_id,
            status="running",
            current_concurrency=aimd.current_concurrency,
        )

        pages_crawled = 0
        pages_failed = 0
        pages_skipped = 0
        pages_unchanged = 0
        consecutive_failures = 0
        total_attempts = 0
        low_text_pages = 0
        total_bytes_fetched = 0
        sitemap_found = False
        urls_discovered = 0
        summary_acc = _SummaryAccumulator()

        wait_acc = [0.0]
        post_process_acc = [0.0]
        fetch_seconds = 0.0
        parse_seconds = 0.0
        db_write_seconds = 0.0

        prev_pages_map = (
            self._website_store.get_latest_completed_crawl_pages(project_id)
            if mode == "changed_only"
            else {}
        )

        write_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        executor = ThreadPoolExecutor(
            max_workers=PARSE_THREAD_POOL_WORKERS,
            thread_name_prefix="crawl-parse",
        )

        def _build_timings_dict() -> dict[str, Any]:
            total_elapsed = max(0.001, self._time() - start_time)
            processed_total = pages_crawled + pages_unchanged
            ppm = round((processed_total / total_elapsed) * 60.0, 2)
            return CrawlTimings(
                total_seconds=round(total_elapsed, 3),
                wait_seconds=round(wait_acc[0], 3),
                fetch_seconds=round(fetch_seconds, 3),
                parse_seconds=round(parse_seconds, 3),
                db_write_seconds=round(db_write_seconds, 3),
                pages_per_minute=ppm,
                throttle_events=aimd.throttle_events,
                http_429_count=aimd.http_429_count,
                http_503_count=aimd.http_503_count,
                workers=max_concurrency,
                post_process_seconds=round(post_process_acc[0], 3),
            ).model_dump(mode="json")

        def _session_snapshot() -> dict[str, Any]:
            return {
                "sitemap_found": sitemap_found,
                "urls_discovered": urls_discovered,
                "pages_crawled": pages_crawled,
                "pages_failed": pages_failed,
                "pages_skipped": pages_skipped,
                "pages_unchanged": pages_unchanged,
                "total_bytes_fetched": total_bytes_fetched,
                "current_concurrency": aimd.current_concurrency,
                "timings_json": json.dumps(_build_timings_dict(), separators=(",", ":")),
            }

        async def _writer_loop() -> None:
            nonlocal db_write_seconds
            pending: list[dict[str, Any]] = []
            last_flush = self._time()
            stop_requested = False

            while not stop_requested:
                timeout_remaining = max(
                    0.05, PROGRESS_FLUSH_INTERVAL_SECONDS - (self._time() - last_flush)
                )
                try:
                    msg = await asyncio.wait_for(
                        write_queue.get(), timeout=timeout_remaining
                    )
                    if msg is None:
                        stop_requested = True
                    else:
                        pending.append(msg)
                        while len(pending) < DB_BATCH_SIZE and not write_queue.empty():
                            nxt = write_queue.get_nowait()
                            if nxt is None:
                                stop_requested = True
                                break
                            pending.append(nxt)
                except asyncio.TimeoutError:
                    pass

                now_w = self._time()
                should_flush = (
                    len(pending) >= DB_BATCH_SIZE
                    or (now_w - last_flush) >= PROGRESS_FLUSH_INTERVAL_SECONDS
                    or (stop_requested and len(pending) > 0)
                )
                if should_flush:
                    t_db = self._time()
                    self._website_store.save_crawled_pages_batch(
                        crawl_id,
                        pending,
                        session_updates=_session_snapshot(),
                    )
                    db_write_seconds += max(0.0, self._time() - t_db)
                    pending.clear()
                    last_flush = self._time()

            if pending:
                t_db = self._time()
                self._website_store.save_crawled_pages_batch(
                    crawl_id,
                    pending,
                    session_updates=_session_snapshot(),
                )
                db_write_seconds += max(0.0, self._time() - t_db)
                pending.clear()

        writer_task: asyncio.Task[None] = asyncio.create_task(_writer_loop())
        loop = asyncio.get_running_loop()

        try:
            async with self._fetcher.open_crawl_session(
                max_connections=max_concurrency
            ) as crawl_session:
                seed_parts = canonicalize_url_parts(project.website_url)
                seed_url = seed_parts.canonical_url
                scope_policy = DomainScopePolicy.from_seed_url(
                    seed_url,
                    allow_www_alias=True,
                    include_subdomains=False,
                )

                t0 = self._time()
                rp, robots_sitemaps, delay_seconds = await self._fetch_robots(
                    seed_url,
                    is_own_site=is_own_site,
                    crawl_session=crawl_session,
                )
                fetch_seconds += max(0.0, self._time() - t0)

                if cancel_event is not None and cancel_event.is_set():
                    await write_queue.put(None)
                    await writer_task
                    return self._finalize_crawl(
                        crawl_id=crawl_id,
                        project_id=project_id,
                        status="cancelled",
                        sitemap_found=sitemap_found,
                        urls_discovered=urls_discovered,
                        pages_crawled=pages_crawled,
                        pages_failed=pages_failed,
                        pages_skipped=pages_skipped,
                        pages_unchanged=pages_unchanged,
                        current_concurrency=aimd.current_concurrency,
                        total_bytes_fetched=total_bytes_fetched,
                        summary_acc=summary_acc,
                        low_text_pages=low_text_pages,
                        error="Crawl cancelled by user.",
                        timings=CrawlTimings(**_build_timings_dict()),
                    )

                t0 = self._time()
                sitemap_found, sitemap_entries = await self._discover_sitemaps(
                    seed_url=seed_url,
                    robots_sitemaps=robots_sitemaps,
                    scope_policy=scope_policy,
                    crawl_session=crawl_session,
                )
                fetch_seconds += max(0.0, self._time() - t0)

                sitemap_urls_set = {u for u, _ in sitemap_entries}
                sitemap_lastmods = {u: lm for u, lm in sitemap_entries if lm}
                sitemap_first_mode = bounded_max_pages > 50 and sitemap_found

                queue: list[_CrawlQueueItem] = []
                seen_urls: set[str] = set()
                seen_hashes: set[str] = set()
                seq_counter = 0

                def _enqueue(
                    candidate_url: str,
                    *,
                    depth: int,
                    source: CrawlDiscoverySource,
                    link_text: str = "",
                    from_home_chrome: bool = False,
                    filter_robots: bool = False,
                ) -> None:
                    nonlocal seq_counter, urls_discovered
                    if depth > bounded_max_depth:
                        return
                    try:
                        parts = canonicalize_url_parts(candidate_url)
                    except UrlScopeError:
                        return
                    if not scope_policy.is_hostname_in_scope(parts.hostname):
                        return
                    if _is_non_html_url(parts.canonical_url):
                        return
                    if filter_robots and rp is not None:
                        if not rp.can_fetch(self._fetcher.USER_AGENT, parts.canonical_url):
                            return
                    if parts.canonical_url in seen_urls:
                        return
                    seen_urls.add(parts.canonical_url)

                    tier, sub_rank = _compute_queue_priority(
                        parts.canonical_url,
                        depth=depth,
                        from_home_chrome=from_home_chrome,
                        link_text=link_text,
                    )
                    seq_counter += 1
                    urls_discovered += 1
                    heapq.heappush(
                        queue,
                        _CrawlQueueItem(
                            tier=tier,
                            sub_rank=sub_rank,
                            depth=depth,
                            path_len=len(urlsplit(parts.canonical_url).path) if tier == 3 else 0,
                            seq=seq_counter,
                            url=parts.canonical_url,
                            discovery_source=source,
                            link_text=link_text,
                        ),
                    )

                def _enqueue_sitemaps_now() -> None:
                    for sm_url, _ in sitemap_entries:
                        _enqueue(
                            sm_url,
                            depth=1,
                            source="sitemap",
                            filter_robots=sitemap_first_mode,
                        )

                def _enqueue_discovered_links(
                    item: _CrawlQueueItem,
                    *,
                    fetched_result: WebFetchResult,
                    chrome_links: list[Any],
                    follow_links: bool = True,
                ) -> None:
                    if not follow_links:
                        if item.depth == 0:
                            _enqueue_sitemaps_now()
                        return
                    if item.depth == 0:
                        for link in chrome_links:
                            _enqueue(
                                link.url,
                                depth=1,
                                source="link",
                                link_text=link.text,
                                from_home_chrome=True,
                            )
                        _enqueue_sitemaps_now()
                        if item.depth < bounded_max_depth:
                            for link in fetched_result.internal_links:
                                _enqueue(
                                    link.url,
                                    depth=1,
                                    source="link",
                                    link_text=link.text,
                                    from_home_chrome=False,
                                )
                        return

                    if item.depth >= bounded_max_depth:
                        return

                    allow_all = (not sitemap_first_mode) or item.tier <= 1
                    for link in fetched_result.internal_links:
                        if not allow_all:
                            try:
                                link_canon = canonicalize_url_parts(link.url).canonical_url
                            except UrlScopeError:
                                continue
                            if link_canon in sitemap_urls_set:
                                continue
                        _enqueue(
                            link.url,
                            depth=item.depth + 1,
                            source="link",
                            link_text=link.text,
                        )

                def _record_unchanged_from_prev(
                    item: _CrawlQueueItem,
                    prev_row: Any,
                    *,
                    http_status_override: int | None = None,
                    etag_override: str | None = None,
                    last_mod_override: str | None = None,
                    curr_lastmod: str | None = None,
                ) -> None:
                    nonlocal pages_unchanged, consecutive_failures, parse_seconds
                    consecutive_failures = 0
                    pages_unchanged += 1
                    if prev_row.content_hash:
                        seen_hashes.add(prev_row.content_hash)

                    write_queue.put_nowait(
                        {
                            "crawl_id": crawl_id,
                            "project_id": project_id,
                            "requested_url": item.url,
                            "canonical_url": item.url,
                            "final_url": prev_row.final_url or item.url,
                            "depth": item.depth,
                            "discovery_source": item.discovery_source,
                            "http_status": http_status_override or prev_row.http_status,
                            "fetch_status": "unchanged",
                            "page_title": prev_row.page_title,
                            "meta_description": prev_row.meta_description,
                            "word_count": prev_row.word_count,
                            "language": prev_row.language,
                            "page_text": prev_row.page_text,
                            "extracted_json": prev_row.extracted_data_json,
                            "seo_json": prev_row.seo_metrics_json,
                            "content_hash": prev_row.content_hash,
                            "etag": etag_override or prev_row.etag,
                            "last_modified": last_mod_override or prev_row.last_modified,
                            "sitemap_lastmod": curr_lastmod or prev_row.sitemap_lastmod,
                            "main_text": getattr(prev_row, "main_text", None),
                            "main_word_count": getattr(prev_row, "main_word_count", 0) or 0,
                            "canonical_url_declared": getattr(
                                prev_row, "canonical_url_declared", None
                            ),
                            "robots_meta": getattr(prev_row, "robots_meta", None),
                            "noindex": bool(getattr(prev_row, "noindex", False)),
                            "nofollow": bool(getattr(prev_row, "nofollow", False)),
                            "links_json": getattr(prev_row, "links_json", None),
                            "images_json": getattr(prev_row, "images_json", None),
                            "head_assets_json": getattr(prev_row, "head_assets_json", None),
                            "page_type": classify_important_page(item.url, item.link_text),
                        }
                    )

                    if prev_row.extracted_data_json:
                        t_p = self._time()
                        try:
                            cached_fetched = WebFetchResult.model_validate(
                                json.loads(prev_row.extracted_data_json)
                            )
                        except Exception:
                            cached_fetched = None
                        parse_seconds += max(0.0, self._time() - t_p)
                        if cached_fetched is not None:
                            page_type = classify_important_page(item.url, item.link_text)
                            summary_acc.observe_page(
                                canonical_url=item.url,
                                page_type=page_type,
                                fetched=cached_fetched,
                                is_seed=(item.depth == 0),
                            )
                            _enqueue_discovered_links(
                                item,
                                fetched_result=cached_fetched,
                                chrome_links=(
                                    cached_fetched.navigation_links
                                    if item.depth == 0
                                    else []
                                ),
                            )
                    elif item.depth == 0:
                        _enqueue_sitemaps_now()

                stop_reason: str | None = None
                final_status = "completed"

                # 1. Process Seed (depth=0) FIRST before starting parallel workers
                seed_item = _CrawlQueueItem(
                    tier=0,
                    sub_rank=0,
                    depth=0,
                    path_len=0,
                    seq=0,
                    url=seed_url,
                    discovery_source="seed",
                    link_text="home",
                )
                seen_urls.add(seed_url)
                urls_discovered += 1

                if rp is not None and not rp.can_fetch(self._fetcher.USER_AGENT, seed_url):
                    pages_skipped += 1
                    write_queue.put_nowait(
                        {
                            "crawl_id": crawl_id,
                            "project_id": project_id,
                            "requested_url": seed_url,
                            "canonical_url": seed_url,
                            "depth": 0,
                            "discovery_source": "seed",
                            "fetch_status": "skipped",
                            "error": "robots_disallowed",
                        }
                    )
                    _enqueue_sitemaps_now()
                else:
                    prev_seed = prev_pages_map.get(seed_url)
                    curr_seed_lm = sitemap_lastmods.get(seed_url)
                    if (
                        mode == "changed_only"
                        and prev_seed is not None
                        and curr_seed_lm is not None
                        and prev_seed.sitemap_lastmod is not None
                        and curr_seed_lm == prev_seed.sitemap_lastmod
                    ):
                        _record_unchanged_from_prev(
                            seed_item,
                            prev_seed,
                            curr_lastmod=curr_seed_lm,
                        )
                    else:
                        total_attempts += 1
                        if_none_match = prev_seed.etag if prev_seed is not None else None
                        if_mod_since = (
                            prev_seed.last_modified if prev_seed is not None else None
                        )
                        t_f = self._time()
                        try:
                            seed_raw = await self._fetch_page_with_retry(
                                seed_url,
                                crawl_id=crawl_id,
                                crawl_session=crawl_session,
                                aimd=aimd,
                                wait_acc=wait_acc,
                                if_none_match=if_none_match,
                                if_modified_since=if_mod_since,
                            )
                            fetch_seconds += max(0.0, self._time() - t_f)
                        except WebFetchContentTypeError as exc:
                            fetch_seconds += max(0.0, self._time() - t_f)
                            pages_skipped += 1
                            write_queue.put_nowait(
                                {
                                    "crawl_id": crawl_id,
                                    "project_id": project_id,
                                    "requested_url": seed_url,
                                    "canonical_url": seed_url,
                                    "depth": 0,
                                    "discovery_source": "seed",
                                    "fetch_status": "skipped",
                                    "error": exc.message,
                                }
                            )
                            final_status = "failed"
                            stop_reason = f"Seed page failed: {exc.message}"
                        except WebFetchError as exc:
                            fetch_seconds += max(0.0, self._time() - t_f)
                            pages_failed += 1
                            consecutive_failures += 1
                            http_stat = (
                                exc.status_code
                                if isinstance(exc, WebFetchHttpError)
                                else None
                            )
                            write_queue.put_nowait(
                                {
                                    "crawl_id": crawl_id,
                                    "project_id": project_id,
                                    "requested_url": seed_url,
                                    "canonical_url": seed_url,
                                    "depth": 0,
                                    "discovery_source": "seed",
                                    "http_status": http_stat,
                                    "fetch_status": "failed",
                                    "error": exc.message,
                                }
                            )
                            final_status = "failed"
                            stop_reason = f"Seed page fetch failed: {exc.message}"
                        else:
                            if seed_raw.not_modified and prev_seed is not None:
                                _record_unchanged_from_prev(
                                    seed_item,
                                    prev_seed,
                                    http_status_override=304,
                                    etag_override=seed_raw.etag,
                                    last_mod_override=seed_raw.last_modified,
                                    curr_lastmod=curr_seed_lm,
                                )
                            else:
                                total_bytes_fetched += len(seed_raw.body_bytes)
                                t_p = self._time()
                                parsed_seed = await loop.run_in_executor(
                                    executor,
                                    lambda: _parse_and_prepare_page(
                                        seed_raw.body_bytes,
                                        requested_url=seed_raw.requested_url,
                                        final_url=seed_raw.final_url,
                                        http_status=seed_raw.http_status,
                                        x_robots_tag=seed_raw.x_robots_tag,
                                    ),
                                )
                                parse_seconds += max(0.0, self._time() - t_p)
                                fetched_res: WebFetchResult = parsed_seed["fetched_result"]
                                page_text: str = parsed_seed["page_text"]
                                word_count: int = parsed_seed["word_count"]
                                content_hash: str = parsed_seed["content_hash"]

                                seen_hashes.add(content_hash)
                                pages_crawled += 1
                                if word_count < LOW_WORD_COUNT_THRESHOLD:
                                    low_text_pages += 1

                                page_type = classify_important_page(seed_url, "home")
                                summary_acc.observe_page(
                                    canonical_url=seed_url,
                                    page_type=page_type,
                                    fetched=fetched_res,
                                    is_seed=True,
                                )
                                write_queue.put_nowait(
                                    {
                                        "crawl_id": crawl_id,
                                        "project_id": project_id,
                                        "requested_url": seed_url,
                                        "canonical_url": seed_url,
                                        "final_url": fetched_res.final_url,
                                        "depth": 0,
                                        "discovery_source": "seed",
                                        "http_status": fetched_res.http_status,
                                        "fetch_status": "success",
                                        "page_title": fetched_res.page_title,
                                        "meta_description": fetched_res.meta_description,
                                        "word_count": word_count,
                                        "language": parsed_seed["language"],
                                        "page_text": page_text,
                                        "extracted_json": parsed_seed["extracted_json"],
                                        "seo_json": parsed_seed["seo_json"],
                                        "content_hash": content_hash,
                                        "etag": seed_raw.etag,
                                        "last_modified": seed_raw.last_modified,
                                        "sitemap_lastmod": curr_seed_lm,
                                        **_enrichment_fields(parsed_seed, page_type),
                                    }
                                )
                                _enqueue_discovered_links(
                                    seed_item,
                                    fetched_result=fetched_res,
                                    chrome_links=parsed_seed["chrome_links"],
                                    follow_links=is_own_site or not parsed_seed["nofollow"],
                                )

                self._website_store.update_crawl_session(
                    crawl_id,
                    sitemap_found=sitemap_found,
                    urls_discovered=urls_discovered,
                    pages_crawled=pages_crawled,
                    pages_failed=pages_failed,
                    pages_skipped=pages_skipped,
                    pages_unchanged=pages_unchanged,
                    current_concurrency=aimd.current_concurrency,
                )

                # 2. Run concurrent worker pool if seed did not fatally fail
                if stop_reason is None and (pages_crawled + pages_unchanged) < bounded_max_pages:
                    cond = asyncio.Condition()
                    inflight_fetches = 0
                    made_worker_request = False

                    def _covered() -> int:
                        return pages_crawled + pages_unchanged

                    def _check_global_stop() -> bool:
                        nonlocal stop_reason, final_status
                        if stop_reason is not None:
                            return True
                        if cancel_event is not None and cancel_event.is_set():
                            final_status = "cancelled"
                            stop_reason = "Crawl cancelled by user."
                            return True
                        if (self._time() - start_time) >= max_duration_seconds:
                            stop_reason = (
                                f"Stopped after reaching crawl time limit "
                                f"({int(max_duration_seconds)}s)."
                            )
                            return True
                        if _covered() >= bounded_max_pages:
                            return True
                        if _covered() == 0 and consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
                            final_status = "failed"
                            stop_reason = (
                                f"Stopped after {consecutive_failures} consecutive failures "
                                "with 0 pages crawled."
                            )
                            return True
                        if total_attempts >= attempt_cap and inflight_fetches == 0:
                            stop_reason = (
                                f"Stopped after reaching maximum fetch attempt cap "
                                f"({attempt_cap})."
                            )
                            if _covered() == 0:
                                final_status = "failed"
                            return True
                        return False

                    async def _worker() -> None:
                        nonlocal inflight_fetches, made_worker_request, total_attempts
                        nonlocal pages_crawled, pages_failed, pages_skipped
                        nonlocal consecutive_failures, low_text_pages
                        nonlocal total_bytes_fetched, fetch_seconds, parse_seconds
                        nonlocal stop_reason, final_status

                        while True:
                            async with cond:
                                while True:
                                    if _check_global_stop():
                                        return
                                    if not queue and inflight_fetches == 0:
                                        return

                                    rem_budget = bounded_max_pages - _covered()
                                    rem_attempts = attempt_cap - total_attempts
                                    max_allowed = min(
                                        aimd.current_concurrency,
                                        rem_budget,
                                        rem_attempts,
                                    )
                                    if _covered() == 0:
                                        rem_fail_budget = (
                                            MAX_CONSECUTIVE_FAILURES - consecutive_failures
                                        )
                                        max_allowed = min(max_allowed, rem_fail_budget)

                                    if queue and max_allowed > 0 and inflight_fetches < max_allowed:
                                        item = heapq.heappop(queue)
                                        break

                                    await cond.wait()

                                # Handle robots disallow synchronously without occupying a network slot
                                if rp is not None and not rp.can_fetch(
                                    self._fetcher.USER_AGENT, item.url
                                ):
                                    pages_skipped += 1
                                    write_queue.put_nowait(
                                        {
                                            "crawl_id": crawl_id,
                                            "project_id": project_id,
                                            "requested_url": item.url,
                                            "canonical_url": item.url,
                                            "depth": item.depth,
                                            "discovery_source": item.discovery_source,
                                            "fetch_status": "skipped",
                                            "error": "robots_disallowed",
                                        }
                                    )
                                    cond.notify_all()
                                    continue

                                # Handle sitemap lastmod shortcut without hitting the network
                                prev_row = prev_pages_map.get(item.url)
                                curr_lm = sitemap_lastmods.get(item.url)
                                if (
                                    mode == "changed_only"
                                    and prev_row is not None
                                    and curr_lm is not None
                                    and prev_row.sitemap_lastmod is not None
                                    and curr_lm == prev_row.sitemap_lastmod
                                ):
                                    _record_unchanged_from_prev(
                                        item,
                                        prev_row,
                                        curr_lastmod=curr_lm,
                                    )
                                    cond.notify_all()
                                    continue

                                # Reserve fetch slot & attempt counter atomically before any await
                                if _covered() >= bounded_max_pages or total_attempts >= attempt_cap:
                                    cond.notify_all()
                                    continue

                                inflight_fetches += 1
                                total_attempts += 1
                                should_delay_before = made_worker_request or (
                                    pages_crawled + pages_failed + pages_skipped + pages_unchanged
                                    > 0
                                )
                                made_worker_request = True

                            # Outside coordinator lock: politeness delay & cooldown
                            try:
                                if cancel_event is not None and cancel_event.is_set():
                                    async with cond:
                                        final_status = "cancelled"
                                        stop_reason = "Crawl cancelled by user."
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                    return

                                cooldown_rem = aimd.cooldown_until - self._time()
                                step_wait = max(
                                    delay_seconds if should_delay_before else 0.0,
                                    cooldown_rem if cooldown_rem > 0 else 0.0,
                                )
                                if step_wait > 0:
                                    await self._sleep_recorded(step_wait, wait_acc)

                                if cancel_event is not None and cancel_event.is_set():
                                    async with cond:
                                        final_status = "cancelled"
                                        stop_reason = "Crawl cancelled by user."
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                    return

                                cond_etag = prev_row.etag if prev_row is not None else None
                                cond_mod = prev_row.last_modified if prev_row is not None else None

                                t_f = self._time()
                                try:
                                    raw = await self._fetch_page_with_retry(
                                        item.url,
                                        crawl_id=crawl_id,
                                        crawl_session=crawl_session,
                                        aimd=aimd,
                                        wait_acc=wait_acc,
                                        if_none_match=cond_etag,
                                        if_modified_since=cond_mod,
                                    )
                                    fetch_dur = max(0.0, self._time() - t_f)
                                except WebFetchContentTypeError as exc:
                                    fetch_dur = max(0.0, self._time() - t_f)
                                    async with cond:
                                        fetch_seconds += fetch_dur
                                        pages_skipped += 1
                                        write_queue.put_nowait(
                                            {
                                                "crawl_id": crawl_id,
                                                "project_id": project_id,
                                                "requested_url": item.url,
                                                "canonical_url": item.url,
                                                "depth": item.depth,
                                                "discovery_source": item.discovery_source,
                                                "fetch_status": "skipped",
                                                "error": exc.message,
                                            }
                                        )
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                    continue
                                except WebFetchError as exc:
                                    fetch_dur = max(0.0, self._time() - t_f)
                                    http_stat = (
                                        exc.status_code
                                        if isinstance(exc, WebFetchHttpError)
                                        else None
                                    )
                                    async with cond:
                                        fetch_seconds += fetch_dur
                                        pages_failed += 1
                                        consecutive_failures += 1
                                        write_queue.put_nowait(
                                            {
                                                "crawl_id": crawl_id,
                                                "project_id": project_id,
                                                "requested_url": item.url,
                                                "canonical_url": item.url,
                                                "depth": item.depth,
                                                "discovery_source": item.discovery_source,
                                                "http_status": http_stat,
                                                "fetch_status": "failed",
                                                "error": exc.message,
                                            }
                                        )
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                    continue

                                # Handle HTTP 304 Not Modified in changed_only mode
                                if raw.not_modified and prev_row is not None:
                                    async with cond:
                                        fetch_seconds += fetch_dur
                                        _record_unchanged_from_prev(
                                            item,
                                            prev_row,
                                            http_status_override=304,
                                            etag_override=raw.etag,
                                            last_mod_override=raw.last_modified,
                                            curr_lastmod=curr_lm,
                                        )
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                    continue

                                # Offload CPU-heavy HTML parsing, SEO & JSON serialization to ThreadPoolExecutor
                                t_p = self._time()
                                parsed = await loop.run_in_executor(
                                    executor,
                                    lambda b=raw.body_bytes, ru=raw.requested_url, fu=raw.final_url, hs=raw.http_status, xr=raw.x_robots_tag: _parse_and_prepare_page(
                                        b,
                                        requested_url=ru,
                                        final_url=fu,
                                        http_status=hs,
                                        x_robots_tag=xr,
                                    ),
                                )
                                parse_dur = max(0.0, self._time() - t_p)

                                async with cond:
                                    fetch_seconds += fetch_dur
                                    parse_seconds += parse_dur
                                    consecutive_failures = 0
                                    total_bytes_fetched += len(raw.body_bytes)

                                    fetched_result: WebFetchResult = parsed["fetched_result"]
                                    page_text_val: str = parsed["page_text"]
                                    word_count_val: int = parsed["word_count"]
                                    content_hash_val: str = parsed["content_hash"]

                                    canonical_target = _canonical_duplicate_target(
                                        item.url,
                                        fetched_result.final_url,
                                        parsed.get("canonical_declared"),
                                        scope_policy,
                                    )
                                    if canonical_target is not None:
                                        write_queue.put_nowait(
                                            {
                                                "crawl_id": crawl_id,
                                                "project_id": project_id,
                                                "requested_url": item.url,
                                                "canonical_url": item.url,
                                                "final_url": fetched_result.final_url,
                                                "depth": item.depth,
                                                "discovery_source": item.discovery_source,
                                                "http_status": fetched_result.http_status,
                                                "fetch_status": "canonical_duplicate",
                                                "error": f"canonical: {canonical_target}"[:1000],
                                                "page_title": fetched_result.page_title,
                                                "meta_description": fetched_result.meta_description,
                                                "word_count": word_count_val,
                                                "language": parsed["language"],
                                                "content_hash": content_hash_val,
                                                "etag": raw.etag,
                                                "last_modified": raw.last_modified,
                                                "sitemap_lastmod": curr_lm,
                                                "canonical_url_declared": canonical_target,
                                                "robots_meta": parsed.get("robots_meta"),
                                                "noindex": bool(parsed.get("noindex")),
                                                "nofollow": bool(parsed.get("nofollow")),
                                            }
                                        )
                                        _enqueue(
                                            canonical_target,
                                            depth=item.depth,
                                            source="link",
                                            link_text=item.link_text,
                                        )
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                        continue

                                    if content_hash_val in seen_hashes:
                                        write_queue.put_nowait(
                                            {
                                                "crawl_id": crawl_id,
                                                "project_id": project_id,
                                                "requested_url": item.url,
                                                "canonical_url": item.url,
                                                "final_url": fetched_result.final_url,
                                                "depth": item.depth,
                                                "discovery_source": item.discovery_source,
                                                "http_status": fetched_result.http_status,
                                                "fetch_status": "duplicate",
                                                "error": "duplicate_content",
                                                "page_title": fetched_result.page_title,
                                                "meta_description": fetched_result.meta_description,
                                                "word_count": word_count_val,
                                                "language": parsed["language"],
                                                "page_text": page_text_val,
                                                "extracted_json": parsed["extracted_json"],
                                                "seo_json": parsed["seo_json"],
                                                "content_hash": content_hash_val,
                                                "etag": raw.etag,
                                                "last_modified": raw.last_modified,
                                                "sitemap_lastmod": curr_lm,
                                                **_enrichment_fields(parsed, None),
                                            }
                                        )
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                        continue

                                    if _covered() >= bounded_max_pages:
                                        inflight_fetches -= 1
                                        cond.notify_all()
                                        continue

                                    seen_hashes.add(content_hash_val)
                                    pages_crawled += 1
                                    if word_count_val < LOW_WORD_COUNT_THRESHOLD:
                                        low_text_pages += 1

                                    page_type = classify_important_page(item.url, item.link_text)
                                    summary_acc.observe_page(
                                        canonical_url=item.url,
                                        page_type=page_type,
                                        fetched=fetched_result,
                                        is_seed=False,
                                    )
                                    write_queue.put_nowait(
                                        {
                                            "crawl_id": crawl_id,
                                            "project_id": project_id,
                                            "requested_url": item.url,
                                            "canonical_url": item.url,
                                            "final_url": fetched_result.final_url,
                                            "depth": item.depth,
                                            "discovery_source": item.discovery_source,
                                            "http_status": fetched_result.http_status,
                                            "fetch_status": "success",
                                            "page_title": fetched_result.page_title,
                                            "meta_description": fetched_result.meta_description,
                                            "word_count": word_count_val,
                                            "language": parsed["language"],
                                            "page_text": page_text_val,
                                            "extracted_json": parsed["extracted_json"],
                                            "seo_json": parsed["seo_json"],
                                            "content_hash": content_hash_val,
                                            "etag": raw.etag,
                                            "last_modified": raw.last_modified,
                                            "sitemap_lastmod": curr_lm,
                                            **_enrichment_fields(parsed, page_type),
                                        }
                                    )
                                    _enqueue_discovered_links(
                                        item,
                                        fetched_result=fetched_result,
                                        chrome_links=[],
                                        follow_links=is_own_site or not parsed["nofollow"],
                                    )
                                    inflight_fetches -= 1
                                    cond.notify_all()
                            except BaseException:
                                async with cond:
                                    if inflight_fetches > 0:
                                        inflight_fetches -= 1
                                    cond.notify_all()
                                raise

                    workers = [
                        asyncio.create_task(_worker()) for _ in range(max_concurrency)
                    ]
                    try:
                        await asyncio.gather(*workers)
                    finally:
                        for w in workers:
                            if not w.done():
                                w.cancel()
                        await asyncio.gather(*workers, return_exceptions=True)

                # Flush all remaining queued pages cleanly through single writer task
                await write_queue.put(None)
                await writer_task

                if final_status == "completed" and not (
                    cancel_event is not None and cancel_event.is_set()
                ):
                    t_post = self._time()
                    try:
                        await self._post_crawl_quality(
                            crawl_id=crawl_id,
                            crawl_session=crawl_session,
                            concurrency=max(1, aimd.current_concurrency),
                            delay_seconds=delay_seconds,
                            sitemap_urls=sitemap_urls_set,
                            robots=rp,
                            cancel_event=cancel_event,
                        )
                    except Exception as exc:  # never fail a finished crawl on analysis
                        logger.warning(
                            "Post-crawl data quality analysis failed",
                            extra={"crawl_id": crawl_id, "error": str(exc)},
                        )
                        summary_acc.add_warning(
                            f"Post-crawl link/content analysis failed: {exc}"[:300]
                        )
                    try:
                        await loop.run_in_executor(
                            executor,
                            lambda: run_crawl_analysis(self._website_store, crawl_id),
                        )
                    except Exception as exc:  # never fail a finished crawl on analysis
                        logger.warning(
                            "Post-crawl brand/tech/keyword analysis failed",
                            extra={"crawl_id": crawl_id, "error": str(exc)},
                        )
                        summary_acc.add_warning(
                            f"Brand kit / tech / keyword analysis failed: {exc}"[:300]
                        )
                    post_process_acc[0] += max(0.0, self._time() - t_post)

                return self._finalize_crawl(
                    crawl_id=crawl_id,
                    project_id=project_id,
                    status=final_status,
                    sitemap_found=sitemap_found,
                    urls_discovered=urls_discovered,
                    pages_crawled=pages_crawled,
                    pages_failed=pages_failed,
                    pages_skipped=pages_skipped,
                    pages_unchanged=pages_unchanged,
                    current_concurrency=aimd.current_concurrency,
                    total_bytes_fetched=total_bytes_fetched,
                    summary_acc=summary_acc,
                    low_text_pages=low_text_pages,
                    error=stop_reason,
                    timings=CrawlTimings(**_build_timings_dict()),
                )
        except asyncio.CancelledError:
            await self._drain_writer_on_abort(
                crawl_id=crawl_id,
                write_queue=write_queue,
                writer_task=writer_task,
                session_snapshot=_session_snapshot(),
            )
            return self._finalize_crawl(
                crawl_id=crawl_id,
                project_id=project_id,
                status="cancelled",
                sitemap_found=sitemap_found,
                urls_discovered=urls_discovered,
                pages_crawled=pages_crawled,
                pages_failed=pages_failed,
                pages_skipped=pages_skipped,
                pages_unchanged=pages_unchanged,
                current_concurrency=aimd.current_concurrency,
                total_bytes_fetched=total_bytes_fetched,
                summary_acc=summary_acc,
                low_text_pages=low_text_pages,
                error="Crawl cancelled.",
                timings=CrawlTimings(**_build_timings_dict()),
            )
        except Exception as exc:
            logger.exception(
                "Website crawl failed unexpectedly",
                extra={"crawl_id": crawl_id, "project_id": project_id, "error": str(exc)},
            )
            await self._drain_writer_on_abort(
                crawl_id=crawl_id,
                write_queue=write_queue,
                writer_task=writer_task,
                session_snapshot=_session_snapshot(),
            )
            return self._finalize_crawl(
                crawl_id=crawl_id,
                project_id=project_id,
                status="failed",
                sitemap_found=sitemap_found,
                urls_discovered=urls_discovered,
                pages_crawled=pages_crawled,
                pages_failed=pages_failed,
                pages_skipped=pages_skipped,
                pages_unchanged=pages_unchanged,
                current_concurrency=aimd.current_concurrency,
                total_bytes_fetched=total_bytes_fetched,
                summary_acc=summary_acc,
                low_text_pages=low_text_pages,
                error=str(exc) or "Crawl failed.",
                timings=CrawlTimings(**_build_timings_dict()),
            )
        finally:
            executor.shutdown(wait=False)

    async def _post_crawl_quality(
        self,
        *,
        crawl_id: str,
        crawl_session: CrawlHttpSession,
        concurrency: int,
        delay_seconds: float,
        sitemap_urls: set[str],
        robots: RobotFileParser | None,
        cancel_event: asyncio.Event | None,
    ) -> None:
        """Boilerplate removal, link graph, orphan detection and broken internal link checks."""
        store = self._website_store

        # 1. Site-level boilerplate removal on main_text.
        texts = store.load_main_texts(crawl_id)
        boilerplate = find_boilerplate_lines(list(texts.values()))
        if boilerplate:
            updates = {
                pid: strip_boilerplate(txt, boilerplate)
                for pid, txt in texts.items()
                if txt
            }
            changed = {pid: t for pid, t in updates.items() if t != texts.get(pid)}
            store.update_main_texts(crawl_id, changed)

        # 2. Link graph.
        pages, links = store.get_crawl_link_graph_inputs(crawl_id)
        ok_pages = [p for p in pages if p["fetch_status"] in ("success", "unchanged")]
        page_by_key: dict[str, dict[str, Any]] = {}
        for p in ok_pages:
            page_by_key.setdefault(_loose_url_key(p["canonical_url"]), p)
            if p.get("final_url"):
                page_by_key.setdefault(_loose_url_key(p["final_url"]), p)
        known_keys: set[str] = set()
        for p in pages:
            known_keys.add(_loose_url_key(p["canonical_url"]))
            if p.get("final_url"):
                known_keys.add(_loose_url_key(p["final_url"]))
        page_key_by_id = {p["page_id"]: _loose_url_key(p["canonical_url"]) for p in ok_pages}
        failed_by_key = {
            _loose_url_key(p["canonical_url"]): p
            for p in pages
            if p["fetch_status"] == "failed"
        }
        failed_linked: dict[str, dict[str, Any]] = {}

        content_in: dict[str, set[str]] = {p["page_id"]: set() for p in ok_pages}
        any_in: dict[str, set[str]] = {p["page_id"]: set() for p in ok_pages}
        content_out: dict[str, set[str]] = {p["page_id"]: set() for p in ok_pages}
        linked_keys: set[str] = set()
        uncrawled_targets: dict[str, dict[str, Any]] = {}
        internal_total = 0
        external_total = 0
        url_by_id = {p["page_id"]: p["canonical_url"] for p in pages}

        for link in links:
            if not link["is_internal"]:
                external_total += 1
                continue
            internal_total += 1
            from_id = link["from_page_id"]
            to_key = _loose_url_key(link["to_url"])
            if to_key == page_key_by_id.get(from_id):
                continue
            linked_keys.add(to_key)
            is_content = link["position"] not in CHROME_POSITIONS
            target = page_by_key.get(to_key)
            if target is not None:
                any_in[target["page_id"]].add(from_id)
                if is_content:
                    content_in[target["page_id"]].add(from_id)
            if is_content and from_id in content_out:
                content_out[from_id].add(to_key)
            failed_page = failed_by_key.get(to_key)
            if failed_page is not None:
                f_entry = failed_linked.setdefault(
                    to_key,
                    {
                        "url": failed_page["canonical_url"],
                        "http_status": failed_page.get("http_status"),
                        "error": failed_page.get("error"),
                        "source_pages": [],
                    },
                )
                src = url_by_id.get(from_id)
                if (
                    src
                    and src not in f_entry["source_pages"]
                    and len(f_entry["source_pages"]) < MAX_SOURCE_PAGES_PER_BROKEN_LINK
                ):
                    f_entry["source_pages"].append(src)
            if to_key not in known_keys:
                entry = uncrawled_targets.setdefault(
                    to_key, {"url": link["to_url"], "count": 0, "sources": []}
                )
                entry["count"] += 1
                src_url = url_by_id.get(from_id)
                if (
                    src_url
                    and src_url not in entry["sources"]
                    and len(entry["sources"]) < MAX_SOURCE_PAGES_PER_BROKEN_LINK
                ):
                    entry["sources"].append(src_url)

        counts = {
            pid: (len(content_in[pid]), len(content_out[pid])) for pid in content_in
        }
        top_linked = sorted(
            ok_pages, key=lambda p: (-len(content_in[p["page_id"]]), p["canonical_url"])
        )[:10]
        no_out = [
            p["canonical_url"]
            for p in ok_pages
            if not content_out[p["page_id"]]
        ][:50]

        orphans: list[str] = [
            p["canonical_url"]
            for p in ok_pages
            if p["depth"] > 0 and not any_in[p["page_id"]]
        ]
        include_sitemap = bool(sitemap_urls) and len(ok_pages) >= 0.9 * len(sitemap_urls)
        if include_sitemap:
            for sm_url in sorted(sitemap_urls):
                key = _loose_url_key(sm_url)
                if key not in known_keys and key not in linked_keys:
                    orphans.append(sm_url)
        coverage_note = f"Based on {len(ok_pages)} crawled pages"
        if sitemap_urls:
            coverage_note += f"; the sitemap lists {len(sitemap_urls)} URLs"
            if not include_sitemap:
                coverage_note += (
                    ". Sitemap URLs were not checked for orphans because less than 90% "
                    "of the sitemap was crawled"
                )
        coverage_note += "."

        # 3. Broken internal links among targets that were not crawled.
        candidates = sorted(
            uncrawled_targets.values(), key=lambda e: (-e["count"], e["url"])
        )
        if robots is not None:
            candidates = [
                c for c in candidates
                if robots.can_fetch(self._fetcher.USER_AGENT, c["url"])
            ]
        candidates = candidates[:MAX_BROKEN_LINK_CHECKS]
        semaphore = asyncio.Semaphore(max(1, concurrency))
        broken: list[dict[str, Any]] = []

        async def _probe(entry: dict[str, Any]) -> None:
            if cancel_event is not None and cancel_event.is_set():
                return
            async with semaphore:
                if delay_seconds > 0:
                    await self._sleep(delay_seconds)
                result = await self._fetcher.probe_url(
                    entry["url"],
                    client=crawl_session.client,
                    dns_resolver=crawl_session.dns_resolver,
                )
            if result.is_broken or (result.http_status is None and result.error):
                if result.error and "Blocked" in result.error:
                    return
                broken.append(
                    {
                        "url": entry["url"],
                        "http_status": result.http_status,
                        "error": result.error,
                        "source_pages": entry["sources"],
                    }
                )

        if candidates:
            await asyncio.gather(*(_probe(c) for c in candidates))
        broken.extend(failed_linked.values())
        broken.sort(key=lambda b: (b["http_status"] is None, b["url"]))

        links_summary = {
            "internal_links_total": internal_total,
            "external_links_total": external_total,
            "targets_checked": len(candidates),
            "broken_links_count": len(broken),
            "broken_links": broken,
            "orphan_pages_count": len(orphans),
            "orphan_pages": orphans[:MAX_ORPHANS_LISTED],
            "top_linked_pages": [
                {
                    "url": p["canonical_url"],
                    "title": p.get("title"),
                    "inlinks": len(content_in[p["page_id"]]),
                }
                for p in top_linked
                if content_in[p["page_id"]]
            ],
            "pages_without_internal_links": no_out,
            "coverage_note": coverage_note,
        }
        store.save_link_graph_results(crawl_id, counts=counts, links_summary=links_summary)

    async def _drain_writer_on_abort(
        self,
        *,
        crawl_id: str,
        write_queue: asyncio.Queue[dict[str, Any] | None],
        writer_task: asyncio.Task[None],
        session_snapshot: dict[str, Any],
    ) -> None:
        """Ensure any remaining buffered page records are flushed when aborted or cancelled."""
        if not writer_task.done():
            writer_task.cancel()
            await asyncio.gather(writer_task, return_exceptions=True)
        remaining: list[dict[str, Any]] = []
        while not write_queue.empty():
            item = write_queue.get_nowait()
            if item is not None:
                remaining.append(item)
        if remaining:
            self._website_store.save_crawled_pages_batch(
                crawl_id, remaining, session_updates=session_snapshot
            )

    def _finalize_crawl(
        self,
        *,
        crawl_id: str,
        project_id: str,
        status: str,
        sitemap_found: bool,
        urls_discovered: int,
        pages_crawled: int,
        pages_failed: int,
        pages_skipped: int,
        pages_unchanged: int,
        current_concurrency: int,
        total_bytes_fetched: int,
        summary_acc: _SummaryAccumulator,
        low_text_pages: int,
        error: str | None,
        timings: CrawlTimings | None = None,
    ) -> CrawlSessionDetail:
        resolved_error = error
        if low_text_pages > 0:
            noun = "page has" if low_text_pages == 1 else "pages have"
            warning = (
                f"{low_text_pages} {noun} very little text; "
                "the site may load content with JavaScript."
            )
            summary_acc.add_warning(warning)
            if resolved_error is None:
                resolved_error = warning

        summary = summary_acc.build()
        self._website_store.update_crawl_session(
            crawl_id,
            status=status,  # type: ignore[arg-type]
            current_concurrency=current_concurrency,
            sitemap_found=sitemap_found,
            urls_discovered=urls_discovered,
            pages_crawled=pages_crawled,
            pages_failed=pages_failed,
            pages_skipped=pages_skipped,
            pages_unchanged=pages_unchanged,
            total_bytes_fetched=total_bytes_fetched,
            summary=summary.model_dump(mode="json"),
            timings=timings.model_dump(mode="json") if timings is not None else None,
            error=resolved_error,
            completed_at=datetime.now(timezone.utc),
        )
        detail = self._website_store.get_project_crawl_session(project_id, crawl_id)
        if detail is None:
            raise RuntimeError(f"CrawlSession '{crawl_id}' disappeared during finalization.")
        return detail
