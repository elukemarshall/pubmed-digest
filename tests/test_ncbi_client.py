"""Tests for the combined NCBI client (fake transport, no network, no real sleep)."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from pubmed_digest.ncbi.cache import ParamValue, ResponseCache, request_key
from pubmed_digest.ncbi.client import (
    DEFAULT_TOOL,
    EUTILS_BASE,
    NCBIClient,
    endpoint_url,
    with_credentials,
)
from pubmed_digest.ncbi.rate_limit import RateLimiter
from pubmed_digest.ncbi.retry import RetryPolicy, TransientHTTPError, TransientNetworkError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

FIXED_NOW = dt.datetime(2026, 12, 15, tzinfo=dt.UTC)


class FakeTransport:
    """Raises queued errors in order, then returns ``body``; records every call."""

    def __init__(self, body: str = "<ok/>", errors: Sequence[Exception] = ()) -> None:
        self.body = body
        self.errors = list(errors)
        self.calls: list[tuple[str, dict[str, ParamValue]]] = []

    def __call__(self, url: str, params: dict[str, ParamValue]) -> str:
        self.calls.append((url, params))
        if self.errors:
            raise self.errors.pop(0)
        return self.body


class CountingLimiter(RateLimiter):
    """A real limiter that never sleeps and counts acquisitions."""

    def __init__(self) -> None:
        super().__init__(3, clock=lambda: 0.0, sleep=lambda _s: None)
        self.acquired = 0

    def acquire(self) -> float:
        self.acquired += 1
        return 0.0


def make_client(
    transport: FakeTransport,
    cache: ResponseCache | None = None,
    *,
    api_key: str | None = None,
    email: str | None = None,
    max_attempts: int = 3,
) -> tuple[NCBIClient, CountingLimiter, list[float]]:
    limiter = CountingLimiter()
    sleeps: list[float] = []
    client = NCBIClient(
        transport,
        limiter,
        RetryPolicy(max_attempts=max_attempts),
        cache,
        api_key=api_key,
        email=email,
        sleep=sleeps.append,
        uniform=lambda: 0.5,
    )
    return client, limiter, sleeps


def make_cache(tmp_path: Path) -> ResponseCache:
    return ResponseCache(tmp_path, ttl_hours=24, clock=lambda: FIXED_NOW)


@pytest.mark.parametrize("endpoint", ["esearch", "esummary", "efetch", " EFetch "])
def test_endpoint_url_builds_fcgi_path(endpoint: str) -> None:
    assert endpoint_url(endpoint) == f"{EUTILS_BASE}{endpoint.strip().lower()}.fcgi"


@pytest.mark.parametrize("endpoint", ["", "einfo", "../esearch", "esearch.fcgi"])
def test_endpoint_url_rejects_unknown_endpoints(endpoint: str) -> None:
    with pytest.raises(ValueError, match="unknown"):
        endpoint_url(endpoint)


def test_with_credentials_always_adds_tool_and_copies_params() -> None:
    params: dict[str, ParamValue] = {"db": "pubmed"}
    merged = with_credentials(params, api_key=None, email=None)
    assert merged == {"db": "pubmed", "tool": DEFAULT_TOOL}
    assert params == {"db": "pubmed"}


def test_with_credentials_adds_trimmed_key_and_email() -> None:
    merged = with_credentials({}, api_key=" k123 ", email=" dev@example.org ")
    assert merged["api_key"] == "k123"
    assert merged["email"] == "dev@example.org"


@pytest.mark.parametrize("blank", [None, "", "   "])
def test_with_credentials_skips_blank_key_and_email(blank: str | None) -> None:
    merged = with_credentials({}, api_key=blank, email=blank)
    assert "api_key" not in merged
    assert "email" not in merged


def test_with_credentials_overrides_caller_supplied_credentials() -> None:
    merged = with_credentials({"tool": "spoof", "api_key": "spoof"}, api_key="real", email=None)
    assert merged["tool"] == DEFAULT_TOOL
    assert merged["api_key"] == "real"


def test_get_calls_transport_with_url_and_credentials() -> None:
    transport = FakeTransport(body="<eSearchResult/>")
    client, limiter, _ = make_client(transport, api_key="k")
    assert client.get("esearch", {"db": "pubmed", "term": "glp-1"}) == "<eSearchResult/>"
    url, params = transport.calls[0]
    assert url == f"{EUTILS_BASE}esearch.fcgi"
    assert params == {"db": "pubmed", "term": "glp-1", "tool": DEFAULT_TOOL, "api_key": "k"}
    assert limiter.acquired == 1


def test_cache_hit_skips_transport_and_limiter(tmp_path: Path) -> None:
    cache = make_cache(tmp_path)
    params: dict[str, ParamValue] = {"db": "pubmed", "id": [1, 2]}
    cache.put(request_key("esummary", params), "cached-body")
    transport = FakeTransport()
    client, limiter, _ = make_client(transport, cache)
    assert client.get("esummary", params) == "cached-body"
    assert transport.calls == []
    assert limiter.acquired == 0


def test_cache_miss_stores_body_under_credential_free_key(tmp_path: Path) -> None:
    cache = make_cache(tmp_path)
    transport = FakeTransport(body="fresh")
    client, _, _ = make_client(transport, cache, api_key="secret-key")
    params: dict[str, ParamValue] = {"db": "pubmed", "id": [7]}
    client.get("efetch", params)
    assert cache.get(request_key("efetch", params)) == "fresh"
    assert all("secret-key" not in p.name for p in tmp_path.iterdir())


def test_second_call_is_served_from_cache(tmp_path: Path) -> None:
    transport = FakeTransport(body="once")
    client, limiter, _ = make_client(transport, make_cache(tmp_path))
    assert client.get("esearch", {"term": "x"}) == "once"
    assert client.get("esearch", {"term": "x"}) == "once"
    assert len(transport.calls) == 1
    assert limiter.acquired == 1


def test_use_cache_false_skips_read_and_write(tmp_path: Path) -> None:
    cache = make_cache(tmp_path)
    params: dict[str, ParamValue] = {"term": "x"}
    cache.put(request_key("esearch", params), "stale")
    transport = FakeTransport(body="live")
    client, _, _ = make_client(transport, cache)
    assert client.get("esearch", params, use_cache=False) == "live"
    assert cache.get(request_key("esearch", params)) == "stale"


def test_every_retry_attempt_waits_on_the_limiter() -> None:
    transport = FakeTransport(errors=[TransientHTTPError(429), TransientHTTPError(503)])
    client, limiter, sleeps = make_client(transport)
    assert client.get("esearch", {"term": "x"}) == "<ok/>"
    assert len(transport.calls) == 3
    assert limiter.acquired == 3
    assert len(sleeps) == 2


def test_permanent_error_is_not_retried_or_cached(tmp_path: Path) -> None:
    cache = make_cache(tmp_path)
    transport = FakeTransport(errors=[TransientHTTPError(400)])
    client, limiter, sleeps = make_client(transport, cache)
    with pytest.raises(TransientHTTPError) as info:
        client.get("esearch", {"term": "x"})
    assert info.value.status == 400
    assert limiter.acquired == 1
    assert sleeps == []
    assert list(tmp_path.glob("*.json")) == []


def test_exhausted_retries_raise_last_error_and_cache_nothing(tmp_path: Path) -> None:
    cache = make_cache(tmp_path)
    transport = FakeTransport(errors=[TransientHTTPError(503)] * 5)
    client, limiter, _ = make_client(transport, cache, max_attempts=2)
    with pytest.raises(TransientHTTPError):
        client.get("esearch", {"term": "x"})
    assert limiter.acquired == 2
    assert list(tmp_path.glob("*.json")) == []


def test_network_drop_is_retried_and_success_is_cached(tmp_path: Path) -> None:
    cache = make_cache(tmp_path)
    transport = FakeTransport(body="<late/>", errors=[TransientNetworkError("TimeoutError")])
    client, limiter, sleeps = make_client(transport, cache)
    assert client.get("esearch", {"term": "x"}) == "<late/>"
    assert limiter.acquired == 2
    assert len(sleeps) == 1
    assert cache.get(request_key("esearch", {"term": "x"})) == "<late/>"


def test_persistent_network_failure_raises_and_caches_nothing(tmp_path: Path) -> None:
    cache = make_cache(tmp_path)
    transport = FakeTransport(errors=[TransientNetworkError("gaierror")] * 5)
    client, limiter, _ = make_client(transport, cache, max_attempts=3)
    with pytest.raises(TransientNetworkError):
        client.get("esearch", {"term": "x"})
    assert limiter.acquired == 3
    assert list(tmp_path.glob("*.json")) == []


def test_unknown_endpoint_fails_before_any_request() -> None:
    transport = FakeTransport()
    client, limiter, _ = make_client(transport)
    with pytest.raises(ValueError, match="unknown"):
        client.get("einfo", {})
    assert transport.calls == []
    assert limiter.acquired == 0
