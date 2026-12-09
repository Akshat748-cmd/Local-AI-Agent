"""Deterministic unit tests for manual Google organic ranking calculation rules."""

from pydantic import ValidationError
import pytest

from app.core.ranking_engine import RankingValidationError, calculate_ranking
from app.schemas.ranking import FIXED_LOCATION, RankCheckRequest, SerpPageInput


def _req(
    website_url: str,
    pages: list[SerpPageInput],
    keyword: str = "seo agency jaipur",
) -> RankCheckRequest:
    return RankCheckRequest(
        website_url=website_url,
        target_keyword=keyword,
        location=FIXED_LOCATION,
        pages=pages,
    )


def test_exact_hostname_and_subdomain_match_on_page_1() -> None:
    res = calculate_ranking(
        _req(
            "https://www.acmejaipur.in",
            [
                SerpPageInput(
                    page_number=1,
                    status="captured",
                    result_urls=[
                        "https://competitor1.com/",
                        "https://shop.acmejaipur.in/jaipur",
                        "https://competitor2.com/",
                    ],
                )
            ],
        )
    )
    assert res.status == "success"
    assert res.matched is True
    assert res.matched_page == 1
    assert res.position_on_page == 2
    assert res.absolute_position == 2
    assert res.absolute_position_known is True
    assert res.matching_url == "https://shop.acmejaipur.in/jaipur"
    assert res.normalized_target_host == "acmejaipur.in"


def test_lookalike_domain_rejected_never_false_matches() -> None:
    res = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(
                    page_number=1,
                    status="captured",
                    result_urls=[
                        "https://acme.in.evil.com/jaipur",
                        "https://notacme.in/",
                        "https://acme-in.com/services",
                    ],
                )
            ],
        )
    )
    assert res.status == "not_found"
    assert res.matched is False
    assert res.matching_url is None
    assert res.total_urls_evaluated == 3


def test_variable_page_counts_never_assume_ten_results_per_page() -> None:
    # Page 1 has only 4 results, Page 2 has 6 results -> Page 2 item #3 MUST be rank #7 (not #13)
    res = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(
                    page_number=2,
                    status="captured",
                    result_urls=[
                        "https://other1.com/",
                        "https://other2.com/",
                        "https://acme.in/jaipur",
                        "https://other3.com/",
                        "https://other4.com/",
                        "https://other5.com/",
                    ],
                ),
                SerpPageInput(
                    page_number=1,
                    status="captured",
                    result_urls=[
                        "https://comp1.com/",
                        "https://comp2.com/",
                        "https://comp3.com/",
                        "https://comp4.com/",
                    ],
                ),
            ],
        )
    )
    assert res.status == "success"
    assert res.matched is True
    assert res.matched_page == 2
    assert res.position_on_page == 3
    assert res.absolute_position == 7
    assert res.absolute_position_known is True
    assert res.total_urls_evaluated == 10


def test_duplicate_urls_preserved_with_supplied_positions() -> None:
    res = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(
                    page_number=1,
                    status="captured",
                    result_urls=[
                        "https://comp1.com/",
                        "https://comp1.com/",  # duplicate competitor preserved
                        "https://acme.in/page-a",
                        "https://acme.in/page-b",
                    ],
                )
            ],
        )
    )
    assert res.status == "success"
    assert res.matched_page == 1
    assert res.position_on_page == 3
    assert res.absolute_position == 3
    assert res.page_summaries[0].url_count == 4
    assert res.page_summaries[0].matched_indices == [3, 4]


def test_empty_captured_page_is_valid_and_contributes_zero() -> None:
    # Page 1 captured cleanly with 0 URLs -> Page 2 match #1 is overall #1 cleanly
    res_match = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(page_number=1, status="captured", result_urls=[]),
                SerpPageInput(
                    page_number=2,
                    status="captured",
                    result_urls=["https://acme.in/jaipur"],
                ),
            ],
        )
    )
    assert res_match.status == "success"
    assert res_match.matched is True
    assert res_match.matched_page == 2
    assert res_match.position_on_page == 1
    assert res_match.absolute_position == 1
    assert res_match.absolute_position_known is True

    # Single empty captured page -> not_found (never blocked)
    res_empty = calculate_ranking(
        _req(
            "https://acme.in",
            [SerpPageInput(page_number=1, status="captured", result_urls=[])],
        )
    )
    assert res_empty.status == "not_found"
    assert res_empty.matched is False
    assert res_empty.total_urls_evaluated == 0


def test_match_before_later_blocked_page_returns_success_with_exact_rank() -> None:
    res = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(
                    page_number=1,
                    status="captured",
                    result_urls=[
                        "https://comp1.com/",
                        "https://acme.in/services",
                    ],
                ),
                SerpPageInput(page_number=2, status="blocked", result_urls=[]),
            ],
        )
    )
    assert res.status == "success"
    assert res.matched is True
    assert res.matched_page == 1
    assert res.position_on_page == 2
    assert res.absolute_position == 2
    assert res.absolute_position_known is True
    assert res.prior_blocked_pages == []


def test_match_after_earlier_blocked_page_returns_blocked_without_inventing_rank() -> None:
    res = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(page_number=1, status="blocked", result_urls=[]),
                SerpPageInput(
                    page_number=2,
                    status="captured",
                    result_urls=[
                        "https://comp1.com/",
                        "https://comp2.com/",
                        "https://blog.acme.in/post",
                    ],
                ),
            ],
        )
    )
    assert res.status == "blocked"
    assert res.matched is True
    assert res.matched_page == 2
    assert res.position_on_page == 3
    assert res.absolute_position is None
    assert res.absolute_position_known is False
    assert res.prior_blocked_pages == [1]
    assert res.matching_url == "https://blog.acme.in/post"


def test_match_after_missing_preceding_page_returns_blocked_without_inventing_rank() -> None:
    # Page 1 supplied, Page 2 omitted, Page 3 matches -> must NOT invent Page 2 count
    res = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(
                    page_number=1,
                    status="captured",
                    result_urls=["https://comp1.com/", "https://comp2.com/"],
                ),
                SerpPageInput(
                    page_number=3,
                    status="captured",
                    result_urls=["https://acme.in/jaipur"],
                ),
            ],
        )
    )
    assert res.status == "blocked"
    assert res.matched is True
    assert res.matched_page == 3
    assert res.position_on_page == 1
    assert res.absolute_position is None
    assert res.absolute_position_known is False
    assert res.missing_prior_pages == [2]


def test_no_match_with_all_captured_vs_with_blocked_page() -> None:
    all_cap = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(page_number=1, status="captured", result_urls=["https://a.com"]),
                SerpPageInput(page_number=2, status="captured", result_urls=["https://b.com"]),
            ],
        )
    )
    assert all_cap.status == "not_found"
    assert all_cap.matched is False
    assert all_cap.total_urls_evaluated == 2

    with_blocked = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(page_number=1, status="captured", result_urls=["https://a.com"]),
                SerpPageInput(page_number=2, status="blocked", result_urls=[]),
            ],
        )
    )
    assert with_blocked.status == "blocked"
    assert with_blocked.matched is False
    assert with_blocked.prior_blocked_pages == [2]


def test_duplicate_page_numbers_rejected() -> None:
    with pytest.raises(RankingValidationError, match="Duplicate page_number 1"):
        calculate_ranking(
            _req(
                "https://acme.in",
                [
                    SerpPageInput(page_number=1, status="captured", result_urls=[]),
                    SerpPageInput(page_number=1, status="blocked", result_urls=[]),
                ],
            )
        )


def test_boundary_max_page_number_max_pages_max_urls_and_middle_empty_page() -> None:
    # Middle empty captured page contributes 0 without blocking Page 3
    mid_empty = calculate_ranking(
        _req(
            "https://acme.in",
            [
                SerpPageInput(
                    page_number=1,
                    status="captured",
                    result_urls=["https://comp1.com/", "https://comp2.com/"],
                ),
                SerpPageInput(page_number=2, status="captured", result_urls=[]),
                SerpPageInput(
                    page_number=3,
                    status="captured",
                    result_urls=["https://acme.in/page-3"],
                ),
            ],
        )
    )
    assert mid_empty.status == "success"
    assert mid_empty.matched_page == 3
    assert mid_empty.absolute_position == 3
    assert mid_empty.absolute_position_known is True

    # Valid max boundaries: 20 pages, page_number=50, 100 URLs on one page
    urls_100 = [f"https://other{i}.example/" for i in range(1, 100)] + [
        "https://shop.acme.in/top"
    ]
    pages_20 = [
        SerpPageInput(page_number=i, status="captured", result_urls=["https://comp.in/"])
        for i in range(1, 20)
    ] + [SerpPageInput(page_number=50, status="captured", result_urls=urls_100)]

    max_res = calculate_ranking(_req("https://acme.in", pages_20))
    # Prior pages 20..49 omitted -> Blocked with page-relative position #100 on Page 50
    assert max_res.status == "blocked"
    assert max_res.matched is True
    assert max_res.matched_page == 50
    assert max_res.position_on_page == 100
    assert max_res.absolute_position is None

    # Schema boundary rejections (>50 page_number, >100 URLs/page, >20 pages)
    with pytest.raises(ValidationError):
        SerpPageInput(page_number=51, status="captured", result_urls=[])

    with pytest.raises(ValidationError):
        SerpPageInput(
            page_number=1,
            status="captured",
            result_urls=[f"https://x{i}.com/" for i in range(101)],
        )

    with pytest.raises(ValidationError):
        _req(
            "https://acme.in",
            [
                SerpPageInput(page_number=i, status="captured", result_urls=[])
                for i in range(1, 22)
            ],
        )
