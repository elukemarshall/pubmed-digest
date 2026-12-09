"""Tests for the publication-type ranking signal (pure, no network)."""

from __future__ import annotations

import pytest

from pubmed_digest.ncbi.models import SummaryRecord
from pubmed_digest.retrieval.pub_type import (
    DEFAULT_PUB_TYPE_WEIGHT,
    PUB_TYPE_WEIGHTS,
    pub_type_weight,
    rank_by_pub_type,
)


def make_record(pmid: str, pub_types: list[str]) -> SummaryRecord:
    """Build a minimal SummaryRecord for ranking tests."""
    return SummaryRecord(
        pmid=pmid,
        title=f"Paper {pmid}",
        journal="Synthetic J",
        pub_date="2024",
        pub_types=pub_types,
    )


@pytest.mark.parametrize(
    ("pub_types", "expected"),
    [
        (["Meta-Analysis"], 1.0),
        (["Randomized Controlled Trial"], 0.9),
        (["Review"], 0.7),
        (["Case Reports"], 0.3),
        (["Editorial"], 0.1),
    ],
)
def test_known_types_use_table_weight(pub_types: list[str], expected: float) -> None:
    """Each known publication type maps to its table weight."""
    assert pub_type_weight(pub_types) == expected


def test_strongest_type_wins() -> None:
    """A record with several types scores as its strongest one."""
    assert pub_type_weight(["Journal Article", "Randomized Controlled Trial"]) == 0.9


def test_lookup_is_case_and_whitespace_insensitive() -> None:
    """NCBI casing quirks must not change the score."""
    assert pub_type_weight(["  meta-ANALYSIS "]) == 1.0


@pytest.mark.parametrize("pub_types", [[], ["Twin Study"], ["Unknown Thing", "Another"]])
def test_unknown_or_missing_types_use_default(pub_types: list[str]) -> None:
    """No recognized type falls back to the default weight."""
    assert pub_type_weight(pub_types) == DEFAULT_PUB_TYPE_WEIGHT


def test_unknown_type_does_not_drag_down_known_type() -> None:
    """An unrecognized tag next to a known one is ignored, not averaged in."""
    assert pub_type_weight(["Case Reports", "Twin Study"]) == 0.3


def test_retraction_vetoes_everything() -> None:
    """A retracted paper scores 0.0 even if it was an RCT."""
    assert pub_type_weight(["Randomized Controlled Trial", "Retracted Publication"]) == 0.0


def test_weights_stay_in_unit_interval() -> None:
    """Every table weight and the default sit in [0, 1]."""
    assert all(0.0 <= w <= 1.0 for w in [*PUB_TYPE_WEIGHTS.values(), DEFAULT_PUB_TYPE_WEIGHT])


def test_rank_orders_strongest_evidence_first() -> None:
    """Meta-analysis beats RCT beats case report."""
    records = [
        make_record("3", ["Case Reports"]),
        make_record("1", ["Meta-Analysis"]),
        make_record("2", ["Randomized Controlled Trial"]),
    ]
    assert [r.pmid for r in rank_by_pub_type(records)] == ["1", "2", "3"]


def test_rank_puts_retracted_last() -> None:
    """A retracted RCT sinks below an editorial."""
    records = [
        make_record("1", ["Randomized Controlled Trial", "Retracted Publication"]),
        make_record("2", ["Editorial"]),
    ]
    assert [r.pmid for r in rank_by_pub_type(records)] == ["2", "1"]


def test_rank_ties_break_on_numeric_pmid() -> None:
    """Equal weights order by PMID as an integer, not a string."""
    records = [make_record("100", ["Review"]), make_record("99", ["Review"])]
    assert [r.pmid for r in rank_by_pub_type(records)] == ["99", "100"]


def test_rank_accepts_any_iterable_and_empty_input() -> None:
    """Generators work and an empty input gives an empty list."""
    assert rank_by_pub_type(iter([])) == []
    gen = (make_record(p, ["Review"]) for p in ["2", "1"])
    assert [r.pmid for r in rank_by_pub_type(gen)] == ["1", "2"]
