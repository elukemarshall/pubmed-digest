"""Retrieval pipeline: one query in, the ranked top-k abstracts out (ADR-0001).

This wires the first four boxes of the SPEC pipeline together::

    ESearch(query)        -> PMIDs, at most ``retmax``, in relevance order
    ESummary(PMIDs)       -> lightweight metadata records
    rank_hybrid(top_k)    -> the few papers worth reading
    EFetch(top_k PMIDs)   -> abstracts, in the ranker's order

Every stage already exists and is tested on its own (D06 to D15). This
module only decides the order, hands each stage's output to the next, and
keeps every intermediate result on ``RetrievalResult``. That lets the CLI
log ``esearch_count``, ``summary_count``, and ``fetch_count`` (ADR-0001,
action item 3) and show why a paper made the cut.

``today`` is a parameter rather than ``date.today()``, so the same query
and the same fixtures always give the same ranking.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

# D16: retrieve() needs search_pubmed, fetch_summaries, and fetch_abstracts from
# pubmed_digest.ncbi.eutils, and rank_hybrid from .combined. Import them here.
from .ranker import DEFAULT_HALF_LIFE_YEARS

if TYPE_CHECKING:
    from datetime import date

    from pubmed_digest.ncbi.client import NCBIClient
    from pubmed_digest.ncbi.efetch import AbstractRecord
    from pubmed_digest.ncbi.esearch import SearchResult
    from pubmed_digest.ncbi.models import SummaryRecord

    from .combined import SignalWeights

DEFAULT_RETMAX = 200
DEFAULT_TOP_K = 10


@dataclass(frozen=True)
class RetrievalResult:
    """What one retrieval run saw, stage by stage.

    ``summaries`` holds every ESummary record (NCBI can skip PMIDs it cannot
    summarize), ``ranked`` the top-k of those, best first, and ``abstracts``
    the EFetch records for ``ranked``, in the same order.
    """

    search: SearchResult
    summaries: tuple[SummaryRecord, ...]
    ranked: tuple[SummaryRecord, ...]
    abstracts: tuple[AbstractRecord, ...]

    @property
    def missing_pmids(self) -> list[str]:
        """Ranked PMIDs that EFetch returned nothing for, in ranked order."""
        raise NotImplementedError("D16: ranked PMIDs with no abstract, in ranked order")

    def stage_counts(self) -> dict[str, int]:
        """Return how many items each stage produced, for the structured log.

        ``esearch_count`` is PubMed's total hit count; ``esearch_returned`` is
        how many PMIDs this run actually asked ESummary about (at most
        ``retmax``).
        """
        raise NotImplementedError("D16: one count per stage, keys as in the docstring and tests")


def retrieve(
    client: NCBIClient,
    query: str,
    *,
    today: date,
    retmax: int = DEFAULT_RETMAX,
    top_k: int = DEFAULT_TOP_K,
    weights: SignalWeights | None = None,
    half_life_years: float = DEFAULT_HALF_LIFE_YEARS,
    use_cache: bool = True,
) -> RetrievalResult:
    """Run ESearch, ESummary, rank, and EFetch for ``query``.

    ESummary sees every PMID ESearch returned; EFetch sees only the ranked
    top ``top_k``. A query with fewer hits than ``top_k`` keeps them all, and
    a query with no hits makes a single ESearch request and returns an empty
    result. ``use_cache=False`` (the CLI's ``--no-cache``) applies to every
    request in the run.

    Raises:
        ValueError: if ``top_k`` is below 1 (checked before any request), or
            for anything ``search_pubmed``, ``fetch_summaries``, or
            ``fetch_abstracts`` rejects: a blank query, a bad ``retmax``, an
            ESearch error, or a body that does not parse.
    """
    raise NotImplementedError(
        "D16: validate top_k, then search -> summaries -> rank_hybrid -> fetch_abstracts"
    )
