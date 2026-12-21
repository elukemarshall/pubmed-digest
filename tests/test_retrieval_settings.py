"""Tests for turning models.toml plus CLI overrides into retrieval settings."""

from __future__ import annotations

import dataclasses

import pytest

from pubmed_digest.config import RankingConfig, RuntimeConfig, load_runtime_config
from pubmed_digest.retrieval.combined import SignalWeights
from pubmed_digest.retrieval.settings import (
    RetrievalSettings,
    resolve_limit,
    retrieval_settings,
    signal_weights,
)


def _config(**ncbi_overrides: int) -> RuntimeConfig:
    """Return the committed models.toml config with some ``[ncbi]`` values replaced."""
    base = load_runtime_config()
    ncbi = base.ncbi.model_copy(update=ncbi_overrides)
    return base.model_copy(update={"ncbi": ncbi})


# --- signal_weights ---------------------------------------------------------


def test_signal_weights_maps_both_ranking_weights() -> None:
    """recency_weight and pub_type_weight land on the matching SignalWeights fields."""
    ranking = RankingConfig(half_life_years=5.0, recency_weight=0.25, pub_type_weight=0.75)

    assert signal_weights(ranking) == SignalWeights(recency=0.25, pub_type=0.75)


def test_signal_weights_keeps_a_zero_weight() -> None:
    """One signal may be switched off; the other still counts."""
    ranking = RankingConfig(half_life_years=5.0, recency_weight=0.0, pub_type_weight=1.0)

    weights = signal_weights(ranking)

    assert weights.recency == 0.0
    assert weights.pub_type == 1.0


def test_signal_weights_from_committed_models_toml() -> None:
    """The committed [ranking] table gives an even split."""
    assert signal_weights(load_runtime_config().ranking) == SignalWeights(0.5, 0.5)


# --- resolve_limit ----------------------------------------------------------


def test_resolve_limit_uses_default_when_flag_is_missing() -> None:
    """None means the user did not pass the flag."""
    assert resolve_limit(None, default=10, hard_cap=25, name="top_k") == 10


@pytest.mark.parametrize("requested", [1, 7, 25])
def test_resolve_limit_keeps_values_from_one_to_the_cap(requested: int) -> None:
    """Both ends of the allowed range are accepted as typed."""
    assert resolve_limit(requested, default=10, hard_cap=25, name="top_k") == requested


def test_resolve_limit_rejects_values_above_the_cap() -> None:
    """Over the cap fails loud instead of being clamped (ADR-0001)."""
    with pytest.raises(ValueError, match=r"top_k must be <= 25"):
        resolve_limit(26, default=10, hard_cap=25, name="top_k")


def test_resolve_limit_error_names_the_setting_and_value() -> None:
    """The message tells the user which flag and what they typed."""
    with pytest.raises(ValueError, match=r"retmax .*got 5000"):
        resolve_limit(5000, default=200, hard_cap=1000, name="retmax")


@pytest.mark.parametrize("requested", [0, -1, -200])
def test_resolve_limit_rejects_values_below_one(requested: int) -> None:
    """Zero and negative limits make no sense for a search or a top-k cut."""
    with pytest.raises(ValueError, match=r"top_k must be >= 1"):
        resolve_limit(requested, default=10, hard_cap=25, name="top_k")


def test_resolve_limit_does_not_check_the_default() -> None:
    """NCBIConfig already guarantees default <= cap, so the default is trusted."""
    assert resolve_limit(None, default=30, hard_cap=25, name="top_k") == 30


# --- retrieval_settings -----------------------------------------------------


def test_retrieval_settings_defaults_come_from_models_toml() -> None:
    """With no overrides every value is the committed config default."""
    settings = retrieval_settings(load_runtime_config())

    assert settings == RetrievalSettings(
        retmax=200,
        top_k=10,
        weights=SignalWeights(0.5, 0.5),
        half_life_years=5.0,
    )


def test_retrieval_settings_applies_overrides() -> None:
    """Flags the user passed replace the config defaults."""
    settings = retrieval_settings(load_runtime_config(), retmax=50, top_k=5)

    assert settings.retmax == 50
    assert settings.top_k == 5


def test_retrieval_settings_override_one_flag_keeps_the_other_default() -> None:
    """Passing only --top-k leaves retmax at its config default."""
    settings = retrieval_settings(load_runtime_config(), top_k=3)

    assert settings.top_k == 3
    assert settings.retmax == 200


def test_retrieval_settings_reads_defaults_from_the_given_config() -> None:
    """Defaults follow the config passed in, not hard-coded numbers."""
    config = _config(esearch_retmax_default=80, top_k_default=4)

    settings = retrieval_settings(config)

    assert settings.retmax == 80
    assert settings.top_k == 4


def test_retrieval_settings_enforces_the_configured_caps() -> None:
    """Caps follow the config too: a lower cap rejects a value the default cap allows."""
    config = _config(top_k_default=5, top_k_hard_cap=5)

    with pytest.raises(ValueError, match=r"top_k must be <= 5"):
        retrieval_settings(config, top_k=6)


def test_retrieval_settings_rejects_retmax_over_cap() -> None:
    """retmax uses the ESearch cap, not the top-k cap."""
    with pytest.raises(ValueError, match=r"retmax must be <= 1000"):
        retrieval_settings(load_runtime_config(), retmax=1001)


def test_retrieval_settings_accepts_retmax_at_cap() -> None:
    """The cap itself is allowed."""
    assert retrieval_settings(load_runtime_config(), retmax=1000).retmax == 1000


def test_retrieval_settings_carries_ranking_table() -> None:
    """half_life_years and both weights come from [ranking]."""
    base = load_runtime_config()
    ranking = RankingConfig(half_life_years=2.0, recency_weight=1.0, pub_type_weight=3.0)
    config = base.model_copy(update={"ranking": ranking})

    settings = retrieval_settings(config)

    assert settings.half_life_years == 2.0
    assert settings.weights == SignalWeights(recency=1.0, pub_type=3.0)


def test_retrieval_settings_is_frozen() -> None:
    """Settings are built once per run and never mutated."""
    settings = retrieval_settings(load_runtime_config())

    with pytest.raises(dataclasses.FrozenInstanceError):
        settings.top_k = 99  # type: ignore[misc]
