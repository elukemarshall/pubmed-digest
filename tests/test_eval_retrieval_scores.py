"""Tests for the retrieval quality scores (pure, no LLM, no network)."""

from __future__ import annotations

from datetime import date

import pytest
from evals.retrieval_scores import (
    RetrievalScore,
    mean_defined,
    precision_at_k,
    recall_at_k,
    score_query,
    summarize,
    top_k_unique,
)

from pubmed_digest.eval_fixtures import GoldenCase, load_all_golden_cases
from pubmed_digest.ncbi.models import SummaryRecord
from pubmed_digest.retrieval import rank_hybrid

RANKED = ["11", "22", "33", "44", "55"]


# --- top_k_unique ---------------------------------------------------------


def test_top_k_keeps_the_ranked_order() -> None:
    """The first three PMIDs come back in the order the ranker chose."""
    assert top_k_unique(["33", "11", "22", "44"], 3) == ["33", "11", "22"]


def test_top_k_drops_repeats_before_the_cut() -> None:
    """A repeated PMID does not take the slot that belongs to the next paper."""
    assert top_k_unique(["11", "11", "22", "33"], 2) == ["11", "22"]


def test_top_k_returns_fewer_when_there_are_fewer() -> None:
    """Asking for ten papers from a list of two returns two."""
    assert top_k_unique(["11", "22"], 10) == ["11", "22"]


@pytest.mark.parametrize("k", [0, -1])
def test_top_k_rejects_k_below_one(k: int) -> None:
    """A slice with -1 would quietly drop the last paper instead of failing."""
    with pytest.raises(ValueError, match="at least 1"):
        top_k_unique(RANKED, k)


# --- recall_at_k ----------------------------------------------------------


@pytest.mark.parametrize(
    ("k", "expected"),
    [(1, 0.0), (2, 0.5), (4, 1.0), (5, 1.0)],
)
def test_recall_grows_as_k_grows(k: int, expected: float) -> None:
    """Two relevant papers at ranks 2 and 4: looking further down finds more."""
    assert recall_at_k(RANKED, ["22", "44"], k) == pytest.approx(expected)


def test_recall_counts_relevant_papers_the_ranker_never_returned() -> None:
    """One of four relevant papers is in the list, so recall is a quarter."""
    assert recall_at_k(RANKED, ["11", "97", "98", "99"], 5) == pytest.approx(0.25)


def test_recall_is_none_when_nothing_is_relevant() -> None:
    """Zero out of zero is not a perfect score and not a failure."""
    assert recall_at_k(RANKED, [], 5) is None


def test_recall_counts_a_repeated_label_once() -> None:
    """A PMID typed twice in the golden file is still one paper."""
    assert recall_at_k(["11"], ["11", "11"], 5) == pytest.approx(1.0)


# --- precision_at_k -------------------------------------------------------


@pytest.mark.parametrize(
    ("k", "expected"),
    [(1, 1.0), (2, 0.5), (4, 0.5), (5, 0.4)],
)
def test_precision_at_each_cutoff(k: int, expected: float) -> None:
    """Relevant papers at ranks 1 and 3: extra papers dilute the list."""
    assert precision_at_k(RANKED, ["11", "33"], k) == pytest.approx(expected)


def test_precision_divides_by_the_papers_actually_there() -> None:
    """Two hits, one relevant: 1/2, not 1/10."""
    assert precision_at_k(["11", "22"], ["11"], 10) == pytest.approx(0.5)


def test_precision_counts_a_repeated_paper_once() -> None:
    """Repeating the one good paper does not raise the score."""
    assert precision_at_k(["11", "11", "22"], ["11"], 3) == pytest.approx(0.5)


def test_precision_is_none_when_nothing_is_relevant() -> None:
    """Every ranker would score 0 here, so the query says nothing about ranking."""
    assert precision_at_k(RANKED, [], 5) is None


def test_returning_nothing_scores_zero_when_there_was_something_to_find() -> None:
    """An empty result list is a miss, not an unmeasurable query."""
    assert recall_at_k([], ["11"], 5) == 0.0
    assert precision_at_k([], ["11"], 5) == 0.0


@pytest.mark.parametrize("relevant", [["11"], []])
def test_scores_reject_k_below_one(relevant: list[str]) -> None:
    """A bad k is an error even when the score would have been None."""
    with pytest.raises(ValueError, match="at least 1"):
        recall_at_k(RANKED, relevant, 0)
    with pytest.raises(ValueError, match="at least 1"):
        precision_at_k(RANKED, relevant, 0)


# --- mean_defined ---------------------------------------------------------


def test_mean_skips_none_but_keeps_zero() -> None:
    """0.0 is a real score and counts. None is not a score and does not."""
    assert mean_defined([1.0, None, 0.0]) == pytest.approx(0.5)


@pytest.mark.parametrize("values", [[], [None, None]])
def test_mean_of_nothing_is_none(values: list[float | None]) -> None:
    """With nothing to average there is no average, and no ZeroDivisionError."""
    assert mean_defined(values) is None


# --- score_query and summarize --------------------------------------------


def make_golden(query_id: str, relevant: list[str]) -> GoldenCase:
    """Build a labeled golden case."""
    return GoldenCase(query_id=query_id, status="captured", relevant_pmids=relevant)


def test_score_query_reports_both_numbers() -> None:
    """Rank 1 is right, one relevant paper is missing: precision 1/2, recall 1/2."""
    score = score_query(make_golden("q1", ["11", "99"]), RANKED, k=2)

    assert score == RetrievalScore(query_id="q1", k=2, recall=0.5, precision=0.5)


def test_score_query_reads_a_one_shot_iterator_once() -> None:
    """A generator of PMIDs is not used up by the first score."""
    score = score_query(make_golden("q1", ["11"]), (pmid for pmid in RANKED), k=1)

    assert (score.recall, score.precision) == (1.0, 1.0)


def test_unlabeled_golden_cases_are_refused() -> None:
    """The committed golden files are all scaffolds, so scoring them is an error."""
    for golden in load_all_golden_cases().values():
        with pytest.raises(ValueError, match="scaffold"):
            score_query(golden, RANKED, k=5)


def test_summary_leaves_unmeasurable_queries_out_of_the_average() -> None:
    """An abstention query is counted but does not move the means."""
    scores = [
        score_query(make_golden("found", ["11"]), RANKED, k=2),
        score_query(make_golden("missed", ["99"]), RANKED, k=2),
        score_query(make_golden("abstain", []), RANKED, k=2),
    ]

    summary = summarize(scores)

    assert (summary.k, summary.queries, summary.scored) == (2, 3, 2)
    assert summary.mean_recall == pytest.approx(0.5)
    assert summary.mean_precision == pytest.approx(0.25)


def test_summary_needs_scores_with_one_k() -> None:
    """Averaging recall@5 with recall@10 would mean nothing, and so would no scores."""
    mixed = [RetrievalScore("q1", 5, 1.0, 1.0), RetrievalScore("q2", 10, 1.0, 1.0)]

    with pytest.raises(ValueError, match="one k"):
        summarize(mixed)
    with pytest.raises(ValueError, match="one k"):
        summarize([])


def test_scores_the_real_ranker() -> None:
    """The hybrid ranker puts a new trial above an old case report, and the score shows it."""

    def record(pmid: str, pub_date: str, pub_type: str) -> SummaryRecord:
        return SummaryRecord(
            pmid=pmid,
            title=f"Paper {pmid}",
            journal="Synthetic J",
            pub_date=pub_date,
            pub_types=[pub_type],
        )

    records = [
        record("1", "1995-01-01", "Case Reports"),
        record("2", "2025-06-01", "Randomized Controlled Trial"),
    ]
    ranked = [paper.pmid for paper in rank_hybrid(records, today=date(2026, 1, 1))]

    score = score_query(make_golden("q1", ["2"]), ranked, k=1)

    assert (score.recall, score.precision) == (1.0, 1.0)
