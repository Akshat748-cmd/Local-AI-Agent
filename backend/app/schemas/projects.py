"""Pydantic schemas and URL validation contracts for marketing Projects."""

from datetime import datetime
import ipaddress
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.url_scope import (
    UrlScopeError,
    _is_ip_literal,
    _strip_www_prefix,
    canonicalize_url_parts,
    normalize_hostname,
)
from app.schemas.website import (
    BusinessProfileRecord,
    CrawlSessionRecord,
    WebsiteAnalysisSummaryItem,
)

ProjectStatus = Literal["active", "archived"]

_BLOCKED_PROJECT_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata",
        "metadata.google.internal",
        "instance-data",
    }
)


def validate_project_website_url(raw_url: str) -> tuple[str, str]:
    """Validate and canonicalize a project website_url using url_scope helpers.

    Rejects non-HTTP(S) URLs, localhost/internal hosts, private IPs, and all IP literals.
    Returns ``(canonical_url, normalized_root_domain)``.
    """
    try:
        parts = canonicalize_url_parts(raw_url)
        norm_host = normalize_hostname(parts.hostname)
    except UrlScopeError as exc:
        raise ValueError(str(exc)) from exc

    if (
        norm_host in _BLOCKED_PROJECT_HOSTNAMES
        or norm_host.endswith(".localhost")
        or norm_host.endswith(".local")
        or norm_host.endswith(".internal")
    ):
        raise ValueError(
            f"Blocked local or internal hostname '{norm_host}' for project website_url."
        )

    bare = norm_host[1:-1] if norm_host.startswith("[") and norm_host.endswith("]") else norm_host
    if _is_ip_literal(bare):
        ip_obj = ipaddress.ip_address(bare)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_reserved
            or ip_obj.is_multicast
            or ip_obj.is_unspecified
        ):
            raise ValueError(
                f"Blocked private or non-public IP address '{bare}' for project website_url."
            )
        raise ValueError(
            f"IP-literal URLs ('{bare}') are not allowed for project website_url; use a public domain name."
        )

    root_domain = _strip_www_prefix(norm_host)
    return parts.canonical_url, root_domain


def _normalize_project_name(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Project name must be a string.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("Project name cannot be empty.")
    if len(cleaned) > 200:
        raise ValueError("Project name must be at most 200 characters.")
    return cleaned


def _normalize_description(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Project description must be a string.")
    cleaned = value.strip()
    return cleaned if cleaned else None


class ProjectCreate(BaseModel):
    """Request payload to create a new business website project."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=200)
    website_url: str = Field(..., min_length=1, max_length=2048)
    description: str | None = Field(default=None, max_length=2000)
    is_own_site: bool = False

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        return _normalize_project_name(value)

    @field_validator("website_url")
    @classmethod
    def validate_website_url(cls, value: str) -> str:
        canonical_url, _ = validate_project_website_url(value)
        return canonical_url

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        return _normalize_description(value)


class ProjectUpdate(BaseModel):
    """Request payload to update mutable fields of an existing project."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    status: ProjectStatus | None = None
    is_own_site: bool | None = None
    website_url: Any = Field(default=None)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _normalize_project_name(value)

    @field_validator("description")
    @classmethod
    def validate_description(cls, value: str | None) -> str | None:
        return _normalize_description(value)


class ProjectRecord(BaseModel):
    """Persisted marketing project record."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    name: str
    website_url: str
    root_domain: str
    description: str | None = None
    is_own_site: bool = False
    status: ProjectStatus
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    """List of marketing projects ordered newest first."""

    model_config = ConfigDict(extra="forbid")

    projects: list[ProjectRecord]


class ProjectScopedResources(BaseModel):
    """Project-isolated intelligence records strictly belonging to one project."""

    model_config = ConfigDict(extra="forbid")

    project_id: str
    business_profiles: list[BusinessProfileRecord]
    crawl_sessions: list[CrawlSessionRecord]
    website_analyses: list[WebsiteAnalysisSummaryItem]
