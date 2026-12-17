"""Tests for NCBI retry with backoff and jitter (no network, no real sleep)."""

from __future__ import annotations

import pytest

from pubmed_digest.ncbi.retry import (
    RetryPolicy,
    TransientHTTPError,
    TransientNetworkError,
    backoff_delay,
    call_with_retry,
    is_retryable,
    is_transient,
    parse_retry_after,
)


class Recorder:
    """Records requested sleeps instead of sleeping."""

    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


class Flaky:
    """Raises the queued errors in order, then returns ``value``."""

    def __init__(self, errors: list[Exception], value: str = "ok") -> None:
        self.errors = list(errors)
        self.value = value
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return self.value


def half() -> float:
    return 0.5


@pytest.mark.parametrize("status", [429, 500, 502, 503, 504])
def test_transient_statuses_are_retryable(status: int) -> None:
    assert is_retryable(status)


@pytest.mark.parametrize("status", [200, 400, 401, 403, 404, 501])
def test_permanent_statuses_are_not_retryable(status: int) -> None:
    assert not is_retryable(status)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("3", 3.0),
        (" 1.5 ", 1.5),
        ("0", 0.0),
        ("-1", None),
        ("soon", None),
        ("Wed, 21 Oct 2026 07:28:00 GMT", None),
        ("nan", None),
    ],
)
def test_parse_retry_after(raw: str | None, expected: float | None) -> None:
    assert parse_retry_after(raw) == expected


@pytest.mark.parametrize(
    "kwargs",
    [{"max_attempts": 0}, {"base_delay": 0.0}, {"base_delay": 2.0, "max_delay": 1.0}],
)
def test_policy_rejects_bad_values(kwargs: dict[str, float]) -> None:
    with pytest.raises(ValueError):
        RetryPolicy(**kwargs)  # type: ignore[arg-type]


def test_backoff_ceiling_doubles_then_clamps() -> None:
    policy = RetryPolicy(base_delay=0.5, max_delay=3.0)
    ceilings = [backoff_delay(n, policy, lambda: 1.0) for n in range(5)]
    assert ceilings == [0.5, 1.0, 2.0, 3.0, 3.0]


def test_backoff_is_jittered_by_uniform() -> None:
    policy = RetryPolicy(base_delay=1.0, max_delay=8.0)
    assert backoff_delay(2, policy, half) == 2.0
    assert backoff_delay(2, policy, lambda: 0.0) == 0.0


def test_backoff_rejects_negative_retry() -> None:
    with pytest.raises(ValueError):
        backoff_delay(-1, RetryPolicy())


def test_success_first_try_never_sleeps() -> None:
    sleep = Recorder()
    fn = Flaky([])
    assert call_with_retry(fn, RetryPolicy(), sleep=sleep, uniform=half) == "ok"
    assert fn.calls == 1
    assert sleep.calls == []


def test_retries_transient_then_succeeds() -> None:
    sleep = Recorder()
    fn = Flaky([TransientHTTPError(429), TransientHTTPError(503)])
    policy = RetryPolicy(max_attempts=4, base_delay=1.0, max_delay=8.0)
    assert call_with_retry(fn, policy, sleep=sleep, uniform=half) == "ok"
    assert fn.calls == 3
    assert sleep.calls == [0.5, 1.0]


def test_gives_up_after_max_attempts_and_reraises_last_error() -> None:
    sleep = Recorder()
    fn = Flaky([TransientHTTPError(500), TransientHTTPError(502), TransientHTTPError(503)])
    with pytest.raises(TransientHTTPError) as info:
        call_with_retry(fn, RetryPolicy(max_attempts=3), sleep=sleep, uniform=half)
    assert info.value.status == 503
    assert fn.calls == 3
    assert len(sleep.calls) == 2


def test_permanent_status_is_not_retried() -> None:
    sleep = Recorder()
    fn = Flaky([TransientHTTPError(404)])
    with pytest.raises(TransientHTTPError):
        call_with_retry(fn, RetryPolicy(), sleep=sleep, uniform=half)
    assert fn.calls == 1
    assert sleep.calls == []


def test_other_exceptions_propagate_immediately() -> None:
    sleep = Recorder()
    fn = Flaky([KeyError("parse")])
    with pytest.raises(KeyError):
        call_with_retry(fn, RetryPolicy(), sleep=sleep, uniform=half)
    assert fn.calls == 1


def test_retry_after_is_a_floor() -> None:
    sleep = Recorder()
    fn = Flaky([TransientHTTPError(429, retry_after="5")])
    call_with_retry(fn, RetryPolicy(base_delay=1.0), sleep=sleep, uniform=half)
    assert sleep.calls == [5.0]


def test_retry_after_smaller_than_backoff_is_ignored() -> None:
    sleep = Recorder()
    fn = Flaky([TransientHTTPError(503, retry_after="0")])
    call_with_retry(fn, RetryPolicy(base_delay=2.0), sleep=sleep, uniform=half)
    assert sleep.calls == [1.0]


def test_single_attempt_policy_never_retries() -> None:
    sleep = Recorder()
    fn = Flaky([TransientHTTPError(429)])
    with pytest.raises(TransientHTTPError):
        call_with_retry(fn, RetryPolicy(max_attempts=1), sleep=sleep)
    assert fn.calls == 1
    assert sleep.calls == []


# --- network errors ---------------------------------------------------------


def test_network_error_message_names_reason() -> None:
    err = TransientNetworkError("TimeoutError")
    assert err.reason == "TimeoutError"
    assert str(err) == "network error: TimeoutError"


@pytest.mark.parametrize(
    ("err", "expected"),
    [
        (TransientNetworkError("ConnectionResetError"), True),
        (TransientHTTPError(429), True),
        (TransientHTTPError(503), True),
        (TransientHTTPError(404), False),
        (KeyError("parse"), False),
        (TimeoutError(), False),
    ],
)
def test_is_transient(err: Exception, expected: bool) -> None:
    assert is_transient(err) is expected


def test_network_errors_are_retried_then_succeed() -> None:
    sleep = Recorder()
    fn = Flaky([TransientNetworkError("TimeoutError"), TransientNetworkError("gaierror")])
    assert call_with_retry(fn, RetryPolicy(base_delay=1.0), sleep=sleep, uniform=half) == "ok"
    assert fn.calls == 3
    assert sleep.calls == [0.5, 1.0]


def test_network_errors_exhaust_attempts_and_reraise_last() -> None:
    sleep = Recorder()
    last = TransientNetworkError("ConnectionResetError")
    fn = Flaky([TransientNetworkError("TimeoutError"), last])
    with pytest.raises(TransientNetworkError) as info:
        call_with_retry(fn, RetryPolicy(max_attempts=2), sleep=sleep, uniform=half)
    assert info.value is last
    assert len(sleep.calls) == 1


def test_mixed_http_and_network_errors_share_the_attempt_budget() -> None:
    sleep = Recorder()
    fn = Flaky([TransientHTTPError(503), TransientNetworkError("TimeoutError")])
    with pytest.raises(TransientNetworkError):
        call_with_retry(fn, RetryPolicy(max_attempts=2), sleep=sleep, uniform=half)
    assert fn.calls == 2


def test_network_error_backoff_has_no_retry_after_floor() -> None:
    sleep = Recorder()
    fn = Flaky([TransientNetworkError("TimeoutError")])
    call_with_retry(fn, RetryPolicy(base_delay=4.0), sleep=sleep, uniform=lambda: 0.0)
    assert sleep.calls == [0.0]
