"""Tests for the combined recency + pub-type score (pure, no network)."""

from __future__ import annotations

from datetime import date

import pytest

from pubmed_digest.ncbi.models import SummaryRecord
from pubmed_digest.retrieval.combined import SignalWeights, combined_score, rank_hybrid

TODAY = date(2026, 1, 1)


def make_record(pmid: str, pub_date: str, pub_types: list[str]) -> SummaryRecord:
    """Build a minimal SummaryRecord for ranking tests."""
    return SummaryRecord(
        pmid=pmid,
        title=f"Paper {pmid}",
        journal="Synthetic J",
        pub_date=pub_date,
        pub_types=pub_types,
    )


def test_fresh_meta_analysis_scores_one() -> None:
    """Both signals at 1.0 give a combined score of 1.0."""
    record = make_record("1", "2026-01-01", ["Meta-Analysis"])
    assert combined_score(record, today=TODAY) == pytest.approx(1.0)


def test_default_weights_are_an_even_blend() -> None:
    """One half-life old (0.5) RCT (0.9) blends to 0.7 with equal weights."""
    record = make_record("1", "2021-01-01", ["Randomized Controlled Trial"])
    assert combined_score(record, today=TODAY) == pytest.approx(0.7, abs=1e-3)


def test_weights_are_normalized() -> None:
    """Scaling every weight by the same factor does not change the score."""
    record = make_record("1", "2021-01-01", ["Review"])
    small = combined_score(record, today=TODAY, weights=SignalWeights(1, 3))
    large = combined_score(record, today=TODAY, weights=SignalWeights(10, 30))
    assert small == pytest.approx(large)


def test_zero_weight_disables_a_signal() -> None:
    """With recency weighted 0, only pub type counts."""
    record = make_record("1", "1990", ["Case Reports"])
    weights = SignalWeights(recency=0, pub_type=1)
    assert combined_score(record, today=TODAY, weights=weights) == pytest.approx(0.3)


def test_retraction_vetoes_even_a_brand_new_paper() -> None:
    """A retracted paper scores 0.0 no matter how recent or how weighted."""
    record = make_record("1", "2026-01-01", ["Retracted Publication", "Meta-Analysis"])
    weights = SignalWeights(recency=1, pub_type=0)
    assert combined_score(record, today=TODAY, weights=weights) == 0.0


@pytest.mark.parametrize(("recency", "pub_type"), [(-0.1, 1.0), (1.0, -1.0), (0.0, 0.0)])
def test_invalid_weights_rejected(recency: float, pub_type: float) -> None:
    """Negative weights, or all-zero weights, are a config error."""
    with pytest.raises(ValueError, match="weight"):
        SignalWeights(recency=recency, pub_type=pub_type)


def test_rank_hybrid_trades_off_both_signals() -> None:
    """An old meta-analysis can lose to a recent RCT, and both beat a retraction."""
    old_meta = make_record("10", "2001-01-01", ["Meta-Analysis"])
    new_rct = make_record("20", "2025-06-01", ["Randomized Controlled Trial"])
    retracted = make_record("30", "2026-01-01", ["Retracted Publication"])
    ranked = rank_hybrid([retracted, old_meta, new_rct], today=TODAY)
    assert [r.pmid for r in ranked] == ["20", "10", "30"]


def test_rank_hybrid_ties_break_on_pmid() -> None:
    """Identical scores order by PMID ascending, so output is deterministic."""
    a = make_record("200", "2020", ["Review"])
    b = make_record("100", "2020", ["Review"])
    assert [r.pmid for r in rank_hybrid([a, b], today=TODAY)] == ["100", "200"]


def test_rank_hybrid_top_k() -> None:
    """top_k truncates; None keeps everything; 0 returns nothing."""
    records = [make_record(str(i), "2020", ["Review"]) for i in range(1, 6)]
    assert len(rank_hybrid(records, today=TODAY, top_k=3)) == 3
    assert len(rank_hybrid(records, today=TODAY)) == 5
    assert rank_hybrid(records, today=TODAY, top_k=0) == []


def test_rank_hybrid_rejects_negative_top_k() -> None:
    """A negative top_k is a caller bug."""
    with pytest.raises(ValueError, match="top_k"):
        rank_hybrid([], today=TODAY, top_k=-1)
