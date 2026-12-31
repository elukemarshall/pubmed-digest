"""Tests for replaying captured PubMed responses (offline, synthetic data)."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from evals.replay import (
    FrozenFixtureError,
    FrozenResponses,
    describe_request,
    frozen_client,
    read_body,
    refuse_network,
)

from pubmed_digest.ncbi.cache import ParamValue, ResponseCache, request_key
from pubmed_digest.ncbi.client import NCBIClient, endpoint_url
from pubmed_digest.ncbi.eutils import (
    efetch_params,
    esearch_params,
    esummary_params,
    fetch_abstracts,
    fetch_summaries,
    search_pubmed,
)
from pubmed_digest.ncbi.rate_limit import RateLimiter
from pubmed_digest.ncbi.retry import RetryPolicy

FIXTURES = Path(__file__).parent / "fixtures"
LONG_AGO = dt.datetime(2020, 1, 1, tzinfo=dt.UTC)
TERM = "glp-1 cardiovascular"
SEARCH: dict[str, ParamValue] = esearch_params(TERM, retmax=20)
SEARCH_KEY = request_key("esearch", SEARCH)


def capture(root: Path, endpoint: str, params: dict[str, ParamValue], body: str) -> Path:
    """Save one response the way a live run would, with a timestamp from 2020."""
    return ResponseCache(root, ttl_hours=1, clock=lambda: LONG_AGO).put(
        request_key(endpoint, params), body
    )


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- read_body ------------------------------------------------------------


def test_read_body_returns_the_payload_unchanged() -> None:
    """The body comes back exactly as NCBI sent it, whitespace included."""
    text = json.dumps({"stored_at": "2020-01-01T00:00:00+00:00", "payload": ' {"a": 1}\n'})
    assert read_body(text, "x.json") == ' {"a": 1}\n'


@pytest.mark.parametrize(
    "text",
    [
        pytest.param("", id="empty file"),
        pytest.param('{"payload": "cut o', id="cut off"),
        pytest.param("[]", id="list"),
        pytest.param("null", id="null"),
        pytest.param('"payload"', id="bare string"),
        pytest.param('{"stored_at": "2020-01-01"}', id="no payload"),
        pytest.param('{"payload": null}', id="null payload"),
        pytest.param('{"payload": {"a": 1}}', id="payload is an object"),
    ],
)
def test_read_body_rejects_a_damaged_file(text: str) -> None:
    """Damage is reported with the file name, so you know what to re-capture."""
    with pytest.raises(FrozenFixtureError, match=r"abc\.json is damaged"):
        read_body(text, "abc.json")


# --- FrozenResponses ------------------------------------------------------


def test_get_returns_a_file_the_live_cache_wrote(tmp_path: Path) -> None:
    """Capture and replay share one file format."""
    capture(tmp_path, "esearch", SEARCH, "body")
    assert FrozenResponses(tmp_path).get(SEARCH_KEY) == "body"


def test_get_never_expires_a_file(tmp_path: Path) -> None:
    """The live cache drops a 2020 file. The frozen one keeps it."""
    capture(tmp_path, "esearch", SEARCH, "body")
    assert ResponseCache(tmp_path, ttl_hours=24).get(SEARCH_KEY) is None
    assert FrozenResponses(tmp_path).get(SEARCH_KEY) == "body"


def test_get_returns_none_when_there_is_no_file(tmp_path: Path) -> None:
    """A miss is None, so the client moves on to its transport."""
    assert FrozenResponses(tmp_path).get(SEARCH_KEY) is None


def test_get_raises_on_a_damaged_file(tmp_path: Path) -> None:
    """The live cache treats damage as a miss. Here that would hide the cause."""
    path = capture(tmp_path, "esearch", SEARCH, "body")
    path.write_text("{", encoding="utf-8")
    assert ResponseCache(tmp_path, ttl_hours=24).get(SEARCH_KEY) is None
    with pytest.raises(FrozenFixtureError, match=path.name):
        FrozenResponses(tmp_path).get(SEARCH_KEY)


def test_get_refuses_a_key_that_is_a_path(tmp_path: Path) -> None:
    """The live cache's key check still applies."""
    with pytest.raises(ValueError, match="not a request key"):
        FrozenResponses(tmp_path).get("../../secrets")


def test_put_refuses_and_leaves_the_file_alone(tmp_path: Path) -> None:
    """An eval run cannot rewrite the data it is graded on."""
    path = capture(tmp_path, "esearch", SEARCH, "body")
    before = path.read_bytes()
    with pytest.raises(FrozenFixtureError, match="read-only"):
        FrozenResponses(tmp_path).put(SEARCH_KEY, "new body")
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


# --- describe_request -----------------------------------------------------


def test_describe_request_names_the_endpoint_and_params() -> None:
    """The endpoint loses its URL and .fcgi, and params are sorted by name."""
    url = endpoint_url("esummary")
    assert describe_request(url, {"id": ["22", "11"], "db": "pubmed"}) == (
        "esummary?db=pubmed&id=22,11"
    )


def test_describe_request_leaves_out_credentials() -> None:
    """The text ends up in a terminal or a CI log, so no key and no email."""
    text = describe_request(
        endpoint_url("esearch"),
        {"db": "pubmed", "api_key": "not-a-real-key", "email": "a@example.org", "tool": "t"},
    )
    assert text == "esearch?db=pubmed"


# --- refuse_network -------------------------------------------------------


def test_refuse_network_names_the_missing_request() -> None:
    """The error says which request had no captured response."""
    with pytest.raises(FrozenFixtureError, match="no captured response for esearch") as caught:
        refuse_network(endpoint_url("esearch"), {**SEARCH, "api_key": "not-a-real-key"})
    assert "retmax=20" in str(caught.value)
    assert "not-a-real-key" not in str(caught.value)


def test_refuse_network_is_not_retried(tmp_path: Path) -> None:
    """Even a client with retries left gives up at once, with no sleeping."""
    slept: list[float] = []
    client = NCBIClient(
        refuse_network,
        RateLimiter(3, sleep=slept.append),
        RetryPolicy(max_attempts=4),
        FrozenResponses(tmp_path),
        sleep=slept.append,
    )
    with pytest.raises(FrozenFixtureError):
        client.get("esearch", SEARCH)
    assert slept == []


# --- frozen_client --------------------------------------------------------


def test_the_whole_retrieval_path_replays_from_files(tmp_path: Path) -> None:
    """Search, summaries, and abstracts run on the real code with no network."""
    pmids = ["90000002", "90000001", "90000003"]
    capture(tmp_path, "esearch", SEARCH, fixture_text("esearch_small.json"))
    capture(tmp_path, "esummary", esummary_params(pmids), fixture_text("esummary_small.json"))
    capture(tmp_path, "efetch", efetch_params(pmids[:2]), fixture_text("efetch_small.xml"))
    client = frozen_client(tmp_path)

    found = search_pubmed(client, TERM, retmax=20)
    summaries = fetch_summaries(client, found.pmids)
    abstracts = fetch_abstracts(client, found.pmids[:2])

    assert found.pmids == pmids
    # The synthetic ESummary marks 90000003 as an error, so the parser skips it.
    assert [record.pmid for record in summaries] == pmids[:2]
    assert [record.pmid for record in abstracts] == pmids[:2]


def test_a_changed_request_is_a_miss(tmp_path: Path) -> None:
    """The key covers every param, so retmax=50 cannot reuse the retmax=20 file."""
    capture(tmp_path, "esearch", SEARCH, fixture_text("esearch_small.json"))
    with pytest.raises(FrozenFixtureError, match="retmax=50"):
        search_pubmed(frozen_client(tmp_path), TERM, retmax=50)


def test_skipping_the_cache_is_refused_too(tmp_path: Path) -> None:
    """--no-cache must not turn into a live PubMed call during an eval."""
    capture(tmp_path, "esearch", SEARCH, fixture_text("esearch_small.json"))
    with pytest.raises(FrozenFixtureError, match="no captured response"):
        search_pubmed(frozen_client(tmp_path), TERM, retmax=20, use_cache=False)


def test_frozen_client_needs_the_directory(tmp_path: Path) -> None:
    """A mistyped query id fails right away and names the directory."""
    with pytest.raises(FrozenFixtureError, match="no_such_query"):
        frozen_client(tmp_path / "no_such_query")
