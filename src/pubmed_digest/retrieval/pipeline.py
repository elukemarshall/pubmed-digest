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

from pubmed_digest.ncbi.eutils import fetch_abstracts, fetch_summaries, search_pubmed

from .combined import rank_hybrid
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
        fetched = {record.pmid for record in self.abstracts}
        return [record.pmid for record in self.ranked if record.pmid not in fetched]

    def stage_counts(self) -> dict[str, int]:
        """Return how many items each stage produced, for the structured log.

        ``esearch_count`` is PubMed's total hit count; ``esearch_returned`` is
        how many PMIDs this run actually asked ESummary about (at most
        ``retmax``).
        """
        return {
            "esearch_count": self.search.count,
            "esearch_returned": len(self.search.pmids),
            "summary_count": len(self.summaries),
            "ranked_count": len(self.ranked),
            "fetch_count": len(self.abstracts),
        }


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
    if top_k < 1:
        msg = f"top_k must be >= 1, got {top_k}"
        raise ValueError(msg)

    search = search_pubmed(client, query, retmax=retmax, use_cache=use_cache)
    summaries = fetch_summaries(client, search.pmids, use_cache=use_cache)
    ranked = rank_hybrid(
        summaries,
        today=today,
        weights=weights,
        half_life_years=half_life_years,
        top_k=top_k,
    )
    abstracts = fetch_abstracts(client, [record.pmid for record in ranked], use_cache=use_cache)
    return RetrievalResult(
        search=search,
        summaries=tuple(summaries),
        ranked=tuple(ranked),
        abstracts=tuple(abstracts),
    )
