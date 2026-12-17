"""Tests for the on-disk NCBI response cache (no network)."""

from __future__ import annotations

import datetime as dt
from typing import TYPE_CHECKING

import pytest

from pubmed_digest.ncbi.cache import (
    ResponseCache,
    canonical_params,
    request_key,
)

if TYPE_CHECKING:
    from pathlib import Path

T0 = dt.datetime(2026, 12, 12, 0, 0, tzinfo=dt.UTC)


class FakeClock:
    """A settable clock so TTL tests never sleep."""

    def __init__(self, now: dt.datetime) -> None:
        self.now = now

    def __call__(self) -> dt.datetime:
        return self.now


def test_canonical_params_sorts_keys_and_joins_lists() -> None:
    params = {"term": "crispr", "db": "pubmed", "id": [3, 1, 2]}
    assert canonical_params(params) == "db=pubmed&id=3,1,2&term=crispr"


def test_canonical_params_drops_credentials() -> None:
    params = {"db": "pubmed", "api_key": "SECRET", "email": "a@b.c", "tool": "pd"}
    assert canonical_params(params) == "db=pubmed"


def test_request_key_ignores_param_order() -> None:
    a = request_key("esearch", {"db": "pubmed", "term": "crispr"})
    b = request_key("esearch", {"term": "crispr", "db": "pubmed"})
    assert a == b
    assert len(a) == 64


def test_request_key_ignores_api_key() -> None:
    plain = request_key("esummary", {"db": "pubmed", "id": ["1"]})
    keyed = request_key("esummary", {"db": "pubmed", "id": ["1"], "api_key": "SECRET"})
    assert plain == keyed


def test_request_key_endpoint_is_case_and_space_insensitive() -> None:
    assert request_key(" ESearch ", {"db": "pubmed"}) == request_key("esearch", {"db": "pubmed"})


def test_request_key_differs_by_endpoint_and_value() -> None:
    base = request_key("esearch", {"term": "crispr"})
    assert base != request_key("efetch", {"term": "crispr"})
    assert base != request_key("esearch", {"term": "car-t"})


def test_request_key_rejects_blank_endpoint() -> None:
    with pytest.raises(ValueError, match="endpoint"):
        request_key("  ", {"db": "pubmed"})


def test_cache_round_trip(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "c", ttl_hours=1, clock=FakeClock(T0))
    key = request_key("esearch", {"term": "crispr"})
    payload = {"esearchresult": {"idlist": ["1", "2"]}}
    path = cache.put(key, payload)
    assert path.name == f"{key}.json"
    assert cache.get(key) == payload


def test_cache_miss_returns_none(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path, ttl_hours=1)
    assert cache.get(request_key("esearch", {"term": "x"})) is None


def test_cache_entry_expires_at_ttl(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    cache = ResponseCache(tmp_path, ttl_hours=2, clock=clock)
    key = request_key("esearch", {"term": "crispr"})
    cache.put(key, {"ok": True})
    clock.now = T0 + dt.timedelta(hours=1, minutes=59)
    assert cache.get(key) == {"ok": True}
    clock.now = T0 + dt.timedelta(hours=2)
    assert cache.get(key) is None


def test_corrupt_entry_is_a_miss(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path, ttl_hours=1, clock=FakeClock(T0))
    key = request_key("esearch", {"term": "crispr"})
    cache.path_for(key).write_text("{not json", encoding="utf-8")
    assert cache.get(key) is None


def test_put_leaves_no_temp_files(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path, ttl_hours=1, clock=FakeClock(T0))
    cache.put(request_key("efetch", {"id": ["1"]}), {"xml": "<x/>"})
    assert [p.suffix for p in tmp_path.iterdir()] == [".json"]


@pytest.mark.parametrize("bad", ["../etc/passwd", "ABC", "g" * 64, "a" * 63])
def test_path_for_rejects_non_digest_keys(tmp_path: Path, bad: str) -> None:
    cache = ResponseCache(tmp_path, ttl_hours=1)
    with pytest.raises(ValueError, match="not a request key"):
        cache.path_for(bad)


def test_ttl_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="ttl_hours"):
        ResponseCache(tmp_path, ttl_hours=0)
