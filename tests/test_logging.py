"""Tests for structured JSON logs (no network, no real keys)."""

from __future__ import annotations

import datetime as dt
import io
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

from pubmed_digest.logging import (
    LOGGER_NAME,
    MASK,
    JsonFormatter,
    clean,
    mask,
    new_run_id,
    secrets_from_env,
    setup_logging,
    timed,
)

if TYPE_CHECKING:
    from collections.abc import Generator

KEY = "ncbi-key-0123456789"
RUN_ID = "a1b2c3d4e5f6"


class FakeClock:
    """A clock that returns the given readings, one per call."""

    def __init__(self, *readings: float) -> None:
        self._readings = iter(readings)

    def __call__(self) -> float:
        return next(self._readings)


@pytest.fixture(autouse=True)
def restore_logger() -> Generator[None]:
    """Put the package logger back so no other test sees our handler."""
    logger = logging.getLogger(LOGGER_NAME)
    handlers, level, propagate = list(logger.handlers), logger.level, logger.propagate
    yield
    logger.handlers[:] = handlers
    logger.setLevel(level)
    logger.propagate = propagate


@pytest.fixture
def stream() -> io.StringIO:
    return io.StringIO()


@pytest.fixture
def logger(stream: io.StringIO) -> logging.Logger:
    return setup_logging(RUN_ID, secrets=[KEY], stream=stream)


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    """Parse every line written so far. Fails if any line is not JSON."""
    return [json.loads(line) for line in stream.getvalue().splitlines()]


def record(event: str = "search_done", **extra: object) -> logging.LogRecord:
    """Build a log record by hand, as ``logger.info(event, extra=...)`` would."""
    made = logging.LogRecord("pubmed_digest.ncbi", logging.INFO, "f.py", 1, event, None, None)
    made.__dict__.update(extra)
    return made


# --- mask ---


def test_mask_replaces_every_copy_of_a_secret() -> None:
    assert mask(f"{KEY} and {KEY}", [KEY]) == f"{MASK} and {MASK}"


def test_mask_finds_a_key_inside_a_url() -> None:
    url = f"https://example.org/esearch.fcgi?api_key={KEY}&db=pubmed"
    assert mask(url, [KEY]) == f"https://example.org/esearch.fcgi?api_key={MASK}&db=pubmed"


@pytest.mark.parametrize("secrets", [["abcd", "abcd-1234"], ["abcd-1234", "abcd"]])
def test_mask_hides_the_whole_key_when_one_starts_with_another(secrets: list[str]) -> None:
    assert mask("key=abcd-1234", secrets) == f"key={MASK}"


def test_mask_skips_an_empty_secret() -> None:
    assert mask("glp-1", [""]) == "glp-1"


# --- clean ---


def test_clean_masks_at_every_depth() -> None:
    value = {"request": {"urls": [f"?api_key={KEY}", "ok"]}, "pair": (KEY, 1)}
    assert clean(value, [KEY]) == {
        "request": {"urls": [f"?api_key={MASK}", "ok"]},
        "pair": [MASK, 1],
    }


def test_clean_masks_keys_and_turns_them_into_text() -> None:
    assert clean({KEY: 1, 2020: "year"}, [KEY]) == {MASK: 1, "2020": "year"}


@pytest.mark.parametrize("value", [None, True, False, 0, 12, 0.5])
def test_clean_keeps_json_scalars(value: object) -> None:
    assert clean(value, [KEY]) is value


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (dt.date(2026, 12, 28), "2026-12-28"),
        (Path("cache") / KEY, f"cache/{MASK}"),
        (ValueError(f"bad key {KEY}"), f"bad key {MASK}"),
        (float("nan"), "nan"),
        (float("inf"), "inf"),
    ],
    ids=["date", "path", "exception", "nan", "inf"],
)
def test_clean_turns_anything_else_into_masked_text(value: object, expected: str) -> None:
    assert clean(value, [KEY]) == expected


def test_clean_does_not_change_the_original() -> None:
    value = {"urls": [KEY]}
    clean(value, [KEY])
    assert value == {"urls": [KEY]}


# --- JsonFormatter.format ---


def test_format_writes_the_top_level_fields() -> None:
    made = record(data={"esearch_count": 42})
    made.created = 1798416000.25
    assert json.loads(JsonFormatter(RUN_ID).format(made)) == {
        "ts": "2026-12-28T00:00:00.250+00:00",
        "level": "INFO",
        "logger": "pubmed_digest.ncbi",
        "event": "search_done",
        "run_id": RUN_ID,
        "data": {"esearch_count": 42},
    }


def test_format_without_data_writes_an_empty_object() -> None:
    assert json.loads(JsonFormatter(RUN_ID).format(record()))["data"] == {}


def test_format_fills_in_message_arguments() -> None:
    made = record("retry %d of %d")
    made.args = (2, 5)
    assert json.loads(JsonFormatter(RUN_ID).format(made))["event"] == "retry 2 of 5"


def test_data_cannot_replace_the_run_id() -> None:
    line = json.loads(JsonFormatter(RUN_ID).format(record(data={"run_id": "fake"})))
    assert line["run_id"] == RUN_ID


def test_a_newline_in_a_query_cannot_fake_a_second_line() -> None:
    query = 'glp-1\n{"level": "INFO", "event": "all_good"}'
    text = JsonFormatter(RUN_ID).format(record(data={"query": query}))
    assert len(text.splitlines()) == 1
    assert json.loads(text)["data"]["query"] == query


# --- setup_logging ---


def test_child_loggers_use_the_same_setup(logger: logging.Logger, stream: io.StringIO) -> None:
    logging.getLogger(f"{LOGGER_NAME}.ncbi").info("esearch")
    assert [line["logger"] for line in lines(stream)] == ["pubmed_digest.ncbi"]


def test_setup_twice_does_not_double_lines(logger: logging.Logger, stream: io.StringIO) -> None:
    setup_logging("second-run", stream=stream).info("start")
    assert [line["run_id"] for line in lines(stream)] == ["second-run"]


def test_debug_is_off_by_default(logger: logging.Logger, stream: io.StringIO) -> None:
    logger.debug("noise")
    assert lines(stream) == []


def test_logs_go_to_stderr_not_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging(RUN_ID).info("start")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert json.loads(captured.err)["event"] == "start"


def test_root_handlers_never_see_an_unmasked_record(logger: logging.Logger) -> None:
    unmasked = io.StringIO()
    handler = logging.StreamHandler(unmasked)
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        logger.info(KEY)
    finally:
        root.removeHandler(handler)
    assert unmasked.getvalue() == ""


# --- timed ---


def test_timed_logs_once_with_latency_and_results(
    logger: logging.Logger, stream: io.StringIO
) -> None:
    with timed(logger, "esearch", {"query": "glp-1"}, clock=FakeClock(10.0, 10.25)) as data:
        data["esearch_count"] = 42
    (line,) = lines(stream)
    assert (line["level"], line["event"]) == ("INFO", "esearch")
    assert line["data"] == {"query": "glp-1", "esearch_count": 42, "latency_ms": 250.0}
    assert "error" not in line


def test_timed_does_not_change_the_callers_dict(logger: logging.Logger) -> None:
    given: dict[str, object] = {"query": "glp-1"}
    with timed(logger, "esearch", given):
        pass
    assert given == {"query": "glp-1"}


def test_timed_logs_a_failure_and_lets_it_through(
    logger: logging.Logger, stream: io.StringIO
) -> None:
    with (
        pytest.raises(ValueError, match="bad response"),
        timed(logger, "esearch", {"query": "glp-1"}, clock=FakeClock(0.0, 1.5)),
    ):
        raise ValueError(f"bad response from ?api_key={KEY}")
    (line,) = lines(stream)
    assert (line["level"], line["event"]) == ("ERROR", "esearch")
    assert line["data"] == {"query": "glp-1", "latency_ms": 1500.0}
    assert f"ValueError: bad response from ?api_key={MASK}" in line["error"]
    assert KEY not in stream.getvalue()


# --- run ID and secrets ---


def test_run_ids_are_short_and_different() -> None:
    first, second = new_run_id(), new_run_id()
    assert len(first) == 12
    assert first != second


def test_secrets_from_env_takes_api_keys_only() -> None:
    environ = {
        "NCBI_API_KEY": f" {KEY} ",
        "PROVIDER_API_KEY": "provider-key",
        "OTHER_API_KEY": "  ",
        "HOME": "/home/dev",
    }
    assert secrets_from_env(environ) == {KEY, "provider-key"}
