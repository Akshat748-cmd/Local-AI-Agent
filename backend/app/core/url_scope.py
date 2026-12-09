"""Deterministic URL canonicalization and strict domain-scope validation."""

from dataclasses import dataclass
import ipaddress
import posixpath
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, field_validator

ALLOWED_HTTP_SCHEMES = frozenset({"http", "https"})

TRACKING_QUERY_PARAMS = frozenset(
    {
        "gclid",
        "gclsrc",
        "dclid",
        "fbclid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "yclid",
        "_hsenc",
        "_hsmi",
        "mkt_tok",
        "igshid",
        "ref_src",
    }
)
TRACKING_QUERY_PREFIXES = ("utm_",)

_CONTROL_OR_SPACE_CHARS = frozenset(chr(c) for c in range(0, 32)) | {"\x7f"}


class UrlScopeError(ValueError):
    """Raised when a URL is malformed, uses an unsupported scheme, or fails scope checks."""


@dataclass(frozen=True)
class CanonicalUrlParts:
    """Normalized URL and its canonical components."""

    canonical_url: str
    scheme: str
    hostname: str
    port: int | None
    path: str
    query: str


def normalize_hostname(hostname: str) -> str:
    """Normalize a hostname or IP literal safely using IDNA (Punycode) and lowercase."""
    cleaned = hostname.strip().rstrip(".").lower()
    if not cleaned:
        raise UrlScopeError("URL hostname cannot be empty.")

    if any(ch.isspace() or ch in _CONTROL_OR_SPACE_CHARS for ch in cleaned):
        raise UrlScopeError("URL hostname contains invalid whitespace or control characters.")

    # Handle bracketed or raw IP literals without passing through IDNA
    bare = cleaned[1:-1] if cleaned.startswith("[") and cleaned.endswith("]") else cleaned
    try:
        ip_obj = ipaddress.ip_address(bare)
        return str(ip_obj)
    except ValueError:
        pass

    try:
        ascii_host = cleaned.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise UrlScopeError(f"Invalid internationalized hostname '{hostname}'.") from exc

    labels = ascii_host.split(".")
    for label in labels:
        if not label or len(label) > 63:
            raise UrlScopeError(f"Invalid DNS label in hostname '{hostname}'.")
        if label.startswith("-") or label.endswith("-"):
            raise UrlScopeError(f"Invalid DNS label hyphenation in hostname '{hostname}'.")
        if not all(ch.isalnum() or ch == "-" or ch == "_" for ch in label):
            raise UrlScopeError(f"Invalid characters in hostname '{hostname}'.")

    return ascii_host


def _is_ip_literal(hostname: str) -> bool:
    try:
        ipaddress.ip_address(hostname)
        return True
    except ValueError:
        return False


def _normalize_path(raw_path: str) -> str:
    if not raw_path:
        return "/"
    # Collapse duplicate slashes
    collapsed = raw_path
    while "//" in collapsed:
        collapsed = collapsed.replace("//", "/")

    had_trailing = len(collapsed) > 1 and collapsed.endswith("/")
    normalized = posixpath.normpath(collapsed)
    if not normalized.startswith("/"):
        normalized = "/" + normalized
    if normalized == "/.":
        normalized = "/"

    # Normalize non-root trailing slashes consistently by stripping trailing "/"
    if len(normalized) > 1 and normalized.endswith("/"):
        normalized = normalized.rstrip("/") or "/"
    elif had_trailing and normalized == "/":
        return "/"
    return normalized


def canonicalize_url_parts(
    raw_url: str,
    *,
    base_url: str | None = None,
) -> CanonicalUrlParts:
    """Validate and canonicalize an HTTP/HTTPS URL deterministically."""
    if not isinstance(raw_url, str):
        raise UrlScopeError("URL must be a string.")
    stripped = raw_url.strip()
    if not stripped or len(stripped) > 2048:
        raise UrlScopeError("URL must be non-empty and at most 2048 characters.")
    if any(ch in _CONTROL_OR_SPACE_CHARS for ch in stripped):
        raise UrlScopeError("URL contains invalid control characters.")

    candidate = urljoin(base_url, stripped) if base_url is not None else stripped
    if len(candidate) > 2048:
        raise UrlScopeError("Resolved URL exceeds maximum length of 2048 characters.")

    try:
        parsed = urlsplit(candidate)
    except ValueError as exc:
        raise UrlScopeError(f"Malformed URL: {exc}") from exc

    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_HTTP_SCHEMES:
        raise UrlScopeError(
            f"Unsupported URL scheme '{scheme or 'none'}'; only HTTP and HTTPS are allowed."
        )

    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise UrlScopeError("URLs containing embedded credentials are blocked.")

    if not parsed.hostname:
        raise UrlScopeError("URL must include a valid hostname.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise UrlScopeError("Invalid port in URL.") from exc

    if port is not None and (port < 1 or port > 65535):
        raise UrlScopeError("Port out of valid range.")

    norm_host = normalize_hostname(parsed.hostname)
    default_port = 443 if scheme == "https" else 80
    effective_port = None if port in (None, default_port) else port

    if _is_ip_literal(norm_host) and ":" in norm_host:
        netloc_host = f"[{norm_host}]"
    else:
        netloc_host = norm_host
    netloc = f"{netloc_host}:{effective_port}" if effective_port is not None else netloc_host

    norm_path = _normalize_path(parsed.path)

    # Filter tracking parameters and sort remaining query parameters deterministically
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    filtered_pairs: list[tuple[str, str]] = []
    for key, val in query_pairs:
        low_key = key.lower()
        if low_key in TRACKING_QUERY_PARAMS or any(
            low_key.startswith(prefix) for prefix in TRACKING_QUERY_PREFIXES
        ):
            continue
        filtered_pairs.append((key, val))

    filtered_pairs.sort(key=lambda item: (item[0], item[1]))
    norm_query = urlencode(filtered_pairs, doseq=True)

    # Fragment intentionally dropped
    canonical = urlunsplit((scheme, netloc, norm_path, norm_query, ""))
    return CanonicalUrlParts(
        canonical_url=canonical,
        scheme=scheme,
        hostname=norm_host,
        port=effective_port,
        path=norm_path,
        query=norm_query,
    )


def canonicalize_url(raw_url: str, *, base_url: str | None = None) -> str:
    """Return the canonicalized HTTP/HTTPS URL string."""
    return canonicalize_url_parts(raw_url, base_url=base_url).canonical_url


def _strip_www_prefix(hostname: str) -> str:
    labels = hostname.split(".")
    if len(labels) >= 3 and labels[0] == "www":
        return ".".join(labels[1:])
    return hostname


class DomainScopePolicy(BaseModel):
    """Strict domain-scope policy separate from SSRF validation."""

    model_config = ConfigDict(extra="forbid")

    seed_hostname: str
    allow_www_alias: bool = True
    include_subdomains: bool = False

    @field_validator("seed_hostname")
    @classmethod
    def _validate_seed_hostname(cls, value: str) -> str:
        return normalize_hostname(value)

    @classmethod
    def from_seed_url(
        cls,
        seed_url: str,
        *,
        allow_www_alias: bool = True,
        include_subdomains: bool = False,
    ) -> "DomainScopePolicy":
        parts = canonicalize_url_parts(seed_url)
        return cls(
            seed_hostname=parts.hostname,
            allow_www_alias=allow_www_alias,
            include_subdomains=include_subdomains,
        )

    def is_hostname_in_scope(self, candidate_hostname: str) -> bool:
        """Check whether candidate_hostname falls strictly inside this domain scope."""
        try:
            candidate = normalize_hostname(candidate_hostname)
        except UrlScopeError:
            return False

        seed = self.seed_hostname
        if candidate == seed:
            return True

        # Never treat IP literals as eligible for www-alias or subdomain matching
        if _is_ip_literal(seed) or _is_ip_literal(candidate):
            return False

        if self.allow_www_alias:
            seed_apex = _strip_www_prefix(seed)
            if candidate == seed_apex or candidate == f"www.{seed_apex}":
                return True

        if not self.include_subdomains:
            return False

        base_domain = _strip_www_prefix(seed) if self.allow_www_alias else seed
        base_labels = base_domain.split(".")
        cand_labels = candidate.split(".")
        if len(cand_labels) <= len(base_labels):
            return False
        return cand_labels[-len(base_labels) :] == base_labels

    def is_url_in_scope(self, candidate_url: str, *, base_url: str | None = None) -> bool:
        """Canonicalize candidate_url and check strict domain scope."""
        try:
            parts = canonicalize_url_parts(candidate_url, base_url=base_url)
        except UrlScopeError:
            return False
        return self.is_hostname_in_scope(parts.hostname)
