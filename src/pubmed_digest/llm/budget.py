"""Spend caps for LLM calls (ADR-0003 "Budget guardrails").

A run stops loudly when it would cost more than ``models.toml`` allows. Three
caps apply::

    [card]       budget_usd  = 0.005   # each paper card, retries included
    [synthesis]  budget_usd  = 0.10    # all synthesis calls in the run
    [budgets]    per_run_usd = 0.50    # everything in the run

Every call is checked twice. ``before_call`` takes an estimate and refuses a
call that would break a cap, so that money is never spent. ``after_call`` takes
the real cost, which is only known once the answer is back.

Amounts are ``Decimal``. Ten-cent floats do not add up to thirty cents, and a
cap that trips on a rounding error is a cap people switch off.
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pubmed_digest.config import RoleName, RuntimeConfig

ZERO = Decimal(0)


def to_usd(amount: float | None) -> Decimal:
    """Convert a cost to an exact dollar amount.

    Raises:
        ValueError: if ``amount`` is ``None``, negative, infinite, or NaN.
            LiteLLM reports ``None`` when it has no price for a model. That
            means "unknown", and counting it as free would switch the cap off.
    """
    if amount is None:
        msg = "cost is unknown, so the budget cannot be enforced"
        raise ValueError(msg)
    usd = Decimal(str(amount))
    if not usd.is_finite() or usd < 0:
        msg = f"cost must be a finite number >= 0, got {amount}"
        raise ValueError(msg)
    return usd


class BudgetExceededError(RuntimeError):
    """Raised when spending is over a cap, or the next call would push it over."""

    def __init__(self, name: str, *, cap: Decimal, spent: Decimal, estimate: Decimal) -> None:
        self.name = name
        self.cap = cap
        self.spent = spent
        self.estimate = estimate
        detail = f"${spent:f} spent"
        if estimate:
            detail += f" and the next call needs about ${estimate:f}"
        super().__init__(f"{name} budget of ${cap:f} exceeded: {detail}")


class Budget:
    """One cap and the money spent against it."""

    def __init__(self, name: str, cap_usd: float) -> None:
        self.name = name
        self.cap = to_usd(cap_usd)
        self.spent = ZERO

    def add(self, cost: Decimal) -> None:
        """Record money that is already spent. Never raises: it is gone either way."""
        self.spent += cost

    def check(self, estimate: Decimal = ZERO) -> None:
        """Raise if spending so far plus ``estimate`` is over the cap.

        Landing exactly on the cap is allowed.

        Raises:
            BudgetExceededError: if the cap is or would be broken.
        """
        if self.spent + estimate > self.cap:
            raise BudgetExceededError(self.name, cap=self.cap, spent=self.spent, estimate=estimate)


class RunBudget:
    """Every cap that applies to one digest run."""

    def __init__(self, config: RuntimeConfig) -> None:
        self._config = config
        self.run = Budget("run", config.budgets.per_run_usd)
        self._role_budgets: dict[str, Budget] = {}

    def budgets_for(self, role: RoleName, pmid: str | None = None) -> list[Budget]:
        """Return the budgets a call counts against, the whole run's first.

        A ``per_card`` role gets a separate budget for each paper, created the
        first time that paper is seen. A ``per_run`` role shares one budget.

        Raises:
            ValueError: if the role is budgeted per card and ``pmid`` is missing.
        """
        role_config = self._config.role(role)
        name = role
        if role_config.budget_kind == "per_card":
            if not pmid:
                msg = f"the {role} role is budgeted per card, so a pmid is required"
                raise ValueError(msg)
            name = f"{role} {pmid}"
        if name not in self._role_budgets:
            self._role_budgets[name] = Budget(name, role_config.budget_usd)
        return [self.run, self._role_budgets[name]]

    def before_call(
        self, role: RoleName, estimate_usd: float | None, *, pmid: str | None = None
    ) -> None:
        """Refuse a call whose estimated cost would break a cap. Records nothing.

        Raises:
            BudgetExceededError: if the call would push any budget over its cap.
            ValueError: if the estimate is unknown or not a valid amount.
        """
        estimate = to_usd(estimate_usd)
        for budget in self.budgets_for(role, pmid):
            budget.check(estimate)

    def after_call(
        self, role: RoleName, cost_usd: float | None, *, pmid: str | None = None
    ) -> None:
        """Record what a call really cost, then raise if a cap is broken.

        The cost is added to every budget before any of them is checked.
        Otherwise the first error would leave the other totals too low.

        Raises:
            BudgetExceededError: if a budget is now over its cap.
            ValueError: if the cost is unknown or not a valid amount.
        """
        cost = to_usd(cost_usd)
        budgets = self.budgets_for(role, pmid)
        for budget in budgets:
            budget.add(cost)
        for budget in budgets:
            budget.check()
