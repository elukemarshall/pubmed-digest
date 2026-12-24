"""Post-generation metadata check for paper cards (ADR-0002, rule 3).

A model fills in every ``PaperCard`` field, including the ones PubMed already
answered. Rule 3 says those fields must equal the ESummary record exactly. This
module compares the two and reports each difference with the expected value, so
a retry prompt can quote it. It never corrects a card: a changed title is a sign
the model was careless, and hiding that would hide the rest of its mistakes.

Everything here is a pure function over models; no LLM or network is called.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pubmed_digest.ncbi.models import SummaryRecord

    from .schema import Digest, PaperCard

type FieldValue = str | tuple[str, ...]

# The fields a card copies from its ESummary record, in ADR-0002 order. ``pmid``
# is not listed because it is the key that pairs a card with its record.
METADATA_FIELDS = ("title", "authors", "journal", "pub_date", "pub_types")

# "et al." closing an author list, either as its own entry or glued to the last
# name ("Smith J, et al.").
_ET_AL = re.compile(r"(?:^|,?\s+)et al\.?$")


@dataclass(frozen=True, slots=True)
class FieldMismatch:
    """One card field that differs from the ESummary record for the same PMID."""

    pmid: str
    field: str
    expected: FieldValue
    actual: FieldValue


@dataclass(frozen=True, slots=True)
class MetadataReport:
    """Metadata violations found in one digest; empty tuples mean none."""

    mismatches: tuple[FieldMismatch, ...]
    unknown_pmids: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Return whether every card matches a retrieved record."""
        return not self.mismatches and not self.unknown_pmids


def freeze(value: str | list[str]) -> FieldValue:
    """Turn a list field into a tuple so a mismatch cannot change after the fact."""
    return value if isinstance(value, str) else tuple(value)


def split_et_al(authors: Sequence[str]) -> tuple[tuple[str, ...], bool]:
    """Return the named authors and whether the list ends in "et al.".

    Only the last entry is checked, because "et al." means "and others" only at
    the end of a list.
    """
    if not authors:
        return (), False
    *names, last = authors
    shortened = _ET_AL.sub("", last)
    if shortened == last:
        return tuple(authors), False
    if shortened:
        names.append(shortened)
    return tuple(names), True


def authors_match(card_authors: Sequence[str], record_authors: Sequence[str]) -> bool:
    """Return whether a card's author list is faithful to the ESummary list.

    A complete list must equal the record's, in order. A list ending in "et al."
    must name at least one author, name them in the record's order from the
    first, and leave someone out. Dropping authors without saying so fails.
    """
    card_names, card_truncated = split_et_al(card_authors)
    record_names, record_truncated = split_et_al(record_authors)
    if not card_truncated:
        return not record_truncated and card_names == record_names
    if not card_names or card_names != record_names[: len(card_names)]:
        return False
    return record_truncated or len(card_names) < len(record_names)


def compare_card(card: PaperCard, record: SummaryRecord) -> tuple[FieldMismatch, ...]:
    """Return every metadata field where ``card`` differs from ``record``.

    Raises:
        ValueError: if the two describe different papers.
    """
    if card.pmid != record.pmid:
        msg = f"cannot compare card {card.pmid} with record {record.pmid}"
        raise ValueError(msg)
    mismatches: list[FieldMismatch] = []
    for field in METADATA_FIELDS:
        expected = freeze(getattr(record, field))
        actual = freeze(getattr(card, field))
        same = (
            authors_match(card.authors, record.authors)
            if field == "authors"
            else actual == expected
        )
        if not same:
            mismatches.append(FieldMismatch(card.pmid, field, expected, actual))
    return tuple(mismatches)


def check_metadata(digest: Digest, records: Iterable[SummaryRecord]) -> MetadataReport:
    """Check every card in ``digest`` against the ESummary record it came from.

    ``records`` should be the papers the model was given (the ranked top-k), not
    every search hit. A card whose PMID is not among them has nothing to compare
    with, so its PMID is reported instead of being skipped.
    """
    by_pmid = {record.pmid: record for record in records}
    mismatches: list[FieldMismatch] = []
    unknown: dict[str, None] = {}
    for card in digest.paper_cards:
        record = by_pmid.get(card.pmid)
        if record is None:
            unknown[card.pmid] = None
        else:
            mismatches.extend(compare_card(card, record))
    return MetadataReport(mismatches=tuple(mismatches), unknown_pmids=tuple(unknown))
