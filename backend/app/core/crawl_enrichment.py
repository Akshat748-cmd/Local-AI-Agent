"""Per-page crawl enrichment: main content, robots/canonical meta, link graph edges and images.

Everything here is deterministic (no LLM) and runs inside the crawler's parse thread pool.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import posixpath
import re
from typing import Any
from urllib.parse import urljoin, urlsplit

from lxml import html as lxml_html

from app.core.brand_kit import extract_style_stats
from app.core.logging import get_logger
from app.core.tech_detect import INLINE_SCRIPT_MARKERS
from app.core.url_scope import DomainScopePolicy, UrlScopeError, canonicalize_url_parts

logger = get_logger(__name__)

try:  # Optional high-quality main-content extractor.
    import trafilatura  # type: ignore[import-untyped]
except Exception:  # pragma: no cover - optional dependency
    trafilatura = None  # type: ignore[assignment]

MAX_MAIN_TEXT_BYTES = 102_400
MIN_MAIN_WORDS = 50
MAX_LINKS_PER_PAGE = 500
MAX_IMAGES_PER_PAGE = 100
MIN_IMAGE_DIMENSION = 100
BOILERPLATE_PAGE_SHARE = 0.6
BOILERPLATE_MIN_PAGES = 3

LinkPosition = str  # "nav" | "header" | "footer" | "main" | "other"
CHROME_POSITIONS = frozenset({"nav", "header", "footer"})

_REMOVE_TAGS = (
    "nav",
    "header",
    "footer",
    "aside",
    "form",
    "script",
    "style",
    "noscript",
    "svg",
    "iframe",
    "template",
    "button",
    "select",
)
_CONSENT_RE = re.compile(r"cookie|consent|gdpr", re.IGNORECASE)
_SKIP_LINK_RE = re.compile(r"skip[-_ ]?(to|link|nav)|screen-reader|sr-only", re.IGNORECASE)
_WS_RE = re.compile(r"[ \t\r\f\v]+")
_PIXEL_HOST_HINTS = (
    "facebook.com/tr",
    "google-analytics.com",
    "googletagmanager.com",
    "doubleclick.net",
    "bat.bing.com",
    "analytics.twitter.com",
    "px.ads.linkedin.com",
    "pixel.",
    "/pixel",
    "scorecardresearch.com",
    "quantserve.com",
)
_IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp", ""})
_SRCSET_W_RE = re.compile(r"(\S+)\s+(\d+)w")


@dataclass
class PageEnrichment:
    """Deterministic enrichment computed from one HTML document."""

    main_text: str = ""
    main_word_count: int = 0
    main_text_method: str = "none"
    canonical_declared: str | None = None
    robots_meta: str | None = None
    noindex: bool = False
    nofollow: bool = False
    links: list[dict[str, Any]] = field(default_factory=list)
    images: list[dict[str, Any]] = field(default_factory=list)
    head_assets: dict[str, Any] = field(default_factory=dict)


def _truncate_utf8(text: str, max_bytes: int) -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def _clean_lines(text: str) -> str:
    lines: list[str] = []
    for raw in text.splitlines():
        line = _WS_RE.sub(" ", raw).strip()
        if line:
            lines.append(line)
    return "\n".join(lines)


def _ancestor_position(el: Any) -> LinkPosition:
    """Classify where an element sits: nav/header/footer/main/other."""
    in_main = False
    node = el.getparent()
    while node is not None:
        tag = node.tag if isinstance(node.tag, str) else ""
        tag = tag.lower()
        if tag == "nav":
            return "nav"
        if tag == "header":
            return "header"
        if tag == "footer":
            return "footer"
        if tag in {"main", "article"}:
            in_main = True
        role = (node.get("role") or "").lower() if hasattr(node, "get") else ""
        if role == "navigation":
            return "nav"
        if role == "contentinfo":
            return "footer"
        if role == "banner":
            return "header"
        if role == "main":
            in_main = True
        node = node.getparent()
    return "main" if in_main else "other"


def _parse_int(value: Any) -> int | None:
    if value is None:
        return None
    match = re.match(r"\s*(\d+)", str(value))
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _is_consent_or_skip(el: Any) -> bool:
    attrs = " ".join(
        str(el.get(name) or "") for name in ("id", "class", "aria-label")
    )
    if attrs and _CONSENT_RE.search(attrs):
        return True
    if el.tag == "a":
        href = str(el.get("href") or "")
        text = el.text_content() if hasattr(el, "text_content") else ""
        if href.startswith("#") and (
            _SKIP_LINK_RE.search(attrs) or "skip to" in text.lower()
        ):
            return True
    if attrs and _SKIP_LINK_RE.search(attrs):
        return True
    return False


def _rule_based_main_text(doc: Any) -> str:
    """Strip chrome/boilerplate elements and return text from <main>/<article> or <body>."""
    for el in list(doc.iter()):
        if not isinstance(el.tag, str):
            continue
        tag = el.tag.lower()
        parent = el.getparent()
        if parent is None:
            continue
        if tag in _REMOVE_TAGS or _is_consent_or_skip(el):
            el.drop_tree()
    containers = doc.xpath("//main | //*[@role='main']")
    if not containers:
        articles = doc.xpath("//article")
        if articles:
            containers = [max(articles, key=lambda a: len(a.text_content() or ""))]
    if not containers:
        body = doc.find("body")
        containers = [body if body is not None else doc]
    parts: list[str] = []
    for container in containers:
        for br in container.iter("br"):
            br.tail = "\n" + (br.tail or "")
        for block in container.iter(
            "p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article"
        ):
            block.tail = "\n" + (block.tail or "")
        parts.append(container.text_content() or "")
    return _clean_lines("\n".join(parts))


def _trafilatura_main_text(html_text: str, url: str) -> str:
    if trafilatura is None:
        return ""
    try:
        extracted = trafilatura.extract(
            html_text,
            url=url,
            include_comments=False,
            include_tables=True,
            include_links=False,
            include_images=False,
            favor_recall=True,
            deduplicate=False,
        )
    except Exception:  # pragma: no cover - library edge cases
        return ""
    return _clean_lines(extracted or "")


def extract_main_text(html_bytes: bytes, *, url: str) -> tuple[str, str]:
    """Return (main_text, method). Prefers trafilatura; falls back to rule-based when < 50 words."""
    try:
        html_text = html_bytes.decode("utf-8", errors="replace")
    except Exception:  # pragma: no cover
        html_text = ""
    traf = _trafilatura_main_text(html_text, url) if html_text else ""
    if len(traf.split()) >= MIN_MAIN_WORDS:
        return _truncate_utf8(traf, MAX_MAIN_TEXT_BYTES), "trafilatura"
    try:
        doc = lxml_html.document_fromstring(html_bytes)
    except Exception:
        return _truncate_utf8(traf, MAX_MAIN_TEXT_BYTES), "trafilatura" if traf else "none"
    rule = _rule_based_main_text(doc)
    if len(rule.split()) >= len(traf.split()):
        return _truncate_utf8(rule, MAX_MAIN_TEXT_BYTES), "rules"
    return _truncate_utf8(traf, MAX_MAIN_TEXT_BYTES), "trafilatura"


def _robots_flags(values: list[str]) -> tuple[bool, bool]:
    tokens: set[str] = set()
    for val in values:
        for tok in re.split(r"[,\s]+", val.lower()):
            tok = tok.strip()
            if ":" in tok:  # "googlebot: noindex" style in X-Robots-Tag
                tok = tok.split(":", 1)[1].strip()
            if tok:
                tokens.add(tok)
    noindex = "noindex" in tokens or "none" in tokens
    nofollow = "nofollow" in tokens or "none" in tokens
    return noindex, nofollow


def _safe_canonical(url: str) -> str | None:
    try:
        return canonicalize_url_parts(url).canonical_url
    except UrlScopeError:
        return None


def _image_src(img: Any, base_url: str) -> tuple[str | None, int | None]:
    candidates = [
        img.get("src"),
        img.get("data-src"),
        img.get("data-lazy-src"),
        img.get("data-original"),
    ]
    srcset_w: int | None = None
    srcset = img.get("srcset") or img.get("data-srcset")
    best_srcset_url: str | None = None
    if srcset:
        best = None
        for match in _SRCSET_W_RE.finditer(srcset):
            width = int(match.group(2))
            if best is None or width > best[1]:
                best = (match.group(1), width)
        if best is not None:
            best_srcset_url, srcset_w = best
    chosen = next((c for c in candidates if c and str(c).strip()), None) or best_srcset_url
    if not chosen:
        return None, srcset_w
    chosen = str(chosen).strip()
    if chosen.startswith("data:"):
        return None, srcset_w
    resolved = urljoin(base_url, chosen)
    if urlsplit(resolved).scheme.lower() not in {"http", "https"}:
        return None, srcset_w
    return resolved[:2048], srcset_w


def _is_pixel_or_icon(src: str, width: int | None, height: int | None, attrs: str) -> bool:
    low = src.lower()
    if any(hint in low for hint in _PIXEL_HOST_HINTS):
        return True
    path = urlsplit(low).path
    ext = posixpath.splitext(path)[1]
    if ext == ".svg" or ext == ".ico":
        return True
    if ext not in _IMAGE_EXTS:
        return True
    if (width is not None and width <= 1) or (height is not None and height <= 1):
        return True
    if (width is not None and width < MIN_IMAGE_DIMENSION) or (
        height is not None and height < MIN_IMAGE_DIMENSION
    ):
        return True
    if "sprite" in low or "sprite" in attrs:
        return True
    return False


def extract_page_enrichment(
    html_bytes: bytes,
    *,
    final_url: str,
    x_robots_tag: str | None = None,
) -> PageEnrichment:
    """Compute main text, robots/canonical meta, internal/external link edges and images."""
    result = PageEnrichment()
    main_text, method = extract_main_text(html_bytes, url=final_url)
    result.main_text = main_text
    result.main_word_count = len(main_text.split()) if main_text else 0
    result.main_text_method = method

    try:
        doc = lxml_html.document_fromstring(html_bytes)
    except Exception:
        return result

    try:
        result.head_assets = extract_head_assets(doc, final_url)
    except Exception as exc:  # pragma: no cover - never fail a page on asset capture
        logger.warning("Head asset capture failed", extra={"url": final_url, "error": str(exc)})

    # Robots meta + X-Robots-Tag
    robots_values: list[str] = []
    for meta in doc.xpath("//meta[@name]"):
        name = str(meta.get("name") or "").strip().lower()
        if name in {"robots", "googlebot"}:
            content = str(meta.get("content") or "").strip()
            if content:
                robots_values.append(content)
    if x_robots_tag:
        robots_values.append(x_robots_tag)
    if robots_values:
        result.robots_meta = " | ".join(robots_values)[:256]
    result.noindex, result.nofollow = _robots_flags(robots_values)

    # Canonical
    for link in doc.xpath("//link[@rel]"):
        rels = str(link.get("rel") or "").lower().split()
        if "canonical" in rels:
            href = str(link.get("href") or "").strip()
            if href:
                resolved = urljoin(final_url, href)
                if urlsplit(resolved).scheme.lower() in {"http", "https"}:
                    result.canonical_declared = _safe_canonical(resolved) or resolved[:2048]
            break

    try:
        scope = DomainScopePolicy.from_seed_url(
            final_url, allow_www_alias=True, include_subdomains=False
        )
    except UrlScopeError:
        scope = None

    # Links (deduped per target + position)
    seen_links: set[tuple[str, str]] = set()
    for anchor in doc.xpath("//a[@href]"):
        if len(result.links) >= MAX_LINKS_PER_PAGE:
            break
        href = str(anchor.get("href") or "").strip()
        if not href or href.startswith("#"):
            continue
        resolved = urljoin(final_url, href)
        parsed = urlsplit(resolved)
        if parsed.scheme.lower() not in {"http", "https"} or parsed.username or parsed.password:
            continue
        target = _safe_canonical(resolved)
        if target is None:
            continue
        position = _ancestor_position(anchor)
        key = (target, position)
        if key in seen_links:
            continue
        seen_links.add(key)
        host = (urlsplit(target).hostname or "").lower()
        try:
            is_internal = bool(scope is not None and scope.is_hostname_in_scope(host))
        except UrlScopeError:
            is_internal = False
        rel = str(anchor.get("rel") or "").lower().split()
        text = " ".join((anchor.text_content() or "").split())[:200]
        result.links.append(
            {
                "to_url": target,
                "anchor_text": text,
                "is_internal": is_internal,
                "rel_nofollow": "nofollow" in rel,
                "position": position,
            }
        )

    # Images
    seen_src: set[str] = set()
    for img in doc.xpath("//img"):
        if len(result.images) >= MAX_IMAGES_PER_PAGE:
            break
        src, srcset_w = _image_src(img, final_url)
        if src is None:
            continue
        width = _parse_int(img.get("width")) or srcset_w
        height = _parse_int(img.get("height"))
        attrs = " ".join(
            str(img.get(name) or "") for name in ("class", "id", "alt")
        ).lower()
        canonical_src = src.split("#", 1)[0]
        is_logo = "logo" in attrs or "logo" in urlsplit(canonical_src).path.lower()
        if is_logo:
            if any(hint in canonical_src.lower() for hint in _PIXEL_HOST_HINTS):
                continue
        elif _is_pixel_or_icon(src, width, height, attrs):
            continue
        if canonical_src in seen_src:
            continue
        seen_src.add(canonical_src)
        position = _ancestor_position(img)
        alt = " ".join(str(img.get("alt") or "").split())[:300] or None
        result.images.append(
            {
                "src": canonical_src,
                "alt": alt,
                "width": width,
                "height": height,
                "in_main_content": position not in CHROME_POSITIONS,
                "is_logo": is_logo,
            }
        )
    return result


_URL_FLAG_MARKERS = (
    "/wp-content/",
    "/wp-includes/",
    "cdn.shopify.com",
    "static.wixstatic.com",
    "static.parastorage.com",
    "/_next/static",
    "squarespace",
    "webflow",
    "framerusercontent.com",
    "gatsby",
)
MAX_HEAD_LINKS = 80
MAX_HEAD_METAS = 60
MAX_SCRIPT_SRCS = 80
MAX_INLINE_SCRIPTS = 10
MAX_INLINE_SCRIPT_CHARS = 2000


def extract_head_assets(doc: Any, base_url: str) -> dict[str, Any]:
    """Compact page assets for brand-kit and tech detection (no raw CSS is stored)."""
    links: list[dict[str, Any]] = []
    for link in doc.xpath("//link[@href]"):
        if len(links) >= MAX_HEAD_LINKS:
            break
        href = str(link.get("href") or "").strip()
        if not href or href.startswith("data:"):
            continue
        links.append(
            {
                "rel": str(link.get("rel") or "").lower()[:60],
                "href": urljoin(base_url, href)[:1024],
                "sizes": (str(link.get("sizes") or "")[:20] or None),
                "type": (str(link.get("type") or "")[:60] or None),
            }
        )
    metas: list[dict[str, Any]] = []
    for meta in doc.xpath("//meta"):
        if len(metas) >= MAX_HEAD_METAS:
            break
        name = meta.get("name") or meta.get("property") or meta.get("http-equiv")
        content = meta.get("content")
        if name and content:
            metas.append({"name": str(name).lower()[:80], "content": str(content)[:300]})
    script_src: list[str] = []
    script_ids: list[str] = []
    inline_scripts: list[str] = []
    for script in doc.xpath("//script"):
        src = str(script.get("src") or "").strip()
        sid = str(script.get("id") or "").strip()
        if sid and len(script_ids) < 20:
            script_ids.append(sid[:80])
        if src:
            if len(script_src) < MAX_SCRIPT_SRCS:
                script_src.append(urljoin(base_url, src)[:1024])
            continue
        body = script.text or ""
        if body and len(inline_scripts) < MAX_INLINE_SCRIPTS and INLINE_SCRIPT_MARKERS.search(body):
            match = INLINE_SCRIPT_MARKERS.search(body)
            start = max(0, (match.start() if match else 0) - 200)
            inline_scripts.append(body[start : start + MAX_INLINE_SCRIPT_CHARS])
    flags: list[str] = []
    for value in doc.xpath("//@src | //@href"):
        low = str(value).lower()
        for marker in _URL_FLAG_MARKERS:
            if marker in low and marker not in flags:
                flags.append(marker)
    bodies = doc.xpath("//body")
    body_class = str(bodies[0].get("class") or "")[:300] if bodies else ""
    style_blocks = [el.text_content() or "" for el in doc.xpath("//style")]
    style_attrs = [str(v) for v in doc.xpath("//@style")]
    return {
        "links": links,
        "metas": metas,
        "script_src": script_src,
        "script_ids": script_ids,
        "inline_scripts": inline_scripts,
        "url_flags": flags,
        "body_class": body_class,
        "style_stats": extract_style_stats(style_blocks, style_attrs),
    }


def find_boilerplate_lines(page_texts: list[str]) -> set[str]:
    """Lines that appear on more than 60% of pages (requires >= 3 pages)."""
    if len(page_texts) < BOILERPLATE_MIN_PAGES:
        return set()
    counts: Counter[str] = Counter()
    for text in page_texts:
        unique_lines = {line.strip() for line in text.splitlines() if line.strip()}
        counts.update(unique_lines)
    threshold = BOILERPLATE_PAGE_SHARE * len(page_texts)
    return {line for line, cnt in counts.items() if cnt > threshold}


def strip_boilerplate(text: str, boilerplate: set[str]) -> str:
    if not boilerplate or not text:
        return text
    kept = [line for line in text.splitlines() if line.strip() and line.strip() not in boilerplate]
    return "\n".join(kept)
