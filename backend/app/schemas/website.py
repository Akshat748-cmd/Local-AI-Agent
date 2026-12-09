"""Pydantic schemas for approval-gated Website Intelligence analysis and persistence."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.tasks import TaskDetailResponse
from app.schemas.website_extraction import (
    BrandAssetCandidate,
    ExtractionProvenance,
    PostalAddressItem,
    ProductServiceCandidate,
    SocialProfileCandidate,
    StructuredBusinessData,
    StructuredContactItem,
    StructuredPageIntelligence,
)
from app.tools.web_fetch import WebFetchResult


ConfidenceLevel = Literal["high", "medium", "low"]
FindingBasis = Literal["observed", "inferred"]
ExtractionCompleteness = Literal["complete", "partial", "empty"]
AiAnalysisStatus = Literal["completed", "unavailable", "error"]
AnalysisScope = Literal["single_page", "multi_page"]
CrawlSessionStatus = Literal[
    "queued",
    "running",
    "completed",
    "failed",
    "cancelled",
    "interrupted",
    "RUNNING",
    "COMPLETED",
    "PARTIAL",
    "FAILED",
    "CANCELLED",
    "NEEDS_REVIEW",
]
PageFetchStatus = Literal[
    "success",
    "failed",
    "skipped",
    "duplicate",
    "unchanged",
    "canonical_duplicate",
    "COMPLETED",
    "FAILED",
    "SKIPPED",
]
DiscoverySource = Literal["seed", "sitemap", "link", "internal_link"]


class EvidenceFinding(BaseModel):
    """Single analytical finding anchored to evidence, confidence, and basis."""

    model_config = ConfigDict(extra="forbid")

    finding: str = Field(..., min_length=1, max_length=600)
    evidence: str | None = Field(default=None, max_length=600)
    confidence: ConfidenceLevel = "low"
    basis: FindingBasis = "observed"


class WebsiteIdentityAnalysis(BaseModel):
    """Identity section parsed from extracted webpage content."""

    model_config = ConfigDict(extra="forbid")

    website_name: EvidenceFinding | None = None
    organization_or_brand: EvidenceFinding | None = None
    website_category: EvidenceFinding | None = None
    primary_purpose: EvidenceFinding | None = None
    target_audience: EvidenceFinding | None = None


class WebsiteProductsAndServices(BaseModel):
    """Products, services, offerings, and explicit pricing findings."""

    model_config = ConfigDict(extra="forbid")

    products: list[EvidenceFinding] = Field(default_factory=list)
    services: list[EvidenceFinding] = Field(default_factory=list)
    main_offerings: list[EvidenceFinding] = Field(default_factory=list)
    pricing_info: list[EvidenceFinding] = Field(default_factory=list)


class WebsiteCompanyInformation(BaseModel):
    """Company background, contacts, address, and social links."""

    model_config = ConfigDict(extra="forbid")

    about: EvidenceFinding | None = None
    contact_info: list[EvidenceFinding] = Field(default_factory=list)
    address: list[EvidenceFinding] = Field(default_factory=list)
    social_links: list[EvidenceFinding] = Field(default_factory=list)


class WebsiteStructureAnalysis(BaseModel):
    """Navigation, internal pages, and main content sections."""

    model_config = ConfigDict(extra="forbid")

    main_navigation: list[EvidenceFinding] = Field(default_factory=list)
    important_internal_pages: list[EvidenceFinding] = Field(default_factory=list)
    main_content_sections: list[EvidenceFinding] = Field(default_factory=list)


class WebsiteSeoMetrics(BaseModel):
    """Deterministic structural SEO facts directly measured from fetched HTML."""

    model_config = ConfigDict(extra="forbid")

    seo_title: str | None = None
    meta_description: str | None = None
    canonical_url: str | None = None
    h1_headings: list[str] = Field(default_factory=list)
    h2_headings: list[str] = Field(default_factory=list)
    h3_headings: list[str] = Field(default_factory=list)
    h1_count: int = 0
    h2_count: int = 0
    h3_count: int = 0
    missing_title: bool = True
    missing_description: bool = True
    missing_h1: bool = True
    multiple_h1: bool = False
    image_alt_count: int = 0


class WebsiteSeoSection(BaseModel):
    """Measured SEO metrics paired with structured AI observations."""

    model_config = ConfigDict(extra="forbid")

    metrics: WebsiteSeoMetrics
    observations: list[EvidenceFinding] = Field(default_factory=list)


class WebsiteTechnologySection(BaseModel):
    """Confirmed observable technology evidence vs. inferred indicators."""

    model_config = ConfigDict(extra="forbid")

    confirmed_evidence: list[EvidenceFinding] = Field(default_factory=list)
    possible_indicators: list[EvidenceFinding] = Field(default_factory=list)


class WebsiteOverallAnalysis(BaseModel):
    """Executive summary, strengths, gaps, and key observations."""

    model_config = ConfigDict(extra="forbid")

    short_summary: EvidenceFinding | None = None
    main_strengths: list[EvidenceFinding] = Field(default_factory=list)
    missing_or_unclear: list[EvidenceFinding] = Field(default_factory=list)
    key_observations: list[EvidenceFinding] = Field(default_factory=list)


class WebsiteAiAnalysis(BaseModel):
    """Complete structured local-LLM Website Intelligence payload."""

    model_config = ConfigDict(extra="forbid")

    website_identity: WebsiteIdentityAnalysis = Field(
        default_factory=WebsiteIdentityAnalysis
    )
    products_and_services: WebsiteProductsAndServices = Field(
        default_factory=WebsiteProductsAndServices
    )
    company_information: WebsiteCompanyInformation = Field(
        default_factory=WebsiteCompanyInformation
    )
    website_structure: WebsiteStructureAnalysis = Field(
        default_factory=WebsiteStructureAnalysis
    )
    seo_observations: list[EvidenceFinding] = Field(default_factory=list)
    technology_and_integrations: WebsiteTechnologySection = Field(
        default_factory=WebsiteTechnologySection
    )
    overall_analysis: WebsiteOverallAnalysis = Field(
        default_factory=WebsiteOverallAnalysis
    )
    scope_disclosure: str = (
        "Single-page fetch analysis only. Only the fetched URL response was inspected; "
        "full-site crawling was not performed."
    )


class WebsiteAnalysisReport(BaseModel):
    """Persisted Website Intelligence report separating extracted facts and AI analysis."""

    model_config = ConfigDict(extra="forbid")

    analysis_id: str
    task_id: str
    project_id: str | None = None
    crawl_id: str | None = None
    business_profile_id: str | None = None
    analysis_scope: AnalysisScope = "single_page"
    requested_url: str
    final_url: str
    http_status: int
    model_used: str
    extraction_completeness: ExtractionCompleteness
    ai_analysis_status: AiAnalysisStatus
    ai_error: str | None = None
    analysis_partial: bool = False
    truncation_disclosure: str | None = None
    extracted_data: WebFetchResult
    seo_metrics: WebsiteSeoMetrics
    ai_analysis: WebsiteAiAnalysis | None = None
    created_at: datetime


class WebsitePlanRequest(BaseModel):
    """Request to create an approval-gated web.fetch_page task for a public URL."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(..., min_length=1, max_length=2048)


class WebsiteExecuteRequest(BaseModel):
    """Optional approval verification payload when executing a planned fetch task."""

    model_config = ConfigDict(extra="forbid")

    plan_version: int | None = Field(default=None, ge=1)
    plan_hash: str | None = Field(default=None, min_length=1, max_length=128)


class WebsiteAnalysisSummaryItem(BaseModel):
    """Compact summary item for listing saved website analyses."""

    model_config = ConfigDict(extra="forbid")

    analysis_id: str
    task_id: str
    project_id: str | None = None
    crawl_id: str | None = None
    business_profile_id: str | None = None
    analysis_scope: AnalysisScope = "single_page"
    requested_url: str
    final_url: str
    http_status: int
    page_title: str | None = None
    model_used: str
    extraction_completeness: ExtractionCompleteness
    ai_analysis_status: AiAnalysisStatus
    analysis_partial: bool
    created_at: datetime


class WebsiteAnalysisListResponse(BaseModel):
    """List of saved website analyses ordered newest first."""

    model_config = ConfigDict(extra="forbid")

    analyses: list[WebsiteAnalysisSummaryItem]


class WebsiteExecuteResponse(BaseModel):
    """Result returned after executing an approved website-fetch task."""

    model_config = ConfigDict(extra="forbid")

    task_detail: TaskDetailResponse
    report: WebsiteAnalysisReport | None = None


class BusinessProfileRecord(BaseModel):
    """Persisted domain-keyed business intelligence profile."""

    model_config = ConfigDict(extra="forbid")

    profile_id: str
    project_id: str | None = None
    root_domain: str
    canonical_url: str
    company_name: str | None = None
    industry: str | None = None
    target_audience: str | None = None
    positioning_summary: str | None = None
    usps: list[Any] = Field(default_factory=list)
    products_services: dict[str, Any] = Field(default_factory=dict)
    brand_identity: dict[str, Any] = Field(default_factory=dict)
    contacts: list[Any] = Field(default_factory=list)
    social_links: list[Any] = Field(default_factory=list)
    tech_stack: list[Any] = Field(default_factory=list)
    latest_analysis_id: str | None = None
    created_at: datetime
    updated_at: datetime


class CrawlSessionRecord(BaseModel):
    """Persisted multi-page crawl session metadata and progress counters."""

    model_config = ConfigDict(extra="forbid")

    crawl_id: str
    task_id: str | None = None
    project_id: str | None = None
    seed_url: str
    root_domain: str
    status: CrawlSessionStatus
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
    summary: dict[str, Any] | None = None
    timings: dict[str, Any] | None = None
    error: str | None = None
    started_at: datetime
    completed_at: datetime | None = None


class CrawledPageRecord(BaseModel):
    """Persisted per-URL crawl outcome, extraction, and SEO metrics."""

    model_config = ConfigDict(extra="forbid")

    page_id: str
    crawl_id: str
    project_id: str | None = None
    requested_url: str
    canonical_url: str
    final_url: str | None = None
    depth: int
    discovery_source: DiscoverySource
    http_status: int | None = None
    fetch_status: PageFetchStatus
    error: str | None = None
    page_title: str | None = None
    meta_description: str | None = None
    word_count: int = 0
    language: str | None = None
    page_text: str | None = None
    extracted_data: WebFetchResult | None = None
    seo_metrics: WebsiteSeoMetrics | None = None
    content_hash: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    sitemap_lastmod: str | None = None
    fetched_at: datetime


class WebsiteFindingCreate(BaseModel):
    """Input payload for persisting a source-linked Website Intelligence finding."""

    model_config = ConfigDict(extra="forbid")

    crawl_id: str | None = None
    page_id: str | None = None
    source_url: str | None = Field(default=None, max_length=2048)
    section: str = Field(..., min_length=1, max_length=64)
    category: str = Field(..., min_length=1, max_length=64)
    finding: str = Field(..., min_length=1)
    evidence: str | None = None
    confidence: ConfidenceLevel = "low"
    basis: FindingBasis = "observed"


class WebsiteFindingRecord(BaseModel):
    """Persisted source-page-linked Website Intelligence finding."""

    model_config = ConfigDict(extra="forbid")

    finding_id: str
    analysis_id: str
    crawl_id: str | None = None
    page_id: str | None = None
    source_url: str | None = None
    section: str
    category: str
    finding: str
    evidence: str | None = None
    confidence: ConfidenceLevel
    basis: FindingBasis
    created_at: datetime
