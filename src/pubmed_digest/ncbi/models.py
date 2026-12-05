"""Typed ESummary records: the lightweight metadata the ranker scores (ADR-0001)."""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

# Pydantic resolves these aliases at runtime, so they cannot move under TYPE_CHECKING.
from pubmed_digest.digest.schema import (  # noqa: TC001
    PMID,
    NonEmptyString,
    PublicationDate,
)

_SORTPUBDATE = re.compile(r"^(\d{4})/(\d{2})/(\d{2})")


def empty_strings() -> list[NonEmptyString]:
    """Return an empty list with a stable string-list type."""
    return []


class SummaryRecord(BaseModel):
    """One PubMed ESummary record, reduced to the fields ranking needs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)

    pmid: PMID
    title: NonEmptyString
    journal: NonEmptyString
    pub_date: PublicationDate
    authors: list[NonEmptyString] = Field(default_factory=empty_strings)
    pub_types: list[NonEmptyString] = Field(default_factory=empty_strings)


def normalize_sortpubdate(raw: str) -> str:
    """Convert ESummary ``sortpubdate`` (``YYYY/MM/DD HH:MM``) to ``YYYY-MM-DD``.

    Raises:
        ValueError: if ``raw`` does not start with a ``YYYY/MM/DD`` date.
    """
    raise NotImplementedError("D01: match _SORTPUBDATE, else raise ValueError")


def parse_esummary(payload: dict[str, Any]) -> list[SummaryRecord]:
    """Parse an ESummary JSON response (``retmode=json``) into records.

    Records come back in the order of ``result.uids``. Entries NCBI marks with
    an ``error`` key (for example, a withdrawn PMID) are skipped. Author
    entries keep only ``authtype == "Author"`` names.

    Raises:
        ValueError: if the payload has no ``result.uids`` list.
    """
    raise NotImplementedError("D01: walk result.uids, skip error entries, build records")
