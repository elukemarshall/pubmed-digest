"""Tests for EFetch XML parsing into abstract records (synthetic fixture, no network)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from pydantic import ValidationError

from pubmed_digest.ncbi.efetch import (
    AbstractRecord,
    AbstractSection,
    element_text,
    parse_efetch,
)

FIXTURE = Path(__file__).parent / "fixtures" / "efetch_small.xml"


def load_fixture() -> str:
    """Load the synthetic EFetch payload."""
    return FIXTURE.read_text(encoding="utf-8")


def wrap(articles: str) -> str:
    """Wrap PubmedArticle snippets in a PubmedArticleSet root."""
    return f"<PubmedArticleSet>{articles}</PubmedArticleSet>"


def article(pmid: str, title: str, abstract: str = "") -> str:
    """Build a minimal PubmedArticle snippet."""
    return (
        "<PubmedArticle><MedlineCitation>"
        f"<PMID>{pmid}</PMID><Article><ArticleTitle>{title}</ArticleTitle>{abstract}"
        "</Article></MedlineCitation></PubmedArticle>"
    )


# --- element_text ---------------------------------------------------------


def test_element_text_flattens_inline_markup() -> None:
    """Text inside <i>/<b> children is kept, tags dropped."""
    element = ET.fromstring("<t>Risk fell by <b>12%</b> in <i>vivo</i>.</t>")
    assert element_text(element) == "Risk fell by 12% in vivo."


def test_element_text_collapses_whitespace() -> None:
    """Newlines, tabs, and repeated spaces collapse to one space and are trimmed."""
    element = ET.fromstring("<t>\n  a   b\n\tc  </t>")
    assert element_text(element) == "a b c"


def test_element_text_none_is_empty() -> None:
    """A missing element reads as an empty string."""
    assert element_text(None) == ""


# --- parse_efetch: fixture ------------------------------------------------


def test_parse_efetch_keeps_document_order() -> None:
    """Records follow the order articles appear in the XML."""
    records = parse_efetch(load_fixture())
    assert [record.pmid for record in records] == ["90000001", "90000002", "90000003"]


def test_parse_efetch_structured_abstract() -> None:
    """Labelled sections survive; empty AbstractText blocks are skipped."""
    record = parse_efetch(load_fixture())[0]
    assert record == AbstractRecord(
        pmid="90000001",
        title="Synthetic GLP-1 cardiovascular outcomes trial.",
        sections=[
            AbstractSection(label="BACKGROUND", text="Synthetic background sentence."),
            AbstractSection(label="METHODS", text="We randomized synthetic participants."),
            AbstractSection(label="RESULTS", text="Risk fell by 12% (HR 0.88)."),
        ],
    )


def test_parse_efetch_unlabelled_abstract() -> None:
    """An unstructured abstract is one section with no label."""
    record = parse_efetch(load_fixture())[1]
    assert record.sections == [AbstractSection(text="One plain paragraph with no label.")]
    assert record.abstract_text == "One plain paragraph with no label."


def test_parse_efetch_keeps_articles_without_abstract() -> None:
    """No <Abstract> means an empty record the caller can abstain on, not a drop."""
    record = parse_efetch(load_fixture())[2]
    assert record.sections == []
    assert not record.has_abstract
    assert record.abstract_text == ""


def test_abstract_text_prefixes_labels() -> None:
    """Labelled sections render as LABEL: text, separated by blank lines."""
    record = parse_efetch(load_fixture())[0]
    assert record.has_abstract
    assert record.abstract_text == (
        "BACKGROUND: Synthetic background sentence.\n\n"
        "METHODS: We randomized synthetic participants.\n\n"
        "RESULTS: Risk fell by 12% (HR 0.88)."
    )


def test_parse_efetch_empty_set() -> None:
    """An empty article set is a valid, empty result."""
    assert parse_efetch(wrap("")) == []


def test_parse_efetch_blank_label_becomes_none() -> None:
    """Label="" is treated as unlabelled, not as an empty label."""
    xml = wrap(
        article("1", "T", '<Abstract><AbstractText Label="">Body.</AbstractText></Abstract>')
    )
    assert parse_efetch(xml)[0].sections == [AbstractSection(text="Body.")]


# --- parse_efetch: failures -----------------------------------------------


def test_parse_efetch_rejects_entity_declarations() -> None:
    """Entity declarations (billion-laughs / XXE shapes) are refused before parsing."""
    xml = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><PubmedArticleSet/>'
    with pytest.raises(ValueError, match="entities"):
        parse_efetch(xml)


def test_parse_efetch_rejects_malformed_xml() -> None:
    """Truncated XML raises ValueError, not a raw ParseError."""
    with pytest.raises(ValueError, match="did not parse"):
        parse_efetch("<PubmedArticleSet><PubmedArticle>")


def test_parse_efetch_rejects_wrong_root() -> None:
    """An NCBI error document (or any other root) is not silently empty."""
    with pytest.raises(ValueError, match="PubmedArticleSet"):
        parse_efetch("<eFetchResult><ERROR>bad id</ERROR></eFetchResult>")


def test_parse_efetch_rejects_missing_citation() -> None:
    """A PubmedArticle without MedlineCitation is malformed."""
    with pytest.raises(ValueError, match="MedlineCitation"):
        parse_efetch(wrap("<PubmedArticle/>"))


def test_parse_efetch_rejects_non_numeric_pmid() -> None:
    """PMIDs still go through the shared PMID validator."""
    with pytest.raises(ValidationError):
        parse_efetch(wrap(article("PMC123", "T")))


def test_parse_efetch_rejects_missing_title() -> None:
    """A record with no title fails validation rather than carrying ''."""
    with pytest.raises(ValidationError):
        parse_efetch(wrap(article("1", "")))


def test_abstract_record_is_frozen() -> None:
    """Records are immutable once parsed."""
    record = AbstractRecord(pmid="1", title="T")
    with pytest.raises(ValidationError):
        record.title = "changed"  # pyright: ignore[reportAttributeAccessIssue]
