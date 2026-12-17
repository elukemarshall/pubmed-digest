"""One NCBI E-utilities client: cache, then rate limit, then retry (ADR-0001).

Every ESearch, ESummary, and EFetch call goes through ``NCBIClient.get``.
The order matters:

1. **Cache first.** A cache hit costs no NCBI request, so it must not
   wait on the rate limiter or count toward retries.
2. **Rate limit every attempt.** A retry is a new request to NCBI, so
   each attempt (not each logical call) waits for a limiter slot.
3. **Retry transient failures.** 429, 5xx, and network drops are retried
   with backoff; anything else surfaces immediately.
4. **Cache only successes.** A failed call never writes an entry.

The HTTP layer is an injected ``Transport`` so this module never touches
the network and tests run offline.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING

from .cache import ParamValue, request_key
from .retry import RetryPolicy, Sleeper, Uniform, call_with_retry

if TYPE_CHECKING:
    from .cache import ResponseCache
    from .rate_limit import RateLimiter

EUTILS_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
ENDPOINTS: frozenset[str] = frozenset({"esearch", "esummary", "efetch"})
DEFAULT_TOOL = "pubmed-digest"

type Params = Mapping[str, ParamValue]
type Transport = Callable[[str, dict[str, ParamValue]], str]
"""Fetch ``url`` with query ``params`` and return the body text.

Raises ``TransientHTTPError`` for non-2xx responses and
``TransientNetworkError`` when the request never got a status.
"""


def endpoint_url(endpoint: str) -> str:
    """Return the full E-utilities URL for a known endpoint.

    Raises:
        ValueError: if ``endpoint`` is not esearch, esummary, or efetch.
    """
    name = endpoint.strip().lower()
    if name not in ENDPOINTS:
        msg = f"unknown E-utilities endpoint: {endpoint!r}"
        raise ValueError(msg)
    return f"{EUTILS_BASE}{name}.fcgi"


def with_credentials(
    params: Params,
    *,
    api_key: str | None,
    email: str | None,
    tool: str = DEFAULT_TOOL,
) -> dict[str, ParamValue]:
    """Return a copy of ``params`` with NCBI identification added.

    ``tool`` is always sent. ``email`` and ``api_key`` are sent only when
    present and non-blank. Caller params never override credentials.
    """
    merged: dict[str, ParamValue] = dict(params)
    merged["tool"] = tool
    for name, value in (("email", email), ("api_key", api_key)):
        cleaned = value.strip() if value is not None else ""
        if cleaned:
            merged[name] = cleaned
    return merged


class NCBIClient:
    """Cached, rate-limited, retrying access to NCBI E-utilities."""

    def __init__(
        self,
        transport: Transport,
        limiter: RateLimiter,
        policy: RetryPolicy,
        cache: ResponseCache | None = None,
        *,
        api_key: str | None = None,
        email: str | None = None,
        sleep: Sleeper = time.sleep,
        uniform: Uniform = random.random,
    ) -> None:
        self._transport = transport
        self._limiter = limiter
        self._policy = policy
        self._cache = cache
        self._api_key = api_key
        self._email = email
        self._sleep = sleep
        self._uniform = uniform

    def get(self, endpoint: str, params: Params, *, use_cache: bool = True) -> str:
        """Return the body for one E-utilities request.

        ``use_cache=False`` (the CLI's ``--no-cache``) skips both the read
        and the write.

        Raises:
            ValueError: for an unknown endpoint.
            TransientHTTPError: when NCBI fails permanently or retries run out.
            TransientNetworkError: when the network keeps failing past retries.
        """
        url = endpoint_url(endpoint)
        cache = self._cache if use_cache else None
        key = request_key(endpoint, params)

        if cache is not None:
            hit = cache.get(key)
            if isinstance(hit, str):
                return hit

        query = with_credentials(params, api_key=self._api_key, email=self._email)

        def attempt() -> str:
            self._limiter.acquire()
            return self._transport(url, query)

        body = call_with_retry(attempt, self._policy, sleep=self._sleep, uniform=self._uniform)

        if cache is not None:
            cache.put(key, body)
        return body
