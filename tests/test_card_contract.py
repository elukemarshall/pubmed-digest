"""Tests that a card can state what PubMed states, including "no author listed" (D29).

``SummaryRecord`` is what PubMed said and ``PaperCard`` is what the model must
repeat (ADR-0002, rule 3). If the record accepts a value that the card rejects,
no honest card exists for that paper, and the model can only invent one.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from pubmed_digest.digest.schema import PaperCard
from pubmed_digest.ncbi.models import SummaryRecord, parse_authors, parse_esummary

PERSON = {"name": "Doe A", "authtype": "Author"}
SECOND_PERSON = {"name": "Roe B", "authtype": "Author"}
GROUP = {"name": "Example Trial Group", "authtype": "CollectiveName"}


def esummary_payload(**overrides: Any) -> dict[str, Any]:
    """Build a one-record ESummary response; ``overrides`` replace entry keys."""
    entry = {
        "uid": "90000001",
        "sortpubdate": "2024/03/05 00:00",
        "source": "Synthetic J Cardiol",
        "title": "Synthetic GLP-1 cardiovascular outcomes trial",
        "authors": [PERSON],
        "pubtype": ["Journal Article"],
    }
    return {"result": {"uids": ["90000001"], "90000001": entry | overrides}}


def card_payload(record: SummaryRecord, **overrides: Any) -> dict[str, Any]:
    """Return the card a faithful model would write for ``record``."""
    prose = {"tldr": "Fewer events.", "why_it_matters": "It may change practice."}
    return record.model_dump() | prose | overrides


def one_record(**overrides: Any) -> SummaryRecord:
    """Parse a one-record ESummary response into its only record."""
    (record,) = parse_esummary(esummary_payload(**overrides))
    return record


# --- parse_authors: who is in the byline ---


def test_parse_authors_keeps_people_in_order() -> None:
    """Author order carries meaning, so it is never changed."""
    assert parse_authors([SECOND_PERSON, PERSON]) == ["Roe B", "Doe A"]


def test_parse_authors_keeps_a_group_that_signed_alone() -> None:
    """A paper signed only by its trial group still has an author."""
    assert parse_authors([GROUP]) == ["Example Trial Group"]


@pytest.mark.parametrize(
    ("entries", "expected"),
    [
        ([PERSON, GROUP], ["Doe A", "Example Trial Group"]),
        ([GROUP, PERSON], ["Example Trial Group", "Doe A"]),
        ([PERSON, GROUP, SECOND_PERSON], ["Doe A", "Example Trial Group", "Roe B"]),
    ],
)
def test_parse_authors_keeps_groups_where_pubmed_put_them(
    entries: list[dict[str, str]], expected: list[str]
) -> None:
    """People and groups share one list; groups are not moved to the end."""
    assert parse_authors(entries) == expected


@pytest.mark.parametrize("entry", [{"name": "Poe C", "authtype": "Editor"}, {"name": "Poe C"}])
def test_parse_authors_drops_names_that_are_not_authors(entry: dict[str, str]) -> None:
    """A name with another role, or with no role at all, is not called an author."""
    assert parse_authors([PERSON, entry]) == ["Doe A"]


def test_parse_authors_of_an_empty_list_is_empty() -> None:
    """Nobody listed is a valid answer, not an error or a placeholder name."""
    assert parse_authors([]) == []


def test_parse_esummary_uses_parse_authors() -> None:
    """The full parser reports the same byline, and [] when the key is absent."""
    assert one_record(authors=[PERSON, GROUP]).authors == ["Doe A", "Example Trial Group"]

    payload = esummary_payload()
    del payload["result"]["90000001"]["authors"]
    assert parse_esummary(payload)[0].authors == []


# --- PaperCard: can it repeat what the record says? ---


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({}, id="ordinary paper"),
        pytest.param({"authors": [PERSON, GROUP]}, id="people and a group"),
        pytest.param({"authors": [GROUP]}, id="group only"),
        pytest.param({"authors": []}, id="no author listed"),
        pytest.param({"pubtype": []}, id="no publication type"),
        pytest.param({"authors": [], "pubtype": []}, id="neither"),
    ],
)
def test_every_record_has_a_valid_card(overrides: dict[str, Any]) -> None:
    """Copying a record's metadata word for word always makes a valid card."""
    record = one_record(**overrides)
    card = PaperCard.model_validate(card_payload(record))
    assert card.model_dump(include=set(SummaryRecord.model_fields)) == record.model_dump()


@pytest.mark.parametrize("field", ["authors", "pub_types"])
def test_card_must_mention_the_field_even_when_it_is_empty(field: str) -> None:
    """Leaving the field out is an error, so "none listed" is always said on purpose."""
    payload = card_payload(one_record())
    del payload[field]
    with pytest.raises(ValidationError, match=field):
        PaperCard.model_validate(payload)


@pytest.mark.parametrize("field", ["authors", "pub_types"])
@pytest.mark.parametrize("value", [[""], ["   "], ["Doe A", ""], None])
def test_empty_list_is_the_only_way_to_say_none(field: str, value: list[str] | None) -> None:
    """Blank names and null are still rejected; only [] means "none listed"."""
    with pytest.raises(ValidationError, match=field):
        PaperCard.model_validate(card_payload(one_record(), **{field: value}))


@pytest.mark.parametrize("field", ["authors", "pub_types"])
def test_json_schema_does_not_ask_for_at_least_one(field: str) -> None:
    """The model is shown this JSON schema, so a minimum here would ask it to invent."""
    schema = PaperCard.model_json_schema()
    assert "minItems" not in schema["properties"][field]
    assert field in schema["required"]
