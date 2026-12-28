"""Structured logs: one JSON object per line, with API keys masked (SPEC §8).

A run writes events, not sentences. Each line has the same top-level keys
(``ts``, ``level``, ``logger``, ``event``, ``run_id``, ``data``), so ``jq`` can
filter a run by ID or add up its latency. Everything specific to one event
goes under ``data``, where it can never collide with ours.

Two rules keep the log safe to share:

- **Mask last, mask everything.** API keys are masked when the line is built,
  not where the event is logged. A key inside a URL or a traceback is caught
  even when the caller never thought about it.
- **One event, one line.** JSON escapes newlines, so a query that contains one
  cannot fake a second log entry.

Logs go to stderr. Stdout belongs to the digest itself.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import time
import uuid
from collections.abc import Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING, TextIO, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Generator

LOGGER_NAME = "pubmed_digest"
MASK = "[redacted]"
SECRET_ENV_SUFFIX = "_API_KEY"


def new_run_id() -> str:
    """Return a short random ID that ties together every line of one run."""
    return uuid.uuid4().hex[:12]


def secrets_from_env(environ: Mapping[str, str]) -> frozenset[str]:
    """Return the value of every ``*_API_KEY`` variable, stripped, without blanks."""
    values = (value.strip() for name, value in environ.items() if name.endswith(SECRET_ENV_SUFFIX))
    return frozenset(value for value in values if value)


def mask(text: str, secrets: Collection[str]) -> str:
    """Return ``text`` with every secret replaced by :data:`MASK`.

    Longer secrets go first, so one key that starts with another is masked
    whole. Empty secrets are skipped.
    """
    for secret in sorted(secrets, key=len, reverse=True):
        if secret:
            text = text.replace(secret, MASK)
    return text


def clean(value: object, secrets: Collection[str]) -> object:
    """Return a JSON-ready copy of ``value`` with secrets masked at every depth.

    Mappings and lists are walked, keys included. ``None``, booleans, and
    finite numbers pass through. Anything JSON has no form for (a date, a
    path, an exception, ``nan``) becomes masked text, so logging an odd value
    never fails and never leaks. ``value`` itself is not changed.
    """
    if isinstance(value, str):
        return mask(value, secrets)
    if isinstance(value, Mapping):
        items = cast("Mapping[object, object]", value).items()
        return {mask(str(key), secrets): clean(item, secrets) for key, item in items}
    if isinstance(value, list | tuple):
        return [clean(item, secrets) for item in cast("list[object]", value)]
    if value is None or isinstance(value, int):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    return mask(str(value), secrets)


class JsonFormatter(logging.Formatter):
    """Format each log record as one line of JSON."""

    def __init__(self, run_id: str, secrets: Collection[str] = ()) -> None:
        super().__init__()
        self._run_id = run_id
        self._secrets = frozenset(secrets)

    def format(self, record: logging.LogRecord) -> str:
        """Return ``record`` as a single JSON line with secrets masked.

        ``data`` is whatever the caller passed as ``extra={"data": {...}}``, or
        ``{}``. ``error`` holds the traceback and appears only when there is one.
        """
        line: dict[str, object] = {
            "ts": dt.datetime.fromtimestamp(record.created, tz=dt.UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "run_id": self._run_id,
            "data": getattr(record, "data", {}),
        }
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(clean(line, self._secrets))


def setup_logging(
    run_id: str,
    *,
    secrets: Collection[str] = (),
    stream: TextIO | None = None,
    level: int = logging.INFO,
) -> logging.Logger:
    """Send the package's logs to ``stream`` (stderr by default) as JSON lines.

    Calling it again replaces the earlier setup, so lines never double up.
    ``propagate`` is off because a handler on the root logger would print the
    same record again without the mask.
    """
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter(run_id, secrets))
    logger = logging.getLogger(LOGGER_NAME)
    for old in list(logger.handlers):
        logger.removeHandler(old)
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False
    return logger


@contextmanager
def timed(
    logger: logging.Logger,
    event: str,
    data: Mapping[str, object] | None = None,
    *,
    clock: Callable[[], float] = time.perf_counter,
) -> Generator[dict[str, object]]:
    """Log ``event`` once when the block ends, with ``latency_ms`` in its data.

    Yields a dict that starts as a copy of ``data``; add results to it inside
    the block. If the block raises, the event is logged at ERROR with the
    traceback, and the exception carries on to the caller::

        with timed(logger, "esearch", {"query": query}) as data:
            result = search_pubmed(client, query, retmax=200)
            data["esearch_count"] = len(result.pmids)
    """
    fields = dict(data or {})
    start = clock()
    try:
        yield fields
    except Exception:
        fields["latency_ms"] = elapsed_ms(start, clock())
        logger.exception(event, extra={"data": fields})
        raise
    fields["latency_ms"] = elapsed_ms(start, clock())
    logger.info(event, extra={"data": fields})


def elapsed_ms(start: float, end: float) -> float:
    """Return the time between two clock readings in milliseconds, to 0.1 ms."""
    return round((end - start) * 1000, 1)
