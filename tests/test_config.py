"""Tests for runtime config loading and validation."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import pytest
from pydantic import ValidationError

from pubmed_digest.config import (
    DEFAULT_MODELS_PATH,
    BudgetConfig,
    ModelRoute,
    NCBIConfig,
    RankingConfig,
    RoleConfig,
    load_runtime_config,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_load_runtime_config_reads_models_toml() -> None:
    """The committed models.toml scaffold loads into the runtime config model."""
    config = load_runtime_config()

    assert DEFAULT_MODELS_PATH.name == "models.toml"
    assert config.card.primary.verification_status == "pending"
    assert config.role("synthesis").budget_kind == "per_run"
    assert config.budgets.per_eval_usd == 5.0
    assert config.ncbi.requests_per_second_without_key == 3
    assert config.ncbi.top_k_hard_cap == 25
    assert config.ranking.half_life_years == 5.0


def test_verified_model_route_requires_date_verified() -> None:
    """A verified route must record when that verification happened."""
    with pytest.raises(ValidationError):
        ModelRoute(
            provider="anthropic",
            model="claude-sonnet-x",
            verification_status="verified",
        )


_VALID_NCBI: dict[str, int] = {
    "requests_per_second_without_key": 3,
    "requests_per_second_with_key": 10,
    "cache_ttl_hours": 24,
    "esearch_retmax_default": 100,
    "esearch_retmax_hard_cap": 500,
    "top_k_default": 10,
    "top_k_hard_cap": 25,
}


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("requests_per_second_with_key", 2),
        ("esearch_retmax_default", 501),
        ("top_k_default", 26),
    ],
)
def test_ncbi_config_rejects_inverted_caps(field: str, value: int) -> None:
    """Defaults above hard caps, or keyed throughput below anonymous, are rejected."""
    with pytest.raises(ValidationError):
        NCBIConfig.model_validate({**_VALID_NCBI, field: value})


def test_ncbi_config_accepts_defaults_equal_to_caps() -> None:
    """A default equal to its hard cap is the boundary case and stays valid."""
    config = NCBIConfig.model_validate(
        {**_VALID_NCBI, "esearch_retmax_default": 500, "top_k_default": 25}
    )

    assert config.top_k_default == config.top_k_hard_cap


def test_model_route_strips_whitespace_and_rejects_blank_fields() -> None:
    """Provider/model are trimmed, and a whitespace-only value is rejected as empty."""
    route = ModelRoute(provider="  anthropic ", model=" claude-sonnet-x  ")

    assert route.provider == "anthropic"
    assert route.model == "claude-sonnet-x"
    with pytest.raises(ValidationError):
        ModelRoute(provider="   ", model="claude-sonnet-x")


def test_verified_model_route_with_date_is_accepted() -> None:
    """A verified route that records its verification date is valid."""
    route = ModelRoute(
        provider="anthropic",
        model="claude-sonnet-x",
        verification_status="verified",
        date_verified=dt.date(2026, 11, 22),
    )

    assert route.date_verified == dt.date(2026, 11, 22)


def test_load_runtime_config_accepts_str_path_and_role_lookup() -> None:
    """A string path loads the same config, and role() maps names to role blocks."""
    config = load_runtime_config(str(DEFAULT_MODELS_PATH))

    assert config.role("card") is config.card
    assert config.role("synthesis") is config.synthesis


@pytest.mark.parametrize("value", [0, -1.0])
def test_budget_config_rejects_non_positive_caps(value: float) -> None:
    """Spend caps must be strictly positive; zero or negative budgets are rejected."""
    with pytest.raises(ValidationError):
        BudgetConfig(per_run_usd=value, per_eval_usd=5.0)
    with pytest.raises(ValidationError):
        BudgetConfig(per_run_usd=1.0, per_eval_usd=value)


def test_role_config_rejects_unknown_budget_kind_and_extra_fields() -> None:
    """budget_kind is a closed set, and unexpected keys are forbidden."""
    route = {"provider": "anthropic", "model": "claude-sonnet-x"}
    valid = {
        "primary": route,
        "fallback": route,
        "budget_kind": "per_card",
        "budget_usd": 0.05,
    }

    assert RoleConfig.model_validate(valid).budget_kind == "per_card"
    with pytest.raises(ValidationError):
        RoleConfig.model_validate({**valid, "budget_kind": "per_day"})
    with pytest.raises(ValidationError):
        RoleConfig.model_validate({**valid, "temperature": 0.2})


def test_load_runtime_config_rejects_unknown_top_level_section(tmp_path: Path) -> None:
    """A custom TOML path is validated too; an unexpected top-level table is rejected."""
    custom = tmp_path / "models.toml"
    custom.write_text(
        DEFAULT_MODELS_PATH.read_text(encoding="utf-8") + "\n[telemetry]\nenabled = true\n",
        encoding="utf-8",
    )

    with pytest.raises(ValidationError):
        load_runtime_config(custom)


@pytest.mark.parametrize(
    "field", ["cache_ttl_hours", "top_k_default", "requests_per_second_without_key"]
)
def test_ncbi_config_rejects_zero_values(field: str) -> None:
    """NCBI settings are positive whole numbers; zero is rejected."""
    with pytest.raises(ValidationError):
        NCBIConfig.model_validate({**_VALID_NCBI, field: 0})


_VALID_RANKING: dict[str, float] = {
    "half_life_years": 5.0,
    "recency_weight": 0.5,
    "pub_type_weight": 0.5,
}


def test_ranking_config_accepts_one_zero_weight() -> None:
    """Turning one signal off is allowed as long as the other still counts."""
    config = RankingConfig.model_validate({**_VALID_RANKING, "recency_weight": 0.0})

    assert config.recency_weight == 0.0
    assert config.pub_type_weight == 0.5


def test_ranking_config_rejects_all_zero_weights() -> None:
    """With both weights at zero the blended score has no denominator."""
    with pytest.raises(ValidationError, match="at least one"):
        RankingConfig.model_validate(
            {**_VALID_RANKING, "recency_weight": 0.0, "pub_type_weight": 0.0}
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("half_life_years", 0.0),
        ("half_life_years", -1.0),
        ("recency_weight", -0.1),
        ("pub_type_weight", -0.1),
    ],
)
def test_ranking_config_rejects_out_of_range_values(field: str, value: float) -> None:
    """Half-life must be positive and weights non-negative."""
    with pytest.raises(ValidationError):
        RankingConfig.model_validate({**_VALID_RANKING, field: value})


def test_ranking_config_rejects_extra_fields() -> None:
    """A typo'd or unsupported key fails loudly instead of being ignored."""
    with pytest.raises(ValidationError):
        RankingConfig.model_validate({**_VALID_RANKING, "citation_weight": 0.2})


def test_load_runtime_config_requires_ranking_section(tmp_path: Path) -> None:
    """A models.toml without [ranking] is rejected rather than silently defaulted."""
    text = DEFAULT_MODELS_PATH.read_text(encoding="utf-8")
    custom = tmp_path / "models.toml"
    custom.write_text(text.split("[ranking]")[0], encoding="utf-8")

    with pytest.raises(ValidationError):
        load_runtime_config(custom)
