"""Replay captured PubMed responses, and never touch the network (ADR-0004).

A benchmark is only fair if every run reads the same papers. PubMed changes
every day, so an eval run reads responses that were captured once and committed
under ``evals/fixtures/pubmed_responses/<query_id>/``.

Two pieces plug into the ordinary ``NCBIClient``, so the code under test is the
same code the CLI runs::

    cache     = FrozenResponses   captured files, which never expire
    transport = refuse_network    raises, so a missing file stops the run

A captured file is what ``ResponseCache.put`` writes: ``<request key>.json``
holding ``{"stored_at": ..., "payload": "<the body NCBI sent>"}``. The key is a
hash of the exact request, so asking for ``retmax=50`` does not find a response
captured with ``retmax=20``.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, NoReturn

from pubmed_digest.ncbi.cache import ResponseCache, canonical_params
from pubmed_digest.ncbi.client import NCBIClient
from pubmed_digest.ncbi.rate_limit import RateLimiter
from pubmed_digest.ncbi.retry import RetryPolicy

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    from pubmed_digest.ncbi.cache import ParamValue


class FrozenFixtureError(RuntimeError):
    """A captured response is missing, damaged, or about to be overwritten.

    Not one of the transient errors ``NCBIClient`` retries, so it stops the run
    on the first attempt.
    """


def read_body(text: str, name: str) -> str:
    """Return the NCBI body stored in one captured file.

    ``text`` is the file's content and ``name`` is its file name, used only in
    the error message.

    Raises:
        FrozenFixtureError: if ``text`` is not a JSON object with a string
            ``payload``.
    """
    try:
        entry: Any = json.loads(text)
        payload: Any = entry["payload"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        msg = f"captured response {name} is damaged"
        raise FrozenFixtureError(msg) from exc
    if not isinstance(payload, str):
        msg = f"captured response {name} is damaged: payload is not text"
        raise FrozenFixtureError(msg)
    return payload


class FrozenResponses(ResponseCache):
    """A read-only ``ResponseCache`` over one query's captured files.

    It differs from the live cache in three ways: files never expire, a damaged
    file is an error instead of a miss, and nothing can be written.
    """

    def __init__(self, root: Path) -> None:
        # The live cache needs a TTL. get() below never looks at it.
        super().__init__(root, ttl_hours=1)

    def get(self, key: str) -> str | None:
        """Return the captured body for ``key``, or ``None`` if there is no file.

        Raises:
            FrozenFixtureError: if the file exists but is damaged.
            ValueError: if ``key`` is not a request key.
        """
        path = self.path_for(key)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        return read_body(text, path.name)

    def put(self, key: str, payload: Any) -> NoReturn:
        """Refuse to write: an eval run must not change its own fixtures."""
        msg = f"captured responses are read-only during an eval run: {key}"
        raise FrozenFixtureError(msg)


def describe_request(url: str, params: Mapping[str, ParamValue]) -> str:
    """Return a request as ``endpoint?name=value&...``, safe to print.

    This is the same text the request key is a hash of, so two requests with
    the same description share one captured file. Credentials are left out.
    """
    endpoint = url.rsplit("/", maxsplit=1)[-1].removesuffix(".fcgi")
    return f"{endpoint}?{canonical_params(params)}"


def refuse_network(url: str, params: Mapping[str, ParamValue]) -> NoReturn:
    """A ``Transport`` that never sends anything.

    ``NCBIClient`` calls its transport only when the cache had no answer, so
    getting here means a captured response is missing.

    Raises:
        FrozenFixtureError: always, naming the request that had no response.
    """
    msg = f"no captured response for {describe_request(url, params)}"
    raise FrozenFixtureError(msg)


def no_wait(_seconds: float) -> None:
    """Skip a rate-limit pause. No request leaves, so there is nothing to space out."""


def frozen_client(directory: Path) -> NCBIClient:
    """Return an ``NCBIClient`` that answers only from the files in ``directory``.

    Raises:
        FrozenFixtureError: if ``directory`` does not exist. A mistyped query id
            should say so, not look like a missing response.
    """
    if not directory.is_dir():
        msg = f"no captured responses directory: {directory}"
        raise FrozenFixtureError(msg)
    return NCBIClient(
        refuse_network,
        RateLimiter(1, sleep=no_wait),
        RetryPolicy(max_attempts=1),
        FrozenResponses(directory),
    )
