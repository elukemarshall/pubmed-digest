"""Tests for the post-generation citation checks (frozen text, no LLM calls)."""

from __future__ import annotations

import pytest

from pubmed_digest.digest.schema import Citation, Digest, PaperCard
from pubmed_digest.llm import CitationReport, check_citations, cited_pmids, split_sentences


def make_card(pmid: str) -> PaperCard:
    """Build a minimal valid paper card for one PMID."""
    return PaperCard(
        pmid=pmid,
        title=f"Paper {pmid}",
        authors=["Smith J"],
        journal="Journal",
        pub_date="2025",
        pub_types=["Journal Article"],
        tldr="Short summary.",
        why_it_matters="Why it matters.",
    )


def make_digest(
    synthesis: str,
    *,
    card_pmids: tuple[str, ...] = ("111", "222"),
    citation_pmids: tuple[str, ...] = (),
) -> Digest:
    """Build a digest whose synthesis text is under test."""
    return Digest(
        query="Do GLP-1 agonists reduce cardiovascular events?",
        paper_cards=[make_card(pmid) for pmid in card_pmids],
        cross_paper_synthesis=synthesis,
        citations=[Citation(pmid=pmid, claim="A claim.") for pmid in citation_pmids],
    )


# --- cited_pmids ---------------------------------------------------------------


def test_cited_pmids_are_deduplicated_in_first_seen_order() -> None:
    """Order follows the text, not numeric order, and repeats collapse."""
    text = "Later paper first [PMID:222][PMID:111], then again [PMID:222]."
    assert cited_pmids(text) == ("222", "111")


@pytest.mark.parametrize(
    "text",
    [
        "No marker at all.",
        "Space after the colon [PMID: 111].",
        "Wrong brackets (PMID:111).",
        "Lowercase [pmid:111].",
        "Two in one marker [PMID:111, PMID:222].",
        "Not a number [PMID:abc].",
        "Empty [PMID:].",
    ],
)
def test_only_the_exact_marker_form_counts(text: str) -> None:
    """A malformed marker is not a citation, so the check fails loud."""
    assert cited_pmids(text) == ()


# --- split_sentences -----------------------------------------------------------


def test_marker_before_the_period_stays_with_its_sentence() -> None:
    """The common ``claim [PMID:n].`` form splits after the period."""
    assert split_sentences("Events fell [PMID:111]. Weight fell [PMID:222].") == (
        "Events fell [PMID:111].",
        "Weight fell [PMID:222].",
    )


def test_markers_after_the_period_belong_to_the_sentence_before_them() -> None:
    """``claim. [PMID:n]`` cites the claim it follows, not the next one."""
    assert split_sentences("Events fell. [PMID:111] [PMID:222] Weight fell.") == (
        "Events fell. [PMID:111] [PMID:222]",
        "Weight fell.",
    )


@pytest.mark.parametrize(
    "text",
    [
        "Risk fell by 12.5% (p = 0.04) [PMID:111].",
        "Smith et al. reported fewer events [PMID:111].",
        "Smith et al. [PMID:111] reported fewer events.",
        "Drug vs. placebo favored the drug [PMID:111].",
        "Some agents (e.g. semaglutide) reduced events [PMID:111].",
    ],
)
def test_decimals_and_abbreviations_do_not_end_a_sentence(text: str) -> None:
    """Periods inside numbers and known abbreviations are not boundaries."""
    assert split_sentences(text) == (text,)


def test_sentences_may_start_in_lowercase() -> None:
    """Gene and molecule names start lowercase, so case cannot decide a boundary."""
    assert split_sentences("Expression rose. mRNA levels fell [PMID:111].") == (
        "Expression rose.",
        "mRNA levels fell [PMID:111].",
    )


def test_question_and_exclamation_marks_and_closing_quotes_end_sentences() -> None:
    """Boundary punctuation may repeat and may sit inside a closing quote."""
    assert split_sentences('Is it safe?! One trial said "yes." Others differ.') == (
        "Is it safe?!",
        'One trial said "yes."',
        "Others differ.",
    )


def test_line_breaks_end_sentences_and_blank_lines_vanish() -> None:
    """Bullets without punctuation are separate claims."""
    assert split_sentences("- Events fell [PMID:111]\n\n- Weight fell\n") == (
        "- Events fell [PMID:111]",
        "- Weight fell",
    )


@pytest.mark.parametrize("text", ["", "   ", "\n\n"])
def test_blank_text_has_no_sentences(text: str) -> None:
    """Whitespace is not a claim."""
    assert split_sentences(text) == ()


# --- check_citations -----------------------------------------------------------


def test_fully_cited_digest_passes() -> None:
    """Every sentence cited, every PMID on a card: nothing to report."""
    report = check_citations(
        make_digest(
            "Events fell [PMID:111]. Weight fell. [PMID:222]",
            citation_pmids=("111", "222"),
        )
    )
    assert report == CitationReport(uncited_sentences=(), unknown_pmids=())
    assert report.ok


def test_uncited_sentences_are_reported_verbatim_in_order() -> None:
    """The user must see exactly which claims had no citation."""
    report = check_citations(
        make_digest("Events fell. Weight fell [PMID:222]. Safety was acceptable.")
    )
    assert report.uncited_sentences == ("Events fell.", "Safety was acceptable.")
    assert report.unknown_pmids == ()
    assert not report.ok


def test_pmid_outside_the_paper_cards_is_reported() -> None:
    """A cited sentence still fails when its PMID was never retrieved."""
    report = check_citations(make_digest("Events fell [PMID:111]. Weight fell [PMID:999]."))
    assert report.uncited_sentences == ()
    assert report.unknown_pmids == ("999",)
    assert not report.ok


def test_unknown_pmids_in_the_citation_list_are_reported() -> None:
    """The structured citations list is held to the same closed set."""
    report = check_citations(make_digest("Events fell [PMID:111].", citation_pmids=("111", "888")))
    assert report.unknown_pmids == ("888",)


def test_unknown_pmids_are_deduplicated_with_inline_ones_first() -> None:
    """One invented PMID cited in both places is one problem."""
    report = check_citations(
        make_digest("Events fell [PMID:999] [PMID:777].", citation_pmids=("888", "999"))
    )
    assert report.unknown_pmids == ("999", "777", "888")


def test_a_pmid_that_only_shares_a_prefix_is_unknown() -> None:
    """Membership is exact; ``11`` is not ``111``."""
    assert check_citations(make_digest("Events fell [PMID:11].")).unknown_pmids == ("11",)
