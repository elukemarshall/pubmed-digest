"""Post-generation citation checks for a synthesized digest (ADR-0002, rules 1 and 2).

Rule 1: every sentence of ``cross_paper_synthesis`` carries an inline
``[PMID:12345678]`` marker. Rule 2: every cited PMID belongs to one of the run's
paper cards. This module only reports violations. Whether to retry or to render
a warning is the caller's decision, and nothing is ever stripped from the text.

Everything here is a pure function over text and models; no LLM is called.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pubmed_digest.digest.schema import Digest

# The one accepted marker form. Near misses such as "[PMID: 1]" or "(PMID 1)" do
# not count, so the sentence is reported as uncited instead of half-trusted.
_CITATION = re.compile(r"\[PMID:([0-9]+)\]")

# Sentence-ending punctuation, any closing quote or bracket, and any markers that
# trail it ("... improved. [PMID:1]"), up to whitespace or the end of the line.
_SENTENCE_END = re.compile(r"[.!?]+[\"')]*(?:\s*\[PMID:[0-9]+\])*(?=\s|$)")

# Words whose period does not end a sentence. Keep this list short: a missing
# entry causes a visible false alarm, while a wrong one can hide an uncited claim.
_ABBREVIATIONS = frozenset({"al.", "vs.", "e.g.", "i.e.", "approx."})


@dataclass(frozen=True, slots=True)
class CitationReport:
    """Citation-rule violations found in one digest; empty tuples mean none."""

    uncited_sentences: tuple[str, ...]
    unknown_pmids: tuple[str, ...]

    @property
    def ok(self) -> bool:
        """Return whether the digest passed both citation rules."""
        return not self.uncited_sentences and not self.unknown_pmids


def cited_pmids(text: str) -> tuple[str, ...]:
    """Return the PMIDs cited inline in ``text``, deduplicated, in first-seen order."""
    return tuple(dict.fromkeys(_CITATION.findall(text)))


def split_sentences(text: str) -> tuple[str, ...]:
    """Split ``text`` into sentences, keeping trailing citation markers attached.

    A marker placed after the period belongs to the sentence it follows. Line
    breaks always end a sentence, so an unpunctuated bullet stands on its own.
    Periods inside numbers ("0.05") and after a known abbreviation ("et al.") do
    not end a sentence.
    """
    sentences: list[str] = []
    for line in text.splitlines():
        start = 0
        for match in _SENTENCE_END.finditer(line):
            last_word = line[start : match.start() + 1].split()[-1]
            if last_word.lstrip("(").lower() in _ABBREVIATIONS:
                continue
            sentences.append(line[start : match.end()].strip())
            start = match.end()
        remainder = line[start:].strip()
        if remainder:
            sentences.append(remainder)
    return tuple(sentences)


def check_citations(digest: Digest) -> CitationReport:
    """Check a digest against the citation-first and closed-set rules (ADR-0002).

    Unknown PMIDs are collected from the inline markers and from
    ``digest.citations``, because the model fills in both and either can invent one.
    """
    allowed = {card.pmid for card in digest.paper_cards}
    cited = dict.fromkeys(
        (*cited_pmids(digest.cross_paper_synthesis), *(c.pmid for c in digest.citations))
    )
    return CitationReport(
        uncited_sentences=tuple(
            sentence
            for sentence in split_sentences(digest.cross_paper_synthesis)
            if not cited_pmids(sentence)
        ),
        unknown_pmids=tuple(pmid for pmid in cited if pmid not in allowed),
    )
