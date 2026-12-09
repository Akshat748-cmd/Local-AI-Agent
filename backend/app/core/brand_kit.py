"""Brand kit extraction (colours, fonts, logo, favicon, theme colour) from crawled pages.

Per page, the crawler stores compact style statistics (not the raw CSS) in
crawled_pages.head_assets_json; this module both computes those statistics and
aggregates them into a site-level brand kit. No LLM and no external CSS downloads.
"""

from __future__ import annotations

import colorsys
from collections import Counter, defaultdict
import re
from typing import Any
from urllib.parse import parse_qs, unquote_plus, urljoin, urlsplit

MAX_STYLE_BYTES_PER_PAGE = 200 * 1024
MAX_STYLE_ATTR_BYTES_PER_PAGE = 50 * 1024
TOP_BRAND_COLOURS = 5
TOP_NEUTRALS = 3
TOP_FONTS = 3
NEUTRAL_SATURATION = 0.10
THEME_COLOR_BONUS = 10
BRAND_VAR_BONUS = 5
BRAND_VAR_HINTS = ("primary", "brand", "accent", "main")

_HEX_RE = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})\b")
_RGB_RE = re.compile(
    r"rgba?\(\s*(\d{1,3}(?:\.\d+)?%?)\s*[, ]\s*(\d{1,3}(?:\.\d+)?%?)\s*[, ]\s*(\d{1,3}(?:\.\d+)?%?)"
    r"(?:\s*[,/]\s*([\d.]+%?))?\s*\)",
    re.IGNORECASE,
)
_HSL_RE = re.compile(
    r"hsla?\(\s*(-?\d+(?:\.\d+)?)(?:deg)?\s*[, ]\s*(\d+(?:\.\d+)?)%\s*[, ]\s*(\d+(?:\.\d+)?)%"
    r"(?:\s*[,/]\s*([\d.]+%?))?\s*\)",
    re.IGNORECASE,
)
_CSS_VAR_RE = re.compile(r"(--[a-zA-Z0-9_-]+)\s*:\s*([^;}{]+)")
_FONT_FAMILY_RE = re.compile(r"font-family\s*:\s*([^;}{]+)", re.IGNORECASE)
_FONT_SHORTHAND_RE = re.compile(r"(?<![-\w])font\s*:\s*([^;}{]+)", re.IGNORECASE)
_FONT_FACE_RE = re.compile(r"@font-face\s*{([^}]*)}", re.IGNORECASE)

GENERIC_FONT_FAMILIES = frozenset(
    {
        "serif",
        "sans-serif",
        "monospace",
        "cursive",
        "fantasy",
        "system-ui",
        "ui-serif",
        "ui-sans-serif",
        "ui-monospace",
        "ui-rounded",
        "emoji",
        "math",
        "fangsong",
        "inherit",
        "initial",
        "unset",
        "revert",
        "-apple-system",
        "blinkmacsystemfont",
        "apple color emoji",
        "segoe ui emoji",
        "segoe ui symbol",
        "noto color emoji",
    }
)


# --------------------------------------------------------------------------- colours


def _clamp(v: float) -> int:
    return max(0, min(255, int(round(v))))


def _channel(token: str) -> int:
    token = token.strip()
    if token.endswith("%"):
        return _clamp(float(token[:-1]) * 2.55)
    return _clamp(float(token))


def _alpha_ok(token: str | None) -> bool:
    if not token:
        return True
    token = token.strip()
    try:
        value = float(token[:-1]) / 100 if token.endswith("%") else float(token)
    except ValueError:
        return True
    return value >= 0.5


def normalize_hex(raw: str) -> str | None:
    """#abc / #aabbcc / #aabbccdd -> #aabbcc (lowercase). Mostly-transparent colours are dropped."""
    value = raw.lstrip("#").lower()
    if len(value) in (3, 4):
        if len(value) == 4 and int(value[3] * 2, 16) < 128:
            return None
        value = "".join(ch * 2 for ch in value[:3])
    elif len(value) in (6, 8):
        if len(value) == 8 and int(value[6:8], 16) < 128:
            return None
        value = value[:6]
    else:
        return None
    return f"#{value}"


def _rgb_to_hex(r: int, g: int, b: int) -> str:
    return f"#{r:02x}{g:02x}{b:02x}"


def find_colours(text: str) -> list[str]:
    """All solid-ish colours in a CSS snippet as normalized hex strings (in order)."""
    found: list[str] = []
    for match in _HEX_RE.finditer(text):
        hx = normalize_hex(match.group(0))
        if hx:
            found.append(hx)
    for match in _RGB_RE.finditer(text):
        try:
            if not _alpha_ok(match.group(4)):
                continue
            found.append(
                _rgb_to_hex(_channel(match.group(1)), _channel(match.group(2)), _channel(match.group(3)))
            )
        except ValueError:
            continue
    for match in _HSL_RE.finditer(text):
        try:
            if not _alpha_ok(match.group(4)):
                continue
            h = (float(match.group(1)) % 360) / 360.0
            s = float(match.group(2)) / 100.0
            lum = float(match.group(3)) / 100.0
            r, g, b = colorsys.hls_to_rgb(h, lum, s)
            found.append(_rgb_to_hex(_clamp(r * 255), _clamp(g * 255), _clamp(b * 255)))
        except ValueError:
            continue
    return found


def is_neutral(hex_colour: str) -> bool:
    """White, black and greys (HSL saturation < 10%) are neutrals, not brand colours."""
    r = int(hex_colour[1:3], 16) / 255
    g = int(hex_colour[3:5], 16) / 255
    b = int(hex_colour[5:7], 16) / 255
    _h, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    if lightness >= 0.97 or lightness <= 0.03:
        return True
    return saturation < NEUTRAL_SATURATION


# ----------------------------------------------------------------------------- fonts


def _split_families(value: str) -> list[str]:
    families: list[str] = []
    for part in value.split(","):
        name = part.strip().strip("'\"").strip()
        if not name or name.lower().startswith("var("):
            continue
        if "!important" in name:
            name = name.replace("!important", "").strip()
        if name.lower() in GENERIC_FONT_FAMILIES:
            continue
        if len(name) > 60:
            continue
        families.append(name)
    return families


def _shorthand_families(value: str) -> list[str]:
    # font: italic 700 16px/1.5 "Inter", sans-serif  -> families come after the size token
    match = re.search(r"\d+(?:\.\d+)?(?:px|em|rem|pt|%)(?:\s*/\s*[\w.%-]+)?\s+(.+)$", value.strip())
    if not match:
        return []
    return _split_families(match.group(1))


def parse_google_font_families(href: str) -> list[str]:
    """Family names from fonts.googleapis.com css?family=A:400|B and css2?family=A:wght@4&family=B."""
    parsed = urlsplit(href)
    if "fonts.googleapis.com" not in (parsed.hostname or ""):
        return []
    families: list[str] = []
    for raw in parse_qs(parsed.query, keep_blank_values=False).get("family", []):
        for piece in raw.split("|"):
            name = unquote_plus(piece.split(":", 1)[0]).strip()
            if name and name not in families:
                families.append(name)
    return families


# --------------------------------------------------------------------- per-page stats


def extract_style_stats(style_blocks: list[str], style_attrs: list[str]) -> dict[str, Any]:
    """Compact colour/font statistics for one page (stored instead of raw CSS)."""
    css = ""
    budget = MAX_STYLE_BYTES_PER_PAGE
    for block in style_blocks:
        if budget <= 0:
            break
        css += block[:budget] + "\n"
        budget -= len(block)
    attrs = ""
    budget = MAX_STYLE_ATTR_BYTES_PER_PAGE
    for attr in style_attrs:
        if budget <= 0:
            break
        attrs += attr[:budget] + ";\n"
        budget -= len(attr)

    colours: dict[str, dict[str, Any]] = {}

    def _add(hx: str, source: str, n: int = 1) -> None:
        entry = colours.setdefault(hx, {"count": 0, "sources": []})
        entry["count"] += n
        if source not in entry["sources"] and len(entry["sources"]) < 6:
            entry["sources"].append(source)

    for hx in find_colours(css):
        _add(hx, "style_block")
    for hx in find_colours(attrs):
        _add(hx, "style_attr")

    var_colours: dict[str, list[str]] = defaultdict(list)
    for match in _CSS_VAR_RE.finditer(css + "\n" + attrs):
        var_name = match.group(1).lower()
        for hx in find_colours(match.group(2)):
            if var_name not in var_colours[hx] and len(var_colours[hx]) < 8:
                var_colours[hx].append(var_name)

    fonts: Counter[str] = Counter()
    for match in _FONT_FAMILY_RE.finditer(css + "\n" + attrs):
        fams = _split_families(match.group(1))
        if fams:
            fonts[fams[0]] += 1
    for match in _FONT_SHORTHAND_RE.finditer(css + "\n" + attrs):
        fams = _shorthand_families(match.group(1))
        if fams:
            fonts[fams[0]] += 1
    font_faces: list[str] = []
    for match in _FONT_FACE_RE.finditer(css):
        fam = _FONT_FAMILY_RE.search(match.group(1))
        if fam:
            for name in _split_families(fam.group(1))[:1]:
                if name not in font_faces:
                    font_faces.append(name)

    return {
        "colours": colours,
        "var_colours": dict(var_colours),
        "fonts": dict(fonts.most_common(20)),
        "font_faces": font_faces[:20],
    }


# ------------------------------------------------------------------------ aggregation


def _first_icon(head_assets: dict[str, Any], base_url: str) -> tuple[str | None, str | None]:
    favicon: str | None = None
    touch: str | None = None
    for link in head_assets.get("links", []):
        rel = str(link.get("rel") or "").lower()
        href = link.get("href")
        if not href:
            continue
        resolved = urljoin(base_url, href)
        if "apple-touch-icon" in rel and touch is None:
            touch = resolved
        elif "icon" in rel.split() and favicon is None:
            favicon = resolved
    return favicon, touch


def build_brand_kit(
    pages: list[dict[str, Any]],
    *,
    logo_images: list[dict[str, Any]],
    summary_logo_url: str | None,
) -> dict[str, Any]:
    """Aggregate per-page style stats into the site brand kit.

    pages: [{"url", "depth", "head_assets": {...}}] for successful/unchanged pages.
    logo_images: page_images rows flagged is_logo, each {"src", "page_url", "depth"}.
    """
    colour_counts: Counter[str] = Counter()
    colour_sources: dict[str, set[str]] = defaultdict(set)
    var_names: dict[str, set[str]] = defaultdict(set)
    font_counts: Counter[str] = Counter()
    google_fonts: Counter[str] = Counter()
    font_faces: Counter[str] = Counter()
    theme_colours: Counter[str] = Counter()
    favicon: str | None = None
    touch_icon: str | None = None
    pages_with_styles = 0

    ordered = sorted(pages, key=lambda p: (p.get("depth") or 0, p.get("url") or ""))
    for page in ordered:
        assets = page.get("head_assets") or {}
        stats = assets.get("style_stats") or {}
        if stats.get("colours") or stats.get("fonts"):
            pages_with_styles += 1
        for hx, info in (stats.get("colours") or {}).items():
            colour_counts[hx] += int(info.get("count", 0))
            colour_sources[hx].update(info.get("sources", []))
        for hx, names in (stats.get("var_colours") or {}).items():
            var_names[hx].update(names)
        for fam, cnt in (stats.get("fonts") or {}).items():
            font_counts[fam] += int(cnt)
        for fam in stats.get("font_faces") or []:
            font_faces[fam] += 1
        for link in assets.get("links", []):
            href = str(link.get("href") or "")
            for fam in parse_google_font_families(href):
                google_fonts[fam] += 1
        for meta in assets.get("metas", []):
            if str(meta.get("name") or "").lower() == "theme-color":
                hx_list = find_colours(str(meta.get("content") or ""))
                if hx_list:
                    theme_colours[hx_list[0]] += 1
        if favicon is None or touch_icon is None:
            fav, touch = _first_icon(assets, page.get("url") or "")
            favicon = favicon or fav
            touch_icon = touch_icon or touch

    theme_colour = theme_colours.most_common(1)[0][0] if theme_colours else None

    scored: list[tuple[float, str]] = []
    for hx, count in colour_counts.items():
        score = float(count)
        if hx == theme_colour:
            score += THEME_COLOR_BONUS
        names = var_names.get(hx, set())
        if any(hint in name for name in names for hint in BRAND_VAR_HINTS):
            score += BRAND_VAR_BONUS * max(
                1, sum(1 for name in names if any(h in name for h in BRAND_VAR_HINTS))
            )
        scored.append((score, hx))
    if theme_colour and theme_colour not in colour_counts:
        scored.append((float(THEME_COLOR_BONUS), theme_colour))
        colour_sources[theme_colour].add("theme_color")
    scored.sort(key=lambda t: (-t[0], t[1]))

    def _entry(hx: str, score: float) -> dict[str, Any]:
        sources = sorted(colour_sources.get(hx, set()))
        if hx == theme_colour and "theme_color" not in sources:
            sources.append("theme_color")
        for name in sorted(var_names.get(hx, set()))[:4]:
            sources.append(f"css_var:{name}")
        return {"hex": hx, "count": colour_counts.get(hx, 0), "score": round(score, 1), "found_in": sources}

    brand = [_entry(hx, sc) for sc, hx in scored if not is_neutral(hx)][:TOP_BRAND_COLOURS]
    neutrals = [_entry(hx, sc) for sc, hx in scored if is_neutral(hx)][:TOP_NEUTRALS]

    combined_fonts: Counter[str] = Counter()
    for fam, cnt in font_counts.items():
        combined_fonts[fam] += cnt
    for fam, cnt in google_fonts.items():
        combined_fonts[fam] += cnt * 3
    for fam, cnt in font_faces.items():
        combined_fonts[fam] += cnt
    fonts = [
        {
            "family": fam,
            "count": cnt,
            "google_font": fam in google_fonts,
        }
        for fam, cnt in combined_fonts.most_common(TOP_FONTS)
    ]

    logo_url: str | None = None
    if logo_images:
        ranked = sorted(logo_images, key=lambda img: (img.get("depth") or 0, img.get("src") or ""))
        logo_url = ranked[0].get("src")
    if logo_url is None:
        logo_url = summary_logo_url

    note = "Colours and fonts came from inline <style> blocks and style attributes only; external CSS files were not read."
    if pages_with_styles == 0:
        note = "No inline styles were found, so colours and fonts may be missing; external CSS files were not read."

    return {
        "logo_url": logo_url,
        "favicon_url": favicon,
        "apple_touch_icon_url": touch_icon,
        "theme_color": theme_colour,
        "brand_colours": brand,
        "neutral_colours": neutrals,
        "fonts": fonts,
        "pages_analyzed": len(pages),
        "pages_with_inline_styles": pages_with_styles,
        "confidence_note": note,
    }
