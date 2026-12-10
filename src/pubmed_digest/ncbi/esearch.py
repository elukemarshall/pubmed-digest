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
        if self.retstart + len(self.pmids) > self.count:
            msg = (
                f"page overruns count: retstart={self.retstart} + "
                f"{len(self.pmids)} pmids > count={self.count}"
            )
            raise ValueError(msg)
        return self

    @property
    def has_more(self) -> bool:
        """True when another page of PMIDs exists after this one."""
        return self.retstart + len(self.pmids) < self.count


def dedupe_preserving_order(pmids: list[str]) -> list[str]:
    """Drop repeated PMIDs, keeping each one's first position."""
    return list(dict.fromkeys(pmids))


def parse_esearch(payload: dict[str, Any]) -> SearchResult:
    """Parse an ESearch JSON response (``retmode=json``) into a ``SearchResult``.

    NCBI sends numbers as strings; they become ints here. PMIDs keep NCBI's
    relevance order with duplicates removed. A blank query translation becomes
    ``None``.

    Raises:
        ValueError: if ``esearchresult`` is missing, NCBI reports an ``ERROR``,
            or ``idlist`` is not a list.
    """
    result = payload.get("esearchresult")
    if not isinstance(result, dict):
        msg = "ESearch payload missing 'esearchresult' object"
        raise ValueError(msg)
    result_map: dict[str, Any] = result  # pyright: ignore[reportUnknownVariableType]
    if "ERROR" in result_map:
        msg = f"ESearch error: {result_map['ERROR']}"
        raise ValueError(msg)
    idlist = result_map.get("idlist")
    if not isinstance(idlist, list):
        msg = "ESearch payload missing 'esearchresult.idlist' list"
        raise ValueError(msg)

    ids: list[Any] = idlist  # pyright: ignore[reportUnknownVariableType]
    pmids = dedupe_preserving_order([str(pmid) for pmid in ids])
    translation = str(result_map.get("querytranslation", "")).strip() or None
    return SearchResult(
        count=int(result_map["count"]),
        retstart=int(result_map.get("retstart", 0)),
        pmids=pmids,
        query_translation=translation,
    )
