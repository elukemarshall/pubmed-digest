"""Recency-decay signal for the deterministic hybrid ranker (ADR-0001).

The ranker is pure: every function takes ``today`` explicitly so results never
depend on the wall clock, and identical inputs always give identical output.
"""

from __future__ import annotations

from datetime import date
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
    parts = value.strip().split("-")
    if not 1 <= len(parts) <= 3 or len(parts[0]) != 4 or not all(p.isdigit() for p in parts):
        msg = f"unrecognized publication date: {value!r}"
        raise ValueError(msg)
    year, month, day = (int(p) for p in [*parts, "1", "1"][:3])
    return date(year, month, day)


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
    if half_life_years <= 0:
        msg = f"half_life_years must be positive, got {half_life_years}"
        raise ValueError(msg)
    age_days = max(0, (today - parse_pub_date(pub_date)).days)
    return 0.5 ** (age_days / (half_life_years * DAYS_PER_YEAR))


def rank_by_recency(
    records: Iterable[SummaryRecord],
    *,
    today: date,
    half_life_years: float = DEFAULT_HALF_LIFE_YEARS,
) -> list[SummaryRecord]:
    """Order records newest-first by recency weight; ties break on PMID ascending."""

    def sort_key(record: SummaryRecord) -> tuple[float, int]:
        weight = recency_weight(record.pub_date, today=today, half_life_years=half_life_years)
        return (-weight, int(record.pmid))

    return sorted(records, key=sort_key)
