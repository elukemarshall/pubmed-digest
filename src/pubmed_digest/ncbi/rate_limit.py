"""Client-side rate limiter for NCBI E-utilities (ADR-0001).

NCBI allows 3 requests/second without an API key and 10 with one. Every
ESearch, ESummary, and EFetch call waits on one shared ``RateLimiter`` so
the client never exceeds that ceiling, even in a tight loop.

The limiter spaces calls evenly: each call reserves the next free slot,
``1 / rate`` seconds after the previous one. Clock and sleep are injected
so tests run instantly and deterministically.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from pubmed_digest.config import NCBIConfig

type MonotonicClock = Callable[[], float]
type Sleeper = Callable[[float], None]


def has_api_key(api_key: str | None) -> bool:
    """Return True only for a present, non-blank API key."""
    return api_key is not None and api_key.strip() != ""


def requests_per_second(ncbi: NCBIConfig, *, keyed: bool) -> int:
    """Pick the configured NCBI ceiling for keyed or anonymous traffic."""
    return ncbi.requests_per_second_with_key if keyed else ncbi.requests_per_second_without_key


class RateLimiter:
    """Evenly spaces calls so no more than ``rate_per_second`` start each second."""

    def __init__(
        self,
        rate_per_second: float,
        clock: MonotonicClock = time.monotonic,
        sleep: Sleeper = time.sleep,
    ) -> None:
        if rate_per_second <= 0:
            msg = "rate_per_second must be positive"
            raise ValueError(msg)
        self.min_interval = 1.0 / rate_per_second
        self._clock = clock
        self._sleep = sleep
        self._next_slot: float | None = None

    @classmethod
    def from_config(
        cls,
        ncbi: NCBIConfig,
        *,
        api_key: str | None,
        clock: MonotonicClock = time.monotonic,
        sleep: Sleeper = time.sleep,
    ) -> Self:
        """Build a limiter at the keyed or anonymous rate from ``[ncbi]`` config."""
        rate = requests_per_second(ncbi, keyed=has_api_key(api_key))
        return cls(rate, clock=clock, sleep=sleep)

    def acquire(self) -> float:
        """Block until the next slot is free; return how long we slept.

        The first call never waits. A caller that falls behind does not
        earn a burst: the next slot is measured from *now*, not from the
        missed slot.
        """
        now = self._clock()
        slot = now if self._next_slot is None else max(now, self._next_slot)
        wait = slot - now
        if wait > 0:
            self._sleep(wait)
        self._next_slot = slot + self.min_interval
        return wait
