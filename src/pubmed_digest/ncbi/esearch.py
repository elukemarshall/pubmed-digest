"""Typed ESearch results: the PMID list that feeds ESummary (ADR-0001)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Pydantic resolves this alias at runtime, so it cannot move under TYPE_CHECKING.
from pubmed_digest.digest.schema import PMID  # noqa: TC001


def empty_pmids() -> list[PMID]:
    """Return an empty list with a stable PMID-list type."""
    return []


class SearchResult(BaseModel):
    """One page of a PubMed ESearch response."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)

    count: int = Field(ge=0)
    retstart: int = Field(ge=0)
    pmids: list[PMID] = Field(default_factory=empty_pmids)
    query_translation: str | None = None

    @model_validator(mode="after")
    def validate_page(self) -> SearchResult:
        """Reject pages that claim more PMIDs than the total hit count."""
        raise NotImplementedError("D06: reject retstart + len(pmids) > count")

    @property
    def has_more(self) -> bool:
        """True when another page of PMIDs exists after this one."""
        raise NotImplementedError("D06: compare retstart + page size to count")


def dedupe_preserving_order(pmids: list[str]) -> list[str]:
    """Drop repeated PMIDs, keeping each one's first position."""
    raise NotImplementedError("D06: dedupe without reordering")


def parse_esearch(payload: dict[str, Any]) -> SearchResult:
    """Parse an ESearch JSON response (``retmode=json``) into a ``SearchResult``.

    NCBI sends numbers as strings; they become ints here. PMIDs keep NCBI's
    relevance order with duplicates removed. A blank query translation becomes
    ``None``.

    Raises:
        ValueError: if ``esearchresult`` is missing, NCBI reports an ``ERROR``,
            or ``idlist`` is not a list.
    """
    raise NotImplementedError("D06: parse esearchresult into SearchResult")
