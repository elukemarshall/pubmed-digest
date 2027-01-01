"""Tests for NCBI credentials and client assembly (fake values, no network)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pydantic import SecretStr, ValidationError

from pubmed_digest.config import load_runtime_config
from pubmed_digest.ncbi.credentials import (
    API_KEY_VAR,
    EMAIL_VAR,
    NCBICredentials,
    build_client,
    load_credentials,
    read_setting,
)

if TYPE_CHECKING:
    from pubmed_digest.config import NCBIConfig
    from pubmed_digest.ncbi.cache import ParamValue

FAKE_KEY = "fake-key-123"
FAKE_EMAIL = "dev@example.org"
REPO_ROOT = Path(__file__).resolve().parents[1]


class FakeTransport:
    """Answers every request with the same body and records the params sent."""

    def __init__(self) -> None:
        self.sent: list[dict[str, ParamValue]] = []

    def __call__(self, url: str, params: dict[str, ParamValue]) -> str:
        self.sent.append(params)
        return "<ok/>"


@pytest.fixture
def ncbi() -> NCBIConfig:
    return load_runtime_config().ncbi


def wait_before_second_call(ncbi: NCBIConfig, credentials: NCBICredentials) -> float:
    """Return how long a client sleeps between two back-to-back requests."""
    sleeps: list[float] = []
    client = build_client(
        ncbi, credentials, transport=FakeTransport(), clock=lambda: 0.0, sleep=sleeps.append
    )
    client.get("esearch", {"term": "a"})
    client.get("esearch", {"term": "b"})
    assert len(sleeps) == 1
    return sleeps[0]


# read_setting


def test_read_setting_strips_the_value() -> None:
    assert read_setting("X", {"X": f"  {FAKE_KEY}\n"}) == FAKE_KEY


@pytest.mark.parametrize("environ", [{}, {"X": ""}, {"X": "  \n"}])
def test_read_setting_treats_blank_as_unset(environ: dict[str, str]) -> None:
    assert read_setting("X", environ) is None


@pytest.mark.parametrize("value", ["fake key", "fake\nkey", "fake\tkey"])
def test_read_setting_rejects_inner_whitespace(value: str) -> None:
    with pytest.raises(ValueError, match="X has whitespace inside it"):
        read_setting("X", {"X": value})


def test_read_setting_error_never_quotes_the_value() -> None:
    with pytest.raises(ValueError, match="whitespace") as caught:
        read_setting("X", {"X": "fakesecret otherhalf"})
    assert "fakesecret" not in str(caught.value)
    assert "otherhalf" not in str(caught.value)


# load_credentials


def test_load_credentials_reads_both_variables() -> None:
    credentials = load_credentials({API_KEY_VAR: f" {FAKE_KEY} ", EMAIL_VAR: FAKE_EMAIL})
    assert credentials.reveal_api_key() == FAKE_KEY
    assert credentials.email == FAKE_EMAIL


def test_load_credentials_without_variables_is_anonymous() -> None:
    credentials = load_credentials({})
    assert credentials.api_key is None
    assert credentials.reveal_api_key() is None
    assert credentials.email is None


def test_load_credentials_defaults_to_the_real_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(API_KEY_VAR, FAKE_KEY)
    monkeypatch.delenv(EMAIL_VAR, raising=False)
    assert load_credentials().reveal_api_key() == FAKE_KEY


def test_load_credentials_given_an_empty_mapping_ignores_the_real_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(API_KEY_VAR, FAKE_KEY)
    assert load_credentials({}).api_key is None


# The key stays hidden


def test_printing_credentials_shows_neither_key_nor_email() -> None:
    credentials = load_credentials({API_KEY_VAR: FAKE_KEY, EMAIL_VAR: FAKE_EMAIL})
    for text in (str(credentials), repr(credentials), f"{credentials.api_key}"):
        assert FAKE_KEY not in text
        assert FAKE_EMAIL not in text


def test_dumping_credentials_to_json_hides_the_key() -> None:
    assert FAKE_KEY not in NCBICredentials(api_key=SecretStr(FAKE_KEY)).model_dump_json()


def test_validation_errors_do_not_quote_the_key() -> None:
    with pytest.raises(ValidationError) as caught:
        NCBICredentials.model_validate({"apikey": FAKE_KEY})
    assert "apikey" in str(caught.value)
    assert FAKE_KEY not in str(caught.value)


# build_client


def test_build_client_sends_the_key_and_email(ncbi: NCBIConfig) -> None:
    transport = FakeTransport()
    credentials = load_credentials({API_KEY_VAR: FAKE_KEY, EMAIL_VAR: FAKE_EMAIL})
    build_client(ncbi, credentials, transport=transport).get("esearch", {"term": "glp-1"})
    assert transport.sent[0]["api_key"] == FAKE_KEY
    assert transport.sent[0]["email"] == FAKE_EMAIL


def test_build_client_without_a_key_sends_none(ncbi: NCBIConfig) -> None:
    transport = FakeTransport()
    build_client(ncbi, NCBICredentials(), transport=transport).get("esearch", {"term": "glp-1"})
    assert "api_key" not in transport.sent[0]
    assert "email" not in transport.sent[0]


def test_build_client_uses_the_keyed_rate_only_with_a_key(ncbi: NCBIConfig) -> None:
    keyed = NCBICredentials(api_key=SecretStr(FAKE_KEY))
    assert wait_before_second_call(ncbi, keyed) == pytest.approx(
        1 / ncbi.requests_per_second_with_key
    )
    assert wait_before_second_call(ncbi, NCBICredentials()) == pytest.approx(
        1 / ncbi.requests_per_second_without_key
    )


def test_build_client_caches_in_cache_dir_without_the_key(ncbi: NCBIConfig, tmp_path: Path) -> None:
    transport = FakeTransport()
    credentials = load_credentials({API_KEY_VAR: FAKE_KEY, EMAIL_VAR: FAKE_EMAIL})
    client = build_client(ncbi, credentials, cache_dir=tmp_path, transport=transport)
    assert client.get("esearch", {"term": "glp-1"}) == client.get("esearch", {"term": "glp-1"})
    assert len(transport.sent) == 1
    (entry,) = tmp_path.iterdir()
    assert FAKE_KEY not in entry.name + entry.read_text(encoding="utf-8")


def test_build_client_without_cache_dir_asks_every_time(ncbi: NCBIConfig) -> None:
    transport = FakeTransport()
    client = build_client(ncbi, NCBICredentials(), transport=transport, sleep=lambda _s: None)
    client.get("esearch", {"term": "glp-1"})
    client.get("esearch", {"term": "glp-1"})
    assert len(transport.sent) == 2


# .env.example


def test_env_example_lists_every_variable_with_no_value() -> None:
    text = (REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assigned = dict(re.findall(r"^(\w+)=(.*)$", text, flags=re.MULTILINE))
    assert assigned == {API_KEY_VAR: "", EMAIL_VAR: ""}
