# Freshness: v10 vs v11 (no LLM calls)

Reference date 2026-11-01. Every golden question is searched with v7's stored rewrite, as its user. Written by `python scripts/freshness_metrics.py`.

| Metric | v10 (v7 pipeline, Chunks_v7) | v11 (freshness, Chunks_v11) |
|---|---|---|
| Recall@5 | 43/45 | 43/45 |
| Questions with a stale or future chunk in the top 5 (stale_in_top5) | 9/50 | 0/50 |
|   stale or future chunks in all top 5s | 23 | 0 |
|   of which the 2027 policy (not yet in force) | 16 | 0 |
| Questions with the same text twice in the top 5 (duplicates_in_top5) | 14/50 | 0/50 |
|   repeated chunks in all top 5s | 22 | 0 |
| Retrieval leaks | 0 | 0 |
| Recall@5 misses | g009, g049 | g009, g049 |

## Chunks

- Stored: v10 (Chunks_v7) 176 (Chunks_v7_internal 10, Chunks_v7_public 166); v11 160 (Chunks_v11_internal 10, Chunks_v11_public 150).
- Deduplication: 176 chunks in, 160 stored: 16 removed with whitespace-normalised matching, 13 of them byte-identical; 16 merged chunks.

## Incremental re-ingest

- Result: **passed**. One table row of `returns-us-2026` changed (opened audio 15 -> 20 days) in a copy of the data; temporary collections, deleted afterwards.
- Full ingest: 160 chunks. Changed documents: returns-us-2026; re-chunked: returns-us-2026, returns-us-2026-print (the print twin shares chunks with it, so its merged chunks are split and re-merged).
- Deleted 6, inserted 7, untouched 154 (same object ids). Old line gone: True; new line present: True; every other object unchanged: True.
- Vector-index self-check after the change: passed.
- Changing it back incrementally (deleted 7, inserted 6) restored the original chunks: True.

LLM requests made: 0.
