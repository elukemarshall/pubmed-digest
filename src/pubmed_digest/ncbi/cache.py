"""On-disk NCBI response cache keyed by request hash (ADR-0001).

ESearch, ESummary, and EFetch responses are cached by a hash of the
endpoint plus its *canonical* query parameters. Credential parameters
(``api_key``, ``email``, ``tool``) are excluded from the key so that a
cached response is shared across keys and so that no secret ever lands
in a filename.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Mapping
from pathlib import Path  # noqa: TC003  (put() will use Path at runtime)
from typing import Any

CREDENTIAL_PARAMS: frozenset[str] = frozenset({"api_key", "email", "tool"})

type ParamValue = str | int | list[str] | list[int]
type Clock = Callable[[], dt.datetime]


def utc_now() -> dt.datetime:
    """Return the current timezone-aware UTC time."""
    return dt.datetime.now(dt.UTC)


def canonical_params(params: Mapping[str, ParamValue]) -> str:
    """Render query params as a stable string, independent of dict order.

    Credential params are dropped. List values are joined with commas, the
    way NCBI accepts ``id=1,2,3``. Keys are sorted.
    """
    raise NotImplementedError(
        "D08: canonical_params: sort keys, drop CREDENTIAL_PARAMS, comma-join lists"
    )


def request_key(endpoint: str, params: Mapping[str, ParamValue]) -> str:
    """Return the SHA-256 hex digest that names one cached request.

    Raises:
        ValueError: if ``endpoint`` is blank.
    """
    raise NotImplementedError("D08: request_key: sha256 of 'endpoint?canonical_params'")


class ResponseCache:
    """A directory of JSON entries, one file per request key, with a TTL."""

    def __init__(self, root: Path, ttl_hours: int, clock: Clock = utc_now) -> None:
        if ttl_hours <= 0:
            msg = "ttl_hours must be positive"
            raise ValueError(msg)
        self.root = root
        self.ttl = dt.timedelta(hours=ttl_hours)
        self._clock = clock

    def path_for(self, key: str) -> Path:
        """Return the file path for ``key``, refusing anything but a hex digest."""
        if len(key) != 64 or any(c not in "0123456789abcdef" for c in key):
            msg = f"not a request key: {key!r}"
            raise ValueError(msg)
        return self.root / f"{key}.json"

    def get(self, key: str) -> Any | None:
        """Return the cached payload, or ``None`` if missing, expired, or corrupt."""
        raise NotImplementedError(
            "D08: ResponseCache.get: read, parse stored_at, enforce TTL, miss on corrupt"
        )

    def put(self, key: str, payload: Any) -> Path:
        """Write ``payload`` atomically (temp file + rename) and return its path."""
        raise NotImplementedError("D08: ResponseCache.put: atomic write via mkstemp + Path.replace")
