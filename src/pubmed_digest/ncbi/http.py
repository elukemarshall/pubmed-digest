"""Stdlib HTTP transport for NCBI E-utilities (ADR-0001).

``NCBIClient`` takes any ``Transport``: a callable that fetches a URL with
query params and returns the body text, raising ``TransientHTTPError`` on
a non-2xx status and ``TransientNetworkError`` when no status arrived.
This module is the real one, built on ``urllib`` so the project gains no
new runtime dependency.

Two rules keep it safe and testable:

- **HTTPS only.** ``urlopen`` will happily open ``file://`` and ``ftp://``
  URLs; we refuse anything that is not ``https`` before any I/O.
- **TLS failures are permanent.** A bad certificate is never retried;
  only timeouts, resets, and DNS hiccups become ``TransientNetworkError``.
- **The opener is injected.** Tests hand in a fake opener, so CI never
  calls NCBI. Only ``urlopen_raw`` touches the network.
"""

from __future__ import annotations

import ssl
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .retry import TransientHTTPError, TransientNetworkError

if TYPE_CHECKING:
    from .cache import ParamValue

DEFAULT_TIMEOUT = 30.0
DEFAULT_USER_AGENT = "pubmed-digest (+https://github.com/elukemarshall/pubmed-digest)"


@dataclass(frozen=True, slots=True)
class RawResponse:
    """What the transport needs from one HTTP response."""

    status: int
    body: bytes
    charset: str | None = None


type Opener = Callable[[urllib.request.Request, float], RawResponse]
"""Send ``request`` with a timeout in seconds and return the raw response.

May raise ``urllib.error.HTTPError`` for non-2xx statuses, as ``urlopen`` does.
"""


def encode_query(params: Mapping[str, ParamValue]) -> str:
    """Encode params as a query string, sorted by key.

    List values become one comma-joined value (``id=1,2,3``), which is how
    E-utilities expects UID lists. Sorting makes URLs stable in logs.
    """
    pairs: list[tuple[str, str]] = []
    for key in sorted(params):
        value = params[key]
        text = ",".join(str(item) for item in value) if isinstance(value, list) else str(value)
        pairs.append((key, text))
    return urllib.parse.urlencode(pairs, safe=",")


def build_url(url: str, params: Mapping[str, ParamValue]) -> str:
    """Return ``url`` with the encoded query appended.

    Raises:
        ValueError: if ``url`` is not an ``https`` URL with a host, or
            already has a query string.
    """
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https" or not parts.netloc:
        msg = f"refusing non-https URL: {url!r}"
        raise ValueError(msg)
    if parts.query:
        msg = f"URL already has a query string: {url!r}"
        raise ValueError(msg)
    query = encode_query(params)
    return f"{url}?{query}" if query else url


def urlopen_raw(request: urllib.request.Request, timeout: float) -> RawResponse:  # pragma: no cover
    """The real opener: one ``urlopen`` call. Never runs in tests."""
    # https is enforced by build_url before a Request is ever built.
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return RawResponse(
            status=response.status,
            body=response.read(),
            charset=response.headers.get_content_charset(),
        )


def classify_network_error(err: OSError) -> TransientNetworkError | None:
    """Return a ``TransientNetworkError`` for ``err``, or None if it is permanent.

    ``urlopen`` wraps connection failures in ``URLError`` (look at
    ``.reason``) but can raise ``TimeoutError`` bare during a read. TLS
    errors are permanent: retrying a bad certificate only hides an attack
    or a misconfiguration. ``HTTPError`` is handled by the caller, never here.
    """
    cause: object = err.reason if isinstance(err, urllib.error.URLError) else err
    if isinstance(cause, ssl.SSLError):
        return None
    if isinstance(cause, OSError):
        return TransientNetworkError(type(cause).__name__)
    return TransientNetworkError(str(cause))


class UrllibTransport:
    """A ``Transport`` for ``NCBIClient`` built on ``urllib``."""

    def __init__(
        self,
        *,
        timeout: float = DEFAULT_TIMEOUT,
        user_agent: str = DEFAULT_USER_AGENT,
        opener: Opener = urlopen_raw,
    ) -> None:
        if timeout <= 0:
            msg = "timeout must be positive"
            raise ValueError(msg)
        self._timeout = timeout
        self._user_agent = user_agent
        self._opener = opener

    def __call__(self, url: str, params: dict[str, ParamValue]) -> str:
        """GET ``url`` with ``params`` and return the decoded body.

        Raises:
            ValueError: for a non-https URL.
            TransientHTTPError: for any non-2xx status, carrying ``Retry-After``.
            TransientNetworkError: for a timeout, reset, or DNS failure.
            urllib.error.URLError: or ``ssl.SSLError`` for a TLS failure (never retried).
        """
        request = urllib.request.Request(  # https enforced by build_url
            build_url(url, params),
            headers={"User-Agent": self._user_agent},
            method="GET",
        )
        try:
            response = self._opener(request, self._timeout)
        except urllib.error.HTTPError as err:
            retry_after = err.headers.get("Retry-After") if err.headers else None
            raise TransientHTTPError(err.code, retry_after=retry_after) from err
        except OSError as err:
            transient = classify_network_error(err)
            if transient is None:
                raise
            raise transient from err

        if not 200 <= response.status < 300:
            raise TransientHTTPError(response.status)
        return response.body.decode(response.charset or "utf-8", errors="replace")
