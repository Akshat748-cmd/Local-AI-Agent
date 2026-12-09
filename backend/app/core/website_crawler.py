"""Multi-page website crawler for data collection scoped to an active Project."""

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import heapq
import posixpath
import re
import time
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from lxml import etree

from app.core.logging import get_logger
from app.core.project_store import ProjectStore
from app.core.url_scope import (
    DomainScopePolicy,
    UrlScopeError,
    canonicalize_url_parts,
)
from app.core.website_analyzer import compute_seo_metrics
from app.core.website_store import WebsiteAnalysisStore
from app.schemas.crawls import (
    CrawlDiscoverySource,
    CrawlSessionDetail,
    CrawlSiteSummary,
    ImportantPageItem,
    SummaryAddressItem,
    SummaryContactItem,
    SummarySocialItem,
)
from app.tools.web_fetch import (
    ALLOWED_CONTENT_TYPES,
    WebFetchContentTypeError,
    WebFetchError,
    WebFetchHttpError,
    WebFetchResult,
    WebPageFetcher,
    extract_html_crawl_bundle,
)

logger = get_logger(__name__)

MAX_CRAWL_PAGES_CAP = 50
MAX_CRAWL_DEPTH_CAP = 5
MAX_SITEMAP_URLS = 500
MAX_CHILD_SITEMAPS = 3
MAX_CRAWL_DURATION_SECONDS = 600.0
DEFAULT_REQUEST_DELAY_SECONDS = 1.0
MAX_ROBOTS_CRAWL_DELAY_SECONDS = 5.0
MAX_PAGE_TEXT_BYTES = 102_400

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

_IMPORTANT_PAGE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("about", ("about", "about-us", "company", "who-we-are", "our-story")),
    ("services", ("service", "services", "solutions", "capabilities", "what-we-do")),
    ("products", ("product", "products", "platform", "features", "offerings")),
    ("pricing", ("pricing", "price", "plans", "packages")),
    ("contact", ("contact", "contact-us", "get-in-touch", "reach-us")),
    ("team", ("team", "our-team", "people", "leadership", "founders")),
    ("faq", ("faq", "faqs", "frequently-asked-questions")),
    ("blog", ("blog", "news", "insights", "articles", "resources", "journal")),
    ("case_studies", ("case-studies", "case-study", "case_studies", "portfolio", "work")),
    ("testimonials", ("testimonial", "testimonials", "reviews", "customers")),
)

_SITEMAP_DIRECTIVE_RE = re.compile(r"^\s*sitemap\s*:\s*(\S+)", re.IGNORECASE)
_TOKEN_SPLIT_RE = re.compile(r"[^a-z0-9]+")


@dataclass(order=True)
class _CrawlQueueItem:
    priority_rank: int
    depth: int
    seq: int
    url: str
    discovery_source: CrawlDiscoverySource
    link_text: str = ""


def _is_non_html_url(url: str) -> bool:
    parsed = urlsplit(url)
    ext = posixpath.splitext(parsed.path.lower())[1]
    return ext in _NON_HTML_EXTENSIONS


def classify_important_page(url: str, link_text: str = "") -> str | None:
    """Match important marketing page types using URL path tokens and anchor text."""
    parsed = urlsplit(url)
    path_clean = parsed.path.strip("/").lower()
    if not path_clean:
        return "home"

    path_tokens = {tok for tok in _TOKEN_SPLIT_RE.split(path_clean) if tok}
    text_tokens = {tok for tok in _TOKEN_SPLIT_RE.split(link_text.lower()) if tok}
    path_hyphen = path_clean.replace("/", " ")
    text_low = link_text.lower()

    for page_type, keywords in _IMPORTANT_PAGE_RULES:
        for kw in keywords:
            if "-" in kw or "_" in kw:
                if kw in path_hyphen or kw.replace("-", " ") in text_low:
                    return page_type
            elif kw in path_tokens or kw in text_tokens:
                return page_type
    return None


def _compute_content_hash(page_text: str) -> str:
    normalized = " ".join(page_text.split()).lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _parse_sitemap_xml(xml_bytes: bytes) -> tuple[str, list[str]]:
    """Safely parse sitemap XML with entity/network resolution disabled."""
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        dtd_validation=False,
        load_dtd=False,
        recover=False,
    )
    root = etree.fromstring(xml_bytes, parser=parser)
    tag_name = etree.QName(root).localname.lower()
    locs: list[str] = []

    if tag_name == "sitemapindex":
        for loc_el in root.xpath(".//*[local-name()='sitemap']/*[local-name()='loc']"):
            if loc_el.text and loc_el.text.strip():
                locs.append(loc_el.text.strip())
        return "sitemapindex", locs

    if tag_name == "urlset":
        for loc_el in root.xpath(".//*[local-name()='url']/*[local-name()='loc']"):
            if loc_el.text and loc_el.text.strip():
                locs.append(loc_el.text.strip())
        return "urlset", locs

    return tag_name, []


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

    def observe_page(
        self,
        *,
        canonical_url: str,
        page_type: str | None,
        fetched: WebFetchResult,
        is_seed: bool,
    ) -> None:
        if page_type is not None:
            key = (page_type, canonical_url)
            if key not in self._important_seen:
                self._important_seen.add(key)
                self._important_pages.setdefault(page_type, []).append(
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
            k = social.url.strip().lower()
            if k and k not in self._socials:
                self._socials[k] = SummarySocialItem(
                    platform=social.platform,
                    url=social.url,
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
            important_pages=self._important_pages,
            logo_url=self._logo_url,
        )


class WebsiteCrawler:
    """Data-collection-only multi-page website crawler bound to a single Project."""

    def __init__(
        self,
        *,
        website_store: WebsiteAnalysisStore,
        project_store: ProjectStore,
        web_fetcher: WebPageFetcher,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        time_fn: Callable[[], float] = time.monotonic,
        max_duration_seconds: float = MAX_CRAWL_DURATION_SECONDS,
    ) -> None:
        self._website_store = website_store
        self._project_store = project_store
        self._fetcher = web_fetcher
        self._sleep = sleep_fn
        self._time = time_fn
        self._max_duration_seconds = max_duration_seconds

    async def _fetch_robots(
        self,
        seed_url: str,
    ) -> tuple[RobotFileParser | None, list[str], float]:
        """Fetch and parse /robots.txt through WebPageFetcher. Returns (parser, sitemaps, delay)."""
        parsed = urlsplit(seed_url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        delay = DEFAULT_REQUEST_DELAY_SECONDS

        try:
            raw = await self._fetcher.fetch_raw(
                robots_url,
                allowed_content_types=_ROBOTS_CONTENT_TYPES,
                accept_header="text/plain,*/*;q=0.1",
            )
        except WebFetchHttpError as exc:
            if exc.status_code in {404, 410}:
                return None, [], delay
            logger.info(
                "robots.txt unavailable; allowing crawl with default delay",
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

        crawl_delay = rp.crawl_delay(self._fetcher.USER_AGENT)
        if crawl_delay is not None:
            try:
                capped = min(float(crawl_delay), MAX_ROBOTS_CRAWL_DELAY_SECONDS)
                delay = max(DEFAULT_REQUEST_DELAY_SECONDS, capped)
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
    ) -> tuple[bool, list[str]]:
        """Discover up to MAX_SITEMAP_URLS in-scope HTML candidate URLs from sitemaps."""
        parsed = urlsplit(seed_url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        candidates = (
            list(robots_sitemaps)
            if robots_sitemaps
            else [f"{origin}/sitemap.xml", f"{origin}/sitemap_index.xml"]
        )

        sitemap_found = False
        collected: list[str] = []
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
                )
            except WebFetchError:
                return

            try:
                kind, locs = _parse_sitemap_xml(raw.body_bytes)
            except Exception:
                return

            if kind == "sitemapindex":
                sitemap_found = True
                if not allow_index:
                    return
                child_count = 0
                for child_url in locs:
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
                for loc_url in locs:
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
                        collected.append(parts.canonical_url)

        for sm_url in candidates:
            if len(collected) >= MAX_SITEMAP_URLS:
                break
            await _process_sitemap(sm_url, allow_index=True)

        return sitemap_found, collected

    async def run_crawl(
        self,
        *,
        crawl_id: str,
        project_id: str,
        max_pages: int = 25,
        max_depth: int = 3,
        cancel_event: asyncio.Event | None = None,
    ) -> CrawlSessionDetail:
        """Execute a bounded, polite crawl for an existing active project."""
        project = self._project_store.get_project(project_id)
        if project is None:
            raise ValueError(f"Project '{project_id}' was not found.")

        bounded_max_pages = min(max(1, max_pages), MAX_CRAWL_PAGES_CAP)
        bounded_max_depth = min(max(1, max_depth), MAX_CRAWL_DEPTH_CAP)
        start_time = self._time()

        self._website_store.update_crawl_session(
            crawl_id,
            status="running",
        )

        pages_crawled = 0
        pages_failed = 0
        pages_skipped = 0
        total_bytes_fetched = 0
        sitemap_found = False
        urls_discovered = 0
        summary_acc = _SummaryAccumulator()

        try:
            seed_parts = canonicalize_url_parts(project.website_url)
            seed_url = seed_parts.canonical_url
            scope_policy = DomainScopePolicy.from_seed_url(
                seed_url,
                allow_www_alias=True,
                include_subdomains=False,
            )

            rp, robots_sitemaps, delay_seconds = await self._fetch_robots(seed_url)
            if cancel_event is not None and cancel_event.is_set():
                return self._finalize_crawl(
                    crawl_id=crawl_id,
                    project_id=project_id,
                    status="cancelled",
                    sitemap_found=sitemap_found,
                    urls_discovered=urls_discovered,
                    pages_crawled=pages_crawled,
                    pages_failed=pages_failed,
                    pages_skipped=pages_skipped,
                    total_bytes_fetched=total_bytes_fetched,
                    summary=summary_acc.build(),
                    error="Crawl cancelled by user.",
                )

            sitemap_found, sitemap_urls = await self._discover_sitemaps(
                seed_url=seed_url,
                robots_sitemaps=robots_sitemaps,
                scope_policy=scope_policy,
            )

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
                if parts.canonical_url in seen_urls:
                    return
                seen_urls.add(parts.canonical_url)

                matched_type = classify_important_page(parts.canonical_url, link_text)
                priority_rank = 0 if (depth == 0 or matched_type is not None) else 1
                seq_counter += 1
                urls_discovered += 1
                heapq.heappush(
                    queue,
                    _CrawlQueueItem(
                        priority_rank=priority_rank,
                        depth=depth,
                        seq=seq_counter,
                        url=parts.canonical_url,
                        discovery_source=source,
                        link_text=link_text,
                    ),
                )

            _enqueue(seed_url, depth=0, source="seed", link_text="home")
            for sm_url in sitemap_urls:
                _enqueue(sm_url, depth=1, source="sitemap")

            self._website_store.update_crawl_session(
                crawl_id,
                sitemap_found=sitemap_found,
                urls_discovered=urls_discovered,
            )

            made_network_request = False

            while queue and pages_crawled < bounded_max_pages:
                if cancel_event is not None and cancel_event.is_set():
                    return self._finalize_crawl(
                        crawl_id=crawl_id,
                        project_id=project_id,
                        status="cancelled",
                        sitemap_found=sitemap_found,
                        urls_discovered=urls_discovered,
                        pages_crawled=pages_crawled,
                        pages_failed=pages_failed,
                        pages_skipped=pages_skipped,
                        total_bytes_fetched=total_bytes_fetched,
                        summary=summary_acc.build(),
                        error="Crawl cancelled by user.",
                    )

                if (self._time() - start_time) >= self._max_duration_seconds:
                    logger.info(
                        "Crawl time limit reached; stopping cleanly",
                        extra={"crawl_id": crawl_id, "project_id": project_id},
                    )
                    break

                item = heapq.heappop(queue)

                if rp is not None and not rp.can_fetch(self._fetcher.USER_AGENT, item.url):
                    pages_skipped += 1
                    self._website_store.save_crawled_page(
                        crawl_id=crawl_id,
                        project_id=project_id,
                        requested_url=item.url,
                        canonical_url=item.url,
                        depth=item.depth,
                        discovery_source=item.discovery_source,
                        fetch_status="skipped",
                        error="robots_disallowed",
                    )
                    self._website_store.update_crawl_session(
                        crawl_id,
                        pages_skipped=pages_skipped,
                    )
                    continue

                if made_network_request:
                    await self._sleep(delay_seconds)
                    if cancel_event is not None and cancel_event.is_set():
                        return self._finalize_crawl(
                            crawl_id=crawl_id,
                            project_id=project_id,
                            status="cancelled",
                            sitemap_found=sitemap_found,
                            urls_discovered=urls_discovered,
                            pages_crawled=pages_crawled,
                            pages_failed=pages_failed,
                            pages_skipped=pages_skipped,
                            total_bytes_fetched=total_bytes_fetched,
                            summary=summary_acc.build(),
                            error="Crawl cancelled by user.",
                        )

                made_network_request = True
                try:
                    raw = await self._fetcher.fetch_raw(
                        item.url,
                        allowed_content_types=ALLOWED_CONTENT_TYPES,
                    )
                except WebFetchContentTypeError as exc:
                    pages_skipped += 1
                    self._website_store.save_crawled_page(
                        crawl_id=crawl_id,
                        project_id=project_id,
                        requested_url=item.url,
                        canonical_url=item.url,
                        depth=item.depth,
                        discovery_source=item.discovery_source,
                        fetch_status="skipped",
                        error=exc.message,
                    )
                    self._website_store.update_crawl_session(
                        crawl_id,
                        pages_skipped=pages_skipped,
                    )
                    continue
                except WebFetchHttpError as exc:
                    pages_failed += 1
                    self._website_store.save_crawled_page(
                        crawl_id=crawl_id,
                        project_id=project_id,
                        requested_url=item.url,
                        canonical_url=item.url,
                        depth=item.depth,
                        discovery_source=item.discovery_source,
                        http_status=exc.status_code,
                        fetch_status="failed",
                        error=exc.message,
                    )
                    self._website_store.update_crawl_session(
                        crawl_id,
                        pages_failed=pages_failed,
                    )
                    continue
                except WebFetchError as exc:
                    pages_failed += 1
                    self._website_store.save_crawled_page(
                        crawl_id=crawl_id,
                        project_id=project_id,
                        requested_url=item.url,
                        canonical_url=item.url,
                        depth=item.depth,
                        discovery_source=item.discovery_source,
                        fetch_status="failed",
                        error=exc.message,
                    )
                    self._website_store.update_crawl_session(
                        crawl_id,
                        pages_failed=pages_failed,
                    )
                    continue

                total_bytes_fetched += len(raw.body_bytes)
                fetched_result, page_text, language = extract_html_crawl_bundle(
                    raw.body_bytes,
                    requested_url=raw.requested_url,
                    final_url=raw.final_url,
                    http_status=raw.http_status,
                    max_readable_chars=MAX_PAGE_TEXT_BYTES,
                    max_page_text_bytes=MAX_PAGE_TEXT_BYTES,
                )
                seo_metrics = compute_seo_metrics(fetched_result)
                word_count = len(page_text.split()) if page_text else 0
                content_hash = _compute_content_hash(page_text)

                if content_hash in seen_hashes:
                    self._website_store.save_crawled_page(
                        crawl_id=crawl_id,
                        project_id=project_id,
                        requested_url=item.url,
                        canonical_url=item.url,
                        final_url=fetched_result.final_url,
                        depth=item.depth,
                        discovery_source=item.discovery_source,
                        http_status=fetched_result.http_status,
                        fetch_status="duplicate",
                        error="duplicate_content",
                        page_title=fetched_result.page_title,
                        meta_description=fetched_result.meta_description,
                        word_count=word_count,
                        language=language,
                        page_text=page_text,
                        extracted_data=fetched_result,
                        seo_metrics=seo_metrics,
                        content_hash=content_hash,
                    )
                    self._website_store.update_crawl_session(
                        crawl_id,
                        total_bytes_fetched=total_bytes_fetched,
                    )
                    continue

                seen_hashes.add(content_hash)
                pages_crawled += 1
                page_type = classify_important_page(item.url, item.link_text)
                summary_acc.observe_page(
                    canonical_url=item.url,
                    page_type=page_type,
                    fetched=fetched_result,
                    is_seed=(item.depth == 0),
                )

                self._website_store.save_crawled_page(
                    crawl_id=crawl_id,
                    project_id=project_id,
                    requested_url=item.url,
                    canonical_url=item.url,
                    final_url=fetched_result.final_url,
                    depth=item.depth,
                    discovery_source=item.discovery_source,
                    http_status=fetched_result.http_status,
                    fetch_status="success",
                    page_title=fetched_result.page_title,
                    meta_description=fetched_result.meta_description,
                    word_count=word_count,
                    language=language,
                    page_text=page_text,
                    extracted_data=fetched_result,
                    seo_metrics=seo_metrics,
                    content_hash=content_hash,
                )

                # Enqueue discovered internal links for next BFS depth
                if item.depth < bounded_max_depth:
                    for link in fetched_result.internal_links:
                        _enqueue(
                            link.url,
                            depth=item.depth + 1,
                            source="link",
                            link_text=link.text,
                        )

                self._website_store.update_crawl_session(
                    crawl_id,
                    urls_discovered=urls_discovered,
                    pages_crawled=pages_crawled,
                    total_bytes_fetched=total_bytes_fetched,
                )

            return self._finalize_crawl(
                crawl_id=crawl_id,
                project_id=project_id,
                status="completed",
                sitemap_found=sitemap_found,
                urls_discovered=urls_discovered,
                pages_crawled=pages_crawled,
                pages_failed=pages_failed,
                pages_skipped=pages_skipped,
                total_bytes_fetched=total_bytes_fetched,
                summary=summary_acc.build(),
                error=None,
            )
        except asyncio.CancelledError:
            return self._finalize_crawl(
                crawl_id=crawl_id,
                project_id=project_id,
                status="cancelled",
                sitemap_found=sitemap_found,
                urls_discovered=urls_discovered,
                pages_crawled=pages_crawled,
                pages_failed=pages_failed,
                pages_skipped=pages_skipped,
                total_bytes_fetched=total_bytes_fetched,
                summary=summary_acc.build(),
                error="Crawl cancelled.",
            )
        except Exception as exc:
            logger.exception(
                "Website crawl failed unexpectedly",
                extra={"crawl_id": crawl_id, "project_id": project_id, "error": str(exc)},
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
                total_bytes_fetched=total_bytes_fetched,
                summary=summary_acc.build(),
                error=str(exc) or "Crawl failed.",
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
        total_bytes_fetched: int,
        summary: CrawlSiteSummary,
        error: str | None,
    ) -> CrawlSessionDetail:
        self._website_store.update_crawl_session(
            crawl_id,
            status=status,  # type: ignore[arg-type]
            sitemap_found=sitemap_found,
            urls_discovered=urls_discovered,
            pages_crawled=pages_crawled,
            pages_failed=pages_failed,
            pages_skipped=pages_skipped,
            total_bytes_fetched=total_bytes_fetched,
            summary=summary.model_dump(mode="json"),
            error=error,
            completed_at=datetime.now(timezone.utc),
        )
        detail = self._website_store.get_project_crawl_session(project_id, crawl_id)
        if detail is None:
            raise RuntimeError(f"CrawlSession '{crawl_id}' disappeared during finalization.")
        return detail
