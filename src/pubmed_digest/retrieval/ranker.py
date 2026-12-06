"""Recency-decay signal for the deterministic hybrid ranker (ADR-0001).

The ranker is pure: every function takes ``today`` explicitly so results never
depend on the wall clock, and identical inputs always give identical output.
"""

from __future__ import annotations

from datetime import date  # noqa: TC003 -- you will call date(...) at runtime
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pubmed_digest.ncbi.models import SummaryRecord

DEFAULT_HALF_LIFE_YEARS = 5.0
DAYS_PER_YEAR = 365.25


def parse_pub_date(value: str) -> date:
    """Parse a ``PublicationDate`` (``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``).

    Missing month or day falls back to ``01``, so a year-only date is treated
    as the first day of that year (the oldest reading, never in the future).

    Raises:
        ValueError: if ``value`` is not one of the three accepted shapes.
    """
    raise NotImplementedError("D02: split on '-', validate, pad missing month/day with 1")


def recency_weight(
    pub_date: str,
    *,
    today: date,
    half_life_years: float = DEFAULT_HALF_LIFE_YEARS,
) -> float:
    """Return an exponential-decay weight in ``(0, 1]`` for a publication date.

    A paper published ``today`` scores 1.0, one ``half_life_years`` old scores
    0.5, two half-lives old 0.25. Future dates clamp to 1.0.

    Raises:
        ValueError: if ``half_life_years`` is not positive or the date is invalid.
    """
    raise NotImplementedError("D02: check half-life > 0, clamp age at 0, 0.5 ** (age / half-life)")


def rank_by_recency(
    records: Iterable[SummaryRecord],
    *,
    today: date,
    half_life_years: float = DEFAULT_HALF_LIFE_YEARS,
) -> list[SummaryRecord]:
    """Order records newest-first by recency weight; ties break on PMID ascending."""
    raise NotImplementedError("D02: sort by (-weight, int(pmid))")
