"""Pydantic v2 request and response schemas for the Google Ranking Checker MVP."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

FIXED_LOCATION = "Jaipur, Rajasthan, India"
MANUAL_CAPTURE_DISCLAIMER = (
    "Calculated strictly from manually supplied Google organic result URLs for "
    "Jaipur, Rajasthan, India. No automated Google scraping or live SERP fetch was performed."
)

RankStatus = Literal["success", "not_found", "blocked"]
PageStatus = Literal["captured", "blocked"]


class HealthResponse(BaseModel):
    """Typed response payload for GET /api/health."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    service: Literal["google-ranking-checker"] = "google-ranking-checker"
    fixed_location: Literal["Jaipur, Rajasthan, India"] = FIXED_LOCATION


class SerpPageInput(BaseModel):
    """Single manually supplied SERP results page."""

    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(..., ge=1, le=50)
    status: PageStatus
    result_urls: list[str] = Field(default_factory=list, max_length=100)


class RankCheckRequest(BaseModel):
    """Input payload for POST /api/rank-check."""

    model_config = ConfigDict(extra="forbid")

    website_url: str = Field(..., min_length=1, max_length=2048)
    target_keyword: str = Field(..., min_length=1, max_length=200)
    location: Literal["Jaipur, Rajasthan, India"] = FIXED_LOCATION
    pages: list[SerpPageInput] = Field(..., min_length=1, max_length=20)

    @field_validator("website_url")
    @classmethod
    def validate_website_url_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Website URL cannot be empty.")
        return cleaned

    @field_validator("target_keyword")
    @classmethod
    def validate_keyword_non_empty(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Target keyword cannot be empty.")
        return cleaned


class PageEvaluationSummary(BaseModel):
    """Per-page deterministic evaluation summary."""

    model_config = ConfigDict(extra="forbid")

    page_number: int = Field(..., ge=1)
    status: PageStatus
    url_count: int = Field(..., ge=0)
    start_position: int | None = None
    matched_indices: list[int] = Field(default_factory=list)


class RankCheckResponse(BaseModel):
    """Structured ranking calculation response."""

    model_config = ConfigDict(extra="forbid")

    status: RankStatus
    website_url: str
    normalized_target_host: str
    target_keyword: str
    location: Literal["Jaipur, Rajasthan, India"] = FIXED_LOCATION
    matched: bool
    matching_url: str | None = None
    matched_page: int | None = None
    position_on_page: int | None = None
    absolute_position: int | None = None
    absolute_position_known: bool
    prior_blocked_pages: list[int] = Field(default_factory=list)
    missing_prior_pages: list[int] = Field(default_factory=list)
    total_pages_submitted: int = Field(..., ge=1)
    total_urls_evaluated: int = Field(..., ge=0)
    explanation: str
    manual_capture_disclaimer: str = MANUAL_CAPTURE_DISCLAIMER
    page_summaries: list[PageEvaluationSummary] = Field(default_factory=list)


AUTO_TERMS_DISCLOSURE = (
    "Automated Microsoft Bing searches run locally in your installed Microsoft Edge browser without CAPTCHA "
    "bypass, stealth plugins, or proxies. Results use Bing India market parameters (mkt=en-IN, cc=IN, setlang=en), "
    "which do not guarantee city-level Jaipur localization. Access may be restricted or rate-limited."
)

BING_DEFAULT_LOCATION_NOTICE = (
    "Bing India market parameters (mkt=en-IN, cc=IN, setlang=en) applied via local Microsoft Edge; "
    "city-level Jaipur localization is not guaranteed by Bing URL parameters."
)

RunState = Literal["queued", "running", "completed", "blocked", "cancelled", "error"]
ScreenshotKind = Literal["page", "match_viewport", "blocked"]
AutoBrowserOption = Literal["edge", "chrome"]


class AutoRankCheckRequest(BaseModel):
    """Input payload to start an automated local browser Google ranking run."""

    model_config = ConfigDict(extra="forbid")

    website_url: str = Field(..., min_length=1, max_length=2048)
    target_keyword: str = Field(..., min_length=1, max_length=200)
    location: Literal["Jaipur, Rajasthan, India"] = FIXED_LOCATION
    max_pages: int = Field(default=3, ge=1, le=10)
    browser: AutoBrowserOption | None = None

    @field_validator("website_url")
    @classmethod
    def validate_website_url_non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Website URL cannot be empty.")
        return cleaned

    @field_validator("target_keyword")
    @classmethod
    def validate_keyword_non_empty(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Target keyword cannot be empty.")
        return cleaned


class ProgressStepSummary(BaseModel):
    """Single real-time execution step emitted by the local Chrome runner."""

    model_config = ConfigDict(extra="forbid")

    timestamp: str
    stage: str
    message: str
    page_number: int | None = None


class ScreenshotEvidence(BaseModel):
    """Metadata and safe API path for a locally captured Google SERP screenshot."""

    model_config = ConfigDict(extra="forbid")

    filename: str
    kind: ScreenshotKind
    page_number: int = Field(..., ge=1)
    url: str
    captured_at: str


class AutoRankRunStatus(BaseModel):
    """Live or completed status snapshot for an automatic Microsoft Bing ranking retrieval run."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    state: RunState
    search_engine: str = "Microsoft Bing"
    browser_name: str = "Microsoft Edge"
    headless: bool = False
    website_url: str
    target_keyword: str
    location: Literal["Jaipur, Rajasthan, India"] = FIXED_LOCATION
    market_params: dict[str, str] = Field(
        default_factory=lambda: {"mkt": "en-IN", "cc": "IN", "setlang": "en"}
    )
    location_notice: str = BING_DEFAULT_LOCATION_NOTICE
    search_url: str | None = None
    matched_title: str | None = None
    max_pages: int = Field(..., ge=1, le=10)
    current_page: int = Field(default=0, ge=0)
    pages_scanned: int = Field(default=0, ge=0)
    current_message: str
    started_at: str
    updated_at: str
    completed_at: str | None = None
    blocked_reason: str | None = None
    error_detail: str | None = None
    terms_notice: str = AUTO_TERMS_DISCLOSURE
    progress_events: list[ProgressStepSummary] = Field(default_factory=list)
    screenshots: list[ScreenshotEvidence] = Field(default_factory=list)
    result: RankCheckResponse | None = None
