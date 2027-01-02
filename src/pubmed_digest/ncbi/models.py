"""Typed ESummary records: the lightweight metadata the ranker scores (ADR-0001)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field

# Pydantic resolves these aliases at runtime, so they cannot move under TYPE_CHECKING.
from pubmed_digest.digest.schema import (  # noqa: TC001
    PMID,
    NonEmptyString,
    PublicationDate,
)

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

# The ESummary ``authtype`` values that put a name in the byline: a person, or a
# group such as a trial consortium. Other roles are not authors of the paper.
_BYLINE_AUTHTYPES = frozenset({"Author", "CollectiveName"})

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
    match = _SORTPUBDATE.match(raw.strip())
    if match is None:
        msg = f"unrecognized sortpubdate: {raw!r}"
        raise ValueError(msg)
    year, month, day = match.groups()
    return f"{year}-{month}-{day}"


def parse_authors(entries: Iterable[Mapping[str, Any]]) -> list[str]:
    """Return the byline names from one ESummary ``authors`` list, in its order.

    Group names count. Some trials are published under the group alone, and
    dropping it would make a signed paper look anonymous. An empty result means
    PubMed lists nobody, which is a fact about the paper and not an error.
    """
    return [str(entry["name"]) for entry in entries if entry.get("authtype") in _BYLINE_AUTHTYPES]


def parse_esummary(payload: dict[str, Any]) -> list[SummaryRecord]:
    """Parse an ESummary JSON response (``retmode=json``) into records.

    Records come back in the order of ``result.uids``. Entries NCBI marks with
    an ``error`` key (for example, a withdrawn PMID) are skipped.

    Raises:
        ValueError: if the payload has no ``result.uids`` list.
    """
    result = payload.get("result")
    if not isinstance(result, dict):
        msg = "ESummary payload missing 'result' object"
        raise ValueError(msg)
    result_map: dict[str, Any] = result  # pyright: ignore[reportUnknownVariableType]
    uids = result_map.get("uids")
    if not isinstance(uids, list):
        msg = "ESummary payload missing 'result.uids' list"
        raise ValueError(msg)

    records: list[SummaryRecord] = []
    for uid in uids:  # pyright: ignore[reportUnknownVariableType]
        entry: dict[str, Any] = result_map[str(uid)]  # pyright: ignore[reportUnknownArgumentType]
        if "error" in entry:
            continue
        records.append(
            SummaryRecord(
                pmid=str(entry["uid"]),
                title=str(entry["title"]),
                journal=str(entry["source"]),
                pub_date=normalize_sortpubdate(str(entry["sortpubdate"])),
                authors=parse_authors(entry.get("authors", [])),
                pub_types=[str(pub_type) for pub_type in entry.get("pubtype", [])],
            )
        )
    return records
