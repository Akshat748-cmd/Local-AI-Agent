"""Post-crawl analysis runner: brand kit, marketing tech detection and keyword/topic map."""

from __future__ import annotations

import json
from typing import Any

from app.core.brand_kit import build_brand_kit
from app.core.keyword_map import build_keyword_map
from app.core.logging import get_logger
from app.core.tech_detect import detect_tech

logger = get_logger(__name__)


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except ValueError:
        return default


def run_crawl_analysis(store: Any, crawl_id: str) -> dict[str, Any]:
    """Compute and persist the three analyses for one crawl. Returns the stored payloads."""
    inputs = store.get_analysis_inputs(crawl_id)
    pages_raw: list[dict[str, Any]] = inputs["pages"]
    summary = inputs.get("summary") or {}

    pages: list[dict[str, Any]] = []
    for row in pages_raw:
        extracted = _loads(row.get("extracted_data_json"), {})
        headings = extracted.get("headings") or {}
        pages.append(
            {
                "page_id": row["page_id"],
                "url": row["canonical_url"],
                "depth": row.get("depth") or 0,
                "title": row.get("page_title"),
                "meta_description": row.get("meta_description"),
                "headings": headings,
                "main_text": row.get("main_text"),
                "page_text": row.get("page_text"),
                "head_assets": _loads(row.get("head_assets_json"), {}),
                "external_links": inputs["external_links"].get(row["page_id"], []),
                "addresses": [
                    " ".join(
                        str(a.get(part) or "")
                        for part in ("locality", "region", "formatted")
                    )
                    for a in (
                        ((extracted.get("structured_intelligence") or {}).get("business_data") or {}).get(
                            "addresses"
                        )
                        or []
                    )
                ],
            }
        )

    brand_kit = build_brand_kit(
        pages,
        logo_images=inputs["logo_images"],
        summary_logo_url=summary.get("logo_url"),
    )
    tech = detect_tech(pages)

    place_names: list[str] = [str(a.get("value") or "") for a in summary.get("addresses", [])]
    for page in pages:
        place_names.extend(page["addresses"])
    keywords = build_keyword_map(pages, place_names=place_names)

    store.save_analysis_results(
        crawl_id,
        brand_kit=brand_kit,
        tech=tech,
        keywords=keywords,
    )
    return {"brand_kit": brand_kit, "tech": tech, "keywords": keywords}
