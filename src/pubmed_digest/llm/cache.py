"""On-disk SQLite cache for LLM answers (ADR-0003 "Caching").

An identical call is paid for once. The key covers everything that can change
an answer: the exact model ID, the prompt version and text, the temperature,
and the output schema. Swap the model or edit the prompt and the key changes,
so old answers stop matching and nothing has to be deleted by hand.

There is no TTL. A PubMed search goes stale because PubMed grows; the answer to
a fixed question from a pinned model does not. The file holds answers and
hashes, never the prompt text, and no API key belongs in an :class:`LLMRequest`.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from pathlib import Path

    type Clock = Callable[[], dt.datetime]

CREATE_TABLE = """
CREATE TABLE IF NOT EXISTS llm_answers (
    key TEXT PRIMARY KEY,
    model TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    answer TEXT NOT NULL,
    stored_at TEXT NOT NULL
)
"""


def utc_now() -> dt.datetime:
    """Return the current timezone-aware UTC time."""
    return dt.datetime.now(dt.UTC)


@dataclass(frozen=True, slots=True)
class LLMRequest:
    """Everything that decides what an LLM call can answer.

    ``schema`` is the JSON Schema the answer must follow, for example
    ``Digest.model_json_schema()``.
    """

    model: str
    prompt_version: str
    system: str
    user: str
    temperature: float
    schema: dict[str, Any]

    def __post_init__(self) -> None:
        """Reject a request that could not be a real call."""
        for name in ("model", "prompt_version", "user"):
            if not getattr(self, name).strip():
                msg = f"{name} must not be blank"
                raise ValueError(msg)
        if not (math.isfinite(self.temperature) and self.temperature >= 0):
            msg = f"temperature must be a number >= 0, got {self.temperature}"
            raise ValueError(msg)

    @property
    def key(self) -> str:
        """Return the SHA-256 hex digest that names this call.

        The fields are written as one JSON list before hashing, so text cannot
        slide from one field into the next and keep the same key. ``0`` and
        ``0.0`` are the same temperature. The schema keeps its own field order:
        a model writes its answer in that order, so reordering the fields can
        change what it says.
        """
        material = json.dumps(
            [
                self.model,
                self.prompt_version,
                self.system,
                self.user,
                float(self.temperature),
                self.schema,
            ]
        )
        return hashlib.sha256(material.encode("utf-8")).hexdigest()


class LLMCache:
    """A SQLite file holding one answer per :attr:`LLMRequest.key`."""

    def __init__(self, path: Path, clock: Clock = utc_now) -> None:
        self.path = path
        self._clock = clock

    @contextmanager
    def _open(self) -> Generator[sqlite3.Connection]:
        """Open the database, commit if the block succeeds, and always close it.

        ``with connection:`` only commits or rolls back. ``closing`` is what
        closes the file.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(CREATE_TABLE)
            yield db

    def get(self, request: LLMRequest) -> str | None:
        """Return the stored answer for ``request``, or ``None`` on a miss."""
        with self._open() as db:
            row = db.execute(
                "SELECT answer FROM llm_answers WHERE key = ?", (request.key,)
            ).fetchone()
        return None if row is None else row[0]

    def put(self, request: LLMRequest, answer: str) -> None:
        """Store ``answer`` for ``request``, replacing any earlier one.

        Raises:
            ValueError: if ``answer`` is blank. An empty reply is a failed
                call, and caching it would repeat the failure on every run.
        """
        if not answer.strip():
            msg = "refusing to cache a blank answer"
            raise ValueError(msg)
        with self._open() as db:
            db.execute(
                """
                INSERT INTO llm_answers (key, model, prompt_version, answer, stored_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT (key) DO UPDATE SET
                    answer = excluded.answer,
                    stored_at = excluded.stored_at
                """,
                (
                    request.key,
                    request.model,
                    request.prompt_version,
                    answer,
                    self._clock().isoformat(),
                ),
            )
