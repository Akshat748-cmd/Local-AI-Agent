"""Deterministic manual SERP organic ranking calculation engine."""

from app.core.url_normalizer import (
    NormalizedUrl,
    UrlNormalizationError,
    is_hostname_match,
    normalize_url,
)
from app.schemas.ranking import (
    PageEvaluationSummary,
    RankCheckRequest,
    RankCheckResponse,
    RankStatus,
)


class RankingValidationError(ValueError):
    """Raised when submitted SERP pages or URLs violate deterministic rules."""


def calculate_ranking(request: RankCheckRequest) -> RankCheckResponse:
    """Compute local Google organic ranking strictly from supplied explicit pages."""
    target_norm = normalize_url(request.website_url, allow_bare_host=True)

    seen_page_numbers: set[int] = set()
    for page in request.pages:
        if page.page_number in seen_page_numbers:
            raise RankingValidationError(
                f"Duplicate page_number {page.page_number}; each page number must be unique."
            )
        seen_page_numbers.add(page.page_number)

    sorted_pages = sorted(request.pages, key=lambda p: p.page_number)

    # Pre-validate all supplied URLs on captured pages cleanly before computing rank.
    parsed_urls_by_page: dict[int, list[NormalizedUrl]] = {}
    for page in sorted_pages:
        if page.status == "blocked":
            parsed_urls_by_page[page.page_number] = []
            continue

        normalized_list: list[NormalizedUrl] = []
        for idx, raw_line in enumerate(page.result_urls, start=1):
            cleaned_line = raw_line.strip()
            if not cleaned_line:
                raise RankingValidationError(
                    f"Page {page.page_number}, line {idx}: Blank URL strings are not permitted inside result_urls."
                )
            try:
                norm_item = normalize_url(
                    cleaned_line,
                    allow_bare_host=False,
                    unwrap_google_redirect=True,
                    unwrap_bing_redirect=True,
                )
            except UrlNormalizationError as exc:
                raise RankingValidationError(
                    f"Page {page.page_number}, line {idx}: {exc}"
                ) from exc
            normalized_list.append(norm_item)
        parsed_urls_by_page[page.page_number] = normalized_list

    cumulative_count = 0
    offset_known = True
    expected_page = 1

    blocked_before_match: list[int] = []
    all_blocked_pages: list[int] = []
    missing_before_match: list[int] = []
    all_missing_pages: list[int] = []

    matched = False
    matching_url: str | None = None
    matched_page: int | None = None
    position_on_page: int | None = None
    absolute_position: int | None = None
    absolute_position_known = False

    page_summaries: list[PageEvaluationSummary] = []

    for page in sorted_pages:
        if page.page_number > expected_page:
            gap = list(range(expected_page, page.page_number))
            all_missing_pages.extend(gap)
            if not matched:
                offset_known = False
                missing_before_match.extend(gap)
        expected_page = page.page_number + 1

        if page.status == "blocked":
            all_blocked_pages.append(page.page_number)
            if not matched:
                offset_known = False
                blocked_before_match.append(page.page_number)
            page_summaries.append(
                PageEvaluationSummary(
                    page_number=page.page_number,
                    status="blocked",
                    url_count=0,
                    start_position=None,
                    matched_indices=[],
                )
            )
            continue

        page_urls = parsed_urls_by_page[page.page_number]
        url_count = len(page_urls)
        start_position = (
            (cumulative_count + 1) if (offset_known and url_count > 0) else None
        )

        matched_indices: list[int] = []
        for idx, candidate in enumerate(page_urls, start=1):
            if is_hostname_match(target_norm.base_host, candidate.hostname):
                matched_indices.append(idx)

        if not matched and matched_indices:
            first_idx = matched_indices[0]
            matched = True
            matched_page = page.page_number
            position_on_page = first_idx
            matching_url = page_urls[first_idx - 1].raw_url
            if offset_known:
                absolute_position = cumulative_count + first_idx
                absolute_position_known = True
            else:
                absolute_position = None
                absolute_position_known = False

        cumulative_count += url_count
        page_summaries.append(
            PageEvaluationSummary(
                page_number=page.page_number,
                status="captured",
                url_count=url_count,
                start_position=start_position,
                matched_indices=matched_indices,
            )
        )

    final_status: RankStatus
    prior_blocked_out: list[int]
    missing_prior_out: list[int]
    explanation: str

    if matched:
        prior_blocked_out = blocked_before_match
        missing_prior_out = missing_before_match
        if absolute_position_known and absolute_position is not None:
            final_status = "success"
            explanation = (
                f"Matched '{target_norm.base_host}' at overall organic position #{absolute_position} "
                f"(Page {matched_page}, position {position_on_page} within page) for "
                f"'{request.target_keyword}' in {request.location}."
            )
        else:
            final_status = "blocked"
            reasons: list[str] = []
            if prior_blocked_out:
                reasons.append(
                    f"blocked earlier page(s) {', '.join(str(p) for p in prior_blocked_out)}"
                )
            if missing_prior_out:
                reasons.append(
                    f"missing earlier page(s) {', '.join(str(p) for p in missing_prior_out)}"
                )
            reason_text = " and ".join(reasons) or "incomplete prior page capture"
            explanation = (
                f"Matched '{target_norm.base_host}' on Page {matched_page} at position "
                f"{position_on_page} within that page, but absolute organic ranking cannot be "
                f"calculated due to {reason_text}."
            )
    else:
        prior_blocked_out = all_blocked_pages
        missing_prior_out = all_missing_pages
        if all_blocked_pages or all_missing_pages:
            final_status = "blocked"
            reasons = []
            if all_blocked_pages:
                reasons.append(
                    f"blocked page(s) {', '.join(str(p) for p in all_blocked_pages)}"
                )
            if all_missing_pages:
                reasons.append(
                    f"missing earlier page(s) {', '.join(str(p) for p in all_missing_pages)}"
                )
            explanation = (
                f"Ranking check incomplete due to {' and '.join(reasons)}. "
                f"No match found among {cumulative_count} captured organic result URL(s)."
            )
        else:
            final_status = "not_found"
            explanation = (
                f"Target hostname '{target_norm.base_host}' was not found across {len(sorted_pages)} "
                f"captured page(s) ({cumulative_count} supplied organic result URL(s)) for "
                f"'{request.target_keyword}' in {request.location}."
            )

    return RankCheckResponse(
        status=final_status,
        website_url=request.website_url,
        normalized_target_host=target_norm.base_host,
        target_keyword=request.target_keyword,
        location=request.location,
        matched=matched,
        matching_url=matching_url,
        matched_page=matched_page,
        position_on_page=position_on_page,
        absolute_position=absolute_position,
        absolute_position_known=absolute_position_known,
        prior_blocked_pages=prior_blocked_out,
        missing_prior_pages=missing_prior_out,
        total_pages_submitted=len(sorted_pages),
        total_urls_evaluated=cumulative_count,
        explanation=explanation,
        page_summaries=page_summaries,
    )
