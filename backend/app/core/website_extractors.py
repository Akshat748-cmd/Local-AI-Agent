"""Deterministic JSON-LD, contact, social profile, and brand identity extractors."""

import json
import re
from typing import Any
from urllib.parse import parse_qs, unquote, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup

from app.core.url_scope import (
    UrlScopeError,
    canonicalize_url,
    normalize_hostname,
)
from app.schemas.website_extraction import (
    BrandAssetCandidate,
    ExtractionProvenance,
    PostalAddressItem,
    ProductServiceCandidate,
    SocialPlatform,
    SocialProfileCandidate,
    StructuredBusinessData,
    StructuredContactItem,
    StructuredPageIntelligence,
)

MAX_JSON_LD_SCRIPTS = 20
MAX_JSON_LD_SCRIPT_BYTES = 200_000
MAX_JSON_LD_NODES = 200
MAX_JSON_LD_DEPTH = 12
MAX_CONTACTS = 30
MAX_SOCIAL_PROFILES = 25
MAX_BRAND_ASSETS = 30
MAX_PRODUCTS_SERVICES = 30
MAX_ADDRESSES = 10
MAX_BREADCRUMBS = 10
MAX_TEXT_SCAN_CHARS = 100_000

_ALLOWED_HTTP_SCHEMES = frozenset({"http", "https"})

# Bounded non-backtracking patterns for visible contact detection
_EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9.-]{1,120}\.[A-Za-z]{2,24}\b"
)
_PHONE_RE = re.compile(
    r"(?:(?<=\s)|^)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,4}\)|\d{2,4})[\s.-]\d{3,4}[\s.-]\d{3,5}(?=\s|$|[.,;)])"
)
_HEX_OR_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{3,8}$|^[A-Za-z]{3,24}$")

_ORG_TYPES = frozenset({"organization", "corporation", "ngo", "educationalorganization"})
_LOCAL_BUSINESS_TYPES = frozenset(
    {
        "localbusiness",
        "professionalservice",
        "restaurant",
        "store",
        "medicalbusiness",
        "legalservice",
        "financialservice",
        "realestateagent",
        "automotivedealership",
        "lodgingbusiness",
        "healthandbeautybusiness",
        "homeandconstructionbusiness",
    }
)
_WEBSITE_TYPES = frozenset({"website"})
_WEBPAGE_TYPES = frozenset({"webpage", "aboutpage", "contactpage", "itempage", "collectionpage"})
_PRODUCT_TYPES = frozenset({"product", "individualproduct", "productmodel"})
_SERVICE_TYPES = frozenset({"service", "webapi", "financialproduct"})
_BREADCRUMB_TYPES = frozenset({"breadcrumblist"})

_SOCIAL_PLATFORM_DOMAINS: tuple[tuple[SocialPlatform, tuple[str, ...]], ...] = (
    ("linkedin", ("linkedin.com",)),
    ("instagram", ("instagram.com",)),
    ("facebook", ("facebook.com", "fb.com")),
    ("x_twitter", ("x.com", "twitter.com")),
    ("youtube", ("youtube.com", "youtu.be")),
    ("pinterest", ("pinterest.com", "pin.it")),
)


def _clean_str(value: Any, max_len: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        return None
    return cleaned[:max_len]


def _resolve_http_url(raw: Any, base_url: str) -> str | None:
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    if not stripped or len(stripped) > 2048:
        return None
    resolved = urljoin(base_url, stripped)
    try:
        parsed = urlsplit(resolved)
    except ValueError:
        return None
    if parsed.scheme.lower() not in _ALLOWED_HTTP_SCHEMES:
        return None
    if parsed.username or parsed.password or not parsed.hostname:
        return None
    return resolved[:2048]


def _normalize_schema_types(raw_type: Any) -> list[str]:
    items = raw_type if isinstance(raw_type, list) else [raw_type]
    types: list[str] = []
    for entry in items:
        if not isinstance(entry, str):
            continue
        cleaned = entry.strip()
        if not cleaned:
            continue
        if "/" in cleaned:
            cleaned = cleaned.rsplit("/", 1)[-1]
        if ":" in cleaned:
            cleaned = cleaned.rsplit(":", 1)[-1]
        if cleaned:
            types.append(cleaned)
    return types


def _flatten_json_ld_nodes(
    payload: Any,
    *,
    max_nodes: int = MAX_JSON_LD_NODES,
    max_depth: int = MAX_JSON_LD_DEPTH,
) -> tuple[list[dict[str, Any]], bool]:
    nodes: list[dict[str, Any]] = []
    truncated = False

    def _walk(item: Any, depth: int) -> None:
        nonlocal truncated
        if truncated or depth > max_depth:
            if depth > max_depth:
                truncated = True
            return
        if isinstance(item, list):
            for child in item:
                if len(nodes) >= max_nodes:
                    truncated = True
                    return
                _walk(child, depth + 1)
            return
        if isinstance(item, dict):
            if len(nodes) >= max_nodes:
                truncated = True
                return
            if "@type" in item:
                nodes.append(item)
            graph = item.get("@graph")
            if graph is not None:
                _walk(graph, depth + 1)

    _walk(payload, 0)
    return nodes, truncated


def _parse_postal_address(raw_addr: Any, source_url: str) -> PostalAddressItem | None:
    if isinstance(raw_addr, str):
        formatted = _clean_str(raw_addr, 500)
        if not formatted:
            return None
        return PostalAddressItem(
            formatted=formatted,
            provenance=ExtractionProvenance(
                source_url=source_url,
                method="json_ld",
                detail="PostalAddress string",
            ),
        )
    if not isinstance(raw_addr, dict):
        return None

    street = _clean_str(raw_addr.get("streetAddress"), 300)
    locality = _clean_str(raw_addr.get("addressLocality"), 150)
    region = _clean_str(raw_addr.get("addressRegion"), 150)
    postal_code = _clean_str(raw_addr.get("postalCode"), 64)
    country_raw = raw_addr.get("addressCountry")
    if isinstance(country_raw, dict):
        country = _clean_str(country_raw.get("name"), 120)
    else:
        country = _clean_str(country_raw, 120)

    parts = [p for p in (street, locality, region, postal_code, country) if p]
    if not parts:
        return None
    formatted = ", ".join(parts)[:500]
    return PostalAddressItem(
        street_address=street,
        locality=locality,
        region=region,
        postal_code=postal_code,
        country=country,
        formatted=formatted,
        provenance=ExtractionProvenance(
            source_url=source_url,
            method="json_ld",
            detail="Schema.org PostalAddress",
        ),
    )


def _extract_offer_price(raw_offers: Any) -> tuple[str | None, str | None]:
    offer_obj: dict[str, Any] | None = None
    if isinstance(raw_offers, dict):
        offer_obj = raw_offers
    elif isinstance(raw_offers, list):
        for item in raw_offers:
            if isinstance(item, dict):
                offer_obj = item
                break
    if offer_obj is None:
        return None, None

    currency = _clean_str(offer_obj.get("priceCurrency"), 32)
    raw_price = offer_obj.get("price")
    if raw_price is None:
        low = offer_obj.get("lowPrice")
        high = offer_obj.get("highPrice")
        if low is not None and high is not None:
            raw_price = f"{low} - {high}"
        elif low is not None:
            raw_price = str(low)
    price_str = _clean_str(str(raw_price), 120) if raw_price is not None else None
    return price_str, currency


def _extract_logo_url(raw_logo: Any, source_url: str) -> str | None:
    if isinstance(raw_logo, str):
        return _resolve_http_url(raw_logo, source_url)
    if isinstance(raw_logo, dict):
        return _resolve_http_url(raw_logo.get("url") or raw_logo.get("contentUrl"), source_url)
    if isinstance(raw_logo, list):
        for entry in raw_logo:
            resolved = _extract_logo_url(entry, source_url)
            if resolved:
                return resolved
    return None


def classify_social_platform(url: str) -> SocialPlatform | None:
    """Classify an external URL strictly by exact/subdomain match on supported social domains."""
    try:
        parsed = urlsplit(url)
        host = normalize_hostname(parsed.hostname or "")
    except (ValueError, UrlScopeError):
        return None

    for platform, domains in _SOCIAL_PLATFORM_DOMAINS:
        for dom in domains:
            if host == dom or host.endswith(f".{dom}"):
                return platform
    return None


def canonicalize_social_profile_url(
    raw_url: str,
    *,
    base_url: str | None = None,
) -> tuple[SocialPlatform, str] | None:
    """Canonicalize a social URL and drop share/content/video links.

    Returns ``(platform, normalized_url)`` for profile/channel/page URLs, or ``None``.
    """
    try:
        parsed_raw = urlsplit(raw_url.strip())
    except ValueError:
        return None

    raw_host = (parsed_raw.hostname or "").strip().lower()
    if raw_host.startswith("www."):
        raw_host = raw_host[4:]
    elif raw_host.startswith("m."):
        raw_host = raw_host[2:]

    # Reject WhatsApp share links containing text= query
    if raw_host in {"wa.me", "api.whatsapp.com", "whatsapp.com"}:
        if "text" in parse_qs(parsed_raw.query):
            return None
        return None

    try:
        canon = canonicalize_url(raw_url, base_url=base_url)
    except UrlScopeError:
        return None

    platform = classify_social_platform(canon)
    if platform is None:
        return None

    parsed = urlsplit(canon)
    try:
        host = normalize_hostname(parsed.hostname or "")
    except UrlScopeError:
        return None

    for prefix in ("www.", "m.", "mobile."):
        if host.startswith(prefix):
            host = host[len(prefix) :]
            break

    if host == "twitter.com":
        host = "x.com"

    # Drop shorteners and bare root URLs without a profile/page path
    if host in {"youtu.be", "pin.it"}:
        return None

    path_clean = parsed.path.rstrip("/")
    if not path_clean:
        return None

    path_low = path_clean.lower()

    if platform == "youtube":
        if (
            path_low == "/watch"
            or path_low.startswith("/watch/")
            or path_low == "/embed"
            or path_low.startswith("/embed/")
            or path_low == "/shorts"
            or path_low.startswith("/shorts/")
        ):
            return None
    elif platform == "facebook":
        if (
            path_low.startswith("/sharer")
            or path_low.startswith("/share")
            or path_low.startswith("/photo")
            or "/posts/" in path_low
            or path_low.endswith("/posts")
            or "/events/" in path_low
            or path_low == "/events"
        ):
            return None
    elif platform == "x_twitter":
        if (
            path_low.startswith("/intent/")
            or path_low == "/intent"
            or path_low.startswith("/share")
            or "/status/" in path_low
        ):
            return None
    elif platform == "linkedin":
        if (
            path_low.startswith("/sharearticle")
            or path_low.startswith("/feed/")
            or path_low == "/feed"
            or path_low.startswith("/posts/")
            or "/posts/" in path_low
        ):
            return None
    elif platform == "instagram":
        if path_low.startswith("/p/") or path_low.startswith("/reel/"):
            return None
    elif platform == "pinterest":
        if path_low.startswith("/pin/"):
            return None

    normalized = urlunsplit((parsed.scheme.lower(), host, path_clean, "", ""))
    return platform, normalized


def _normalize_phone_key(phone: str) -> str:
    digits = "".join(ch for ch in phone if ch.isdigit())
    return digits


def _is_plausible_phone(candidate: str) -> bool:
    digits = _normalize_phone_key(candidate)
    if len(digits) < 7 or len(digits) > 15:
        return False
    # Reject obvious non-phone date/range shapes like 2024-2025 or 1999-01-01
    if re.fullmatch(r"(?:19|20)\d{2}[-./](?:19|20)\d{2}", candidate.strip()):
        return False
    if re.fullmatch(r"(?:19|20)\d{2}[-./]\d{2}[-./]\d{2}", candidate.strip()):
        return False
    return True


def _extract_json_ld_intelligence(
    soup: BeautifulSoup,
    *,
    source_url: str,
) -> tuple[
    StructuredBusinessData,
    list[StructuredContactItem],
    list[str],
    list[str],
]:
    """Parse JSON-LD scripts cleanly with strict size, depth, and node bounds."""
    business = StructuredBusinessData()
    contacts: list[StructuredContactItem] = []
    same_as_urls: list[str] = []
    logo_urls: list[str] = []

    seen_types: set[str] = set()
    seen_products: set[tuple[str, str]] = set()
    seen_addresses: set[str] = set()

    scripts = soup.find_all(
        "script",
        attrs={"type": re.compile(r"^\s*application/ld\+json", re.IGNORECASE)},
    )
    if len(scripts) > MAX_JSON_LD_SCRIPTS:
        business.truncated = True

    for script in scripts[:MAX_JSON_LD_SCRIPTS]:
        raw_text = script.string if script.string is not None else script.get_text()
        if not isinstance(raw_text, str) or not raw_text.strip():
            continue
        if len(raw_text.encode("utf-8", errors="replace")) > MAX_JSON_LD_SCRIPT_BYTES:
            business.truncated = True
            continue

        business.json_ld_scripts_processed += 1
        try:
            parsed = json.loads(raw_text)
        except ValueError:
            business.json_ld_parse_errors += 1
            continue

        nodes, node_truncated = _flatten_json_ld_nodes(parsed)
        if node_truncated:
            business.truncated = True

        for node in nodes:
            node_types = _normalize_schema_types(node.get("@type"))
            for t_name in node_types:
                if t_name not in seen_types and len(business.schema_types_found) < 30:
                    seen_types.add(t_name)
                    business.schema_types_found.append(t_name[:80])

            low_types = {t.lower() for t in node_types}

            if low_types & (_ORG_TYPES | _LOCAL_BUSINESS_TYPES):
                org_name = _clean_str(node.get("name") or node.get("legalName"), 300)
                if org_name and business.organization_name is None:
                    business.organization_name = org_name
                desc = _clean_str(node.get("description"), 1000)
                if desc and business.description is None:
                    business.description = desc
                site_url = _resolve_http_url(node.get("url"), source_url)
                if site_url and business.website_url is None:
                    business.website_url = site_url

                logo = _extract_logo_url(node.get("logo"), source_url)
                if logo and logo not in logo_urls:
                    logo_urls.append(logo)

                tel = _clean_str(node.get("telephone"), 100)
                if tel:
                    contacts.append(
                        StructuredContactItem(
                            contact_type="phone",
                            value=tel,
                            label="JSON-LD telephone",
                            provenance=ExtractionProvenance(
                                source_url=source_url,
                                method="json_ld",
                                detail="Organization/LocalBusiness telephone",
                            ),
                        )
                    )
                email = _clean_str(node.get("email"), 200)
                if email:
                    cleaned_email = email.removeprefix("mailto:").strip()
                    if _EMAIL_RE.fullmatch(cleaned_email):
                        contacts.append(
                            StructuredContactItem(
                                contact_type="email",
                                value=cleaned_email,
                                label="JSON-LD email",
                                provenance=ExtractionProvenance(
                                    source_url=source_url,
                                    method="json_ld",
                                    detail="Organization/LocalBusiness email",
                                ),
                            )
                        )

                raw_addresses = node.get("address")
                addr_list = raw_addresses if isinstance(raw_addresses, list) else [raw_addresses]
                for addr_item in addr_list:
                    parsed_addr = _parse_postal_address(addr_item, source_url)
                    if parsed_addr is not None:
                        key = parsed_addr.formatted.lower()
                        if key not in seen_addresses and len(business.addresses) < MAX_ADDRESSES:
                            seen_addresses.add(key)
                            business.addresses.append(parsed_addr)
                            contacts.append(
                                StructuredContactItem(
                                    contact_type="address",
                                    value=parsed_addr.formatted[:300],
                                    label="JSON-LD address",
                                    provenance=parsed_addr.provenance,
                                )
                            )

                raw_same_as = node.get("sameAs")
                same_list = raw_same_as if isinstance(raw_same_as, list) else [raw_same_as]
                for item in same_list:
                    resolved = _resolve_http_url(item, source_url)
                    if resolved and resolved not in same_as_urls:
                        same_as_urls.append(resolved)

            if low_types & _WEBSITE_TYPES:
                ws_name = _clean_str(node.get("name"), 300)
                if ws_name and business.website_name is None:
                    business.website_name = ws_name
                ws_url = _resolve_http_url(node.get("url"), source_url)
                if ws_url and business.website_url is None:
                    business.website_url = ws_url
                ws_desc = _clean_str(node.get("description"), 1000)
                if ws_desc and business.description is None:
                    business.description = ws_desc

            if low_types & _WEBPAGE_TYPES:
                wp_name = _clean_str(node.get("name"), 300)
                if wp_name and business.website_name is None:
                    business.website_name = wp_name
                wp_desc = _clean_str(node.get("description"), 1000)
                if wp_desc and business.description is None:
                    business.description = wp_desc

            if low_types & (_PRODUCT_TYPES | _SERVICE_TYPES):
                kind = "service" if (low_types & _SERVICE_TYPES) and not (low_types & _PRODUCT_TYPES) else "product"
                name = _clean_str(node.get("name"), 300)
                if name:
                    key = (kind, name.lower())
                    if key not in seen_products and len(business.products_and_services) < MAX_PRODUCTS_SERVICES:
                        seen_products.add(key)
                        price, currency = _extract_offer_price(node.get("offers"))
                        business.products_and_services.append(
                            ProductServiceCandidate(
                                item_type=kind,
                                name=name,
                                description=_clean_str(node.get("description"), 600),
                                price=price,
                                price_currency=currency,
                                url=_resolve_http_url(node.get("url"), source_url),
                                provenance=ExtractionProvenance(
                                    source_url=source_url,
                                    method="json_ld",
                                    detail=f"Schema.org {', '.join(node_types)}",
                                ),
                            )
                        )

            if low_types & _BREADCRUMB_TYPES:
                elements = node.get("itemListElement")
                if isinstance(elements, list) and len(business.breadcrumbs) < MAX_BREADCRUMBS:
                    sorted_els = sorted(
                        [el for el in elements if isinstance(el, dict)],
                        key=lambda x: x.get("position", 0) if isinstance(x.get("position"), int) else 0,
                    )
                    trail: list[str] = []
                    for el in sorted_els[:20]:
                        label = _clean_str(el.get("name"), 150)
                        if not label and isinstance(el.get("item"), dict):
                            label = _clean_str(el["item"].get("name"), 150)
                        if label:
                            trail.append(label)
                    if trail:
                        business.breadcrumbs.append(trail)

    return business, contacts, same_as_urls, logo_urls


def _extract_contacts(
    soup: BeautifulSoup,
    readable_text: str,
    *,
    source_url: str,
    json_ld_contacts: list[StructuredContactItem],
) -> list[StructuredContactItem]:
    results: list[StructuredContactItem] = []
    seen_emails: set[str] = set()
    seen_phones: set[str] = set()
    seen_addresses: set[str] = set()

    def _add(item: StructuredContactItem) -> None:
        if len(results) >= MAX_CONTACTS:
            return
        if item.contact_type == "email":
            key = item.value.lower()
            if key in seen_emails:
                return
            seen_emails.add(key)
        elif item.contact_type == "phone":
            key = _normalize_phone_key(item.value)
            if len(key) < 7 or key in seen_phones:
                return
            seen_phones.add(key)
        else:
            key = " ".join(item.value.lower().split())
            if not key or key in seen_addresses:
                return
            seen_addresses.add(key)
        results.append(item)

    for item in json_ld_contacts:
        _add(item)

    # 1. Explicit mailto: and tel: anchor hrefs
    for anchor in soup.find_all("a", href=True):
        href_raw = str(anchor.get("href", "")).strip()
        low_href = href_raw.lower()
        link_label = _clean_str(anchor.get_text(" ", strip=True), 150)
        if low_href.startswith("mailto:"):
            addr_part = unquote(href_raw[7:].split("?", 1)[0]).strip()
            if addr_part and _EMAIL_RE.fullmatch(addr_part):
                _add(
                    StructuredContactItem(
                        contact_type="email",
                        value=addr_part[:300],
                        label=link_label,
                        provenance=ExtractionProvenance(
                            source_url=source_url,
                            method="html_link",
                            detail="mailto: anchor",
                        ),
                    )
                )
        elif low_href.startswith("tel:"):
            phone_part = unquote(href_raw[4:].split("?", 1)[0]).strip()
            if phone_part and len(_normalize_phone_key(phone_part)) >= 7:
                _add(
                    StructuredContactItem(
                        contact_type="phone",
                        value=phone_part[:100],
                        label=link_label,
                        provenance=ExtractionProvenance(
                            source_url=source_url,
                            method="html_link",
                            detail="tel: anchor",
                        ),
                    )
                )

    # 2. <address> HTML tags
    for addr_tag in soup.find_all("address"):
        addr_text = _clean_str(addr_tag.get_text(" ", strip=True), 300)
        if addr_text and len(addr_text) >= 6:
            _add(
                StructuredContactItem(
                    contact_type="address",
                    value=addr_text,
                    label="HTML <address>",
                    provenance=ExtractionProvenance(
                        source_url=source_url,
                        method="html_tag",
                        detail="<address> element",
                    ),
                )
            )

    # 3. Visible emails and phone numbers in bounded readable text
    bounded_text = readable_text[:MAX_TEXT_SCAN_CHARS]
    for match in _EMAIL_RE.findall(bounded_text):
        _add(
            StructuredContactItem(
                contact_type="email",
                value=match[:300],
                provenance=ExtractionProvenance(
                    source_url=source_url,
                    method="text_regex",
                    detail="Visible page text email",
                ),
            )
        )

    for match in _PHONE_RE.findall(bounded_text):
        cleaned_phone = _clean_str(match, 100)
        if cleaned_phone and _is_plausible_phone(cleaned_phone):
            _add(
                StructuredContactItem(
                    contact_type="phone",
                    value=cleaned_phone,
                    provenance=ExtractionProvenance(
                        source_url=source_url,
                        method="text_regex",
                        detail="Visible page text phone",
                    ),
                )
            )

    return results


def _extract_social_profiles(
    soup: BeautifulSoup,
    *,
    source_url: str,
    json_ld_same_as: list[str],
) -> list[SocialProfileCandidate]:
    profiles: list[SocialProfileCandidate] = []
    seen_urls: set[str] = set()

    def _add(raw_url: str, method: str, detail: str) -> None:
        if len(profiles) >= MAX_SOCIAL_PROFILES:
            return
        normalized = canonicalize_social_profile_url(raw_url, base_url=source_url)
        if normalized is None:
            return
        platform, canon = normalized
        if canon in seen_urls:
            return
        seen_urls.add(canon)
        profiles.append(
            SocialProfileCandidate(
                platform=platform,
                url=canon,
                provenance=ExtractionProvenance(
                    source_url=source_url,
                    method=method,  # type: ignore[arg-type]
                    detail=detail,
                ),
            )
        )

    for same_url in json_ld_same_as:
        _add(same_url, "json_ld", "Schema.org sameAs")

    for anchor in soup.find_all("a", href=True):
        href_raw = str(anchor.get("href", "")).strip()
        if not href_raw or href_raw.startswith("#"):
            continue
        _add(href_raw, "html_link", "Anchor href")

    return profiles


def _extract_brand_assets(
    soup: BeautifulSoup,
    *,
    source_url: str,
    organization_name: str | None,
    json_ld_logos: list[str],
) -> list[BrandAssetCandidate]:
    assets: list[BrandAssetCandidate] = []
    seen: set[tuple[str, str]] = set()

    def _add(asset_type: str, value: str, method: str, detail: str) -> None:
        if len(assets) >= MAX_BRAND_ASSETS:
            return
        cleaned = value.strip()[:2048]
        if not cleaned:
            return
        key = (asset_type, cleaned.lower())
        if key in seen:
            return
        seen.add(key)
        assets.append(
            BrandAssetCandidate(
                asset_type=asset_type,  # type: ignore[arg-type]
                value=cleaned,
                provenance=ExtractionProvenance(
                    source_url=source_url,
                    method=method,  # type: ignore[arg-type]
                    detail=detail,
                ),
            )
        )

    # 1. JSON-LD logos
    for logo_url in json_ld_logos:
        _add("logo", logo_url, "json_ld", "Schema.org logo")

    # 2. Favicon and Touch Icon links
    for link in soup.find_all("link"):
        rels = [str(r).strip().lower() for r in (link.get("rel") or [])]
        if any(rel in {"icon", "shortcut", "apple-touch-icon"} or "icon" in rel for rel in rels):
            href = _resolve_http_url(link.get("href"), source_url)
            if href:
                _add("favicon", href, "html_link", f"link[rel={' '.join(rels)}]")

    # 3. OpenGraph image & theme-color meta tags
    for meta in soup.find_all("meta"):
        prop = str(meta.get("property", "")).strip().lower()
        name = str(meta.get("name", "")).strip().lower()
        content_val = meta.get("content")
        if not isinstance(content_val, str) or not content_val.strip():
            continue
        if prop in {"og:image", "og:image:url"} or name == "twitter:image":
            resolved = _resolve_http_url(content_val, source_url)
            if resolved:
                _add("og_image", resolved, "html_meta", f"meta[{prop or name}]")
        elif name == "theme-color":
            color_val = content_val.strip()[:64]
            if _HEX_OR_COLOR_RE.match(color_val):
                _add("theme_color", color_val, "html_meta", "meta[theme-color]")

    # 4. Evidenced <img> logo candidates and brand alt texts
    org_token = organization_name.lower() if organization_name else None
    for img in soup.find_all("img"):
        src = _resolve_http_url(img.get("src"), source_url)
        alt_text = _clean_str(img.get("alt"), 200)
        classes = " ".join(str(c) for c in (img.get("class") or [])).lower()
        img_id = str(img.get("id", "")).lower()
        alt_low = (alt_text or "").lower()
        src_low = (src or "").lower()

        has_logo_evidence = (
            "logo" in alt_low
            or "logo" in classes
            or "logo" in img_id
            or "logo" in src_low
        )
        if src and has_logo_evidence:
            _add("logo", src, "html_tag", "img with explicit logo marker")

        if alt_text and (
            "logo" in alt_low
            or "brand" in alt_low
            or (org_token is not None and len(org_token) >= 3 and org_token in alt_low)
        ):
            _add("brand_alt_text", alt_text, "html_tag", "img brand/logo alt text")

    return assets


def extract_json_ld_bundle(
    soup: BeautifulSoup,
    *,
    source_url: str,
) -> tuple[
    StructuredBusinessData,
    list[StructuredContactItem],
    list[str],
    list[str],
]:
    """Extract JSON-LD structured data prior to stripping <script> tags."""
    return _extract_json_ld_intelligence(soup, source_url=source_url)


def extract_page_intelligence(
    soup: BeautifulSoup,
    readable_text: str,
    *,
    requested_url: str,
    final_url: str,
    pre_extracted_json_ld: tuple[
        StructuredBusinessData,
        list[StructuredContactItem],
        list[str],
        list[str],
    ]
    | None = None,
) -> StructuredPageIntelligence:
    """Run all Stage 2 deterministic extractors cleanly on parsed HTML (never fetching remote URLs)."""
    try:
        canon_req = canonicalize_url(requested_url)
    except UrlScopeError:
        canon_req = None
    try:
        canon_final = canonicalize_url(final_url)
    except UrlScopeError:
        canon_final = None

    source_url = canon_final or final_url

    if pre_extracted_json_ld is not None:
        business, json_ld_contacts, same_as_urls, logo_urls = pre_extracted_json_ld
    else:
        business, json_ld_contacts, same_as_urls, logo_urls = _extract_json_ld_intelligence(
            soup, source_url=source_url
        )
    contacts = _extract_contacts(
        soup,
        readable_text,
        source_url=source_url,
        json_ld_contacts=json_ld_contacts,
    )
    social_profiles = _extract_social_profiles(
        soup,
        source_url=source_url,
        json_ld_same_as=same_as_urls,
    )
    brand_assets = _extract_brand_assets(
        soup,
        source_url=source_url,
        organization_name=business.organization_name,
        json_ld_logos=logo_urls,
    )

    return StructuredPageIntelligence(
        canonical_requested_url=canon_req,
        canonical_final_url=canon_final,
        business_data=business,
        contacts=contacts,
        social_profiles=social_profiles,
        brand_assets=brand_assets,
    )
