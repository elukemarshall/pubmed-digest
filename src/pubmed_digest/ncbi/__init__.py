"""NCBI E-utilities models and helpers."""

from .efetch import AbstractRecord, AbstractSection, element_text, parse_efetch
from .esearch import SearchResult, dedupe_preserving_order, parse_esearch
from .eutils import fetch_abstracts, fetch_summaries, search_pubmed
from .models import SummaryRecord, normalize_sortpubdate, parse_esummary

__all__ = [
    "AbstractRecord",
    "AbstractSection",
    "SearchResult",
    "SummaryRecord",
    "dedupe_preserving_order",
    "element_text",
    "fetch_abstracts",
    "fetch_summaries",
    "normalize_sortpubdate",
    "parse_efetch",
    "parse_esearch",
    "parse_esummary",
    "search_pubmed",
]
