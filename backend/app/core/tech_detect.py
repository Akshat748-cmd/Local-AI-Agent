"""Marketing technology detection from stored head assets and link edges (rule table, no LLM)."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

MAX_EVIDENCE_CHARS = 100
MAX_PAGES_PER_DETECTION = 10

# Inline <script> text is only kept when it matches one of these markers (keeps the DB small).
INLINE_SCRIPT_MARKERS = re.compile(
    r"gtag\(|googletagmanager|google-analytics|GTM-|\bG-[A-Z0-9]{4,}|\bUA-\d+|\bAW-\d+|fbq\(|fbevents|"
    r"_linkedin_partner_id|snap\.licdn|hotjar|hjid|clarity|ttq\.|tiktok|tawk|intercom|crisp|zE\(|zendesk|"
    r"hs-scripts|hubspot|calendly|grecaptcha|recaptcha|wixBiSession|Shopify|wp-emoji|wpApiSettings|"
    r"__NEXT_DATA__|webpackChunk_N_E|Webflow|squarespace|framer|elementor|woocommerce|whatsapp",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TechRule:
    name: str
    category: str  # cms | analytics | ads | engagement
    sources: tuple[str, ...]  # script_src | link_href | meta_generator | inline | url_flag | ext_link | script_id | body_class
    pattern: re.Pattern[str]
    id_pattern: re.Pattern[str] | None = None


def _rx(p: str) -> re.Pattern[str]:
    return re.compile(p, re.IGNORECASE)


RULES: tuple[TechRule, ...] = (
    # CMS / builders
    TechRule("WordPress", "cms", ("meta_generator", "url_flag", "script_src", "link_href", "inline"),
             _rx(r"wordpress|/wp-content/|/wp-includes/|wp-emoji|wpApiSettings")),
    TechRule("WooCommerce", "cms", ("meta_generator", "script_src", "link_href", "body_class", "inline"),
             _rx(r"woocommerce")),
    TechRule("Elementor", "cms", ("meta_generator", "script_src", "link_href", "body_class", "inline"),
             _rx(r"elementor")),
    TechRule("Wix", "cms", ("meta_generator", "script_src", "url_flag", "inline"),
             _rx(r"wix\.com|static\.parastorage\.com|static\.wixstatic\.com|wixBiSession")),
    TechRule("Shopify", "cms", ("meta_generator", "script_src", "url_flag", "link_href", "inline"),
             _rx(r"cdn\.shopify\.com|myshopify\.com|\bShopify\.(shop|theme)|shopify")),
    TechRule("Squarespace", "cms", ("meta_generator", "script_src", "url_flag", "inline"),
             _rx(r"squarespace")),
    TechRule("Webflow", "cms", ("meta_generator", "script_src", "url_flag", "inline"),
             _rx(r"webflow")),
    TechRule("Next.js", "cms", ("script_src", "script_id", "url_flag", "inline"),
             _rx(r"/_next/static|__NEXT_DATA__|webpackChunk_N_E")),
    TechRule("Gatsby", "cms", ("meta_generator", "script_src", "url_flag"),
             _rx(r"gatsby")),
    TechRule("Framer", "cms", ("meta_generator", "script_src", "url_flag"),
             _rx(r"framer(usercontent)?\.com|framer")),
    # Analytics
    TechRule("Google Analytics 4", "analytics", ("script_src", "inline"),
             _rx(r"gtag/js\?id=G-|gtag\(\s*['\"]config['\"]\s*,\s*['\"]G-"),
             _rx(r"\bG-[A-Z0-9]{6,12}\b")),
    TechRule("Universal Analytics", "analytics", ("script_src", "inline"),
             _rx(r"\bUA-\d{4,10}-\d{1,4}\b|google-analytics\.com/analytics\.js"),
             _rx(r"\bUA-\d{4,10}-\d{1,4}\b")),
    TechRule("Google Tag Manager", "analytics", ("script_src", "inline"),
             _rx(r"googletagmanager\.com/gtm\.js|\bGTM-[A-Z0-9]{4,10}\b"),
             _rx(r"\bGTM-[A-Z0-9]{4,10}\b")),
    TechRule("Hotjar", "analytics", ("script_src", "inline"),
             _rx(r"static\.hotjar\.com|hotjar|hjid"),
             _rx(r"hjid\s*:\s*(\d+)")),
    TechRule("Microsoft Clarity", "analytics", ("script_src", "inline"),
             _rx(r"clarity\.ms|clarity\s*\(|\"clarity\""),
             _rx(r"clarity\.ms/tag/([a-z0-9]+)")),
    # Ads / pixels
    TechRule("Meta Pixel", "ads", ("script_src", "inline"),
             _rx(r"connect\.facebook\.net/[^\"']*/fbevents\.js|fbq\(\s*['\"]init['\"]"),
             _rx(r"fbq\(\s*['\"]init['\"]\s*,\s*['\"]?(\d{6,20})")),
    TechRule("Google Ads", "ads", ("script_src", "inline"),
             _rx(r"\bAW-\d{6,12}\b|googleadservices\.com"),
             _rx(r"\bAW-\d{6,12}\b")),
    TechRule("LinkedIn Insight", "ads", ("script_src", "inline"),
             _rx(r"snap\.licdn\.com|_linkedin_partner_id"),
             _rx(r"_linkedin_partner_id\s*=\s*['\"]?(\d+)")),
    TechRule("TikTok Pixel", "ads", ("script_src", "inline"),
             _rx(r"analytics\.tiktok\.com|ttq\.load\(|ttq\.page"),
             _rx(r"ttq\.load\(\s*['\"]([A-Z0-9]+)")),
    # Engagement
    TechRule("WhatsApp", "engagement", ("ext_link", "script_src", "inline"),
             _rx(r"wa\.me/|api\.whatsapp\.com|web\.whatsapp\.com|whatsapp")),
    TechRule("Tawk.to", "engagement", ("script_src", "inline"), _rx(r"embed\.tawk\.to|tawk")),
    TechRule("Intercom", "engagement", ("script_src", "inline"), _rx(r"widget\.intercom\.io|intercomSettings|intercom")),
    TechRule("Crisp", "engagement", ("script_src", "inline"), _rx(r"client\.crisp\.chat|\$crisp|CRISP_WEBSITE_ID")),
    TechRule("Zendesk", "engagement", ("script_src", "inline"), _rx(r"static\.zdassets\.com|zendesk|zE\(")),
    TechRule("HubSpot", "engagement", ("script_src", "inline", "ext_link"),
             _rx(r"js\.hs-scripts\.com|js\.hsforms\.net|hubspot"),
             _rx(r"hs-scripts\.com/(\d+)")),
    TechRule("Calendly", "engagement", ("script_src", "ext_link", "inline"), _rx(r"calendly\.com")),
    TechRule("reCAPTCHA", "engagement", ("script_src", "inline"), _rx(r"recaptcha|grecaptcha")),
)


def _haystacks(page: dict[str, Any]) -> dict[str, list[str]]:
    assets = page.get("head_assets") or {}
    generator = [
        str(m.get("content") or "")
        for m in assets.get("metas", [])
        if str(m.get("name") or "").lower() == "generator"
    ]
    return {
        "script_src": [str(s) for s in assets.get("script_src", [])],
        "link_href": [str(link.get("href") or "") for link in assets.get("links", [])],
        "meta_generator": generator,
        "inline": [str(s) for s in assets.get("inline_scripts", [])],
        "url_flag": [str(f) for f in assets.get("url_flags", [])],
        "script_id": [str(s) for s in assets.get("script_ids", [])],
        "body_class": [str(assets.get("body_class") or "")],
        "ext_link": [str(u) for u in page.get("external_links", [])],
    }


def detect_tech(pages: list[dict[str, Any]]) -> dict[str, Any]:
    """pages: [{"url", "head_assets", "external_links": [...]}] -> detections + marketing insights."""
    found: dict[str, dict[str, Any]] = {}
    for page in pages:
        stacks = _haystacks(page)
        for rule in RULES:
            for source in rule.sources:
                hit = None
                for text in stacks.get(source, []):
                    match = rule.pattern.search(text)
                    if match:
                        hit = (text, match)
                        break
                if hit is None:
                    continue
                text, match = hit
                entry = found.setdefault(
                    rule.name,
                    {
                        "name": rule.name,
                        "category": rule.category,
                        "evidence": "",
                        "evidence_source": source,
                        "pages": [],
                        "ids": [],
                    },
                )
                if not entry["evidence"]:
                    start = max(0, match.start() - 20)
                    entry["evidence"] = " ".join(text[start : start + MAX_EVIDENCE_CHARS].split())
                url = page.get("url")
                if url and url not in entry["pages"] and len(entry["pages"]) < MAX_PAGES_PER_DETECTION:
                    entry["pages"].append(url)
                if rule.id_pattern is not None:
                    for text_any in stacks.get(source, []):
                        for id_match in rule.id_pattern.finditer(text_any):
                            value = id_match.group(1) if id_match.groups() else id_match.group(0)
                            if value and value not in entry["ids"] and len(entry["ids"]) < 10:
                                entry["ids"].append(value)
                break

    detections = sorted(found.values(), key=lambda d: (d["category"], d["name"]))
    names = {d["name"] for d in detections}
    insights: list[dict[str, str]] = []

    def _add(level: str, text: str) -> None:
        insights.append({"level": level, "text": text})

    analytics = {"Google Analytics 4", "Universal Analytics", "Google Tag Manager", "Hotjar", "Microsoft Clarity"}
    if not names & analytics:
        _add("high", "No analytics detected: visits and conversions are probably not being measured.")
    if "Google Tag Manager" in names and "Google Analytics 4" not in names:
        _add(
            "medium",
            "Google Tag Manager is present but no GA4 tag was found in the page code "
            "(GA4 may be configured inside GTM; check the GTM container).",
        )
    if "Universal Analytics" in names and "Google Analytics 4" not in names:
        _add("high", "Only Universal Analytics (UA-) was found; it stopped collecting data in 2023. Move to GA4.")
    if "Meta Pixel" not in names:
        _add("high", "No Meta Pixel: Instagram/Facebook ads cannot retarget website visitors or track conversions.")
    if "LinkedIn Insight" not in names:
        _add("low", "No LinkedIn Insight Tag: LinkedIn ads cannot retarget visitors (matters most for B2B).")
    if "Google Ads" not in names:
        _add("low", "No Google Ads conversion tag found in the page code.")
    engagement = {"WhatsApp", "Tawk.to", "Intercom", "Crisp", "Zendesk", "HubSpot"}
    if not names & engagement:
        _add("medium", "No chat or WhatsApp contact option detected: visitors have no instant way to reach you.")
    if "Calendly" in names:
        _add("info", "Calendly booking links found: good for demo or consultation bookings.")

    return {
        "detections": detections,
        "insights": insights,
        "pages_analyzed": len(pages),
        "note": "Detected from page HTML only (script/link tags, meta generator, inline scripts, links). "
        "Tools loaded inside a tag manager may not be visible.",
    }
