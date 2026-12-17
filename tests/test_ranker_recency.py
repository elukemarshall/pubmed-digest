"""Tests for the recency-decay ranking signal (pure, no network, no wall clock)."""

from __future__ import annotations

from datetime import date

import pytest

from pubmed_digest.ncbi.models import SummaryRecord
from pubmed_digest.retrieval.ranker import parse_pub_date, rank_by_recency, recency_weight

TODAY = date(2026, 1, 1)


def make_record(pmid: str, pub_date: str) -> SummaryRecord:
    """Build a minimal SummaryRecord for ranking tests."""
    return SummaryRecord(pmid=pmid, title=f"Paper {pmid}", journal="Synthetic J", pub_date=pub_date)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2024-03-05", date(2024, 3, 5)),
        ("2024-03", date(2024, 3, 1)),
        ("2024", date(2024, 1, 1)),
        (" 2024 ", date(2024, 1, 1)),
    ],
)
def test_parse_pub_date_accepts_partial_dates(raw: str, expected: date) -> None:
    """Year and year-month dates fill missing parts with 01."""
    assert parse_pub_date(raw) == expected


@pytest.mark.parametrize("raw", ["", "24", "2024/03/05", "2024-3-x", "2024-01-02-03", "2024-13"])
def test_parse_pub_date_rejects_bad_input(raw: str) -> None:
    """Anything outside the three accepted shapes fails loudly."""
    with pytest.raises(ValueError):
        parse_pub_date(raw)


def test_recency_weight_is_one_today() -> None:
    """A paper published today has full weight."""
    assert recency_weight("2026-01-01", today=TODAY) == 1.0


def test_recency_weight_halves_each_half_life() -> None:
    """One half-life old scores ~0.5, two half-lives ~0.25."""
    assert recency_weight("2021-01-01", today=TODAY) == pytest.approx(0.5, abs=1e-3)
    assert recency_weight("2016-01-01", today=TODAY) == pytest.approx(0.25, abs=1e-3)


def test_recency_weight_respects_custom_half_life() -> None:
    """A one-year half-life decays much faster than the default."""
    assert recency_weight("2025-01-01", today=TODAY, half_life_years=1.0) == pytest.approx(
        0.5, abs=1e-3
    )


def test_recency_weight_clamps_future_dates() -> None:
    """Future-dated (e.g. epub-ahead) records never exceed 1.0."""
    assert recency_weight("2027-06-01", today=TODAY) == 1.0


@pytest.mark.parametrize("half_life", [0.0, -1.0])
def test_recency_weight_rejects_non_positive_half_life(half_life: float) -> None:
    """A zero or negative half-life is a config error."""
    with pytest.raises(ValueError, match="half_life_years"):
        recency_weight("2024", today=TODAY, half_life_years=half_life)


def test_rank_by_recency_orders_newest_first() -> None:
    """Newer papers rank above older ones."""
    records = [
        make_record("1", "2010"),
        make_record("2", "2025-06"),
        make_record("3", "2018-02-14"),
    ]
    assert [r.pmid for r in rank_by_recency(records, today=TODAY)] == ["2", "3", "1"]


def test_rank_by_recency_breaks_ties_by_pmid() -> None:
    """Equal dates fall back to ascending numeric PMID, so output is deterministic."""
    records = [make_record("30", "2024"), make_record("4", "2024"), make_record("200", "2024")]
    assert [r.pmid for r in rank_by_recency(records, today=TODAY)] == ["4", "30", "200"]


def test_rank_by_recency_does_not_mutate_input() -> None:
    """Ranking returns a new list and leaves the caller's list alone."""
    records = [make_record("1", "2010"), make_record("2", "2025")]
    ranked = rank_by_recency(records, today=TODAY)
    assert [r.pmid for r in records] == ["1", "2"]
    assert ranked is not records
