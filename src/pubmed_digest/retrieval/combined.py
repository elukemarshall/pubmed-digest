"""Combined score: blend recency and publication-type signals (ADR-0001).

Each signal is already a weight in ``[0, 1]``. The combined score is their
weighted mean, so it also lands in ``[0, 1]``. A retracted paper always scores
0.0, however recent it is: the pub-type veto survives blending.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

# D04: you will also need pub_type_weight (.pub_type) and recency_weight (.ranker).
from .ranker import DEFAULT_HALF_LIFE_YEARS

if TYPE_CHECKING:
    from collections.abc import Iterable
    from datetime import date

    from pubmed_digest.ncbi.models import SummaryRecord


@dataclass(frozen=True)
class SignalWeights:
    """Relative importance of each ranking signal.

    Weights are non-negative and need not sum to 1; they are normalized when
    the score is computed. At least one must be positive.
    """

    recency: float = 0.5
    pub_type: float = 0.5

    def __post_init__(self) -> None:
        raise NotImplementedError("D04: reject negative weights and all-zero weights")


def combined_score(
    record: SummaryRecord,
    *,
    today: date,
    weights: SignalWeights | None = None,
    half_life_years: float = DEFAULT_HALF_LIFE_YEARS,
) -> float:
    """Return the weighted mean of the recency and pub-type signals, in ``[0, 1]``.

    A record whose pub-type weight is 0.0 (retracted) scores 0.0 outright.
    """
    raise NotImplementedError("D04: veto retractions, then weighted mean of the two signals")


def rank_hybrid(
    records: Iterable[SummaryRecord],
    *,
    today: date,
    weights: SignalWeights | None = None,
    half_life_years: float = DEFAULT_HALF_LIFE_YEARS,
    top_k: int | None = None,
) -> list[SummaryRecord]:
    """Order records by combined score, best first; ties break on PMID ascending.

    ``top_k`` keeps only the first ``k`` results (``None`` keeps all).

    Raises:
        ValueError: if ``top_k`` is negative.
    """
    raise NotImplementedError("D04: validate top_k, sort by (-score, pmid), truncate")
