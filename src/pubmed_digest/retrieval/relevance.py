"""Title-relevance signal for the deterministic hybrid ranker (ADR-0001).

Recency and publication type say how fresh and how strong a paper is. Neither
looks at the question. This module scores how well each title matches the query
with BM25, the standard keyword-ranking formula::

    score(title) = sum over query terms of

                         tf * (K1 + 1)
        idf(term) * -----------------------
                    tf + K1 * length_factor

    length_factor = 1 - B + B * (title length / average title length)

``tf`` is how often the term appears in the title. ``idf`` is high for a term
few titles share and near zero for one they nearly all share.

Unlike the other two signals, this one depends on the whole candidate set: the
same paper can score differently next to different papers. ADR-0001 asks for
title and MeSH matching, but ``SummaryRecord`` carries no MeSH terms, so this
scores titles only.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

    from pubmed_digest.ncbi.models import SummaryRecord

# The usual BM25 defaults. K1 sets how quickly repeats of a term stop helping;
# B sets how much a long title is penalized (0 = not at all, 1 = fully).
K1 = 1.2
B = 0.75

_WORD = re.compile(r"[^\W_]+")

# Function and question words only. "s" is what is left of "Alzheimer's".
# fmt: off
STOPWORDS = frozenset({
    "a", "about", "an", "and", "are", "as", "at", "be", "between", "by", "can", "do", "does",
    "for", "from", "how", "in", "into", "is", "it", "its", "not", "of", "on", "or", "s", "than",
    "that", "the", "their", "there", "these", "this", "those", "to", "was", "were", "what",
    "when", "where", "which", "who", "why", "with",
})
# fmt: on


def tokenize(text: str) -> list[str]:
    """Split ``text`` into lowercase words, dropping punctuation and stopwords.

    ``"GLP-1"`` becomes ``["glp", "1"]``, so it also matches ``"GLP 1"``.
    Repeats are kept, because BM25 counts them. Words are not stemmed:
    ``"agonist"`` and ``"agonists"`` are different terms.
    """
    return [word for word in _WORD.findall(text.casefold()) if word not in STOPWORDS]


def inverse_document_frequency(containing: int, total: int) -> float:
    """Return how informative a term is: ``ln(1 + (N - n + 0.5) / (n + 0.5))``.

    ``containing`` (n) is how many titles have the term and ``total`` (N) is
    how many titles there are. The ``1 +`` keeps the result above zero even
    for a term that every title contains.

    Raises:
        ValueError: if ``containing`` is negative or larger than ``total``.
    """
    if not 0 <= containing <= total:
        msg = f"containing must be between 0 and {total}, got {containing}"
        raise ValueError(msg)
    return math.log(1 + (total - containing + 0.5) / (containing + 0.5))


def bm25_scores(query: str, titles: Sequence[str]) -> list[float]:
    """Return one BM25 score per title, in the order given.

    Scores are zero or higher with no fixed maximum. A term repeated in the
    query counts once. A title sharing no term with the query scores 0.0.
    """
    counts = [Counter(tokenize(title)) for title in titles]
    lengths = [count.total() for count in counts]
    if not any(lengths):
        return [0.0] * len(titles)
    average_length = sum(lengths) / len(lengths)

    scores = [0.0] * len(titles)
    for term in dict.fromkeys(tokenize(query)):
        containing = sum(term in count for count in counts)
        idf = inverse_document_frequency(containing, len(titles))
        for i, (count, length) in enumerate(zip(counts, lengths, strict=True)):
            tf = count[term]
            length_factor = 1 - B + B * length / average_length
            scores[i] += idf * tf * (K1 + 1) / (tf + K1 * length_factor)
    return scores


def relevance_weights(query: str, records: Iterable[SummaryRecord]) -> dict[str, float]:
    """Return a weight in ``[0, 1]`` for each record, keyed by PMID.

    BM25 has no fixed maximum, so scores are divided by the best one in the
    set. The best match always gets 1.0, which means "best of these", not "a
    good match". When no title matches at all, every weight is 0.0.
    """
    candidates = list(records)
    scores = bm25_scores(query, [record.title for record in candidates])
    best = max(scores, default=0.0)
    if best == 0.0:
        return {record.pmid: 0.0 for record in candidates}
    return {record.pmid: score / best for record, score in zip(candidates, scores, strict=True)}


def rank_by_relevance(query: str, records: Iterable[SummaryRecord]) -> list[SummaryRecord]:
    """Order records by title relevance, best first; ties break on PMID ascending."""
    candidates = list(records)
    weights = relevance_weights(query, candidates)

    def sort_key(record: SummaryRecord) -> tuple[float, int]:
        return (-weights[record.pmid], int(record.pmid))

    return sorted(candidates, key=sort_key)
