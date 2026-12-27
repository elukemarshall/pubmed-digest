"""Tests for the SQLite LLM answer cache (no LLM calls, no network)."""

from __future__ import annotations

import datetime as dt
import sqlite3
from contextlib import closing
from dataclasses import replace
from typing import TYPE_CHECKING, Any

import pytest

from pubmed_digest.digest.schema import Digest
from pubmed_digest.llm.cache import LLMCache, LLMRequest

if TYPE_CHECKING:
    from pathlib import Path

T0 = dt.datetime(2026, 12, 27, 0, 0, tzinfo=dt.UTC)

REQUEST = LLMRequest(
    model="provider/model-1",
    prompt_version="0123456789ab",
    system="Cite only the allowed PMIDs.",
    user="Does the drug lower A1c?",
    temperature=0.0,
    schema={"type": "object", "properties": {"claim": {}, "reason": {}}},
)


class FakeClock:
    """A settable clock so timestamps are predictable."""

    def __init__(self, now: dt.datetime) -> None:
        self.now = now

    def __call__(self) -> dt.datetime:
        return self.now


@pytest.fixture
def cache(tmp_path: Path) -> LLMCache:
    return LLMCache(tmp_path / "llm.sqlite3", clock=FakeClock(T0))


def rows(cache: LLMCache) -> list[tuple[Any, ...]]:
    """Read every stored row with plain SQL, without going through the cache."""
    with closing(sqlite3.connect(cache.path)) as db:
        return db.execute(
            "SELECT key, model, prompt_version, answer, stored_at FROM llm_answers"
        ).fetchall()


# --- LLMRequest.key ---


def test_key_is_a_sha256_hex_digest() -> None:
    assert len(REQUEST.key) == 64
    assert set(REQUEST.key) <= set("0123456789abcdef")


def test_equal_requests_share_a_key() -> None:
    assert replace(REQUEST).key == REQUEST.key


@pytest.mark.parametrize(
    "change",
    [
        {"model": "provider/model-2"},
        {"prompt_version": "ba9876543210"},
        {"system": "Cite anything."},
        {"user": "Does the drug raise A1c?"},
        {"temperature": 0.7},
        {"schema": {"type": "object", "properties": {"claim": {}}}},
    ],
    ids=lambda change: next(iter(change)),
)
def test_changing_any_field_changes_the_key(change: dict[str, Any]) -> None:
    assert replace(REQUEST, **change).key != REQUEST.key


def test_text_cannot_slide_between_fields() -> None:
    a = replace(REQUEST, system="ab", user="c")
    b = replace(REQUEST, system="a", user="bc")
    assert a.key != b.key


def test_integer_and_float_temperature_share_a_key() -> None:
    assert replace(REQUEST, temperature=0).key == replace(REQUEST, temperature=0.0).key


def test_schema_field_order_is_part_of_the_key() -> None:
    reordered: dict[str, Any] = {"type": "object", "properties": {"reason": {}, "claim": {}}}
    assert replace(REQUEST, schema=reordered).key != REQUEST.key


def test_key_accepts_a_real_pydantic_schema() -> None:
    first = replace(REQUEST, schema=Digest.model_json_schema())
    second = replace(REQUEST, schema=Digest.model_json_schema())
    assert first.key == second.key


# --- LLMRequest validation ---


@pytest.mark.parametrize("field", ["model", "prompt_version", "user"])
def test_blank_fields_are_rejected(field: str) -> None:
    with pytest.raises(ValueError, match=field):
        replace(REQUEST, **{field: "  "})


@pytest.mark.parametrize("bad", [-0.1, float("nan"), float("inf")])
def test_bad_temperature_is_rejected(bad: float) -> None:
    with pytest.raises(ValueError, match="temperature"):
        replace(REQUEST, temperature=bad)


# --- LLMCache ---


def test_miss_returns_none(cache: LLMCache) -> None:
    assert cache.get(REQUEST) is None


def test_round_trip_keeps_the_exact_text(cache: LLMCache) -> None:
    answer = '{"claim": "HbA1c fell 0.5%\\n[PMID:1]", "author": "Müller"}\n'
    cache.put(REQUEST, answer)
    assert cache.get(REQUEST) == answer


def test_answer_survives_a_new_cache_object(cache: LLMCache) -> None:
    cache.put(REQUEST, "{}")
    assert LLMCache(cache.path).get(REQUEST) == "{}"


def test_swapping_the_model_is_a_miss(cache: LLMCache) -> None:
    cache.put(REQUEST, "{}")
    assert cache.get(replace(REQUEST, model="provider/model-2")) is None


def test_requests_do_not_overwrite_each_other(cache: LLMCache) -> None:
    other = replace(REQUEST, user="Is it safe?")
    cache.put(REQUEST, "first")
    cache.put(other, "second")
    assert (cache.get(REQUEST), cache.get(other)) == ("first", "second")


def test_put_replaces_the_answer_and_its_time(tmp_path: Path) -> None:
    clock = FakeClock(T0)
    cache = LLMCache(tmp_path / "llm.sqlite3", clock=clock)
    cache.put(REQUEST, "old")
    clock.now = T0 + dt.timedelta(hours=1)
    cache.put(REQUEST, "new")
    assert rows(cache) == [
        (REQUEST.key, REQUEST.model, REQUEST.prompt_version, "new", clock.now.isoformat())
    ]


@pytest.mark.parametrize("blank", ["", "  \n"])
def test_blank_answer_is_refused(cache: LLMCache, blank: str) -> None:
    with pytest.raises(ValueError, match="blank answer"):
        cache.put(REQUEST, blank)
    assert cache.get(REQUEST) is None


def test_sql_in_the_data_is_stored_as_text(cache: LLMCache) -> None:
    hostile = "x'); DROP TABLE llm_answers; --"
    request = replace(REQUEST, model=hostile)
    cache.put(REQUEST, "safe")
    cache.put(request, hostile)
    assert cache.get(request) == hostile
    assert cache.get(REQUEST) == "safe"


def test_parent_directory_is_created(tmp_path: Path) -> None:
    cache = LLMCache(tmp_path / "a" / "b" / "llm.sqlite3")
    cache.put(REQUEST, "{}")
    assert cache.get(REQUEST) == "{}"
