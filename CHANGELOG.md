# Changelog

All notable changes to `pubmed-digest` are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Spawned from the Fabrica template; renamed package to `pubmed_digest`.
- `docs/SPEC.md` and ADRs 0001–0004 covering metadata-first retrieval,
  structured-output grounding, model routing, and benchmark methodology.
- ADR 0005 preserves the inherited toolchain rationale (formerly ADR 0001).
- Runtime `pydantic` dependency for typed domain and config models.
- `models.toml` scaffold with validated role, budget, and NCBI runtime config.
- `[ranking]` table in `models.toml` validated by `RankingConfig` (half-life and signal weights).
- `ncbi.client.NCBIClient`: one E-utilities entry point that checks the cache, rate-limits
  every attempt, retries transient failures, and caches only successes (injected transport).
- `ncbi.http.UrllibTransport`: stdlib HTTPS-only transport for `NCBIClient` that maps non-2xx
  responses to `TransientHTTPError` (with `Retry-After`); opener is injected so CI stays offline.
- `ncbi.retry.TransientNetworkError`: timeouts, resets, and DNS failures from `UrllibTransport`
  are now retried by `NCBIClient`; TLS certificate failures still surface immediately.
- `ncbi.eutils.search_pubmed` / `fetch_summaries`: typed ESearch and ESummary calls through
  `NCBIClient`; ESummary PMIDs are deduped and sent in batches of 200; non-JSON bodies raise
  `ValueError` naming the endpoint.
- `ncbi.eutils.fetch_abstracts`: typed EFetch call for the ranked top-k; PMIDs are deduped and
  sent in batches of 200, and records come back in the ranker's order (`order_by_pmids`), not
  NCBI's. Articles without an abstract are kept so the digest can abstain.
- Offline benchmark fixture scaffold (`queries.jsonl`, golden case files, and
  per-query response directories) for the first Phase 1 implementation slice.

### Fixed
- `PaperCard` accepts an empty `authors` or `pub_types` list (the key is still required), so a
  paper PubMed lists without authors no longer forces the model to invent one.
- `ncbi.models.parse_authors`: group authors (`CollectiveName`) are kept in the byline. They were
  dropped, which made papers signed only by a trial group look anonymous.

## [0.1.0] - 2026-04-30

### Added
- Initial scaffold with `pyproject.toml` using PEP 735 dependency groups, src-layout package, MIT license.
- `pytest` smoke tests with `pythonpath = ["src"]` to bypass hatchling editable-install fragility.
- `ruff` linting + formatting with curated rule set (E, W, F, I, N, UP, B, C4, SIM, RET, PTH, TID, TC).
- `pyright` strict-mode type checking with `extraPaths = ["src"]` for the same reason.
- `pre-commit` hooks: trailing whitespace, end-of-file, YAML/TOML validation, large-file blocking, private-key detection, merge-conflict detection, ruff, ruff-format, pyright.
- GitHub Actions CI running ruff + pyright + pytest on push and PR.
- ADR 0001 documenting toolchain decisions.
- README with badges, quickstart, stack table, project layout, dev commands.
