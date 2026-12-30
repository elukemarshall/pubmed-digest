"""Retrieval quality scores for the benchmark (ADR-0004, axis 1).

Two numbers say whether the ranker put the right papers in front of the LLM::

    recall@k    = relevant papers in the top k / all relevant papers
    precision@k = relevant papers in the top k / papers in the top k

"Relevant" means the PMIDs a person listed in the query's golden case. The
scores are pure functions of the ranked PMIDs, so no LLM and no network.

A score that cannot be measured is ``None``, never 0 or 1. Averages skip it, so
a query with no right answer cannot make a ranker look better or worse.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Sequence

    from pubmed_digest.eval_fixtures import GoldenCase


def top_k_unique(ranked: Iterable[str], k: int) -> list[str]:
    """Return the first ``k`` different PMIDs, in ranked order.

    Repeats are dropped before the cut, so a PMID listed twice neither counts
    twice nor takes a slot from the next paper.

    Raises:
        ValueError: if ``k`` is below 1.
    """
    if k < 1:
        msg = f"k must be at least 1, got {k}"
        raise ValueError(msg)
    return list(dict.fromkeys(ranked))[:k]


def recall_at_k(ranked: Iterable[str], relevant: Collection[str], k: int) -> float | None:
    """Return the fraction of relevant papers that made the top ``k``.

    ``None`` if no paper is relevant: there was nothing to find.

    Raises:
        ValueError: if ``k`` is below 1.
    """
    top = top_k_unique(ranked, k)
    wanted = set(relevant)
    if not wanted:
        return None
    return len(wanted.intersection(top)) / len(wanted)


def precision_at_k(ranked: Iterable[str], relevant: Collection[str], k: int) -> float | None:
    """Return the fraction of the top ``k`` papers that are relevant.

    Divides by the papers actually there, which can be fewer than ``k``. A
    niche query with three hits is not marked down for the other seven slots.

    ``None`` if no paper is relevant, because every ranker would score 0. If
    relevant papers exist and the ranker returned nothing, the score is 0.0.

    Raises:
        ValueError: if ``k`` is below 1.
    """
    top = top_k_unique(ranked, k)
    wanted = set(relevant)
    if not wanted:
        return None
    if not top:
        return 0.0
    return len(wanted.intersection(top)) / len(top)


def mean_defined(values: Iterable[float | None]) -> float | None:
    """Average the values that are not ``None``; ``None`` if there are none left."""
    defined = [value for value in values if value is not None]
    if not defined:
        return None
    return sum(defined) / len(defined)


@dataclass(frozen=True)
class RetrievalScore:
    """Recall and precision for one benchmark query."""

    query_id: str
    k: int
    recall: float | None
    precision: float | None


@dataclass(frozen=True)
class RetrievalSummary:
    """Averages over a query set, with how many queries they are based on."""

    k: int
    queries: int
    scored: int
    mean_recall: float | None
    mean_precision: float | None


def score_query(golden: GoldenCase, ranked: Iterable[str], *, k: int) -> RetrievalScore:
    """Score one query's ranked PMIDs against its golden case.

    Raises:
        ValueError: if ``k`` is below 1, or if the golden case is still a
            scaffold. Its empty PMID list means "nobody has labeled this yet",
            not "no paper is relevant".
    """
    if golden.status == "scaffold":
        msg = f"golden case {golden.query_id!r} is still a scaffold, so it cannot be scored"
        raise ValueError(msg)
    pmids = list(ranked)
    return RetrievalScore(
        query_id=golden.query_id,
        k=k,
        recall=recall_at_k(pmids, golden.relevant_pmids, k),
        precision=precision_at_k(pmids, golden.relevant_pmids, k),
    )


def summarize(scores: Sequence[RetrievalScore]) -> RetrievalSummary:
    """Average per-query scores. Every query counts the same, however many papers it has.

    Raises:
        ValueError: if ``scores`` is empty or mixes different values of ``k``.
    """
    cutoffs = {score.k for score in scores}
    if len(cutoffs) != 1:
        msg = f"scores must all use one k, got {sorted(cutoffs)}"
        raise ValueError(msg)
    return RetrievalSummary(
        k=cutoffs.pop(),
        queries=len(scores),
        scored=sum(1 for score in scores if score.recall is not None),
        mean_recall=mean_defined(score.recall for score in scores),
        mean_precision=mean_defined(score.precision for score in scores),
    )
