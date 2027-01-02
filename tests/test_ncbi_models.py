"""Tests for ESummary parsing into typed records (synthetic fixture, no network)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from pubmed_digest.ncbi.models import SummaryRecord, normalize_sortpubdate, parse_esummary

FIXTURE = Path(__file__).parent / "fixtures" / "esummary_small.json"


def load_fixture() -> dict[str, Any]:
    """Load the synthetic ESummary payload."""
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2024/03/05 00:00", "2024-03-05"),
        ("2021/01/01 00:00", "2021-01-01"),
        ("  1999/12/31 00:00  ", "1999-12-31"),
    ],
)
def test_normalize_sortpubdate(raw: str, expected: str) -> None:
    """sortpubdate strings normalize to ISO dates."""
    assert normalize_sortpubdate(raw) == expected


@pytest.mark.parametrize("raw", ["", "2024 Mar 5", "24/03/05", "2024-03-05"])
def test_normalize_sortpubdate_rejects_other_formats(raw: str) -> None:
    """Anything that is not YYYY/MM/DD fails loudly."""
    with pytest.raises(ValueError, match="sortpubdate"):
        normalize_sortpubdate(raw)


def test_parse_esummary_preserves_uid_order_and_skips_errors() -> None:
    """Records follow result.uids order; error entries are dropped."""
    records = parse_esummary(load_fixture())
    assert [record.pmid for record in records] == ["90000002", "90000001"]


def test_parse_esummary_maps_fields() -> None:
    """Fields map from NCBI names to SummaryRecord names."""
    record = parse_esummary(load_fixture())[1]
    assert record == SummaryRecord(
        pmid="90000001",
        title="Synthetic GLP-1 cardiovascular outcomes trial",
        journal="Synthetic J Cardiol",
        pub_date="2024-03-05",
        authors=["Doe A", "Example Trial Group"],
        pub_types=["Journal Article", "Randomized Controlled Trial"],
    )


def test_parse_esummary_allows_empty_authors() -> None:
    """Reviews with no listed authors still parse."""
    assert parse_esummary(load_fixture())[0].authors == []


@pytest.mark.parametrize("payload", [{}, {"result": []}, {"result": {"uids": "x"}}])
def test_parse_esummary_rejects_malformed_payload(payload: dict[str, Any]) -> None:
    """A payload without result.uids is an error, not an empty list."""
    with pytest.raises(ValueError, match="result"):
        parse_esummary(payload)


def test_summary_record_is_frozen_and_strict() -> None:
    """Records are immutable and reject unknown fields."""
    record = parse_esummary(load_fixture())[0]
    with pytest.raises(ValidationError):
        record.title = "changed"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        SummaryRecord.model_validate({**record.model_dump(), "mesh": ["Obesity"]})
