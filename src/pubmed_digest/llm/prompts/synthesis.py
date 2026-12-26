"""Build the cross-paper synthesis prompt from paper cards (ADR-0002).

The grounding rules live in ``templates/synthesis/system.txt``. This module
supplies the data: the question, the closed set of PMIDs the model may cite, and
one block per paper. ADR-0002 also checks the answer against the same rules after
the call, because a prompt is a request and not a guarantee.

Card text comes from abstracts that anyone can publish, so it is untrusted. Each
card is written as JSON inside a ``<paper>`` block, and escaped so that no text
in a card can close its own block and pose as instructions.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from pubmed_digest.digest.schema import PaperCard

    from .template import RenderedPrompt

# What the synthesis may draw on. ``authors`` is left out on purpose: who wrote a
# paper is not evidence, and long author lists cost tokens on every call. ``pmid``
# is not listed because it goes on the ``<paper>`` tag.
SYNTHESIS_FIELDS = (
    "title",
    "journal",
    "pub_date",
    "pub_types",
    "tldr",
    "why_it_matters",
    "key_findings",
    "limitations",
)


def format_paper(card: PaperCard) -> str:
    """Return one ``<paper>`` block holding the card's evidence as JSON.

    Every ``</`` in the JSON becomes ``<\\/``. JSON allows that escape, so the
    text still decodes to the original, but it can no longer end the block. A
    lone ``<`` is left alone so that "p<0.05" stays readable.
    """
    raise NotImplementedError("D22: write the card as escaped JSON inside a paper block")


def synthesis_prompt(query: str, cards: Sequence[PaperCard]) -> RenderedPrompt:
    """Return the prompt that asks for a cited answer to ``query`` from ``cards``.

    Papers keep the order of ``cards``, which is the ranker's order.

    Raises:
        ValueError: if ``query`` is blank, ``cards`` is empty, or a PMID repeats.
    """
    raise NotImplementedError("D22: reject bad input, then render the synthesis template")
