"""Typed E-utilities calls: ESearch and ESummary through ``NCBIClient`` (SPEC steps 1-2).

This module is the seam between transport and parsing. ``NCBIClient.get``
returns raw body text; the parsers in ``esearch`` and ``models`` take decoded
JSON. The functions here build the query params, send them through the
client, decode the body, and hand it to the right parser, so a caller asks
for ``SearchResult`` or ``SummaryRecord`` and never touches JSON.

ESummary takes many PMIDs per request, but NCBI asks clients to switch to
POST beyond about 200 UIDs. ``fetch_summaries`` therefore sends PMIDs in
batches, so a 1,000-hit search stays a handful of small GET requests.
"""

from __future__ import annotations

import json
from itertools import batched
from typing import TYPE_CHECKING, Any

from .esearch import SearchResult, dedupe_preserving_order, parse_esearch
from .models import SummaryRecord, parse_esummary

if TYPE_CHECKING:
    from collections.abc import Sequence

    from .cache import ParamValue
    from .client import NCBIClient

PUBMED_DB = "pubmed"
ESUMMARY_BATCH_SIZE = 200


def esearch_params(term: str, *, retmax: int, retstart: int = 0) -> dict[str, ParamValue]:
    """Return ESearch params for one page of PubMed hits in relevance order.

    Raises:
        ValueError: if ``term`` is blank, ``retmax`` is below 1, or
            ``retstart`` is negative.
    """
    cleaned = term.strip()
    if not cleaned:
        msg = "search term must not be blank"
        raise ValueError(msg)
    if retmax < 1:
        msg = f"retmax must be >= 1, got {retmax}"
        raise ValueError(msg)
    if retstart < 0:
        msg = f"retstart must be >= 0, got {retstart}"
        raise ValueError(msg)
    return {
        "db": PUBMED_DB,
        "term": cleaned,
        "retmode": "json",
        "retmax": retmax,
        "retstart": retstart,
        "sort": "relevance",
    }


def esummary_params(pmids: Sequence[str]) -> dict[str, ParamValue]:
    """Return ESummary params for one batch of PMIDs.

    Raises:
        ValueError: if ``pmids`` is empty.
    """
    if not pmids:
        msg = "esummary needs at least one PMID"
        raise ValueError(msg)
    return {"db": PUBMED_DB, "id": list(pmids), "retmode": "json"}


def decode_json(body: str, endpoint: str) -> dict[str, Any]:
    """Decode an E-utilities JSON body into a dict.

    NCBI sometimes answers a JSON request with an HTML error page or an
    empty body, so both a parse failure and a non-object top level are
    reported as ``ValueError`` naming the endpoint.

    Raises:
        ValueError: if ``body`` is not JSON or its top level is not an object.
    """
    try:
        payload: Any = json.loads(body)
    except json.JSONDecodeError as exc:
        msg = f"{endpoint} response is not JSON: {exc.msg}"
        raise ValueError(msg) from exc
    if not isinstance(payload, dict):
        msg = f"{endpoint} response is not a JSON object"
        raise ValueError(msg)
    return payload  # pyright: ignore[reportUnknownVariableType]


def search_pubmed(
    client: NCBIClient,
    term: str,
    *,
    retmax: int,
    retstart: int = 0,
    use_cache: bool = True,
) -> SearchResult:
    """Run one ESearch page and return the typed result.

    Raises:
        ValueError: for invalid params, a non-JSON body, or an ESearch error.
    """
    params = esearch_params(term, retmax=retmax, retstart=retstart)
    body = client.get("esearch", params, use_cache=use_cache)
    return parse_esearch(decode_json(body, "esearch"))


def fetch_summaries(
    client: NCBIClient,
    pmids: Sequence[str],
    *,
    batch_size: int = ESUMMARY_BATCH_SIZE,
    use_cache: bool = True,
) -> list[SummaryRecord]:
    """Fetch ESummary records for ``pmids``, ``batch_size`` PMIDs per request.

    Duplicate PMIDs are dropped first (first position wins). Batches are
    requested in input order, and within a batch records follow NCBI's
    ``uids`` order. PMIDs NCBI cannot summarize are skipped by
    ``parse_esummary``. An empty ``pmids`` makes no request.

    Raises:
        ValueError: if ``batch_size`` is below 1, or a body is not valid JSON.
    """
    if batch_size < 1:
        msg = f"batch_size must be >= 1, got {batch_size}"
        raise ValueError(msg)
    unique = dedupe_preserving_order(list(pmids))
    records: list[SummaryRecord] = []
    for batch in batched(unique, batch_size):
        body = client.get("esummary", esummary_params(batch), use_cache=use_cache)
        records.extend(parse_esummary(decode_json(body, "esummary")))
    return records
