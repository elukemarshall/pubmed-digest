"""Metadata-first retrieval: deterministic ranking over ESummary records (ADR-0001)."""

from .ranker import parse_pub_date, rank_by_recency, recency_weight

__all__ = ["parse_pub_date", "rank_by_recency", "recency_weight"]
