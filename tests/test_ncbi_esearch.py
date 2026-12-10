"""Tests for ESearch parsing into a typed result (synthetic fixtures, no network)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pubmed_digest.ncbi.esearch import SearchResult, dedupe_preserving_order, parse_esearch

FIXTURES = Path(__file__).parent / "fixtures"


def load(name: str) -> dict[str, Any]:
    """Load a synthetic ESearch payload by file name."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_dedupe_preserving_order_keeps_first_position() -> None:
    """Repeats are dropped; first occurrence wins."""
    assert dedupe_preserving_order(["3", "1", "3", "2", "1"]) == ["3", "1", "2"]


def test_dedupe_preserving_order_empty() -> None:
    """An empty list stays empty."""
    assert dedupe_preserving_order([]) == []


def test_parse_esearch_converts_string_numbers() -> None:
    """count and retstart arrive as strings and become ints."""
    result = parse_esearch(load("esearch_small.json"))
    assert result.count == 57
    assert result.retstart == 0


def test_parse_esearch_dedupes_pmids_in_relevance_order() -> None:
    """Duplicate PMIDs are removed without reordering."""
    result = parse_esearch(load("esearch_small.json"))
    assert result.pmids == ["90000002", "90000001", "90000003"]


def test_parse_esearch_strips_query_translation() -> None:
    """querytranslation is kept, whitespace-stripped."""
    result = parse_esearch(load("esearch_small.json"))
    assert result.query_translation is not None
    assert result.query_translation.startswith('("glucagon-like peptide 1"')
    assert result.query_translation.endswith("cardiovascular[All Fields]")


def test_parse_esearch_blank_translation_is_none() -> None:
    """A missing or blank translation becomes None."""
    payload: dict[str, Any] = {
        "esearchresult": {"count": "0", "idlist": [], "querytranslation": "   "}
    }
    assert parse_esearch(payload).query_translation is None


def test_parse_esearch_zero_hits() -> None:
    """Zero hits parse to an empty page with nothing more to fetch."""
    result = parse_esearch({"esearchresult": {"count": "0", "retstart": "0", "idlist": []}})
    assert result.pmids == []
    assert result.has_more is False


def test_parse_esearch_defaults_retstart_to_zero() -> None:
    """retstart is optional and defaults to 0."""
    result = parse_esearch({"esearchresult": {"count": "1", "idlist": ["5"]}})
    assert result.retstart == 0


def test_has_more_when_count_exceeds_page() -> None:
    """has_more is True while retstart + page size < count."""
    assert parse_esearch(load("esearch_small.json")).has_more is True


def test_has_more_false_on_last_page() -> None:
    """The last page reports nothing more."""
    result = SearchResult(count=5, retstart=3, pmids=["1", "2"])
    assert result.has_more is False


def test_parse_esearch_raises_on_ncbi_error() -> None:
    """An ERROR key surfaces NCBI's message."""
    with pytest.raises(ValueError, match="Invalid query syntax"):
        parse_esearch(load("esearch_error.json"))


@pytest.mark.parametrize(
    ("payload", "match"),
    [
        ({}, "esearchresult"),
        ({"esearchresult": []}, "esearchresult"),
        ({"esearchresult": {"count": "1"}}, "idlist"),
        ({"esearchresult": {"count": "1", "idlist": "5"}}, "idlist"),
    ],
)
def test_parse_esearch_rejects_malformed_payloads(payload: dict[str, Any], match: str) -> None:
    """Structural problems fail loudly with the missing key named."""
    with pytest.raises(ValueError, match=match):
        parse_esearch(payload)


def test_search_result_rejects_page_overrun() -> None:
    """A page cannot hold more PMIDs than count allows."""
    with pytest.raises(ValidationError, match="overruns count"):
        SearchResult(count=1, retstart=0, pmids=["1", "2"])


def test_search_result_rejects_non_numeric_pmid() -> None:
    """PMIDs must be digit strings."""
    with pytest.raises(ValidationError):
        SearchResult(count=1, retstart=0, pmids=["abc"])


def test_search_result_rejects_negative_count() -> None:
    """count must be non-negative."""
    with pytest.raises(ValidationError):
        SearchResult(count=-1, retstart=0)


def test_search_result_is_frozen() -> None:
    """Results are immutable once parsed."""
    result = SearchResult(count=1, retstart=0, pmids=["1"])
    with pytest.raises(ValidationError):
        result.count = 2  # pyright: ignore[reportAttributeAccessIssue]
