"""LLM-facing helpers: post-generation checks now, model routing later (ADR-0002, ADR-0003)."""

from .verifier import CitationReport, check_citations, cited_pmids, split_sentences

__all__ = ["CitationReport", "check_citations", "cited_pmids", "split_sentences"]
