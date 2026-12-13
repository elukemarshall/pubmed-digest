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
    raise NotImplementedError("D09: True only for a non-None, non-blank key")


def requests_per_second(ncbi: NCBIConfig, *, keyed: bool) -> int:
    """Pick the configured NCBI ceiling for keyed or anonymous traffic."""
    raise NotImplementedError("D09: return the keyed or anonymous rate from ncbi")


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
        raise NotImplementedError("D09: reserve the next slot, sleep the gap, return it")
