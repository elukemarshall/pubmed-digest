"""Tests for the Markdown and JSON digest exporters (pure functions, no LLM calls)."""

from __future__ import annotations

import pytest

from pubmed_digest.digest.export import escape_markdown, link_citations, to_json, to_markdown
from pubmed_digest.digest.schema import Citation, Digest, PaperCard


def make_card(pmid: str = "111", *, title: str = "GLP-1 agonists and heart outcomes") -> PaperCard:
    """Build a small paper card with every list filled in."""
    return PaperCard(
        pmid=pmid,
        title=title,
        authors=["Smith J", "Lee K"],
        journal="Heart Journal",
        pub_date="2025-06",
        pub_types=["Randomized Controlled Trial"],
        tldr="Fewer events on treatment.",
        why_it_matters="Benefit beyond glucose control.",
        key_findings=["Events fell by 12.5%."],
        limitations=["Short follow-up."],
    )


def make_digest(
    synthesis: str = "Events fell [PMID:111].",
    *,
    cards: tuple[PaperCard, ...] = (),
    citations: tuple[Citation, ...] = (),
    abstentions: tuple[str, ...] = (),
) -> Digest:
    """Build a digest around the piece under test."""
    return Digest(
        query="Do GLP-1 agonists reduce cardiovascular events?",
        paper_cards=list(cards) or [make_card()],
        cross_paper_synthesis=synthesis,
        citations=list(citations),
        abstentions=list(abstentions),
    )


# --- escape_markdown -----------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Events fell by 12.5% (p = 0.04), HR 0.80.",
        "-5% change from baseline",
        "12.5 mg once weekly",
        "TNF-α and IL-6 levels",
    ],
)
def test_ordinary_scientific_text_is_unchanged(text: str) -> None:
    """Escaping only touches characters that would change the rendering."""
    assert escape_markdown(text) == text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("HLA-B*27 and HLA-B*57", r"HLA-B\*27 and HLA-B\*57"),
        ("TP53_mut_allele", r"TP53\_mut\_allele"),
        ("p<0.05", r"p\<0.05"),
        ("Outcomes [corrected]", r"Outcomes \[corrected\]"),
        ("the `obs` table", r"the \`obs\` table"),
        ("AT&amp;T", r"AT\&amp;T"),
        ("a\\*b", r"a\\\*b"),
    ],
)
def test_inline_markup_is_escaped(text: str, expected: str) -> None:
    """Allele names, comparisons, and brackets survive as literal characters."""
    assert escape_markdown(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (">50% of patients responded", r"\>50% of patients responded"),
        ("# Results", r"\# Results"),
        ("- item", r"\- item"),
        ("+ item", r"\+ item"),
        ("2. Results", r"2\. Results"),
        ("2) Results", r"2\) Results"),
        ("---", r"--\-"),
    ],
)
def test_block_markers_at_the_start_are_escaped(text: str, expected: str) -> None:
    """A field cannot open a quote, heading, list, or rule."""
    assert escape_markdown(text) == expected


def test_block_markers_inside_the_line_are_left_alone() -> None:
    """A dash or a number followed by a period is only special at the start."""
    assert escape_markdown("Dose - week 2. Then stop") == "Dose - week 2. Then stop"


def test_whitespace_collapses_to_one_line() -> None:
    """A line break in a title must not start a new block."""
    assert escape_markdown("  Heart\n\n# outcomes\tin  adults ") == r"Heart \# outcomes in adults"


# --- link_citations ------------------------------------------------------------


def test_known_pmid_becomes_a_pubmed_link() -> None:
    """The marker keeps its text and gains a link."""
    assert link_citations("Events fell [PMID:111].", {"111"}) == (
        "Events fell [PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/)."
    )


def test_unknown_pmid_stays_plain_text() -> None:
    """An invented PMID is shown, but never dressed up as a working citation."""
    assert link_citations("Weight fell [PMID:999].", {"111"}) == r"Weight fell \[PMID:999\]."


def test_adjacent_markers_are_judged_separately() -> None:
    """One bad PMID does not unlink its neighbor."""
    assert link_citations("Both [PMID:111][PMID:11]", {"111"}) == (
        r"Both [PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/)\[PMID:11\]"
    )


def test_model_written_links_do_not_survive() -> None:
    """Model text cannot choose where a citation points."""
    assert link_citations("See [PMID:111](https://example.com) now", {"111"}) == (
        "See [PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/)(https://example.com) now"
    )


def test_exclamation_mark_before_a_marker_does_not_make_an_image() -> None:
    """``![text](url)`` is image syntax, so the ``!`` has to be escaped."""
    assert link_citations("Events fell![PMID:111]", {"111"}) == (
        r"Events fell\![PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/)"
    )


def test_text_around_a_link_is_still_escaped() -> None:
    """Linking does not switch escaping off."""
    assert link_citations("p<0.05 [PMID:111] in HLA-B*27", {"111"}) == (
        r"p\<0.05 [PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/) in HLA-B\*27"
    )


# --- to_markdown ---------------------------------------------------------------


def test_full_digest_layout() -> None:
    """The whole document, so a layout change is always a visible diff."""
    digest = make_digest(
        citations=(Citation(pmid="111", claim="Events fell."),),
        abstentions=("Effect in type 1 diabetes.",),
    )
    assert to_markdown(digest) == (
        "# Do GLP-1 agonists reduce cardiovascular events?\n"
        "\n"
        "## Synthesis\n"
        "\n"
        "Events fell [PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/).\n"
        "\n"
        "## Not answered\n"
        "\n"
        "- Effect in type 1 diabetes.\n"
        "\n"
        "## Citations\n"
        "\n"
        "- [PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/) Events fell.\n"
        "\n"
        "## Papers\n"
        "\n"
        "### 1. GLP-1 agonists and heart outcomes\n"
        "\n"
        "Smith J, Lee K · Heart Journal · 2025-06 · Randomized Controlled Trial · "
        "[PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/)\n"
        "\n"
        "**TL;DR:** Fewer events on treatment.\n"
        "\n"
        "**Why it matters:** Benefit beyond glucose control.\n"
        "\n"
        "**Key findings**\n"
        "\n"
        "- Events fell by 12.5%.\n"
        "\n"
        "**Limitations**\n"
        "\n"
        "- Short follow-up.\n"
    )


def test_cards_are_numbered_in_the_given_order() -> None:
    """The exporter keeps the ranker's order; it does not sort."""
    markdown = to_markdown(make_digest(cards=(make_card("222", title="B"), make_card(title="A"))))
    assert markdown.index("### 1. B") < markdown.index("### 2. A")


def test_empty_lists_are_reported_not_dropped() -> None:
    """Abstentions, citations, findings, and limitations all say when they are empty."""
    card = make_card().model_copy(update={"key_findings": [], "limitations": []})
    markdown = to_markdown(make_digest(cards=(card,)))
    assert markdown.count("None reported.") == 4


def test_each_synthesis_line_is_its_own_paragraph() -> None:
    """Blank lines vanish and a model-written bullet stays literal text."""
    markdown = to_markdown(make_digest("First [PMID:111].\n\n- Second [PMID:999]."))
    body = markdown.split("## Synthesis\n\n")[1].split("\n\n## Not answered")[0]
    assert body == (
        "First [PMID:111](https://pubmed.ncbi.nlm.nih.gov/111/).\n\n" + r"\- Second \[PMID:999\]."
    )


def test_unknown_pmid_in_the_citation_list_is_not_linked() -> None:
    """The structured citations list gets the same closed-set treatment."""
    markdown = to_markdown(make_digest(citations=(Citation(pmid="999", claim="Made up."),)))
    assert r"- \[PMID:999\] Made up." in markdown
    assert "nih.gov/999" not in markdown


def test_card_fields_are_escaped() -> None:
    """Raw HTML in PubMed or model text never reaches the document."""
    raw = "<b>x</b>"
    card = PaperCard(
        pmid="111",
        title=raw,
        authors=[raw],
        journal=raw,
        pub_date="2025",
        pub_types=[raw],
        tldr=raw,
        why_it_matters=raw,
        key_findings=[raw],
        limitations=[raw],
    )
    markdown = to_markdown(make_digest(cards=(card,), abstentions=(raw,)))
    assert raw not in markdown
    assert markdown.count(r"\<b\>x\</b\>") == 9


# --- to_json -------------------------------------------------------------------


def test_json_round_trips() -> None:
    """JSON is the lossless format: reading it back gives an equal digest."""
    digest = make_digest(
        "TNF-α fell <5% [PMID:111].\nSecond line [PMID:999].",
        citations=(Citation(pmid="111", claim="TNF-α fell."),),
    )
    text = to_json(digest)
    assert Digest.model_validate_json(text) == digest
    assert text.endswith("}\n")
    assert "TNF-α" in text
