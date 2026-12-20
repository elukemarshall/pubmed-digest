"""Tests for the retrieval pipeline: ESearch -> ESummary -> rank -> EFetch (offline fake)."""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from pubmed_digest.ncbi.cache import ParamValue, ResponseCache
from pubmed_digest.ncbi.client import NCBIClient, endpoint_url
from pubmed_digest.ncbi.rate_limit import RateLimiter
from pubmed_digest.ncbi.retry import RetryPolicy
from pubmed_digest.retrieval import RetrievalResult, SignalWeights, rank_hybrid, retrieve

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

TODAY = dt.date(2026, 12, 20)
ESEARCH_URL = endpoint_url("esearch")
ESUMMARY_URL = endpoint_url("esummary")
EFETCH_URL = endpoint_url("efetch")
ENDPOINT_NAMES = {ESEARCH_URL: "esearch", ESUMMARY_URL: "esummary", EFETCH_URL: "efetch"}


@dataclass(frozen=True)
class Paper:
    pmid: str
    sortpubdate: str
    pub_type: str


# ESearch relevance order. Recency and evidence type disagree on purpose, so
# changing the weights or the half-life visibly changes the ranking.
PAPERS = (
    Paper("30000001", "2010/01/01 00:00", "Case Reports"),  # old and weak
    Paper("30000002", "2026/06/01 00:00", "Meta-Analysis"),  # recent and strong
    Paper("30000003", "2012/01/01 00:00", "Randomized Controlled Trial"),  # old but strong
    Paper("30000004", "2026/12/01 00:00", "Journal Article"),  # newest but weak
    Paper("30000005", "2026/11/01 00:00", "Retracted Publication"),  # vetoed
)
DEFAULT_TOP_3 = ["30000002", "30000004", "30000003"]


class FakePubMed:
    """Answers ESearch, ESummary, and EFetch from ``papers`` and records every call.

    ESearch honours ``retmax`` and reports ``total`` hits (default: all papers).
    ESummary marks PMIDs in ``unsummarized`` with an error entry. EFetch skips
    PMIDs in ``efetch_drops`` and answers in *reverse* order, the way NCBI is
    allowed to, so ranked order has to be restored by the pipeline.
    """

    def __init__(
        self,
        papers: Sequence[Paper] = PAPERS,
        *,
        total: int | None = None,
        unsummarized: frozenset[str] = frozenset(),
        efetch_drops: frozenset[str] = frozenset(),
    ) -> None:
        self.papers = {paper.pmid: paper for paper in papers}
        self.order = [paper.pmid for paper in papers]
        self.total = len(self.order) if total is None else total
        self.unsummarized = unsummarized
        self.efetch_drops = efetch_drops
        self.calls: list[tuple[str, dict[str, ParamValue]]] = []

    def __call__(self, url: str, params: dict[str, ParamValue]) -> str:
        self.calls.append((url, params))
        if url == ESEARCH_URL:
            return self.esearch(params)
        if url == ESUMMARY_URL:
            return self.esummary(params)
        if url == EFETCH_URL:
            return self.efetch(params)
        msg = f"unexpected url {url}"
        raise AssertionError(msg)

    def esearch(self, params: dict[str, ParamValue]) -> str:
        retmax = params["retmax"]
        assert isinstance(retmax, int)
        idlist = self.order[:retmax]
        return json.dumps(
            {"esearchresult": {"count": str(self.total), "retstart": "0", "idlist": idlist}}
        )

    def esummary(self, params: dict[str, ParamValue]) -> str:
        uids = ids_of(params)
        result: dict[str, Any] = {"uids": uids}
        for uid in uids:
            if uid in self.unsummarized:
                result[uid] = {"uid": uid, "error": "cannot get document summary"}
                continue
            paper = self.papers[uid]
            result[uid] = {
                "uid": uid,
                "sortpubdate": paper.sortpubdate,
                "source": "Synthetic J",
                "title": f"Synthetic paper {uid}",
                "authors": [],
                "pubtype": [paper.pub_type],
            }
        return json.dumps({"result": result})

    def efetch(self, params: dict[str, ParamValue]) -> str:
        pmids = [pmid for pmid in ids_of(params) if pmid not in self.efetch_drops]
        articles = "".join(
            f"<PubmedArticle><MedlineCitation><PMID>{pmid}</PMID><Article>"
            f"<ArticleTitle>Synthetic paper {pmid}</ArticleTitle>"
            f"<Abstract><AbstractText>Abstract {pmid}.</AbstractText></Abstract>"
            f"</Article></MedlineCitation></PubmedArticle>"
            for pmid in reversed(pmids)
        )
        return f"<PubmedArticleSet>{articles}</PubmedArticleSet>"

    def endpoints(self) -> list[str]:
        return [ENDPOINT_NAMES[url] for url, _params in self.calls]

    def ids_sent_to(self, endpoint: str) -> list[str]:
        url = endpoint_url(endpoint)
        return [
            pmid for call_url, params in self.calls if call_url == url for pmid in ids_of(params)
        ]


def ids_of(params: dict[str, ParamValue]) -> list[str]:
    ids = params["id"]
    assert isinstance(ids, list)
    return [str(pmid) for pmid in ids]


def make_client(transport: FakePubMed, cache: ResponseCache | None = None) -> NCBIClient:
    limiter = RateLimiter(3, clock=lambda: 0.0, sleep=lambda _s: None)
    return NCBIClient(
        transport,
        limiter,
        RetryPolicy(max_attempts=1),
        cache,
        sleep=lambda _s: None,
        uniform=lambda: 0.5,
    )


def pmids(records: Sequence[Any]) -> list[str]:
    return [record.pmid for record in records]


# --- stage order and what each stage is sent ----------------------------------


def test_retrieve_calls_esearch_then_esummary_then_efetch() -> None:
    fake = FakePubMed()
    retrieve(make_client(fake), "glp-1 cardiovascular", today=TODAY, top_k=3)
    assert fake.endpoints() == ["esearch", "esummary", "efetch"]


def test_retrieve_sends_query_and_retmax_to_esearch() -> None:
    fake = FakePubMed()
    retrieve(make_client(fake), "  glp-1 cardiovascular ", today=TODAY, retmax=4, top_k=3)
    _url, params = fake.calls[0]
    assert params["term"] == "glp-1 cardiovascular"
    assert params["retmax"] == 4


def test_retrieve_summarizes_every_search_hit() -> None:
    fake = FakePubMed()
    result = retrieve(make_client(fake), "q", today=TODAY, top_k=2)
    assert fake.ids_sent_to("esummary") == [paper.pmid for paper in PAPERS]
    assert pmids(result.summaries) == [paper.pmid for paper in PAPERS]


def test_retrieve_fetches_only_the_ranked_top_k() -> None:
    fake = FakePubMed()
    retrieve(make_client(fake), "q", today=TODAY, top_k=3)
    assert fake.ids_sent_to("efetch") == DEFAULT_TOP_3


# --- ranking -----------------------------------------------------------------


def test_retrieve_ranks_with_the_hybrid_score() -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=3)
    assert pmids(result.ranked) == DEFAULT_TOP_3


def test_retrieve_ranking_matches_rank_hybrid_on_its_own_summaries() -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=3)
    assert list(result.ranked) == rank_hybrid(result.summaries, today=TODAY, top_k=3)


def test_retrieve_returns_abstracts_in_ranked_order_not_ncbi_order() -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=3)
    assert pmids(result.abstracts) == DEFAULT_TOP_3
    assert result.abstracts[0].abstract_text == "Abstract 30000002."


@pytest.mark.parametrize(
    ("weights", "expected"),
    [
        (SignalWeights(recency=1, pub_type=0), ["30000004", "30000002", "30000003"]),
        (SignalWeights(recency=0, pub_type=1), ["30000002", "30000003", "30000004"]),
    ],
)
def test_retrieve_passes_weights_to_the_ranker(weights: SignalWeights, expected: list[str]) -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=3, weights=weights)
    assert pmids(result.ranked) == expected


def test_retrieve_passes_half_life_to_the_ranker() -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=3, half_life_years=0.1)
    assert pmids(result.ranked) == ["30000004", "30000002", "30000003"]


def test_retrieve_never_ranks_a_retracted_paper_above_others() -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=5)
    assert result.ranked[-1].pmid == "30000005"


# --- edge cases ----------------------------------------------------------------


def test_retrieve_keeps_every_hit_when_there_are_fewer_than_top_k() -> None:
    fake = FakePubMed(PAPERS[:2])
    result = retrieve(make_client(fake), "q", today=TODAY, top_k=10)
    assert pmids(result.ranked) == ["30000002", "30000001"]
    assert fake.ids_sent_to("efetch") == ["30000002", "30000001"]


def test_retrieve_with_no_hits_makes_only_the_esearch_request() -> None:
    fake = FakePubMed(())
    result = retrieve(make_client(fake), "q", today=TODAY)
    assert fake.endpoints() == ["esearch"]
    assert result.summaries == ()
    assert result.ranked == ()
    assert result.abstracts == ()


@pytest.mark.parametrize("top_k", [0, -3])
def test_retrieve_rejects_top_k_below_one_before_any_request(top_k: int) -> None:
    fake = FakePubMed()
    with pytest.raises(ValueError, match="top_k must be >= 1"):
        retrieve(make_client(fake), "q", today=TODAY, top_k=top_k)
    assert fake.calls == []


def test_retrieve_rejects_a_blank_query_before_any_request() -> None:
    fake = FakePubMed()
    with pytest.raises(ValueError, match="blank"):
        retrieve(make_client(fake), "   ", today=TODAY)
    assert fake.calls == []


def test_retrieve_skips_pmids_esummary_cannot_summarize() -> None:
    fake = FakePubMed(unsummarized=frozenset({"30000002"}))
    result = retrieve(make_client(fake), "q", today=TODAY, top_k=3)
    assert "30000002" not in pmids(result.summaries)
    assert "30000002" not in fake.ids_sent_to("efetch")
    assert pmids(result.ranked) == ["30000004", "30000003", "30000001"]


# --- missing_pmids and stage_counts -------------------------------------------


def test_missing_pmids_lists_ranked_pmids_efetch_did_not_return() -> None:
    fake = FakePubMed(efetch_drops=frozenset({"30000004"}))
    result = retrieve(make_client(fake), "q", today=TODAY, top_k=3)
    assert pmids(result.abstracts) == ["30000002", "30000003"]
    assert result.missing_pmids == ["30000004"]


def test_missing_pmids_is_empty_when_every_ranked_paper_was_fetched() -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=3)
    assert result.missing_pmids == []


def test_stage_counts_reports_each_stage() -> None:
    fake = FakePubMed(
        total=57,
        unsummarized=frozenset({"30000003"}),
        efetch_drops=frozenset({"30000004"}),
    )
    result = retrieve(make_client(fake), "q", today=TODAY, retmax=4, top_k=2)
    assert result.stage_counts() == {
        "esearch_count": 57,
        "esearch_returned": 4,
        "summary_count": 3,
        "ranked_count": 2,
        "fetch_count": 1,
    }


def test_stage_counts_for_a_query_with_no_hits_are_all_zero() -> None:
    result = retrieve(make_client(FakePubMed(())), "q", today=TODAY)
    assert set(result.stage_counts().values()) == {0}


# --- caching and immutability ---------------------------------------------------


def test_use_cache_false_skips_the_cache_for_every_stage(tmp_path: Path) -> None:
    fake = FakePubMed()
    client = make_client(fake, ResponseCache(tmp_path, ttl_hours=1))

    retrieve(client, "q", today=TODAY, top_k=3)
    assert len(fake.calls) == 3

    retrieve(client, "q", today=TODAY, top_k=3)
    assert len(fake.calls) == 3, "second run should be served from the cache"

    retrieve(client, "q", today=TODAY, top_k=3, use_cache=False)
    assert len(fake.calls) == 6


def test_retrieval_result_is_frozen() -> None:
    result = retrieve(make_client(FakePubMed()), "q", today=TODAY, top_k=3)
    assert isinstance(result, RetrievalResult)
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.ranked = ()  # type: ignore[misc]
