"""Automatic job ingestion: fetch postings from sources, drop duplicates, queue the rest.

- `base`: the `Source` interface every adapter implements, and `RawPosting`.
- `sources`: the adapters, by name.
- `runner`: fetch -> normalise -> filter -> dedupe -> insert, one `ingest_runs` row per source.
- `schedule`: when the worker runs next.
"""
