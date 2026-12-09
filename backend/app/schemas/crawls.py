"""Pydantic schemas for multi-page project website crawls and crawled page inspection."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.website import WebsiteSeoMetrics
from app.tools.web_fetch import WebFetchResult

CrawlJobStatus = Literal[
    "queued", "running", "completed", "failed", "cancelled", "interrupted"
]
CrawlPageStatus = Literal[
    "success", "failed", "skipped", "duplicate", "unchanged", "canonical_duplicate"
]
CrawlDiscoverySource = Literal["seed", "sitemap", "link"]
CrawlMode = Literal["full", "changed_only"]


class CrawlStartRequest(BaseModel):
    """Request body to trigger a background website crawl for a project."""

    model_config = ConfigDict(extra="forbid")

    max_pages: int = Field(default=25, ge=1, le=500)
    max_depth: int = Field(default=3, ge=1, le=5)
    mode: CrawlMode = "full"


class SummaryContactItem(BaseModel):
    """Unique email or phone candidate found during a crawl with source page URL."""

    model_config = ConfigDict(extra="forbid")

    value: str
    label: str | None = None
    source_url: str


class SummaryAddressItem(BaseModel):
    """Unique physical address found during a crawl with source page URL."""

    model_config = ConfigDict(extra="forbid")

    value: str
    source_url: str


class SummarySocialItem(BaseModel):
    """Unique social profile URL found during a crawl with source page URL."""

    model_config = ConfigDict(extra="forbid")

    platform: str
    url: str
    source_url: str


class ImportantPageItem(BaseModel):
    """Important page matched during a crawl by page type."""

    model_config = ConfigDict(extra="forbid")

    page_type: str
    url: str
    title: str | None = None


class CrawlSiteSummary(BaseModel):
    """Aggregated site-level facts collected across all crawled pages."""

    model_config = ConfigDict(extra="forbid")

    emails: list[SummaryContactItem] = Field(default_factory=list)
    phones: list[SummaryContactItem] = Field(default_factory=list)
    addresses: list[SummaryAddressItem] = Field(default_factory=list)
    social_profiles: list[SummarySocialItem] = Field(default_factory=list)
    important_pages: dict[str, list[ImportantPageItem]] = Field(default_factory=dict)
    logo_url: str | None = None
    warnings: list[str] = Field(default_factory=list)


class CrawlTimings(BaseModel):
    """Timing and throughput telemetry collected during a crawl session."""

    model_config = ConfigDict(extra="forbid")

    total_seconds: float = 0.0
    wait_seconds: float = 0.0
    fetch_seconds: float = 0.0
    parse_seconds: float = 0.0
    db_write_seconds: float = 0.0
    pages_per_minute: float = 0.0
    throttle_events: int = 0
    http_429_count: int = 0
    http_503_count: int = 0
    workers: int = 1
    post_process_seconds: float = 0.0


class BrokenLinkItem(BaseModel):
    """Internal link target that returned 4xx/5xx (or could not be reached)."""

    model_config = ConfigDict(extra="forbid")

    url: str
    http_status: int | None = None
    error: str | None = None
    source_pages: list[str] = Field(default_factory=list)


class LinkedPageItem(BaseModel):
    """Page URL with its internal inlink count (content links only)."""

    model_config = ConfigDict(extra="forbid")

    url: str
    title: str | None = None
    inlinks: int = 0


class CrawlLinksSummary(BaseModel):
    """Internal link graph summary computed after a crawl."""

    model_config = ConfigDict(extra="forbid")

    internal_links_total: int = 0
    external_links_total: int = 0
    targets_checked: int = 0
    broken_links_count: int = 0
    broken_links: list[BrokenLinkItem] = Field(default_factory=list)
    orphan_pages_count: int = 0
    orphan_pages: list[str] = Field(default_factory=list)
    top_linked_pages: list[LinkedPageItem] = Field(default_factory=list)
    pages_without_internal_links: list[str] = Field(default_factory=list)
    coverage_note: str | None = None


class CrawlSessionDetail(BaseModel):
    """Crawl session record with progress counters and optional site-level summary."""

    model_config = ConfigDict(extra="forbid")

    crawl_id: str
    project_id: str
    seed_url: str
    root_domain: str
    status: str
    max_pages: int
    max_depth: int
    crawl_mode: str = "full"
    current_concurrency: int = 1
    use_sitemap: bool
    sitemap_found: bool
    urls_discovered: int
    pages_crawled: int
    pages_failed: int
    pages_skipped: int
    pages_unchanged: int = 0
    total_bytes_fetched: int
    summary: CrawlSiteSummary | None = None
    timings: CrawlTimings | None = None
    links_summary: CrawlLinksSummary | None = None
    status_counts: dict[str, int] | None = None
    error: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class CrawlSessionListResponse(BaseModel):
    """List of crawl sessions for a project ordered newest first."""

    model_config = ConfigDict(extra="forbid")

    crawls: list[CrawlSessionDetail]


class CrawlPageListItem(BaseModel):
    """Lightweight crawled page row for table listing (omits full page_text)."""

    model_config = ConfigDict(extra="forbid")

    page_id: str
    crawl_id: str
    project_id: str
    requested_url: str
    canonical_url: str
    final_url: str | None = None
    depth: int
    discovery_source: str
    http_status: int | None = None
    fetch_status: str
    error: str | None = None
    page_title: str | None = None
    meta_description: str | None = None
    word_count: int
    main_word_count: int = 0
    inlinks_count: int = 0
    outlinks_count: int = 0
    noindex: bool = False
    nofollow: bool = False
    canonical_url_declared: str | None = None
    language: str | None = None
    fetched_at: datetime


class CrawlPageListResponse(BaseModel):
    """Paginated list of crawled pages for a crawl session."""

    model_config = ConfigDict(extra="forbid")

    pages: list[CrawlPageListItem]
    total: int
    limit: int = 100
    offset: int = 0


class PageImageItem(BaseModel):
    """Image referenced on a crawled page (not downloaded)."""

    model_config = ConfigDict(extra="forbid")

    src: str
    alt: str | None = None
    width: int | None = None
    height: int | None = None
    in_main_content: bool = True
    is_logo: bool = False
    source_page_type: str | None = None


class CrawlPageDetail(BaseModel):
    """Complete crawled page record including full text, extracted data, and SEO metrics."""

    model_config = ConfigDict(extra="forbid")

    page_id: str
    crawl_id: str
    project_id: str
    requested_url: str
    canonical_url: str
    final_url: str | None = None
    depth: int
    discovery_source: str
    http_status: int | None = None
    fetch_status: str
    error: str | None = None
    page_title: str | None = None
    meta_description: str | None = None
    word_count: int
    language: str | None = None
    page_text: str | None = None
    extracted_data: WebFetchResult | None = None
    seo_metrics: WebsiteSeoMetrics | None = None
    content_hash: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    sitemap_lastmod: str | None = None
    main_text: str | None = None
    main_word_count: int = 0
    canonical_url_declared: str | None = None
    robots_meta: str | None = None
    noindex: bool = False
    nofollow: bool = False
    inlinks_count: int = 0
    outlinks_count: int = 0
    images: list[PageImageItem] = Field(default_factory=list)
    fetched_at: datetime
