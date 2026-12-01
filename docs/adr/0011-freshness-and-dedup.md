# ADR 0011: Freshness filter, deduplicated chunks and incremental re-ingestion (v11)

- **Status:** Accepted
- **Date:** 2026-11-30
- **Versions:** Weaviate 1.40.1 (DATE properties and range filters), Python client 4.23.1.

## Context

The knowledge base keeps more than one version of the UK returns policy:

- the 2025 policy, superseded on 2026-04-01;
- the 2026 policy in force;
- since this session, a 2027 policy published before it takes effect on 2027-01-01.

All three share a title and region, and their chunks score the same. Region filtering
(Session 6) can't separate them, and the Session 13 tie-break only orders equal scores.
On today's knowledge base, v10 answers g016 ("opened earbuds in the UK") with the 2027
policy's **21 days** instead of 15.

The Markdown and print versions of each policy are also the same text, so v7's top 5
often spends two slots on one passage. Measured with v7's stored rewrites: 9 of 50
questions had a stale or future chunk in the top 5, and 14 of 50 had the same text twice.

Finally, every ingest rebuilt the whole collection, even when one document changed.

## Decision

1. **Validity from metadata, set by the generators.**
   - Every document has `effective_date`. A version names its successor
     (`superseded_by`), and its validity ends on the successor's effective date.
   - `content_hash` is the SHA-256 of the generated file (with its sidecar, for a PDF),
     stored only in the manifest, because a file can't contain its own hash.
   - `build_all` checks that every successor exists and takes effect later.
2. **Filter in the database, before ranking.**
   - Ingestion writes `valid_from` and `valid_until` as DATE properties.
   - The search adds `valid_from <= D < valid_until` to the Weaviate query, beside the
     region filter. So stale and future chunks never take a candidate slot, and the
     corrective flow's wider retry can't reach them either.
   - `D` is the reference date (`configs/business_rules.yaml`, the same day the agent's
     tools use).
   - On an order question, the agent passes the order's date as `as_of` to
     `search_knowledge_base`, so the policy in force when the order was placed is used.
     A date after the reference date is clamped to it, so a customer can't reach a
     not-yet-in-force policy by naming a future date.
   - Region and role still come only from the profile.
3. **Store identical chunks once.** Two chunks merge only when all of these match:
   - their whitespace-normalised text (runs of spaces collapse, and spaces beside table
     pipes don't count, because the PDF parser writes `|a|b|`);
   - region, audience (which decides the collection, and so the role that may read it),
     trust level, effective date and validity end.

   An internal and a public chunk never merge, nor does a stale chunk with its current
   twin. The merged chunk keeps the canonical source (the web version before `-print`,
   then the lowest doc_id) and lists every source in `sources`. Citations show the
   canonical source, and recall counts any source.
4. **Incremental re-ingestion** (`scripts/ingest.py --stage v11 --changed`).
   - It compares manifest hashes with the hashes stored on the chunks.
   - Changed and removed documents lose their chunks. Changed and added documents are
     re-chunked.
   - A twin that shared a deleted merged chunk is re-chunked too, and so is a document
     whose successor changed (its `valid_until` moves).
   - The planner (`ingestion/incremental.py`) is a pure function. Tests check that its
     result equals a full re-ingest, and that untouched objects keep their ids. The index
     self-check runs afterwards.
5. **A new stage, v11 = v10 + `freshness: true`, with its own collections**
   (`Chunks_v11_public`, `Chunks_v11_internal`). Validity and merged sources are written at
   ingestion, so the stage can't reuse v7's index (a validator enforces this). v8–v10 keep
   their exact tools: `as_of` exists only on freshness stages.
6. **The CI gate's primary stage is v11.** It must keep recall@5 within 2 of its baseline,
   `stale_in_top5 = 0` and `duplicates_in_top5 = 0`. v7 stays as the secondary check.

## Alternatives considered

- **Delete superseded documents from the index.** That's simpler, but it loses the
  policy that applied to an old order, and the 2027 policy would have to be kept out
  until its first day. A date filter handles past, present and future with one rule.
- **Filter after retrieval, in Python.** Stale chunks would still take candidate slots,
  and the reranker would see them. Weaviate's filter runs before ranking, as the region
  filter does.
- **Prefer the newest version in the tie-break** (Session 13 already does). It orders
  equal scores, but can't drop a version. It also ranks the 2027 policy first, which is
  exactly wrong today.
- **Ask the model to check dates.** It can't tell from a chunk which version is in force,
  and it costs calls.
- **Deduplicate at query time** (drop repeated text from the top 5). That works for
  ranking but doubles storage and embedding. Merging at ingestion also gives one citation
  with every source listed.
- **Hash-based incremental ingest without merge awareness.** That's wrong as soon as a
  stored chunk belongs to two documents: deleting it for one document silently removes it
  from the other.

## Consequences

- **Measured with no LLM, v10 vs v11** (v7's stored rewrites, `results/v11/freshness.md`):
  - recall@5 43/45 for both;
  - stale_in_top5 9/50 → 0/50;
  - duplicates_in_top5 14/50 → 0/50;
  - the 2027 policy reached v10's top 5s 16 times, and v11's 0 times.
  - Chunks: 176 → 160. 16 merged; 13 of those are byte-identical, and 3 differ only in
    table spacing.
- **Not every twin chunk merges.** The PDF parser turns "Effective date" into a heading,
  so each policy's first chunk differs from its Markdown twin, and India's print table
  repeats its header after a page break. They stay separate: their texts are different.
- **Weaviate's DATE is int64 nanoseconds since 1970** (it ends in 2262). The open-ended
  `valid_until` is 2199-12-31, not 9999-12-31; the larger date silently broke the filter
  (6 of 150 chunks matched).
- **A document whose every chunk is screened out** (two flagged listings) is never
  stored, so the planner reports it as `screened_out` instead of as added on every run.
- **The agent's prompt gains one note** on freshness stages, about when to pass `as_of`.
  Its first wording made the model ask for an order id on g017 instead of looking the
  order up. The rewording ("handle orders exactly as above; never ask for a date or id
  just for this") fixed it.
