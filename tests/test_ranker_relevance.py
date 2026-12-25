"""Tests for the BM25 title-relevance signal (pure, no network)."""

from __future__ import annotations

import math

import pytest

from pubmed_digest.ncbi.models import SummaryRecord
from pubmed_digest.retrieval.relevance import (
    bm25_scores,
    inverse_document_frequency,
    rank_by_relevance,
    relevance_weights,
    tokenize,
)


def make_record(pmid: str, title: str) -> SummaryRecord:
    """Build a minimal SummaryRecord for ranking tests."""
    return SummaryRecord(pmid=pmid, title=title, journal="Synthetic J", pub_date="2024")


# --- tokenize (given) ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Heart Failure", ["heart", "failure"]),
        ("GLP-1 receptor agonists", ["glp", "1", "receptor", "agonists"]),
        ("What is the role of PMM2?", ["role", "pmm2"]),
        ("Alzheimer's disease", ["alzheimer", "disease"]),
        ("Alzheimer\u2019s disease", ["alzheimer", "disease"]),
        ("TNF-\u03b1 in sepsis", ["tnf", "\u03b1", "sepsis"]),
        ("risk, risk, risk", ["risk", "risk", "risk"]),
        ("of the and", []),
        ("", []),
    ],
)
def test_tokenize(text: str, expected: list[str]) -> None:
    """Words are lowercased, punctuation and stopwords go, repeats stay."""
    assert tokenize(text) == expected


# --- inverse_document_frequency ---


@pytest.mark.parametrize(
    ("containing", "total", "expected"),
    [
        (1, 2, math.log(2)),  # 1 + 1.5 / 1.5
        (2, 2, math.log(1.2)),  # 1 + 0.5 / 2.5
        (0, 1, math.log(4)),  # 1 + 1.5 / 0.5
    ],
)
def test_idf_matches_hand_computed_values(containing: int, total: int, expected: float) -> None:
    """Small cases you can check with a calculator."""
    assert inverse_document_frequency(containing, total) == pytest.approx(expected)


def test_idf_falls_as_a_term_gets_more_common() -> None:
    """The rarer the term, the more it tells you."""
    values = [inverse_document_frequency(n, 200) for n in (1, 10, 100, 200)]
    assert values == sorted(values, reverse=True)
    assert len(set(values)) == len(values)


def test_idf_stays_positive_for_a_term_in_every_title() -> None:
    """Matching a common term may add almost nothing, but it never costs points."""
    assert 0 < inverse_document_frequency(200, 200) < 0.01


@pytest.mark.parametrize(("containing", "total"), [(-1, 5), (6, 5)])
def test_idf_rejects_impossible_counts(containing: int, total: int) -> None:
    """A term cannot be in fewer than zero titles or in more than there are."""
    with pytest.raises(ValueError, match="containing must be between 0 and 5"):
        inverse_document_frequency(containing, total)


# --- bm25_scores ---


def test_single_match_at_average_length_scores_exactly_the_idf() -> None:
    """With tf = 1 and an average-length title, everything but the idf cancels."""
    scores = bm25_scores("alpha", ["alpha beta", "gamma delta"])
    assert scores == pytest.approx([math.log(2), 0.0])


def test_repeating_a_term_helps_but_less_than_double() -> None:
    """tf = 2 multiplies the score by 2 * 2.2 / 3.2 = 1.375, not by 2."""
    scores = bm25_scores("alpha", ["alpha alpha beta", "gamma delta epsilon"])
    assert scores == pytest.approx([1.375 * math.log(2), 0.0])


def test_shorter_title_wins_when_the_match_is_the_same() -> None:
    """One matching word out of one says more than one out of three."""
    scores = bm25_scores("alpha", ["alpha", "alpha beta gamma"])
    idf = math.log(1.2)
    assert scores == pytest.approx([idf * 2.2 / 1.75, idf * 2.2 / 2.65])


def test_rare_term_beats_common_term() -> None:
    """Every title is about semaglutide, so only "stroke" separates them."""
    titles = ["semaglutide weight", "semaglutide stroke", "semaglutide nausea"]
    scores = bm25_scores("semaglutide stroke", titles)
    assert scores[1] > 3 * scores[0]
    assert scores[0] == pytest.approx(scores[2])
    assert scores[0] > 0


def test_scores_add_up_over_query_terms() -> None:
    """A two-term query scores the sum of its one-term queries."""
    titles = ["alpha beta", "alpha gamma", "delta beta epsilon"]
    both = bm25_scores("alpha beta", titles)
    alpha, beta = bm25_scores("alpha", titles), bm25_scores("beta", titles)
    assert both == pytest.approx([a + b for a, b in zip(alpha, beta, strict=True)])


def test_repeated_query_term_counts_once() -> None:
    """Typing a word twice does not make it matter twice."""
    titles = ["alpha beta", "gamma delta"]
    assert bm25_scores("alpha ALPHA alpha", titles) == bm25_scores("alpha", titles)


def test_word_order_and_case_do_not_matter() -> None:
    """BM25 sees a bag of words."""
    assert bm25_scores("Heart Failure", ["failure of the HEART", "kidney"]) == pytest.approx(
        bm25_scores("failure heart", ["heart failure", "kidney"])
    )


@pytest.mark.parametrize(
    ("query", "titles", "expected"),
    [
        ("alpha", [], []),
        ("zeta", ["alpha", "beta"], [0.0, 0.0]),
        ("what is the", ["alpha", "beta"], [0.0, 0.0]),
        ("alpha", ["???", "of the"], [0.0, 0.0]),
    ],
    ids=["no-titles", "no-match", "query-all-stopwords", "titles-with-no-words"],
)
def test_nothing_to_match_scores_zero(query: str, titles: list[str], expected: list[float]) -> None:
    """Empty cases return zeros, never a ZeroDivisionError."""
    assert bm25_scores(query, titles) == expected


def test_title_with_no_words_next_to_real_titles_scores_zero() -> None:
    """One unusable title does not break the others."""
    scores = bm25_scores("alpha", ["???", "alpha beta"])
    assert scores[0] == 0.0
    assert scores[1] > 0


# --- relevance_weights ---


def test_weights_are_scaled_so_the_best_match_is_one() -> None:
    """Weights keep the ratios of the raw scores and top out at 1.0."""
    records = [make_record("1", "alpha"), make_record("2", "alpha beta gamma")]
    weights = relevance_weights("alpha", records)
    assert weights == pytest.approx({"1": 1.0, "2": 1.75 / 2.65})


def test_weights_cover_every_record_and_stay_in_unit_interval() -> None:
    """A record that does not match is present with 0.0, not missing."""
    records = [
        make_record("1", "GLP-1 agonists and cardiovascular outcomes"),
        make_record("2", "Cardiovascular outcomes in type 2 diabetes"),
        make_record("3", "Deep brain stimulation"),
    ]
    weights = relevance_weights("GLP-1 cardiovascular outcomes", records)
    assert list(weights) == ["1", "2", "3"]
    assert weights["1"] == 1.0
    assert 0.0 < weights["2"] < 1.0
    assert weights["3"] == 0.0


def test_no_match_anywhere_gives_all_zeros() -> None:
    """No best score to divide by, so nobody gets 1.0."""
    records = [make_record("1", "alpha"), make_record("2", "beta")]
    assert relevance_weights("zeta", records) == {"1": 0.0, "2": 0.0}


def test_weight_depends_on_the_other_candidates() -> None:
    """The same paper scores differently in different company."""
    paper = make_record("1", "Cardiovascular outcomes")
    better = make_record("2", "Semaglutide cardiovascular outcomes")
    query = "semaglutide cardiovascular outcomes"
    assert relevance_weights(query, [paper])["1"] == 1.0
    assert relevance_weights(query, [paper, better])["1"] < 1.0


def test_weights_accept_a_generator_and_empty_input() -> None:
    """Records may be an iterable that can only be read once."""
    assert relevance_weights("alpha", iter([])) == {}
    gen = (make_record(p, "alpha") for p in ["1", "2"])
    assert relevance_weights("alpha", gen) == {"1": 1.0, "2": 1.0}


# --- rank_by_relevance (given, needs the three functions above) ---


def test_rank_answers_the_question_first() -> None:
    """A full question ranks the on-topic title above partial and unrelated ones."""
    records = [
        make_record("1", "Deep brain stimulation for tremor"),
        make_record("2", "Cardiovascular outcomes with statins"),
        make_record("3", "GLP-1 receptor agonists and cardiovascular outcomes"),
    ]
    query = "What do trials show about GLP-1 receptor agonists and cardiovascular outcomes?"
    assert [r.pmid for r in rank_by_relevance(query, records)] == ["3", "2", "1"]


def test_rank_ties_break_on_numeric_pmid() -> None:
    """Equal weights order by PMID as an integer, not a string."""
    records = [make_record("100", "alpha"), make_record("99", "alpha")]
    assert [r.pmid for r in rank_by_relevance("alpha", records)] == ["99", "100"]
