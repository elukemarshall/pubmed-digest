"""Tests for the urllib transport (fake opener, no network)."""

from __future__ import annotations

import email.message
import socket
import ssl
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

import pytest

from pubmed_digest.ncbi.client import endpoint_url
from pubmed_digest.ncbi.http import (
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    RawResponse,
    UrllibTransport,
    build_url,
    classify_network_error,
    encode_query,
)
from pubmed_digest.ncbi.retry import TransientHTTPError, TransientNetworkError, is_retryable

if TYPE_CHECKING:
    from pubmed_digest.ncbi.cache import ParamValue

ESEARCH = endpoint_url("esearch")


class FakeOpener:
    """Returns ``response`` or raises ``error``; records every request."""

    def __init__(
        self,
        response: RawResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        self.response = response or RawResponse(status=200, body=b"<ok/>")
        self.error = error
        self.requests: list[tuple[urllib.request.Request, float]] = []

    def __call__(self, request: urllib.request.Request, timeout: float) -> RawResponse:
        self.requests.append((request, timeout))
        if self.error is not None:
            raise self.error
        return self.response


def http_error(code: int, retry_after: str | None = None) -> urllib.error.HTTPError:
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return urllib.error.HTTPError(ESEARCH, code, "error", headers, None)


# --- encode_query -----------------------------------------------------------


def test_encode_query_sorts_keys() -> None:
    assert encode_query({"term": "crispr", "db": "pubmed"}) == "db=pubmed&term=crispr"


def test_encode_query_joins_lists_with_commas() -> None:
    assert encode_query({"id": [1, 22, 333]}) == "id=1,22,333"


def test_encode_query_joins_string_lists() -> None:
    assert encode_query({"id": ["40000001", "40000002"]}) == "id=40000001,40000002"


def test_encode_query_renders_ints() -> None:
    assert encode_query({"retmax": 20}) == "retmax=20"


def test_encode_query_escapes_spaces_and_reserved_chars() -> None:
    assert encode_query({"term": "gene therapy[tiab] & AAV"}) == (
        "term=gene+therapy%5Btiab%5D+%26+AAV"
    )


def test_encode_query_empty() -> None:
    assert encode_query({}) == ""


# --- build_url --------------------------------------------------------------


def test_build_url_appends_query() -> None:
    assert build_url(ESEARCH, {"db": "pubmed"}) == f"{ESEARCH}?db=pubmed"


def test_build_url_without_params_is_unchanged() -> None:
    assert build_url(ESEARCH, {}) == ESEARCH


@pytest.mark.parametrize(
    "url",
    [
        "http://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
        "file:///etc/passwd",
        "ftp://example.org/x",
        "https:///no-host",
        "eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",
    ],
)
def test_build_url_refuses_non_https(url: str) -> None:
    with pytest.raises(ValueError, match="non-https"):
        build_url(url, {"db": "pubmed"})


def test_build_url_refuses_existing_query() -> None:
    with pytest.raises(ValueError, match="query string"):
        build_url(f"{ESEARCH}?db=pubmed", {"term": "x"})


# --- UrllibTransport --------------------------------------------------------


def test_transport_returns_decoded_body() -> None:
    opener = FakeOpener(RawResponse(status=200, body=b'{"esearchresult": {}}'))
    transport = UrllibTransport(opener=opener)
    assert transport(ESEARCH, {"db": "pubmed"}) == '{"esearchresult": {}}'


def test_transport_sends_full_url_as_get() -> None:
    opener = FakeOpener()
    params: dict[str, ParamValue] = {"db": "pubmed", "id": [1, 2]}
    UrllibTransport(opener=opener)(ESEARCH, params)
    request, _ = opener.requests[0]
    assert request.full_url == f"{ESEARCH}?db=pubmed&id=1,2"
    assert request.get_method() == "GET"


def test_transport_sets_user_agent() -> None:
    opener = FakeOpener()
    UrllibTransport(opener=opener)(ESEARCH, {})
    request, _ = opener.requests[0]
    assert request.get_header("User-agent") == DEFAULT_USER_AGENT


def test_transport_custom_user_agent() -> None:
    opener = FakeOpener()
    UrllibTransport(user_agent="test-agent/1.0", opener=opener)(ESEARCH, {})
    request, _ = opener.requests[0]
    assert request.get_header("User-agent") == "test-agent/1.0"


def test_transport_passes_timeout() -> None:
    opener = FakeOpener()
    UrllibTransport(timeout=5.0, opener=opener)(ESEARCH, {})
    assert opener.requests[0][1] == 5.0


def test_transport_default_timeout() -> None:
    opener = FakeOpener()
    UrllibTransport(opener=opener)(ESEARCH, {})
    assert opener.requests[0][1] == DEFAULT_TIMEOUT


@pytest.mark.parametrize("timeout", [0.0, -1.0])
def test_transport_rejects_non_positive_timeout(timeout: float) -> None:
    with pytest.raises(ValueError, match="timeout"):
        UrllibTransport(timeout=timeout)


def test_transport_uses_declared_charset() -> None:
    body = "Müller".encode("latin-1")
    opener = FakeOpener(RawResponse(status=200, body=body, charset="latin-1"))
    assert UrllibTransport(opener=opener)(ESEARCH, {}) == "Müller"


def test_transport_defaults_to_utf8() -> None:
    opener = FakeOpener(RawResponse(status=200, body="β-catenin".encode()))
    assert UrllibTransport(opener=opener)(ESEARCH, {}) == "β-catenin"


def test_transport_replaces_undecodable_bytes() -> None:
    opener = FakeOpener(RawResponse(status=200, body=b"ok\xff"))
    assert UrllibTransport(opener=opener)(ESEARCH, {}) == "ok�"


def test_transport_maps_http_error_to_transient() -> None:
    opener = FakeOpener(error=http_error(503))
    with pytest.raises(TransientHTTPError) as info:
        UrllibTransport(opener=opener)(ESEARCH, {})
    assert info.value.status == 503
    assert info.value.retry_after is None
    assert is_retryable(info.value.status)


def test_transport_carries_retry_after() -> None:
    opener = FakeOpener(error=http_error(429, retry_after="2"))
    with pytest.raises(TransientHTTPError) as info:
        UrllibTransport(opener=opener)(ESEARCH, {})
    assert info.value.status == 429
    assert info.value.retry_after == "2"


def test_transport_maps_client_error_without_retrying_semantics() -> None:
    opener = FakeOpener(error=http_error(400))
    with pytest.raises(TransientHTTPError) as info:
        UrllibTransport(opener=opener)(ESEARCH, {})
    assert info.value.status == 400
    assert not is_retryable(info.value.status)


def test_transport_chains_original_http_error() -> None:
    original = http_error(500)
    opener = FakeOpener(error=original)
    with pytest.raises(TransientHTTPError) as info:
        UrllibTransport(opener=opener)(ESEARCH, {})
    assert info.value.__cause__ is original


def test_transport_rejects_non_2xx_response_without_exception() -> None:
    opener = FakeOpener(RawResponse(status=502, body=b"bad gateway"))
    with pytest.raises(TransientHTTPError) as info:
        UrllibTransport(opener=opener)(ESEARCH, {})
    assert info.value.status == 502


def test_transport_refuses_http_before_opening() -> None:
    opener = FakeOpener()
    with pytest.raises(ValueError, match="non-https"):
        UrllibTransport(opener=opener)("http://eutils.ncbi.nlm.nih.gov/x", {})
    assert opener.requests == []


# --- network errors ---------------------------------------------------------


@pytest.mark.parametrize(
    ("err", "reason"),
    [
        (urllib.error.URLError(TimeoutError("timed out")), "TimeoutError"),
        (urllib.error.URLError(ConnectionRefusedError(111, "refused")), "ConnectionRefusedError"),
        (urllib.error.URLError(socket.gaierror(-3, "name resolution")), "gaierror"),
        (urllib.error.URLError("dns failure"), "dns failure"),
        (TimeoutError("read timed out"), "TimeoutError"),
        (ConnectionResetError(104, "reset by peer"), "ConnectionResetError"),
    ],
)
def test_classify_transient_network_errors(err: OSError, reason: str) -> None:
    transient = classify_network_error(err)
    assert isinstance(transient, TransientNetworkError)
    assert transient.reason == reason


@pytest.mark.parametrize(
    "err",
    [
        urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed")),
        urllib.error.URLError(ssl.SSLError(1, "wrong version number")),
        ssl.SSLError(1, "handshake failure"),
    ],
)
def test_classify_tls_errors_as_permanent(err: OSError) -> None:
    assert classify_network_error(err) is None


def test_transport_maps_timeout_to_network_error() -> None:
    original = urllib.error.URLError(TimeoutError("timed out"))
    opener = FakeOpener(error=original)
    with pytest.raises(TransientNetworkError) as info:
        UrllibTransport(opener=opener)(ESEARCH, {})
    assert info.value.reason == "TimeoutError"
    assert info.value.__cause__ is original


def test_transport_maps_bare_read_timeout() -> None:
    opener = FakeOpener(error=TimeoutError("read timed out"))
    with pytest.raises(TransientNetworkError):
        UrllibTransport(opener=opener)(ESEARCH, {})


def test_transport_still_maps_http_error_before_url_error() -> None:
    # HTTPError subclasses URLError; it must keep its status, not become a network error.
    opener = FakeOpener(error=http_error(503))
    with pytest.raises(TransientHTTPError):
        UrllibTransport(opener=opener)(ESEARCH, {})


def test_transport_lets_tls_errors_propagate_unchanged() -> None:
    original = urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed"))
    opener = FakeOpener(error=original)
    with pytest.raises(urllib.error.URLError) as info:
        UrllibTransport(opener=opener)(ESEARCH, {})
    assert info.value is original


def test_transport_lets_non_network_errors_propagate() -> None:
    opener = FakeOpener(error=KeyError("boom"))
    with pytest.raises(KeyError):
        UrllibTransport(opener=opener)(ESEARCH, {})
