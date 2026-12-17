"""Tests for the NCBI rate limiter (no real sleeping, no network)."""

from __future__ import annotations

import pytest

from pubmed_digest.config import load_runtime_config
from pubmed_digest.ncbi.rate_limit import RateLimiter, has_api_key, requests_per_second


class FakeTime:
    """A monotonic clock that only moves when someone sleeps or we advance it."""

    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_limiter(rate: float, fake: FakeTime) -> RateLimiter:
    return RateLimiter(rate, clock=fake.clock, sleep=fake.sleep)


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, False), ("", False), ("   ", False), ("abc123", True)],
)
def test_has_api_key(value: str | None, *, expected: bool) -> None:
    assert has_api_key(value) is expected


def test_requests_per_second_uses_config_values() -> None:
    ncbi = load_runtime_config().ncbi
    assert requests_per_second(ncbi, keyed=False) == 3
    assert requests_per_second(ncbi, keyed=True) == 10


@pytest.mark.parametrize("rate", [0, -1, -0.5])
def test_rejects_non_positive_rate(rate: float) -> None:
    with pytest.raises(ValueError, match="positive"):
        RateLimiter(rate)


def test_first_call_does_not_wait() -> None:
    fake = FakeTime()
    limiter = make_limiter(3, fake)
    assert limiter.acquire() == 0
    assert fake.sleeps == []


def test_back_to_back_calls_are_spaced_by_min_interval() -> None:
    fake = FakeTime()
    limiter = make_limiter(4, fake)
    waits = [limiter.acquire() for _ in range(5)]
    assert waits == pytest.approx([0, 0.25, 0.25, 0.25, 0.25])
    assert fake.now == pytest.approx(101.0)


def test_never_more_than_rate_calls_in_any_one_second_window() -> None:
    fake = FakeTime()
    limiter = make_limiter(3, fake)
    starts: list[float] = []
    for _ in range(10):
        limiter.acquire()
        starts.append(fake.now)
    for i, start in enumerate(starts):
        in_window = [t for t in starts[i:] if t < start + 1.0 - 1e-9]
        assert len(in_window) <= 3


def test_idle_caller_waits_only_for_remaining_gap() -> None:
    fake = FakeTime()
    limiter = make_limiter(2, fake)
    limiter.acquire()
    fake.now += 0.2
    assert limiter.acquire() == pytest.approx(0.3)


def test_idle_time_does_not_bank_a_burst() -> None:
    fake = FakeTime()
    limiter = make_limiter(2, fake)
    limiter.acquire()
    fake.now += 10.0
    assert limiter.acquire() == 0
    assert limiter.acquire() == pytest.approx(0.5)


def test_from_config_picks_keyed_rate() -> None:
    ncbi = load_runtime_config().ncbi
    fake = FakeTime()
    keyed = RateLimiter.from_config(ncbi, api_key="k", clock=fake.clock, sleep=fake.sleep)
    anon = RateLimiter.from_config(ncbi, api_key=" ", clock=fake.clock, sleep=fake.sleep)
    assert keyed.min_interval == pytest.approx(0.1)
    assert anon.min_interval == pytest.approx(1 / 3)
