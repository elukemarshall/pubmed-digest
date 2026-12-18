"""Tests for typed ESearch/ESummary calls through NCBIClient (fake transport, offline)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from pubmed_digest.ncbi.cache import ParamValue, ResponseCache
from pubmed_digest.ncbi.client import NCBIClient, endpoint_url
from pubmed_digest.ncbi.eutils import (
    ESUMMARY_BATCH_SIZE,
    decode_json,
    esearch_params,
    esummary_params,
    fetch_summaries,
    search_pubmed,
)
from pubmed_digest.ncbi.rate_limit import RateLimiter
from pubmed_digest.ncbi.retry import RetryPolicy

if TYPE_CHECKING:
    from collections.abc import Callable

FIXTURES = Path(__file__).parent / "fixtures"
FIXED_NOW = dt.datetime(2026, 12, 18, tzinfo=dt.UTC)
ESEARCH_URL = endpoint_url("esearch")
ESUMMARY_URL = endpoint_url("esummary")


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def synthetic_esummary(params: dict[str, ParamValue]) -> str:
    """Build an ESummary body that echoes the requested PMIDs in order."""
    ids = params["id"]
    assert isinstance(ids, list)
    uids = [str(pmid) for pmid in ids]
    result: dict[str, Any] = {"uids": uids}
    for uid in uids:
        result[uid] = {
            "uid": uid,
            "sortpubdate": "2024/01/01 00:00",
            "source": "Synthetic J",
            "title": f"Synthetic paper {uid}",
            "authors": [],
            "pubtype": ["Journal Article"],
        }
    return json.dumps({"result": result})


class RoutingTransport:
    """Answers each endpoint from its own responder and records every call."""

    def __init__(self, **responders: Callable[[dict[str, ParamValue]], str]) -> None:
        self.responders = {endpoint_url(name): fn for name, fn in responders.items()}
        self.calls: list[tuple[str, dict[str, ParamValue]]] = []

    def __call__(self, url: str, params: dict[str, ParamValue]) -> str:
        self.calls.append((url, params))
        return self.responders[url](params)

    def ids_per_call(self) -> list[list[str]]:
        batches: list[list[str]] = []
        for _url, params in self.calls:
            ids = params["id"]
            assert isinstance(ids, list)
            batches.append([str(pmid) for pmid in ids])
        return batches


def make_client(transport: RoutingTransport, cache: ResponseCache | None = None) -> NCBIClient:
    limiter = RateLimiter(3, clock=lambda: 0.0, sleep=lambda _s: None)
    return NCBIClient(
        transport,
        limiter,
        RetryPolicy(max_attempts=1),
        cache,
        sleep=lambda _s: None,
        uniform=lambda: 0.5,
    )


# --- params builders -------------------------------------------------------


def test_esearch_params_defaults() -> None:
    assert esearch_params("glp-1 cardiovascular", retmax=20) == {
        "db": "pubmed",
        "term": "glp-1 cardiovascular",
        "retmode": "json",
        "retmax": 20,
        "retstart": 0,
        "sort": "relevance",
    }


def test_esearch_params_strips_term_and_keeps_retstart() -> None:
    params = esearch_params("  crispr  ", retmax=5, retstart=10)
    assert params["term"] == "crispr"
    assert params["retstart"] == 10


@pytest.mark.parametrize(
    ("term", "retmax", "retstart", "fragment"),
    [
        ("   ", 10, 0, "blank"),
        ("crispr", 0, 0, "retmax"),
        ("crispr", 10, -1, "retstart"),
    ],
)
def test_esearch_params_rejects_bad_input(
    term: str, retmax: int, retstart: int, fragment: str
) -> None:
    with pytest.raises(ValueError, match=fragment):
        esearch_params(term, retmax=retmax, retstart=retstart)


def test_esummary_params_sends_id_list() -> None:
    assert esummary_params(("1", "2")) == {"db": "pubmed", "id": ["1", "2"], "retmode": "json"}


def test_esummary_params_rejects_empty() -> None:
    with pytest.raises(ValueError, match="at least one PMID"):
        esummary_params([])


# --- decode_json -----------------------------------------------------------


def test_decode_json_returns_object() -> None:
    assert decode_json('{"a": 1}', "esearch") == {"a": 1}


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ("<html><body>Bad Gateway</body></html>", "esummary response is not JSON"),
        ("", "esummary response is not JSON"),
        ("[1, 2]", "esummary response is not a JSON object"),
        ('"just a string"', "esummary response is not a JSON object"),
    ],
)
def test_decode_json_rejects_non_objects(body: str, fragment: str) -> None:
    with pytest.raises(ValueError, match=fragment):
        decode_json(body, "esummary")


def test_decode_json_chains_the_parse_error() -> None:
    with pytest.raises(ValueError, match="not JSON") as info:
        decode_json("{", "esearch")
    assert isinstance(info.value.__cause__, json.JSONDecodeError)


# --- search_pubmed ---------------------------------------------------------


def test_search_pubmed_returns_typed_result() -> None:
    transport = RoutingTransport(esearch=lambda _p: fixture_text("esearch_small.json"))
    result = search_pubmed(make_client(transport), "glp-1 cardiovascular", retmax=4)
    assert result.count == 57
    assert result.pmids == ["90000002", "90000001", "90000003"]
    assert result.has_more is True


def test_search_pubmed_sends_esearch_params_with_credentials() -> None:
    transport = RoutingTransport(esearch=lambda _p: fixture_text("esearch_small.json"))
    search_pubmed(make_client(transport), "  glp-1  ", retmax=4, retstart=0)
    [(url, params)] = transport.calls
    assert url == ESEARCH_URL
    assert params["term"] == "glp-1"
    assert params["retmode"] == "json"
    assert params["retmax"] == 4
    assert params["tool"] == "pubmed-digest"


def test_search_pubmed_surfaces_ncbi_error() -> None:
    transport = RoutingTransport(esearch=lambda _p: fixture_text("esearch_error.json"))
    with pytest.raises(ValueError, match="ESearch error"):
        search_pubmed(make_client(transport), "crispr", retmax=5)


def test_search_pubmed_rejects_html_body() -> None:
    transport = RoutingTransport(esearch=lambda _p: "<html>503</html>")
    with pytest.raises(ValueError, match="esearch response is not JSON"):
        search_pubmed(make_client(transport), "crispr", retmax=5)


def test_search_pubmed_validates_before_any_request() -> None:
    transport = RoutingTransport(esearch=lambda _p: fixture_text("esearch_small.json"))
    with pytest.raises(ValueError, match="blank"):
        search_pubmed(make_client(transport), "   ", retmax=5)
    assert transport.calls == []


def test_search_pubmed_second_call_is_served_from_cache(tmp_path: Path) -> None:
    transport = RoutingTransport(esearch=lambda _p: fixture_text("esearch_small.json"))
    cache = ResponseCache(tmp_path, ttl_hours=24, clock=lambda: FIXED_NOW)
    client = make_client(transport, cache)
    first = search_pubmed(client, "glp-1", retmax=4)
    second = search_pubmed(client, "glp-1", retmax=4)
    assert first == second
    assert len(transport.calls) == 1


def test_search_pubmed_use_cache_false_always_hits_transport(tmp_path: Path) -> None:
    transport = RoutingTransport(esearch=lambda _p: fixture_text("esearch_small.json"))
    cache = ResponseCache(tmp_path, ttl_hours=24, clock=lambda: FIXED_NOW)
    client = make_client(transport, cache)
    search_pubmed(client, "glp-1", retmax=4, use_cache=False)
    search_pubmed(client, "glp-1", retmax=4, use_cache=False)
    assert len(transport.calls) == 2


# --- fetch_summaries -------------------------------------------------------


def test_fetch_summaries_parses_fixture_and_skips_errors() -> None:
    transport = RoutingTransport(esummary=lambda _p: fixture_text("esummary_small.json"))
    records = fetch_summaries(make_client(transport), ["90000002", "90000001", "90000003"])
    assert [record.pmid for record in records] == ["90000002", "90000001"]
    [(url, params)] = transport.calls
    assert url == ESUMMARY_URL
    assert params["id"] == ["90000002", "90000001", "90000003"]
    assert params["retmode"] == "json"


def test_fetch_summaries_splits_into_batches_in_input_order() -> None:
    transport = RoutingTransport(esummary=synthetic_esummary)
    pmids = ["5", "4", "3", "2", "1"]
    records = fetch_summaries(make_client(transport), pmids, batch_size=2)
    assert transport.ids_per_call() == [["5", "4"], ["3", "2"], ["1"]]
    assert [record.pmid for record in records] == pmids


def test_fetch_summaries_dedupes_before_batching() -> None:
    transport = RoutingTransport(esummary=synthetic_esummary)
    records = fetch_summaries(make_client(transport), ["1", "2", "1", "3", "2"], batch_size=2)
    assert transport.ids_per_call() == [["1", "2"], ["3"]]
    assert [record.pmid for record in records] == ["1", "2", "3"]


def test_fetch_summaries_default_batch_size_is_200() -> None:
    transport = RoutingTransport(esummary=synthetic_esummary)
    pmids = [str(n) for n in range(1, 451)]
    records = fetch_summaries(make_client(transport), pmids)
    assert ESUMMARY_BATCH_SIZE == 200
    assert [len(batch) for batch in transport.ids_per_call()] == [200, 200, 50]
    assert len(records) == 450


def test_fetch_summaries_empty_input_makes_no_request() -> None:
    transport = RoutingTransport(esummary=synthetic_esummary)
    assert fetch_summaries(make_client(transport), []) == []
    assert transport.calls == []


def test_fetch_summaries_rejects_bad_batch_size_before_any_request() -> None:
    transport = RoutingTransport(esummary=synthetic_esummary)
    with pytest.raises(ValueError, match="batch_size"):
        fetch_summaries(make_client(transport), ["1"], batch_size=0)
    assert transport.calls == []


def test_fetch_summaries_rejects_non_json_body() -> None:
    transport = RoutingTransport(esummary=lambda _p: "Service Unavailable")
    with pytest.raises(ValueError, match="esummary response is not JSON"):
        fetch_summaries(make_client(transport), ["1"])


def test_fetch_summaries_caches_each_batch(tmp_path: Path) -> None:
    transport = RoutingTransport(esummary=synthetic_esummary)
    cache = ResponseCache(tmp_path, ttl_hours=24, clock=lambda: FIXED_NOW)
    client = make_client(transport, cache)
    fetch_summaries(client, ["1", "2", "3"], batch_size=2)
    fetch_summaries(client, ["1", "2", "3"], batch_size=2)
    assert len(transport.calls) == 2
