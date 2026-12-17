"""Combined score: blend recency and publication-type signals (ADR-0001).

Each signal is already a weight in ``[0, 1]``. The combined score is their
weighted mean, so it also lands in ``[0, 1]``. A retracted paper always scores
0.0, however recent it is: the pub-type veto survives blending.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .pub_type import pub_type_weight
from .ranker import DEFAULT_HALF_LIFE_YEARS, recency_weight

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
        if self.recency < 0 or self.pub_type < 0:
            msg = f"signal weights must be non-negative, got {self}"
            raise ValueError(msg)
        if self.recency + self.pub_type == 0:
            msg = "at least one signal weight must be positive"
            raise ValueError(msg)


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
    weights = weights or SignalWeights()
    type_signal = pub_type_weight(record.pub_types)
    if type_signal == 0.0:
        return 0.0
    recency_signal = recency_weight(record.pub_date, today=today, half_life_years=half_life_years)
    total = weights.recency + weights.pub_type
    return (weights.recency * recency_signal + weights.pub_type * type_signal) / total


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
    if top_k is not None and top_k < 0:
        msg = f"top_k must be non-negative, got {top_k}"
        raise ValueError(msg)

    def sort_key(record: SummaryRecord) -> tuple[float, int]:
        score = combined_score(
            record, today=today, weights=weights, half_life_years=half_life_years
        )
        return (-score, int(record.pmid))

    ranked = sorted(records, key=sort_key)
    return ranked if top_k is None else ranked[:top_k]
