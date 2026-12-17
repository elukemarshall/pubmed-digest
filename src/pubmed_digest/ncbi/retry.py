"""Bounded retry with exponential backoff and full jitter (ADR-0001).

NCBI answers bursts with HTTP 429 and occasionally fails with a 5xx, and
the network itself sometimes drops a connection or times out. Those are
*transient*: the same request will likely succeed a moment later.
Everything else (400, 404, a TLS certificate failure, a parse error) is
permanent and must surface immediately, never be retried.

Delay before retry ``n`` (0-based) is drawn uniformly from
``[0, min(max_delay, base_delay * 2**n)]`` ("full jitter"), so many
clients that fail together do not retry together. A server
``Retry-After`` header is a floor: we never retry sooner than asked.

Sleep and randomness are injected so tests run instantly and
deterministically.
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass

type Sleeper = Callable[[float], None]
type Uniform = Callable[[], float]

RETRYABLE_STATUS: frozenset[int] = frozenset({429, 500, 502, 503, 504})


class TransientHTTPError(Exception):
    """An HTTP failure carrying the status and any ``Retry-After`` value."""

    def __init__(self, status: int, retry_after: str | None = None) -> None:
        super().__init__(f"HTTP {status}")
        self.status = status
        self.retry_after = retry_after


class TransientNetworkError(Exception):
    """A request that never got an HTTP status: timeout, reset, DNS hiccup."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"network error: {reason}")
        self.reason = reason


def is_retryable(status: int) -> bool:
    """Return True for statuses worth retrying (429 and transient 5xx)."""
    return status in RETRYABLE_STATUS


def is_transient(err: Exception) -> bool:
    """Return True if ``err`` is worth retrying.

    Network errors always are. HTTP errors are only for retryable
    statuses. Anything else is permanent.
    """
    if isinstance(err, TransientHTTPError):
        return is_retryable(err.status)
    return isinstance(err, TransientNetworkError)


def parse_retry_after(value: str | None) -> float | None:
    """Parse a delta-seconds ``Retry-After`` header; None if absent or unusable.

    The HTTP-date form is deliberately unsupported (NCBI sends seconds).
    Negative values are treated as unusable.
    """
    if value is None:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    if seconds < 0 or seconds != seconds:  # reject negatives and NaN
        return None
    return seconds


@dataclass(frozen=True, slots=True)
class RetryPolicy:
    """How many attempts to make and how long backoff may grow."""

    max_attempts: int = 4
    base_delay: float = 0.5
    max_delay: float = 8.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            msg = "max_attempts must be >= 1"
            raise ValueError(msg)
        if self.base_delay <= 0:
            msg = "base_delay must be positive"
            raise ValueError(msg)
        if self.max_delay < self.base_delay:
            msg = "max_delay must be >= base_delay"
            raise ValueError(msg)


def backoff_delay(retry: int, policy: RetryPolicy, uniform: Uniform = random.random) -> float:
    """Return the full-jitter delay before 0-based ``retry``.

    ``uniform`` returns a float in ``[0, 1)``; the ceiling doubles per
    retry and is clamped to ``policy.max_delay``.
    """
    if retry < 0:
        msg = "retry must be >= 0"
        raise ValueError(msg)
    ceiling = min(policy.max_delay, policy.base_delay * 2**retry)
    return uniform() * ceiling


def call_with_retry[T](
    fn: Callable[[], T],
    policy: RetryPolicy,
    sleep: Sleeper = time.sleep,
    uniform: Uniform = random.random,
) -> T:
    """Call ``fn``, retrying transient failures up to ``policy.max_attempts`` total.

    Non-retryable statuses and any other exception propagate on the first
    failure. When attempts run out, the last transient error is raised.
    """
    retry = 0
    while True:
        try:
            return fn()
        except (TransientHTTPError, TransientNetworkError) as err:
            if not is_transient(err) or retry + 1 >= policy.max_attempts:
                raise
            delay = backoff_delay(retry, policy, uniform)
            retry_after = err.retry_after if isinstance(err, TransientHTTPError) else None
            floor = parse_retry_after(retry_after)
            if floor is not None:
                delay = max(delay, floor)
            sleep(delay)
            retry += 1
