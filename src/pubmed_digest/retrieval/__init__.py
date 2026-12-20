"""Metadata-first retrieval: deterministic ranking over ESummary records (ADR-0001)."""

from .combined import SignalWeights, combined_score, rank_hybrid
from .pipeline import RetrievalResult, retrieve
from .pub_type import pub_type_weight, rank_by_pub_type
from .ranker import parse_pub_date, rank_by_recency, recency_weight

__all__ = [
    "RetrievalResult",
    "SignalWeights",
    "combined_score",
    "parse_pub_date",
    "pub_type_weight",
    "rank_by_pub_type",
    "rank_by_recency",
    "rank_hybrid",
    "recency_weight",
    "retrieve",
]
