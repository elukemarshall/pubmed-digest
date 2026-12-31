# Frozen Fixtures

This directory is the benchmark scaffold for `pubmed-digest`.

Structure:

- `queries.jsonl` — one benchmark query per line.
- `golden/` — one JSON file per query ID with the expected scoring targets.
- `pubmed_responses/<query_id>/` — captured ESearch, ESummary, and EFetch
  payloads keyed by request hash once live fixture capture begins.
  `evals/replay.py` reads them. Each file is one entry written by
  `ResponseCache.put`, so capturing a query means running it once with the live
  cache pointed at its directory.

Current status:

- Query definitions are present.
- Golden files are scaffold placeholders.
- PubMed response directories are empty by design in this first
  implementation slice.
