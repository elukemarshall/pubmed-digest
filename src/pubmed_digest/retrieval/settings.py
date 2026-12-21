"""Retrieval settings: ``models.toml`` defaults plus CLI overrides (ADR-0001).

``retrieve()`` takes plain keyword arguments (``retmax``, ``top_k``,
``weights``, ``half_life_years``) so it stays easy to test. The CLI should not
hard-code those numbers. They live in ``models.toml``::

    [ncbi]
    esearch_retmax_default = 200
    esearch_retmax_hard_cap = 1000
    top_k_default = 10
    top_k_hard_cap = 25

    [ranking]
    half_life_years = 5.0
    recency_weight = 0.5
    pub_type_weight = 0.5

This module turns that config, plus whatever the user typed on the command
line, into one frozen ``RetrievalSettings``. A flag the user left out falls
back to the config default. A flag above the hard cap is rejected, not
clamped: ADR-0001 says the CLI fails loud with a clear message rather than
quietly doing something other than what was asked.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

# D17: signal_weights() builds a SignalWeights at runtime, so once you implement
# it, move this import out of the TYPE_CHECKING block (ruff's TC rules will tell you).
if TYPE_CHECKING:
    from pubmed_digest.config import RankingConfig, RuntimeConfig

    from .combined import SignalWeights


@dataclass(frozen=True)
class RetrievalSettings:
    """Everything ``retrieve()`` needs besides the client, query, and date."""

    retmax: int
    top_k: int
    weights: SignalWeights
    half_life_years: float


def signal_weights(ranking: RankingConfig) -> SignalWeights:
    """Map the ``[ranking]`` table onto the ranker's ``SignalWeights``."""
    raise NotImplementedError("D17: recency_weight -> recency, pub_type_weight -> pub_type")


def resolve_limit(requested: int | None, *, default: int, hard_cap: int, name: str) -> int:
    """Return ``requested``, or ``default`` when it is ``None``.

    ``name`` is the setting's name as the user knows it (``"top_k"``), so the
    error says which flag was wrong.

    Raises:
        ValueError: if ``requested`` is below 1 or above ``hard_cap``.
    """
    raise NotImplementedError("D17: None -> default; reject < 1 and > hard_cap; else requested")


def retrieval_settings(
    config: RuntimeConfig,
    *,
    retmax: int | None = None,
    top_k: int | None = None,
) -> RetrievalSettings:
    """Build ``RetrievalSettings`` from ``config`` and optional CLI overrides.

    Raises:
        ValueError: if ``retmax`` or ``top_k`` is below 1 or above its hard cap.
    """
    raise NotImplementedError(
        "D17: resolve retmax and top_k against [ncbi], weights and half-life from [ranking]"
    )
