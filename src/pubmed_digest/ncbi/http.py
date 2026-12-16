"""Stdlib HTTP transport for NCBI E-utilities (ADR-0001).

``NCBIClient`` takes any ``Transport``: a callable that fetches a URL with
query params and returns the body text, raising ``TransientHTTPError`` on
a non-2xx status. This module is the real one, built on ``urllib`` so the
project gains no new runtime dependency.

Two rules keep it safe and testable:

- **HTTPS only.** ``urlopen`` will happily open ``file://`` and ``ftp://``
  URLs; we refuse anything that is not ``https`` before any I/O.
- **The opener is injected.** Tests hand in a fake opener, so CI never
  calls NCBI. Only ``urlopen_raw`` touches the network.
"""

from __future__ import annotations

import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .retry import TransientHTTPError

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
    raise NotImplementedError("D12: encode_query")


def build_url(url: str, params: Mapping[str, ParamValue]) -> str:
    """Return ``url`` with the encoded query appended.

    Raises:
        ValueError: if ``url`` is not an ``https`` URL with a host, or
            already has a query string.
    """
    raise NotImplementedError("D12: build_url")


def urlopen_raw(request: urllib.request.Request, timeout: float) -> RawResponse:  # pragma: no cover
    """The real opener: one ``urlopen`` call. Never runs in tests."""
    # https is enforced by build_url before a Request is ever built.
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return RawResponse(
            status=response.status,
            body=response.read(),
            charset=response.headers.get_content_charset(),
        )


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
        """
        _ = (url, params, self._timeout, self._user_agent, self._opener)
        _ = (urllib.error, urllib.parse, TransientHTTPError)
        raise NotImplementedError("D12: UrllibTransport.__call__")
