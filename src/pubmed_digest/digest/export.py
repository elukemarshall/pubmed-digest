"""Markdown and JSON exporters for a finished digest (ADR-0002, "Output formats").

Exporters are pure functions over ``Digest``: they never call an LLM and add no
information. Titles come from PubMed and prose comes from a model, so every
string is treated as untrusted plain text and escaped before it is placed in the
Markdown. The only links written are to PubMed, for papers this run retrieved.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from .schema import Digest, PaperCard

_PUBMED_URL = "https://pubmed.ncbi.nlm.nih.gov/{pmid}/"

# Characters that can start markup anywhere in a line: emphasis, code, links,
# raw HTML, entities, headings, block quotes, and the escape character itself.
# "!" matters only before "[", where it would turn a citation link into an image.
_INLINE_MARKUP = re.compile(r"[\\`*_~\[\]<>&#]|!(?=\[)")

# A list marker ("- ", "+ ", "2. ", "2) ") or a rule ("---") at the start of a line.
# "-5%" and "12.5 mg" do not match, because no space follows the marker.
_LEADING_MARKER = re.compile(r"^(?:[-+]+|[0-9]{1,9}[.)])(?=\s|$)")

# "[PMID:123]" as it looks after escape_markdown() has run.
_ESCAPED_CITATION = re.compile(r"\\\[PMID:([0-9]+)\\\]")


def escape_markdown(text: str) -> str:
    """Return ``text`` as one line of Markdown that renders as the same characters.

    Runs of whitespace, including line breaks, become a single space, so a field
    can never start a new Markdown block.
    """
    line = " ".join(text.split())
    line = _INLINE_MARKUP.sub(lambda match: "\\" + match[0], line)
    # The backslash goes before the last character: "2." must become "2\.".
    return _LEADING_MARKER.sub(lambda match: match[0][:-1] + "\\" + match[0][-1], line)


def link_citations(text: str, known_pmids: Collection[str]) -> str:
    """Escape one line of prose, then link its ``[PMID:n]`` markers to PubMed.

    Only PMIDs in ``known_pmids`` are linked. An invented PMID usually belongs to
    some real, unrelated paper, so a link would make a bad citation look checked.
    """

    def link(match: re.Match[str]) -> str:
        return _pubmed_link(match[1]) if match[1] in known_pmids else match[0]

    return _ESCAPED_CITATION.sub(link, escape_markdown(text))


def card_to_markdown(number: int, card: PaperCard) -> str:
    """Render one paper card as a numbered subsection."""
    source = (", ".join(card.authors), card.journal, card.pub_date, ", ".join(card.pub_types))
    return "\n\n".join(
        [
            f"### {number}. {escape_markdown(card.title)}",
            " · ".join([*(escape_markdown(part) for part in source), _pubmed_link(card.pmid)]),
            f"**TL;DR:** {escape_markdown(card.tldr)}",
            f"**Why it matters:** {escape_markdown(card.why_it_matters)}",
            "**Key findings**",
            _bullets(escape_markdown(item) for item in card.key_findings),
            "**Limitations**",
            _bullets(escape_markdown(item) for item in card.limitations),
        ]
    )


def to_markdown(digest: Digest) -> str:
    """Render a digest as Markdown, synthesis first and paper cards last (SPEC §11).

    Each non-blank line of the synthesis becomes its own paragraph. Empty lists
    are rendered as "None reported." rather than dropped, so the reader can tell
    that the model listed nothing from the exporter leaving something out.
    """
    known_pmids = {card.pmid for card in digest.paper_cards}
    synthesis = digest.cross_paper_synthesis.splitlines()
    blocks = [
        f"# {escape_markdown(digest.query)}",
        "## Synthesis",
        *(link_citations(line, known_pmids) for line in synthesis if line.strip()),
        "## Not answered",
        _bullets(escape_markdown(item) for item in digest.abstentions),
        "## Citations",
        _bullets(
            link_citations(f"[PMID:{citation.pmid}] {citation.claim}", known_pmids)
            for citation in digest.citations
        ),
        "## Papers",
        *(
            card_to_markdown(number, card)
            for number, card in enumerate(digest.paper_cards, start=1)
        ),
    ]
    return "\n\n".join(blocks) + "\n"


def to_json(digest: Digest) -> str:
    """Render a digest as indented JSON that ``Digest.model_validate_json`` reads back."""
    return digest.model_dump_json(indent=2) + "\n"


def _pubmed_link(pmid: str) -> str:
    """Return a Markdown link to one PubMed record."""
    return f"[PMID:{pmid}]({_PUBMED_URL.format(pmid=pmid)})"


def _bullets(items: Iterable[str]) -> str:
    """Return already-escaped items as a bullet list, or a visible "none" line."""
    return "\n".join(f"- {item}" for item in items) or "None reported."
