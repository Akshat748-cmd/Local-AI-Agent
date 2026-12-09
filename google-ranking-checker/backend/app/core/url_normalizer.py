"""Pure deterministic URL normalization and hostname/subdomain matching (zero network I/O)."""

import base64
import binascii
from dataclasses import dataclass
import ipaddress
import posixpath
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ALLOWED_SCHEMES = frozenset({"http", "https"})
_CONTROL_OR_SPACE_RE = re.compile(r"[\s\x00-\x1f\x7f]")
_GOOGLE_HOST_RE = re.compile(r"^(?:www\.)?google\.[a-z]{2,}(?:\.[a-z]{2,})?$")
_BING_HOST_RE = re.compile(r"^(?:[a-z0-9-]+\.)?bing\.com$")
_UNSUPPORTED_SCHEME_PREFIX_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


class UrlNormalizationError(ValueError):
    """Raised when a URL is malformed, uses an unsupported scheme, or contains credentials."""


@dataclass(frozen=True)
class NormalizedUrl:
    """Canonicalized HTTP/HTTPS URL and normalized hostname."""

    raw_url: str
    canonical_url: str
    scheme: str
    hostname: str
    base_host: str
    port: int | None
    path: str
    query: str


def is_ip_literal(hostname: str) -> bool:
    """Return True if hostname is an IPv4 or IPv6 literal."""
    bare = hostname[1:-1] if hostname.startswith("[") and hostname.endswith("]") else hostname
    try:
        ipaddress.ip_address(bare)
        return True
    except ValueError:
        return False


def normalize_hostname(hostname: str) -> str:
    """Normalize a hostname safely to lowercase IDNA ASCII and validate DNS labels."""
    cleaned = hostname.strip().rstrip(".").lower()
    if not cleaned:
        raise UrlNormalizationError("URL hostname cannot be empty.")

    if _CONTROL_OR_SPACE_RE.search(cleaned):
        raise UrlNormalizationError("Hostname contains invalid whitespace or control characters.")

    bare = cleaned[1:-1] if cleaned.startswith("[") and cleaned.endswith("]") else cleaned
    try:
        ip_obj = ipaddress.ip_address(bare)
        return str(ip_obj)
    except ValueError:
        pass

    try:
        ascii_host = cleaned.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise UrlNormalizationError(f"Invalid internationalized hostname '{hostname}'.") from exc

    labels = ascii_host.split(".")
    if len(labels) < 2:
        raise UrlNormalizationError(
            f"Hostname '{hostname}' must include a valid domain suffix."
        )

    for label in labels:
        if not label or len(label) > 63:
            raise UrlNormalizationError(f"Invalid DNS label in hostname '{hostname}'.")
        if label.startswith("-") or label.endswith("-"):
            raise UrlNormalizationError(f"Invalid hyphenation in hostname '{hostname}'.")
        if not all(ch.isalnum() or ch == "-" for ch in label):
            raise UrlNormalizationError(f"Invalid characters in hostname '{hostname}'.")

    return ascii_host


def strip_www_prefix(hostname: str) -> str:
    """Strip a single leading 'www.' label when hostname has >= 3 labels and is not an IP."""
    if is_ip_literal(hostname):
        return hostname
    labels = hostname.split(".")
    if len(labels) >= 3 and labels[0] == "www":
        return ".".join(labels[1:])
    return hostname


def _normalize_path(raw_path: str) -> str:
    if not raw_path:
        return "/"
    collapsed = raw_path
    while "//" in collapsed:
        collapsed = collapsed.replace("//", "/")
    normalized = posixpath.normpath(collapsed)
    if not normalized.startswith("/"):
        normalized = "/" + normalized
    if normalized == "/.":
        return "/"
    if len(normalized) > 1 and normalized.endswith("/"):
        normalized = normalized.rstrip("/") or "/"
    return normalized


def _unwrap_google_redirect(raw_url: str, parsed_hostname: str, parsed_path: str, parsed_query: str) -> str | None:
    """Extract target URL if user pasted a Google /url?q=... copy-link wrapper."""
    if parsed_path != "/url":
        return None
    if not _GOOGLE_HOST_RE.match(parsed_hostname):
        return None
    for key, val in parse_qsl(parsed_query, keep_blank_values=False):
        if key in {"q", "url"} and val.strip():
            candidate = val.strip()
            try:
                inner = urlsplit(candidate)
            except ValueError:
                return None
            if inner.scheme.lower() in ALLOWED_SCHEMES and inner.hostname:
                return candidate
    return None


def decode_bing_redirect_url(raw_url: str) -> str | None:
    """Decode a Microsoft Bing /ck/a?...&u=a1<urlsafe_b64> redirect URL without network I/O."""
    if not isinstance(raw_url, str):
        return None
    stripped = raw_url.strip()
    if not stripped or _CONTROL_OR_SPACE_RE.search(stripped):
        return None

    try:
        parsed = urlsplit(stripped)
    except ValueError:
        return None

    host = normalize_hostname(parsed.hostname) if parsed.hostname else ""
    if parsed.path != "/ck/a":
        return None
    if host and not _BING_HOST_RE.match(host):
        return None

    for key, val in parse_qsl(parsed.query, keep_blank_values=False):
        if key != "u" or not val.strip():
            continue
        encoded_val = val.strip()
        candidate: str | None = None
        if encoded_val.startswith(("http://", "https://")):
            candidate = encoded_val
        elif encoded_val.startswith("a1"):
            b64_part = encoded_val[2:]
            if not b64_part:
                return None
            padded = b64_part + ("=" * (-len(b64_part) % 4))
            try:
                decoded_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
                candidate = decoded_bytes.decode("utf-8").strip()
            except (ValueError, UnicodeDecodeError, binascii.Error):
                return None
        if not candidate or _CONTROL_OR_SPACE_RE.search(candidate):
            return None
        try:
            inner = urlsplit(candidate)
        except ValueError:
            return None
        if inner.scheme.lower() in ALLOWED_SCHEMES and inner.hostname:
            return candidate
    return None


def _unwrap_bing_redirect(parsed_hostname: str, parsed_path: str, parsed_query: str) -> str | None:
    """Extract target URL if user pasted a Bing /ck/a?...&u=a1... tracking wrapper."""
    if parsed_path != "/ck/a" or not _BING_HOST_RE.match(parsed_hostname):
        return None
    return decode_bing_redirect_url(f"https://{parsed_hostname}{parsed_path}?{parsed_query}")


def normalize_url(
    raw_url: str,
    *,
    allow_bare_host: bool = False,
    unwrap_google_redirect: bool = False,
    unwrap_bing_redirect: bool = False,
) -> NormalizedUrl:
    """Validate and normalize an HTTP/HTTPS URL cleanly without network calls."""
    if not isinstance(raw_url, str):
        raise UrlNormalizationError("URL must be a string.")
    stripped = raw_url.strip()
    if not stripped or len(stripped) > 2048:
        raise UrlNormalizationError("URL must be non-empty and at most 2048 characters.")
    if _CONTROL_OR_SPACE_RE.search(stripped):
        raise UrlNormalizationError("URL contains whitespace or control characters.")

    candidate = stripped
    if allow_bare_host and "://" not in candidate:
        if _UNSUPPORTED_SCHEME_PREFIX_RE.match(candidate) and not re.match(
            r"^[A-Za-z0-9.-]+:\d+(?:/|$)", candidate
        ):
            raise UrlNormalizationError(
                "Unsupported URL scheme; only HTTP and HTTPS URLs are allowed."
            )
        if candidate.startswith(("/", "\\", ".")):
            raise UrlNormalizationError("Relative or filesystem paths are not valid website URLs.")
        candidate = f"https://{candidate}"

    try:
        parsed = urlsplit(candidate)
    except ValueError as exc:
        raise UrlNormalizationError(f"Malformed URL: {exc}") from exc

    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UrlNormalizationError(
            f"Unsupported URL scheme '{scheme or 'none'}'; only HTTP and HTTPS are allowed."
        )

    if parsed.username or parsed.password or "@" in parsed.netloc:
        raise UrlNormalizationError("URLs containing embedded credentials are not allowed.")

    if not parsed.hostname:
        raise UrlNormalizationError("URL must include a valid hostname.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise UrlNormalizationError("Invalid port number in URL.") from exc

    if port is not None and (port < 1 or port > 65535):
        raise UrlNormalizationError("Port number out of valid range (1-65535).")

    norm_host = normalize_hostname(parsed.hostname)

    if unwrap_google_redirect:
        unwrapped = _unwrap_google_redirect(
            stripped, norm_host, parsed.path, parsed.query
        )
        if unwrapped is not None and unwrapped != stripped:
            return normalize_url(
                unwrapped,
                allow_bare_host=False,
                unwrap_google_redirect=False,
                unwrap_bing_redirect=False,
            )

    if unwrap_bing_redirect:
        unwrapped_bing = _unwrap_bing_redirect(norm_host, parsed.path, parsed.query)
        if unwrapped_bing is not None and unwrapped_bing != stripped:
            return normalize_url(
                unwrapped_bing,
                allow_bare_host=False,
                unwrap_google_redirect=False,
                unwrap_bing_redirect=False,
            )

    default_port = 443 if scheme == "https" else 80
    effective_port = None if port in (None, default_port) else port
    netloc_host = f"[{norm_host}]" if is_ip_literal(norm_host) and ":" in norm_host else norm_host
    netloc = f"{netloc_host}:{effective_port}" if effective_port is not None else netloc_host

    norm_path = _normalize_path(parsed.path)
    query_pairs = parse_qsl(parsed.query, keep_blank_values=True)
    norm_query = urlencode(query_pairs, doseq=True) if query_pairs else ""

    # Drop fragments and default ports deterministically.
    canonical = urlunsplit((scheme, netloc, norm_path, norm_query, ""))
    return NormalizedUrl(
        raw_url=stripped,
        canonical_url=canonical,
        scheme=scheme,
        hostname=norm_host,
        base_host=strip_www_prefix(norm_host),
        port=effective_port,
        path=norm_path,
        query=norm_query,
    )


def is_hostname_match(target_host: str, candidate_host: str) -> bool:
    """Match exact normalized host and subdomains at DNS label boundaries, rejecting lookalikes."""
    norm_target = strip_www_prefix(normalize_hostname(target_host))
    norm_candidate = normalize_hostname(candidate_host)

    if norm_candidate == norm_target:
        return True

    if is_ip_literal(norm_target) or is_ip_literal(norm_candidate):
        return False

    target_labels = norm_target.split(".")
    cand_labels = norm_candidate.split(".")
    if len(cand_labels) < len(target_labels):
        return False
    return cand_labels[-len(target_labels) :] == target_labels
