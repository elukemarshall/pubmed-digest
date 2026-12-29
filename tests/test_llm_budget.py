"""Tests for the LLM spend caps (no LLM calls, no network)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from pubmed_digest.config import RuntimeConfig, load_runtime_config
from pubmed_digest.llm.budget import Budget, BudgetExceededError, RunBudget, to_usd


def make_config(
    *, card: float = 0.05, synthesis: float = 0.10, per_run: float = 0.50
) -> RuntimeConfig:
    """Return the committed config with these caps instead of its own."""
    payload = load_runtime_config().model_dump()
    payload["card"]["budget_usd"] = card
    payload["synthesis"]["budget_usd"] = synthesis
    payload["budgets"]["per_run_usd"] = per_run
    return RuntimeConfig.model_validate(payload)


# --- to_usd ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(0.1, "0.1"), (0.005, "0.005"), (1.2e-05, "0.000012"), (0, "0"), (2, "2")],
)
def test_to_usd_keeps_the_amount_as_written(amount: float, expected: str) -> None:
    """0.1 becomes exactly 0.1, not the long binary fraction a float really holds."""
    assert to_usd(amount) == Decimal(expected)


def test_to_usd_rejects_an_unknown_cost() -> None:
    """None means LiteLLM has no price for the model. It does not mean free."""
    with pytest.raises(ValueError, match="unknown"):
        to_usd(None)


@pytest.mark.parametrize("amount", [-0.01, float("nan"), float("inf"), float("-inf")])
def test_to_usd_rejects_impossible_amounts(amount: float) -> None:
    """A refund, NaN, or infinity in the total would make the cap meaningless."""
    with pytest.raises(ValueError, match="finite"):
        to_usd(amount)


# --- Budget ---------------------------------------------------------------


def test_budget_starts_with_nothing_spent() -> None:
    """A new budget allows a free call and has spent nothing."""
    budget = Budget("run", 0.50)

    budget.check()

    assert budget.spent == 0


def test_spending_exactly_the_cap_is_allowed() -> None:
    """Three ten-cent calls fit a thirty-cent cap. With floats they would not."""
    budget = Budget("run", 0.30)
    for _ in range(3):
        budget.add(to_usd(0.10))

    budget.check()

    assert budget.spent == Decimal("0.30")


def test_one_cent_over_the_cap_raises() -> None:
    """The error says which budget broke, its cap, and what was spent."""
    budget = Budget("run", 0.30)
    budget.add(to_usd(0.31))

    with pytest.raises(BudgetExceededError) as caught:
        budget.check()

    assert caught.value.name == "run"
    assert caught.value.cap == Decimal("0.30")
    assert caught.value.spent == Decimal("0.31")
    assert str(caught.value) == "run budget of $0.3 exceeded: $0.31 spent"


def test_check_counts_the_estimate_but_does_not_record_it() -> None:
    """Asking "would this fit?" must not use up any budget."""
    budget = Budget("run", 0.30)
    budget.add(to_usd(0.25))

    budget.check(to_usd(0.05))
    with pytest.raises(BudgetExceededError, match=r"next call needs about \$0\.06"):
        budget.check(to_usd(0.06))

    assert budget.spent == Decimal("0.25")


def test_very_small_costs_are_not_shown_in_scientific_notation() -> None:
    """A reader should see $0.000012, not $1.2E-5."""
    budget = Budget("card 1", 0.00001)

    with pytest.raises(BudgetExceededError, match=r"about \$0\.000012$"):
        budget.check(to_usd(1.2e-05))


# --- RunBudget: which budgets a call counts against -----------------------


def test_each_paper_gets_its_own_card_budget() -> None:
    """An expensive first card must not use up the second card's money."""
    budget = RunBudget(make_config(card=0.05))
    budget.after_call("card", 0.05, pmid="111")

    budget.before_call("card", 0.05, pmid="222")

    assert budget.run.spent == Decimal("0.05")


def test_retries_of_one_card_share_its_budget() -> None:
    """Two attempts at the same paper add up, so a retry loop cannot run away."""
    budget = RunBudget(make_config(card=0.05))
    budget.after_call("card", 0.03, pmid="111")

    with pytest.raises(BudgetExceededError) as caught:
        budget.before_call("card", 0.03, pmid="111")

    assert caught.value.name == "card 111"


def test_synthesis_calls_share_one_budget() -> None:
    """The synthesis role is capped per run, whatever pmid is passed."""
    budget = RunBudget(make_config(synthesis=0.10))
    budget.after_call("synthesis", 0.06)

    with pytest.raises(BudgetExceededError) as caught:
        budget.before_call("synthesis", 0.06, pmid="111")

    assert caught.value.name == "synthesis"


@pytest.mark.parametrize("pmid", [None, ""])
def test_a_card_call_needs_a_pmid(pmid: str | None) -> None:
    """Without one, every card would share a budget meant for a single paper."""
    budget = RunBudget(make_config())

    with pytest.raises(ValueError, match="pmid is required"):
        budget.before_call("card", 0.01, pmid=pmid)


# --- RunBudget: before and after a call -----------------------------------


def test_before_call_records_nothing() -> None:
    """A refused or abandoned call costs nothing."""
    budget = RunBudget(make_config())

    budget.before_call("card", 0.01, pmid="111")

    assert budget.run.spent == 0


def test_cards_and_synthesis_both_count_toward_the_run() -> None:
    """Every call fits its own cap, but together they break the run's."""
    budget = RunBudget(make_config(card=0.05, synthesis=0.10, per_run=0.12))
    budget.after_call("card", 0.04, pmid="111")
    budget.after_call("card", 0.04, pmid="222")

    with pytest.raises(BudgetExceededError) as caught:
        budget.before_call("synthesis", 0.05)

    assert caught.value.name == "run"
    assert budget.run.spent == Decimal("0.08")


def test_a_call_that_cost_more_than_estimated_still_raises() -> None:
    """The estimate is a guess, so the real cost is checked as well."""
    budget = RunBudget(make_config(card=0.05))
    budget.before_call("card", 0.01, pmid="111")

    with pytest.raises(BudgetExceededError) as caught:
        budget.after_call("card", 0.06, pmid="111")

    assert caught.value.name == "card 111"


def test_money_over_the_cap_is_recorded_in_every_budget() -> None:
    """The error must not hide the spend: the run and the card both count it."""
    budget = RunBudget(make_config(card=0.05, per_run=0.50))

    with pytest.raises(BudgetExceededError):
        budget.after_call("card", 0.06, pmid="111")

    assert [b.spent for b in budget.budgets_for("card", "111")] == [Decimal("0.06")] * 2


def test_the_run_cap_is_reported_before_the_card_cap() -> None:
    """If both break, the caller must hear "stop the run", not "skip this card"."""
    budget = RunBudget(make_config(card=0.05, per_run=0.05))

    with pytest.raises(BudgetExceededError) as caught:
        budget.after_call("card", 0.06, pmid="111")

    assert caught.value.name == "run"
    assert budget.budgets_for("card", "111")[1].spent == Decimal("0.06")


def test_a_cached_answer_is_free_even_when_the_budget_is_used_up() -> None:
    """Cache hits cost zero (ADR-0003), so a run at its cap can still use them."""
    budget = RunBudget(make_config(card=0.05, per_run=0.05))
    budget.after_call("card", 0.05, pmid="111")

    budget.before_call("card", 0, pmid="222")
    budget.after_call("card", 0, pmid="222")

    assert budget.run.spent == Decimal("0.05")


def test_an_unknown_cost_stops_the_run() -> None:
    """Both halves of the check refuse a cost nobody can name."""
    budget = RunBudget(make_config())

    with pytest.raises(ValueError, match="unknown"):
        budget.before_call("synthesis", None)
    with pytest.raises(ValueError, match="unknown"):
        budget.after_call("synthesis", None)


def test_the_committed_config_covers_a_full_default_run() -> None:
    """At every cap in models.toml, the default ten cards plus synthesis fit in one run."""
    config = load_runtime_config()
    budget = RunBudget(config)

    for number in range(config.ncbi.top_k_default):
        budget.after_call("card", config.card.budget_usd, pmid=str(number + 1))
    budget.after_call("synthesis", config.synthesis.budget_usd)

    assert budget.run.spent == Decimal("0.15")
