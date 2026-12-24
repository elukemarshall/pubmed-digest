"""Tests for the card metadata check (synthetic records, no LLM, no network)."""

from __future__ import annotations

import pytest

from pubmed_digest.digest.metadata import (
    METADATA_FIELDS,
    FieldMismatch,
    authors_match,
    check_metadata,
    compare_card,
    split_et_al,
)
from pubmed_digest.digest.schema import Digest, PaperCard
from pubmed_digest.ncbi.models import SummaryRecord

RECORD = SummaryRecord(
    pmid="111",
    title="Synthetic GLP-1 outcomes trial.",
    journal="Synthetic J Cardiol",
    pub_date="2024-03-05",
    authors=["Doe A", "Roe B", "Poe C"],
    pub_types=["Journal Article", "Randomized Controlled Trial"],
)
OTHER_RECORD = RECORD.model_copy(update={"pmid": "222", "title": "Synthetic incretin review."})


def make_card(record: SummaryRecord = RECORD, **changes: object) -> PaperCard:
    """Build a card that copies ``record`` faithfully, then apply ``changes``."""
    prose = {"tldr": "Fewer events.", "why_it_matters": "It may change practice."}
    return PaperCard.model_validate(record.model_dump() | prose | changes)


def make_digest(*cards: PaperCard) -> Digest:
    """Wrap ``cards`` in a minimal digest."""
    return Digest(
        query="Do GLP-1 agonists reduce events?",
        paper_cards=list(cards),
        cross_paper_synthesis="Events fell [PMID:111].",
    )


# --- split_et_al ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("authors", "expected"),
    [
        ([], ((), False)),
        (["Doe A", "Roe B"], (("Doe A", "Roe B"), False)),
        (["Doe A", "et al."], (("Doe A",), True)),
        (["Doe A", "et al"], (("Doe A",), True)),
        (["Doe A, et al."], (("Doe A",), True)),
        (["Doe A", "Roe B et al."], (("Doe A", "Roe B"), True)),
        (["et al."], ((), True)),
    ],
)
def test_split_et_al(authors: list[str], expected: tuple[tuple[str, ...], bool]) -> None:
    """The marker is recognized as its own entry or glued to the last name."""
    assert split_et_al(authors) == expected


@pytest.mark.parametrize("name", ["Pietal", "Biet Al", "van Het Al"])
def test_split_et_al_leaves_lookalike_names_alone(name: str) -> None:
    """A surname that merely resembles the marker is still a name."""
    assert split_et_al([name]) == ((name,), False)


def test_split_et_al_only_looks_at_the_last_entry() -> None:
    """A marker in the middle of a list is not a truncation, so it stays visible."""
    authors = ["Doe A", "et al.", "Roe B"]
    assert split_et_al(authors) == (tuple(authors), False)


# --- authors_match -------------------------------------------------------------------

FULL = ["Doe A", "Roe B", "Poe C"]
TRUNCATED = ["Doe A", "Roe B", "et al."]


@pytest.mark.parametrize(
    ("card", "record"),
    [
        pytest.param(FULL, FULL, id="same-list"),
        pytest.param(["Doe A", "et al."], FULL, id="card-shortened-openly"),
        pytest.param(["Doe A, et al."], FULL, id="marker-glued-to-name"),
        pytest.param(TRUNCATED, TRUNCATED, id="both-truncated"),
        pytest.param(["Doe A", "et al."], TRUNCATED, id="card-shorter-than-truncated-record"),
        pytest.param(["Doe A, Roe B"], ["Doe A, Roe B"], id="odd-but-verbatim"),
    ],
)
def test_authors_match_accepts_faithful_lists(card: list[str], record: list[str]) -> None:
    """Equal lists pass, and so does a prefix that admits it is one."""
    assert authors_match(card, record)


@pytest.mark.parametrize(
    ("card", "record"),
    [
        pytest.param(["Doe A", "Roe B"], FULL, id="author-dropped-silently"),
        pytest.param([*FULL, "Moe D"], FULL, id="author-invented"),
        pytest.param(["Roe B", "Doe A", "Poe C"], FULL, id="order-changed"),
        pytest.param(["Doe Alice", "Roe B", "Poe C"], FULL, id="name-expanded"),
        pytest.param(["Roe B", "et al."], FULL, id="first-author-skipped"),
        pytest.param([*FULL, "et al."], FULL, id="nobody-left-out"),
        pytest.param(["et al."], FULL, id="nobody-named"),
        pytest.param(["Doe A", "Roe B"], TRUNCATED, id="marker-dropped"),
        pytest.param(FULL, TRUNCATED, id="names-past-the-truncation"),
        pytest.param([*FULL, "et al."], TRUNCATED, id="extra-name-before-marker"),
        pytest.param(["Doe A"], [], id="record-has-no-authors"),
    ],
)
def test_authors_match_rejects_unfaithful_lists(card: list[str], record: list[str]) -> None:
    """Anything the record does not support is a mismatch."""
    assert not authors_match(card, record)


# --- compare_card --------------------------------------------------------------------


def test_faithful_card_has_no_mismatches() -> None:
    """A card copied from its record passes."""
    assert compare_card(make_card(), RECORD) == ()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        pytest.param("title", "Synthetic GLP-1 outcomes trial", id="title-lost-its-period"),
        pytest.param("title", "synthetic GLP-1 outcomes trial.", id="title-changed-case"),
        pytest.param("journal", "Synthetic Journal of Cardiology", id="journal-spelled-out"),
        pytest.param("pub_date", "2024", id="date-less-precise"),
    ],
)
def test_text_fields_must_match_exactly(field: str, value: str) -> None:
    """Near misses count: the model was asked to copy, not to paraphrase."""
    assert compare_card(make_card(RECORD, **{field: value}), RECORD) == (
        FieldMismatch("111", field, expected=getattr(RECORD, field), actual=value),
    )


def test_list_values_are_reported_as_tuples() -> None:
    """List fields are frozen, so a report cannot change after it is made."""
    (mismatch,) = compare_card(make_card(pub_types=["Review"]), RECORD)
    assert mismatch == FieldMismatch(
        "111",
        "pub_types",
        expected=("Journal Article", "Randomized Controlled Trial"),
        actual=("Review",),
    )


def test_openly_shortened_author_list_is_not_a_mismatch() -> None:
    """compare_card uses the author rule, not plain equality."""
    assert compare_card(make_card(authors=["Doe A", "et al."]), RECORD) == ()


def test_every_mismatch_is_reported_in_field_order() -> None:
    """One retry should be able to fix everything, so the check never stops early."""
    card = make_card(
        title="Wrong", authors=["Moe D"], journal="Wrong", pub_date="1999", pub_types=["Wrong"]
    )
    assert tuple(m.field for m in compare_card(card, RECORD)) == METADATA_FIELDS


def test_generated_prose_is_not_compared() -> None:
    """Only copied fields are checked; the model owns the prose."""
    card = make_card(tldr="Something else.", key_findings=["A finding."])
    assert compare_card(card, RECORD) == ()


def test_comparing_different_papers_is_a_caller_error() -> None:
    """Pairing a card with the wrong record is a bug, not a model mistake."""
    with pytest.raises(ValueError, match="card 111 with record 222"):
        compare_card(make_card(), OTHER_RECORD)


def test_metadata_fields_cover_everything_the_models_share() -> None:
    """A new field on both models must be added to the check, or this fails."""
    shared = set(PaperCard.model_fields) & set(SummaryRecord.model_fields)
    assert shared == {"pmid", *METADATA_FIELDS}


# --- check_metadata ------------------------------------------------------------------


def test_faithful_digest_is_ok() -> None:
    """Record order does not matter; cards are paired by PMID."""
    digest = make_digest(make_card(), make_card(OTHER_RECORD))
    report = check_metadata(digest, [OTHER_RECORD, RECORD])
    assert report.ok
    assert report.mismatches == ()
    assert report.unknown_pmids == ()


def test_mismatches_follow_card_order() -> None:
    """Mismatches from several cards are collected in the digest's order."""
    digest = make_digest(make_card(OTHER_RECORD, title="Wrong"), make_card(journal="Wrong"))
    report = check_metadata(digest, [RECORD, OTHER_RECORD])
    assert not report.ok
    assert [(m.pmid, m.field) for m in report.mismatches] == [("222", "title"), ("111", "journal")]


def test_card_for_an_unretrieved_paper_is_reported() -> None:
    """A card with no record is never skipped, and is listed once."""
    invented = make_card(pmid="999")
    report = check_metadata(make_digest(make_card(), invented, invented), [RECORD])
    assert not report.ok
    assert report.unknown_pmids == ("999",)
    assert report.mismatches == ()


def test_records_may_be_a_one_shot_iterable() -> None:
    """A generator works even when there are several cards to look up."""
    digest = make_digest(make_card(), make_card(OTHER_RECORD))
    assert check_metadata(digest, (r for r in (RECORD, OTHER_RECORD))).ok


def test_check_does_not_correct_the_digest() -> None:
    """The check reports; it never repairs the card."""
    digest = make_digest(make_card(title="Wrong"))
    before = digest.model_copy(deep=True)
    check_metadata(digest, [RECORD])
    assert digest == before


def test_record_without_authors_always_fails() -> None:
    """Known gap: PaperCard needs an author, so the model has to invent one here."""
    anonymous = RECORD.model_copy(update={"authors": []})
    report = check_metadata(make_digest(make_card(authors=["Anonymous"])), [anonymous])
    assert report.mismatches == (
        FieldMismatch("111", "authors", expected=(), actual=("Anonymous",)),
    )
