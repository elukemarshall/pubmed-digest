"""Publication-type weighting signal for the deterministic hybrid ranker (ADR-0001).

Stronger study designs (meta-analyses, systematic reviews, RCTs) outrank
weaker ones (case reports, editorials). A retracted paper always scores 0.0.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pubmed_digest.ncbi.models import SummaryRecord

# Keys are PubMed publication types, lowercased for case-insensitive lookup.
PUB_TYPE_WEIGHTS: dict[str, float] = {
    "meta-analysis": 1.0,
    "systematic review": 1.0,
    "randomized controlled trial": 0.9,
    "clinical trial": 0.75,
    "review": 0.7,
    "observational study": 0.6,
    "journal article": 0.5,
    "case reports": 0.3,
    "letter": 0.1,
    "comment": 0.1,
    "editorial": 0.1,
}
DEFAULT_PUB_TYPE_WEIGHT = 0.4
RETRACTED = "retracted publication"


def pub_type_weight(pub_types: Iterable[str]) -> float:
    """Return a weight in ``[0, 1]`` for a record's publication types.

    The strongest known type wins (a paper tagged both "Journal Article" and
    "Randomized Controlled Trial" scores as an RCT). Unknown or missing types
    fall back to ``DEFAULT_PUB_TYPE_WEIGHT``. "Retracted Publication" vetoes
    everything and returns 0.0.
    """
    normalized = {t.strip().lower() for t in pub_types}
    if RETRACTED in normalized:
        return 0.0
    known = [PUB_TYPE_WEIGHTS[t] for t in normalized if t in PUB_TYPE_WEIGHTS]
    return max(known, default=DEFAULT_PUB_TYPE_WEIGHT)


def rank_by_pub_type(records: Iterable[SummaryRecord]) -> list[SummaryRecord]:
    """Order records strongest-evidence first; ties break on PMID ascending."""

    def sort_key(record: SummaryRecord) -> tuple[float, int]:
        return (-pub_type_weight(record.pub_types), int(record.pmid))

    return sorted(records, key=sort_key)
