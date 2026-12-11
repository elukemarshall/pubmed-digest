"""Typed EFetch abstracts: the grounding text the LLM summarizes (SPEC pipeline step 4)."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # noqa: F401  # pyright: ignore[reportUnusedImport] - D07 needs it
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field

# Pydantic resolves these aliases at runtime, so they cannot move under TYPE_CHECKING.
from pubmed_digest.digest.schema import PMID, NonEmptyString  # noqa: TC001

if TYPE_CHECKING:
    from xml.etree.ElementTree import Element

_WHITESPACE = re.compile(r"\s+")
_ENTITY_DECL = re.compile(r"<!ENTITY", re.IGNORECASE)


class AbstractSection(BaseModel):
    """One ``<AbstractText>`` block; structured abstracts carry a ``Label``."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)

    label: NonEmptyString | None = None
    text: NonEmptyString


def empty_sections() -> list[AbstractSection]:
    """Return an empty list with a stable section-list type."""
    return []


class AbstractRecord(BaseModel):
    """One PubMed article from EFetch, reduced to what grounding needs."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)

    pmid: PMID
    title: NonEmptyString
    sections: list[AbstractSection] = Field(default_factory=empty_sections)

    @property
    def has_abstract(self) -> bool:
        """True when at least one abstract section was found."""
        return bool(self.sections)

    @property
    def abstract_text(self) -> str:
        """Sections joined by blank lines, each prefixed ``LABEL: `` when labelled."""
        return "\n\n".join(
            f"{section.label}: {section.text}" if section.label else section.text
            for section in self.sections
        )


def element_text(element: Element | None) -> str:
    """Flatten an element's text, including inline markup like ``<i>``, to one line.

    Whitespace runs (newlines, tabs, repeated spaces) collapse to a single space.
    A missing element yields ``""``.
    """
    raise NotImplementedError("D07: element_text")


def parse_efetch(xml_text: str) -> list[AbstractRecord]:
    """Parse an EFetch ``db=pubmed&retmode=xml`` response into abstract records.

    Records follow document order. Articles without an ``<Abstract>`` are kept
    with no sections so the caller can abstain explicitly. Empty
    ``<AbstractText>`` blocks are skipped.

    Raises:
        ValueError: if the document declares entities, does not parse, or the
            root is not ``<PubmedArticleSet>``.
    """
    raise NotImplementedError("D07: parse_efetch")
