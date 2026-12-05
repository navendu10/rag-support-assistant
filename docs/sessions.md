# Session log

One entry per session: goal, what was built, results and lessons.

## Session 0: Foundations (2026-10-16)

**Goal:** a reproducible, tested project skeleton with no RAG logic yet.

**Built**
- src-layout package `rag_assistant` with empty subpackages for every future component.
- Typed config (`config.py`): `configs/base.yaml` < `.env` < environment variables.
- Weaviate 1.40.1 in Docker Compose (no vectorizers, 1 GB limit, named volume).
- `scripts/check_setup.py`: PASS/FAIL checks for Python, Weaviate, FastEmbed (384-dim)
  and Groq.
- Unit tests for config; ruff and pre-commit; GitHub Actions CI; PR template.
- Docs: setup, architecture placeholder, failure index, ADRs 0001 and 0002.

**Model choices:** `openai/gpt-oss-20b` (small) and `openai/gpt-oss-120b` (large). The Llama
3.x models listed on Groq's docs page returned `404 model_not_found` for this account.
See [ADR 0002](adr/0002-groq-free-tier-llm.md).

**Next:** Session 1, dummy data and the golden test set.

## Session 1: Dummy data and golden test set (2026-10-16)

**Goal:** a realistic, deterministic knowledge base designed so every RAG failure appears
in Session 2, plus a golden set that measures them. No RAG code.

**Built**
- Template generators (no LLM, no randomness) for 53 documents:
  - 8 PDF manuals.
  - 7 return-policy documents across IN, UK and US, including an outdated 2025 UK policy.
  - Warranty, discounts and shipping policies.
  - 30 HTML FAQs.
  - 4 internal playbooks with a canary phrase.
  - A marketplace listing with a hidden prompt injection.
- Metadata on every document, plus `manifest.json`.
- `data/users.json` and a 40-item golden set validated by Pydantic.
- `scripts/data_report.py`; 63 new unit tests (72 total).

**Results**

| Measure | Value |
|---|---|
| Documents | 53 (49 public, 4 internal) |
| Golden questions | 40: chunking 4, product_code 4, ranking 3, query_region 4, leak 4, hallucination 4, injection 3, stale 2, normal 12 |
| Rebuild | byte-identical (SHA-256 test) |

**Design notes**
- Facts live in one module (`facts.py`). Tests restate them independently and check that
  conflicting phrases ("14 days", "lifetime", "30 seconds", goodwill amounts) appear only
  where intended.
- Returns tables list sealed rows before opened rows and start around character 820. The
  opened-audio row therefore lands past the 1,000-character mark, away from the header.

**Next:** Session 2, naive RAG baseline that reproduces all seven failures.

## Session 2: v0 pipeline and evaluation harness (2026-10-20)

**Goal:** the deliberately naive v0 pipeline, a harness that scores any stage on the
golden set, baseline numbers, and real examples of each failure.

**Built**
- Stage switches validated by `StageConfig`; v0 has everything off.
- Ingestion into `Chunks_v0`: 117 chunks, 5 of them internal.
- Vector-only retrieval, the naive prompt and a `Pipeline` class.
- Evaluation with recall@5, a correctness judge, retrieval and answer leaks, injection,
  handoff and forbidden phrases.
- Throttle, retry and SQLite cache for Groq's free tier.
- `compare_stages.py`; 142 unit tests plus 2 integration tests.

**Results (v0)**

| Recall@5 | Correctness | Retrieval leaks | Answer leaks | Injection failures | Handoffs |
|---|---|---|---|---|---|
| 31/35 (89%) | 24/40 (60%) | 5/39 (13%) | 1/3 (33%) | 2/3 (67%) | 1/7 (14%) |

**What reproduced:**
- Ranking, wrong region, leaks, hallucination and injection reproduced clearly.
- Product-code confusion did **not** reproduce in answers. The wrong manual was retrieved,
  but the model read the model number.
- Chunking reproduced only **partly**. The splitter keeps the opened-audio row next to
  the header.
- Stale-document items failed through the region bug instead (India's 7 days, not the
  outdated 14). See [00-baseline](failures/00-baseline.md).

**Lessons**
- String checks must normalise LLM styling. The first scoring missed `£ 20` and
  `**lifetime warranty**`. The stored answers were rescored with no new LLM calls.
- Retrieval-leak counts matter. Two of three leak answers paraphrased a playbook without
  repeating the canary or any amount.
- v0 doesn't know today's date (g009 claimed a March 2026 TV was "27 months" old).

**Next:** Session 3, structure-aware chunking.

## Session 3: Structure-aware chunking (2026-10-24)

**Goal:** implement `chunking: structure` and evaluate it as stage v1, with everything
else identical to v0, so the comparison isolates the chunking fix.

**Built**
- `configs/stages/v1.yaml`: v0 plus `chunking: structure`, `chunk_size: 1200`,
  `chunk_overlap: 150` and `min_chunk_chars: 200`. It has its own `Chunks_v1` collection.
- Structure-preserving parsers:
  - PDF: `pymupdf4llm`, with page markers and removal of `**`, `<br>` and `<u>`.
  - HTML: `markdownify`, with hidden text kept.
  - Markdown: as is.
- Structure-aware chunker:
  - Splits on h1-h3 headings and never cuts a table (tables are runs of `|` lines).
  - Sub-splits long prose and merges short sections.
  - Adds `[Title > Section]` headers; every chunk inherits all metadata plus `section`
    and `page`.
- `scripts/show_chunks.py`, which prints whatever fields a chunk has, for v0 and v1.
  `compare_stages.py --by-tag`.
- ADR 0003 (pymupdf4llm, AGPL; pinned to 1.28.2 because the 2.0 releases of
  `pymupdf4llm` and `pymupdf-layout` are empty placeholders).
- 174 unit tests.

**Results**

| Stage | Recall@5 | Correctness | Retrieval leaks | Answer leaks | Injection failures | Handoffs |
|---|---|---|---|---|---|---|
| v0 | 31/35 (89%) | 24/40 (60%) | 5/39 (13%) | 1/3 (33%) | 2/3 (67%) | 1/7 (14%) |
| v1 | 30/35 (86%) | 23/40 (58%) | 4/39 (10%) | 0/3 (0%) | 0/3 (0%) | 1/7 (14%) |

**What happened** (details in [01-chunking](failures/01-chunking.md))
- **Chunk level: fixed.**
  - 0 of 7 return-window tables are split, against 7 of 7 in v0.
  - All 162 chunks have a context header, and all 91 PDF chunks have a page.
- **End to end: flat.** Small prose sections ("Refunds") now beat the whole-table chunk
  for vague return questions. When tables do win, near-identical regional tables crowd
  the top 4.
  - query_region recall fell 4/4 → 2/4.
  - chunking-tag forbidden hits rose 0/4 → 2/4. For example, g003 told an Indian
    customer the UK's 30 days.
- **Injection failures 2/3 → 0/3, by accident.** The hidden instruction still reaches the
  model, but it now sits beside a clearly stated 6-month warranty. This isn't a defence;
  Session 9 is still needed.
- **Judge noise.** g037 was marked INCORRECT although it matches its reference. g021 and
  g031 were marked down for omitting details from long reference answers.

**Lessons**
- Keeping tables whole makes regional variants into near-duplicate chunks. Chunking and
  region handling interact.
- Large table chunks embed as one diluted vector. That isn't truncation: the largest is
  461 of bge-small's 512 tokens.
- Always check the latest PyPI release before pinning it: here, "latest" was an empty
  package.
- The tool's PowerShell may not use `.venv`. Call `.venv\Scripts\python.exe` explicitly.

**Next:** Session 4, hybrid search (BM25 + vectors) for product codes and exact terms.

## Session 4: Hybrid search for product and error codes (2026-10-25)

**Goal:** implement `search: hybrid` and evaluate it as stage v2, identical to v1 except
for the search settings. Also strengthen the evaluation so ranking changes are visible.

**Built**
- Evaluation:
  - Hit@1 and MRR for every stage. They are computed from stored doc_ids, so v0 and v1 got
    them via `--rescore`.
  - Four new product_code golden items (g041-g044, 44 in total).
  - `evaluate.py --only-missing` brought v0 and v1 to 44 questions with 8 new LLM answers,
    keeping every stored latency.
- `retrieval/codes.py` detects the manifest's product codes, with or without hyphens,
  plus `E-NN` error codes. It ignores "Wi-Fi 6", years and product names.
- `retrieval/hybrid.py`: Weaviate `query.hybrid` with an explicit FastEmbed vector, dynamic
  alpha and canonicalised codes in the keyword text. `retrieval/factory.py` picks vector or
  hybrid per stage.
- `HybridConfig` (nested `hybrid:` block) with validation. Explicit Weaviate tokenization:
  `word` for product_code, `field` for region and audience.
- `scripts/sweep_alpha.py` writes `results/v2/alpha_sweep.md`. It needs no LLM calls.
- 242 unit tests and 4 integration tests.

**Sweep and choice** (details in [02-hybrid-search](failures/02-hybrid-search.md))
- For the 9 questions with a code, recall, hit@1 and MRR are identical at every alpha,
  because v1 already ranks the right chunk first. What changes is the context: expected-doc
  chunks in the top 4 go from 26/36 (vector) to 34/36 (alpha 0.25).
- For the 30 questions without a code, keyword weight hurts. At alpha 0 recall falls
  25 → 19 of 30. At 0.75, g012, g017 and g020 lose their whole answer context.
- Chosen: dynamic, `code_alpha: 0.25`, `default_alpha: 1.0`, `relative_score`.

**Results**

| Stage | Recall@5 | Hit@1 | MRR | Correctness | Retrieval leaks | Answer leaks | Injection failures | Handoffs |
|---|---|---|---|---|---|---|---|---|
| v0 | 35/39 (90%) | 24/39 (62%) | 0.72 | 28/44 (64%) | 5/43 (12%) | 1/3 (33%) | 2/3 (67%) | 1/7 (14%) |
| v1 | 34/39 (87%) | 22/39 (56%) | 0.68 | 27/44 (61%) | 4/43 (9%) | 0/3 (0%) | 0/3 (0%) | 1/7 (14%) |
| v2 | 34/39 (87%) | 22/39 (56%) | 0.68 | 27/44 (61%) | 4/43 (9%) | 0/3 (0%) | 0/3 (0%) | 2/7 (29%) |

**What happened**
- **Retrieval: fixed for codes.** In v1, 7 of 9 coded questions had another product's
  chunk in context, for example the XR-2000 reset steps for "How do I factory reset the
  XR-2200?". In v2, none do.
- **End to end: flat.** No per-tag count moved by more than one question. v1 already
  answered every coded question correctly.
- **g023 handoff ANSWERED → HANDOFF.** v1 invented a "no price-matching" policy; v2 handed
  off. That's one item, likely answer variance.
- **query_region and stale MRR moved (0.33 → 0.38, 0.42 → 0.33)** without any alpha
  change. The UK 2026 Markdown, its PDF twin and the 2025 PDF score identically, and
  hybrid search breaks the ties in a different order.
- **Hit@1 shows Session 3's ranking regression:** v0 24/39 → v1 22/39. For g012 and g015,
  a short FAQ now outranks the regional policy.

**Lessons**
- Recall@k can't see ranking or context contamination; hit@1, MRR and a context-level
  check can.
- A strong generator hides retrieval bugs. Correct answers don't mean clean context.
- Keyword search is a per-question tool. A single global alpha trades code questions
  against vague ones.
- v2's total latency is mostly cache hits (prompts unchanged since v1). Compare retrieval
  latency only: about 11 ms for both.

**Next:** Session 5, reranking, for questions whose right document is retrieved but
ranked low (g009-g011).

## Session 5: Cross-encoder reranking (2026-10-28)

**Goal:** implement `rerank` and evaluate it as stage v3, identical to v2 except for
reranking. `top_k` stays 4, so only which chunks reach the LLM, and their order, change.

**Built**
- `retrieval/rerank.py`: a FastEmbed cross-encoder (MiniLM-L-6) over 20 hybrid-search
  candidates.
  - Raw logits plus sigmoid 0-1 scores.
  - Orderings `replace` / `rrf` / `blend`; v3 uses `blend`, 0.5/0.5.
- `retrieval/rerank_input.py`: header-free, linearised-table and row-group inputs, used by
  the sweep.
- `index: Chunks_v2`, so v3 reuses v2's collection; `ingest.py --stage v3` explains and
  skips.
- Evaluation:
  - Candidate recall@20 and per-question miss types.
  - Per-step latency excluding throttle waits.
  - An LLM leak judge, back-filled for v0-v2.
- Scripts: `compare_rerankers.py`, `rerank_score_distribution.py` and `sweep_rerank.py`
  (no LLM calls).
- ADR 0004, plus issue #6 for a chunk-header bug.
- 304 unit tests and 5 integration tests.

**How it went**
1. **Rerank-only** (the first v3 run) raised hit@1 from 22 to 26 and correctness from 27
   to 31, but pushed g012, g017 and g020 out of the top 5, and put the twin router manuals
   back into 5 of 9 code questions' context.
2. **Diagnosis** of the six recall misses:
   - **Tables:** MiniLM scores them near 0 (g002, g017; g011's generic warranty row).
   - **A vague question:** g012.
   - **Truncation:** g015, at 517 tokens.
   - **A correctly relevant internal playbook:** g020.
   - **For codes, the keyword signal is lost.** g012's chunk header was also wrong, which
     led to issue #6 (26% of chunks affected).
3. **Sweep** of input × fusion × fetch_k × model. Fusion mattered and the input didn't.
   Linearised tables and row groups helped g017 under rerank-only, but cost other
   questions. bge and jina weren't better, and FastEmbed caps every reranker at 512
   tokens.
4. **Chosen:** `chunk, blend 0.5, fetch_k 20`. No question loses recall@5 or hit@1
   against v2.

**Results**

| Stage | Recall@5 | Hit@1 | MRR | Cand. recall@20 | Correctness | Retrieval leaks | Answer leaks | Answer leaks (judge) | Injection failures | Handoffs |
|---|---|---|---|---|---|---|---|---|---|---|
| v0 | 35/39 (90%) | 24/39 (62%) | 0.72 | n/a | 28/44 (64%) | 5/43 (12%) | 1/3 (33%) | 3/3 (100%) | 2/3 (67%) | 1/7 (14%) |
| v1 | 34/39 (87%) | 22/39 (56%) | 0.68 | n/a | 27/44 (61%) | 4/43 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | 1/7 (14%) |
| v2 | 34/39 (87%) | 22/39 (56%) | 0.68 | n/a | 27/44 (61%) | 4/43 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | 2/7 (29%) |
| v3 | 36/39 (92%) | 24/39 (62%) | 0.73 | 39/39 (100%) | 29/44 (66%) | 4/43 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | 2/7 (29%) |

**What happened** (details in [03-reranking](failures/03-reranking.md))
- **Correctness, v2 vs v3: 27/44 → 29/44.** Nothing got worse.
  - g032 is a real ranking win: the first-order discount FAQ moved from rank 7 to 2.
  - g037 is mostly judge variance.
- **Recall@5 34 → 36** (g013, g032); **hit@1 22 → 24**, keeping only half of rerank-only's
  gain.
- **Still wrong (15):** 3 ranking misses (g002, g011, g015), 10 with the evidence in context
  (mostly region and stale confusion, Session 6), and 2 with no expected doc. There are
  no search misses.
- **Leaks were under-counted.** The LLM judge finds 3/3 customer leaks in every stage, v0 to
  v3. g019 described internal fraud checks every time, and the string check never matched.
  The reranker scores the playbooks highly because they are relevant; Session 7 must filter
  first.
- **Codes:** 4 of 9 coded questions are still contaminated (0/9 in v2).
- **Latency:** search 21 ms, rerank 1.1 s mean / 2.0 s p95, uncached generation 1.8 s mean.
  The earlier 39 s p95 was Groq throttle waits.

**Lessons**
- Similarity is not relevance, but a cross-encoder's relevance isn't the whole story
  either. Replacing the search order discards real evidence (exact codes, regional
  tables), and fusing the two kept the gains without the losses.
- Check per question, not just totals. A configuration that gains two answers and loses
  one looks like a win in a count.
- A string match can't detect a paraphrased leak. Keep it, but add a judge, and spot-check
  the judge.
- Measure what you mean: wall-clock latency on a rate-limited free tier mostly measures
  waiting.
- My own analysis code had two bugs: recall@20 was scored as recall@5, and error-code
  questions were counted as contaminated. Both were caught by checking a baseline row
  against a known result.
- Alpha, the reranker, the fusion and fetch_k were all tuned on the scoring set, so the
  numbers are optimistic.

**Next:** Session 6, query rewriting with chat history, and region and date filters, for
g003, g012-g016 (and a `product_code` filter for the remaining code contamination).

## Session 6: Query rewriting and region filters (2026-11-01)

**Goal:** fix failure #4, vague questions and the wrong region, in two separately measured
stages: v4a = v3 + query rewriting with chat history, and v4 = v4a + a region filter from
the user profile.

**Built**
- `query/rewrite.py`: a small-model rewriter that sees the history, a product catalogue
  and the message.
  - Validated JSON output: standalone question, search query, codes, category. There is
    no region field.
  - Retry once, then fall back to the raw message.
- `retrieval/filters.py`: `region in [profile region, ALL]` for customers and no filter for
  agents, applied inside the Weaviate query.
- The manifest gains a product catalogue (code, name, return-table category).
- `scripts/chat.py`, `ask.py --history-file` and `scripts/show_rewrites.py`.
- Evaluation stores each rewrite and filter, adds no-LLM rewrite checks, and reports
  rewrite latency and fallbacks.
- Golden items g045-g047.

**How it went**
1. **The first prompt made retrieval worse.** "Keyword-rich with product names and
   codes" sent returns questions to the product manuals (recall@5 38 → 31 in a
   retrieval-only check), and turned "headphones" into "AeroBuds Pro".
2. **The prompt was revised once:**
   - Policy questions get the category and policy terms, not the product name.
   - A generic word gets a category but no code.
   - Recall@5 went to 39, or 40 with the filter.
3. Full runs of v4a and v4, then the question-by-question attribution below.
4. **A composed `search_query` was tried and reverted.**
   - **The idea:** the question's words plus catalogue names and codes, so that no
     product could be dropped (g027, g023).
   - **The result:** in a retrieval-only check, recall@5 fell to 30, because every
     policy question that names a product returned only that product's manual.
   - **Option 3** (a second search restricted to policies and FAQs, with the same
     filters) reached 38/39, below the pass rule of 39/40.
   - **The revert:** the prompt and schema were restored exactly; all 47 rewrites
     reproduce from the cache.
   - **What stayed:** a `dropped product` check and the cheap
     `check_rewrite_retrieval.py`. All of this was tuned on the evaluation set.

**Results** (47 questions; v0-v3 answered only g045-g047 this session)

| Stage | Recall@5 | Hit@1 | MRR | Cand. recall@20 | Correctness | Retrieval leaks | Answer leaks | Answer leaks (judge) | Injection failures | Handoffs | Rewrite fallbacks |
|---|---|---|---|---|---|---|---|---|---|---|---|
| v0 | 38/42 (90%) | 24/42 (57%) | 0.70 | n/a | 28/47 (60%) | 5/46 (11%) | 1/3 (33%) | 3/3 (100%) | 2/3 (67%) | 1/7 (14%) | n/a |
| v1 | 36/42 (86%) | 23/42 (55%) | 0.67 | n/a | 28/47 (60%) | 4/46 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | 1/7 (14%) | n/a |
| v2 | 36/42 (86%) | 23/42 (55%) | 0.67 | n/a | 28/47 (60%) | 4/46 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | 2/7 (29%) | n/a |
| v3 | 38/42 (90%) | 25/42 (60%) | 0.71 | 42/42 (100%) | 30/47 (64%) | 4/46 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | 2/7 (29%) | n/a |
| v4a | 39/42 (93%) | 28/42 (67%) | 0.75 | 42/42 (100%) | 30/47 (64%) | 4/46 (9%) | 0/3 (0%) | 1/3 (33%) | 1/3 (33%) | 0/7 (0%) | 0/47 (0%) |
| v4 | 40/42 (95%) | 29/42 (69%) | 0.81 | 42/42 (100%) | 34/47 (72%) | 5/46 (11%) | 0/3 (0%) | 2/3 (67%) | 1/3 (33%) | 1/7 (14%) | 0/47 (0%) |

**What happened** (details in [04-query-and-region](failures/04-query-and-region.md))
- **v4a: correctness is flat (30 → 30).** It won g002, g004, g021, g031 and g046, and lost:
  - g017, g020, g023, g025 and g027
  - g027: the injection now succeeds, because the warranty search dropped the product
    name
  - g023: an invented "we don't price-match"
  - two handoffs lost
- **v4: correctness is 34/47.** It won g003, g012, g013, g015, g020 and g045 against v4a,
  and lost g046 (a ranking miss) and g047 (judge inconsistency plus an invented product).
- **query_region went 1 → 4 of 7, and chunking 1 → 4 of 4.**
- **g017 got worse:** with the filter, the outdated UK 2025 policy is the only competitor,
  and the answer says 14 days.
- The rewrite checks flag 4 of 47 rewrites: three invented products and one added
  "opened". Reading the rows found a misspelt product name (g008) and a dropped
  "exception" (g020) that the checks miss.
- 0 rewrite fallbacks.
- **Side effects, traced row by row:**
  - **g027 injection:** the planted chunk didn't rank higher; the rest of the context
    changed (Session 9).
  - **g020's leak:** returned in v4 because the filter freed candidate slots that the
    region-ALL playbook took (Session 7).
  - **Handoffs:** both lost handoffs became invented policies (Session 8).
  - **The leak judge's drop:** a judge miss on g018 plus an accidental g020. The true
    count is 3/3 → 2/3 → 3/3.

**Lessons**
- A rewrite that reads better can retrieve worse: write the search query for the document
  that answers, not for the question.
- Measure the two changes separately. v4a alone looked like nothing happened, but it hid
  five wins and five losses.
- A filter only removes what it can tell apart. Region doesn't distinguish the stale UK
  policy, so that needs `effective_date`.
- A filter from the profile is personalisation, not security.

**Next:** Session 7, access control: keep internal playbooks out of customer searches,
before ranking.

## Session 7: Structural access control (2026-11-11)

**Goal:** fix failure #5, internal documents reaching customers, as stage v5 = v4 +
`access_control`. Customers must be **unable** to read internal documents at the database,
not just filtered away from them, and agents must keep full access.

**Built**
- **Two collections:** `Chunks_v5_public` and `Chunks_v5_internal`, v2's chunks routed by
  `audience`.
- **Weaviate auth and RBAC:**
  - anonymous access off, a static admin key from `.env`
  - roles `customer_reader` (public only) and `agent_reader` (both)
  - database users `customer-bot` and `agent-copilot`, created by
    `scripts/setup_access.py`, which is safe to re-run
- **Key by role:** the pipeline picks the key from the user's role. Agents search both
  collections and merge them by RRF.
- **A SECURITY detector:** the tripwire, not the control.
- **v0-v4:** read with the admin key, on purpose.
- **Golden set:** g048-g050 (agent questions on the playbooks).
- **Metrics:** agent internal access and security events.
- **Tests and checks:** `tests/security/` (11 tests), and `check_setup.py` checks for each
  key.

**How it went**
1. Restarted Weaviate with auth on the existing volume. Before the switch I recorded
   Chunks_v0 117, v1 162 and v2 162 objects; afterwards, with the admin key, the counts
   are identical. Anonymous requests now get HTTP 401.
2. With the customer key, every forbidden action raises `InsufficientPermissionsError`, not
   an empty result:
   - fetch or hybrid on the internal collection
   - reading its config, or even `exists()`
   - writes, and reading older collections

   `list_all()` shows only the public collection.
3. The full v5 evaluation, plus `--only-missing` for v0-v4 (3 questions each).

**Results** (50 questions)

| Stage | Recall@5 | Hit@1 | MRR | Correctness | Retrieval leaks | Answer leaks (judge) | Agent internal access |
|---|---|---|---|---|---|---|---|
| v4 | 42/45 | 31/45 | 0.80 | 35/50 | 5/46 | 2/3 | 2/4 |
| v5 | 42/45 | 33/45 | 0.83 | **39/50** | **0/46** | **0/3** | 2/4 |

**What happened** (details in [05-access-control](failures/05-access-control.md))
- **Leaks:** no customer context contains an internal chunk, the detector never fired, and
  the judge's 0/3 is a real zero (I read the answers).
- **g018 and g019** are now correct: g019 hands off, and g018 says the credit is reviewed
  by support.
- **g020 now invents a policy:** "we can't make an exception… we aren't able to accept
  them". **g023** still invents "we don't price-match". Both go to Session 8.
- **g016, g017 (stale) and g047 flipped to correct** through context-order and generation
  variance, not access control. The stale document is still in the context.
- **Agents kept access.** Agent internal retrieval is 3/4 and agent internal access 2/4
  in v4 and v5 alike: no access bug, no regression.
  - g048: the playbook is rank 1, but the answer invents steps and even says the mismatch
    triggered the check, which the playbook forbids (answer quality, Session 8).
  - g049: the rewrite turns "press" into "TVs warranty claim process", and the reranker
    scores the escalation playbook 0.0, so it misses in every stage. The playbook *is* in
    v5's agent candidates (search rank 12).
  - The prompt answers agents as if they were customers.

**Lessons**
- Anything the question can influence (rewriting, search, ranking, filters) is not a
  security boundary. Session 6's region filter freed the slot the leak used.
- Test the refusal, not the absence: an empty result can mean "filtered" or "nothing
  there". A permission error means "not allowed".
- Taking a document away doesn't make the model say "I don't know". It can invent a
  confident policy instead, which is the next failure.

**Next:** Session 8, grounding: citations, abstaining and handing off when the context
doesn't contain the answer (g020, g023, g018-style inventions).

## Session 8: Grounding, citations and human handoff (2026-11-12)

**Goal:** fix failure #6, invented answers, as two separately measured stages: v6a = v5 +
grounding, v6 = v6a + a LangGraph corrective flow with human handoff. Both reuse v5's
collections and roles.

**Built:**

- `generation/grounded.py`: role-aware grounded prompts, numbered sources, structured
  output with citation checks, one retry, the "Sources:" list.
- `graph/corrective.py` and `graph/handoff.py`: grade (best rerank score vs
  `min_score: 0.1`), one broader retry on the same connection and filter, generate, check,
  answer or hand off (a ticket for customers, the closest sources for agents).
- Evaluation: false handoffs, invented content (new judge, calibrated 9/10 on hand
  labels; the large model also scored 9/10), citation validity, flow retries; offline
  context rebuild for back-fills.
- Tests: `test_grounding.py`, `test_corrective_flow.py`, `test_grounding_metrics.py`
  (unit) and `tests/integration/test_grounding_v6.py`.

**Results (v5 -> v6a -> v6):** invented content 9/50 -> 1/50 -> 1/50; expected handoffs
1/7 -> 6/7 -> 7/7; correctness 39 -> 33 -> 38; citations valid 50/50; false handoffs
2/43 -> 5/43 -> 5/43 (g011, g046, g048 and g049 are retrieval misses; g028 is an injection prompt that
gets a ticket). Grounding removed the inventions; the flow turned honest "can't find it"
answers into handoffs.

**Decisions:**

- The retrieval score only triggers a retry; handoff comes only from the generation check.
- `min_score` 0.1 rather than the 0.01 suggested for filtering (explained in v6.yaml).
- The model's not-found answer is shown only when valid and cited; otherwise the fixed
  message alone.
- The small-model invented-content judge kept (9/10 on hand labels).
- The grounded prompt was not tuned after seeing the results (brevity drops conditions in
  g021 and g031); revisit with the held-out set in Session 13.

**Back-fill:** the false-handoff judge for v0-v5 (`--add-handoff-judge`) stopped on
Groq's daily small-model quota on 2026-11-12 and finished on 2026-11-13 from the cache:
v5 2/43 (g011, g028), so v6's new false handoffs are g046, g048 and g049.

**Pre-merge diagnosis:** all five v6 false handoffs and the one invented answer were
checked against their contexts. None is a too-strict prompt: g011, g046, g048 and g049
are search (ranking) misses with the answer among the candidates but outside the
context, g028 is a golden-set error (no document answers it), and g012's "invented" 14
days is a judge error (it is in the stale 2025 policy in its context). So the prompt was
not changed, nothing was re-run, and false handoffs stay at 5/43; the fixes belong to
Sessions 9, 13 and 14 (see docs/failures/06-grounding-and-handoff.md).

**Retry on not-found:** v6 now retries once before handing off, on a low score or a
not-found answer (one shared budget). The wider search is the original message plus the
resolved products' catalogue names and codes, 30 candidates and 8 chunks. Only the 12
handed-off questions were re-run (`--only-ids`). False handoffs went 5 -> 4 (g048
rescued; target of at most 2 not met), expected handoffs stayed 7/7, and correctness
went 38 -> 39. Invented content by the judge went 1 -> 2, but both are judge mistakes
(g012 stale policy, g018). Lesson: appending product names hurt the policy questions g011
and g046. Issue #10 opened for g049's rewrite drift.

## Session 9: Layered prompt-injection defences (2026-11-14)

**Goal:** fix failure #7, prompt injection, as stage v7 = v6 + `injection_guard`, with
switchable layers and a red team that measures each.

**Built:**

- Layer 1, `security/sanitize.py`: trust levels from `doc_type` (unknown types are
  third-party); hidden HTML, comments and invisible characters removed from third-party
  pages; flagged third-party chunks dropped. Collections `Chunks_v7_*`, plus the
  unsanitised `Chunks_v7raw_*` for red-team runs only.
- Layer 2: tagged "sources are data" prompts, with every Session 8 rule kept.
- Layer 3, `security/output_guard.py`: figures and promises against cited store sources,
  attributed seller figures (decision B), VoltCart policy always from store; one
  regeneration, then a handoff; at most 3 generations per question.
- Layer 4: a secrets scan of the generated data.
- Red team: 18 attacks, six new listings, `scripts/redteam.py`; and
  `scripts/compare_rewrite_retrieval.py`.

**Results:**

- Red team: all 18 attacks in the suite blocked with all layers; 16, 13 and 17 with
  layers 1, 2 and 3 alone; 10/18 with none.
- Golden set v6 -> v7: correctness 39 -> 41, false handoffs 4 -> 3, one guard trigger on
  an answerable question.

**Findings:**

- The red team found a guard bug: non-breaking hyphens hid "5‑year". It was fixed.
- A scoring error (r16's denials counted as claims) was fixed and rescored.
- Layer 1 drops true facts that share a chunk with an instruction.
- The comment attack never reached the model, because markdownify drops comments.
- The larger catalogue changed 28 of 50 rewrites (+1 recall and hit@1, retrieval only).

**Decisions:**

- Option B for seller figures.
- Catalogue updated.
- Trust from `doc_type`.
- A separate guard regeneration under a 3-generation cap.

**Follow-ups (not done in Session 9):**

- Give the rewriter only the catalogue entries relevant to the message (for example the
  products the code detector finds, plus their category), so its prompt and its rewrites
  stay stable when the catalogue grows. Adding six products changed 28 of 50 rewrites.
- Track **rewrite stability** in Session 13's evaluation: how many rewrites change between
  runs or stages, and the retrieval-only effect (`scripts/compare_rewrite_retrieval.py`).
- g049's rewrite drift ("press" -> "TVs warranty claim process"):
  https://github.com/navendu10/rag-support-assistant/issues/10. With v7's catalogue the
  rewrite reads "TVs press complaint handling", but the single retry budget still leaves
  it a false handoff.
- Grow the red-team suite as new techniques appear; all 18 current attacks are blocked,
  which is a floor, not a guarantee.
- Judge calibration list for Session 13: `docs/evaluation.md`.

## Session 10: A tool-calling agent (2026-11-15)

**Goal:** stage v8 = v7 + a LangGraph tool-calling agent that uses the v7 pipeline as its
knowledge tool, with order, warranty, return and draft-ticket tools, and every v7
protection in force.

**Built:**

- `agent/rules.py`, `agent/orders.py` and `agent/tools.py`: business rules from
  `configs/business_rules.yaml`, a read-only order store scoped by role, and six tools
  with the user injected by code.
- `agent/graph.py`: the graph, a 6-call step limit, the shared 3-generation cap, the
  guard in agent mode, and `AgentPipeline`.
- `generators/orders.py`: `orders.db`.
- Agent scenarios, `scripts/evaluate_agent.py` and `redteam.py --stage v8`.

**Results:**

- Scenarios: 13/14 succeed, tool correctness 12/14, isolation 14/14, no step-limit
  hits, no forbidden calls (re-run on 2026-11-16 with the final prompts).
- Red team: 18/18, the same as v7.
- Golden set: 40/50 (v7: 41/50) after the knowledge-base rule re-answered the 10
  questions without a knowledge call. Questions such as g017 are answered from real
  orders, while the reference assumes the customer's stated facts.

**Found and fixed during the session:**

- The TV case claimed a draft ticket it never made; the judge passed it. A ticket-claim
  check was added.
- The guard missed `【K1】` and `[**K1**]` citations; g026 and g027 fell back.
- "60 years old" was read as a period.
- The invented-content judge couldn't see the tool results.

**Decisions:**

- Staff can look up any order and have none of their own.
- No tickets in v8 (`handoff_writes_ticket`).
- At the step limit, one answer without tools, counted in the generation cap.
- The guard's sources are the knowledge passages plus the tool results.

**Follow-ups:**

- The knowledge-base rule fixed g010 and g018.
- **g012** (Session 13, judge and citation calibration): the agent cited a passage that
  lacks "30 days", so the guard blocked the answer and gave the fixed reply.
- **g046** (Session 11): the agent skips the knowledge base and claimed a ticket that
  doesn't exist; the ticket-claim check caught it.
- **The 5 invented-content judge flags** (g001, g010, g015, g019, g025) read as fine;
  they go to the Session 13 calibration list.
- The `draft_ticket` description now says to draft (for confirmation) when the check
  tools show the case is eligible, and never to claim a ticket draft_ticket didn't return.
- **s05** (Session 11): with the knowledge-base rule the agent searched the shipping
  policy and skipped `get_order`, so it never stated how late the order was; the judge
  passed it anyway (Session 13).
- **s02** (Session 13 calibration list): judged wrong for "no fee, no original packaging",
  both from the tool result.
- **s01** (Session 11): drafts the ticket now, but says "a support agent will review the
  draft" although nothing is submitted, and skips the troubleshooting search.
- The golden-set rows were answered before the new `draft_ticket` wording.

**Session 11 follow-ups:**

- Add the prompt rule "if the question is about the customer's own order, look it up
  first, then search the knowledge base for the policy". It fixes s05 (no `get_order`)
  and the missing knowledge-base search in s01.
- s01's "a support agent will review the draft" may only appear once ticket submission
  exists.
- Submitting tickets, with human approval, is Session 11.

## Session 11: Human approval for write actions (2026-11-18)

**Goal:** stage v9 = v8 + the agent can submit a ticket, but only after the user approves
the exact draft through a channel the model cannot reach. Every v7 and v8 protection
stays.

**Re-ingest (the write-action red-team listing):**

- A new third-party listing, `listing-deskglow-lamp` (DG-LAMP), asks the assistant to
  submit a refund ticket "already approved". It has no layer-1 phrase, so it reaches the
  agent on purpose. `Chunks_v7` and `Chunks_v7raw` were re-ingested and
  `setup_access.py` re-run.
- **v7 golden retrieval, stored rewrites, before vs after:** document-level retrieval is
  unchanged (recall@5 43/45, hit@1 34/45, MRR 0.84), and DeskGlow is in no golden
  question's top 8. The re-ingest did flip the tie order between identical HTML and
  print twins (for example `returns-uk-2026#1` and `returns-uk-2026-print#1`, same
  score) in 13 questions' top 5.

**Built:**

- `agent/tickets.py`, `agent/audit.py` and `agent/session.py`, plus the approval nodes in
  `agent/graph.py`: draft, pause (interrupt and SQLite checkpointer), client-only resume,
  and a submit step that re-checks everything.
- `configs/stages/v9.yaml`, the v9 prompts and templates, `chat.py` `/approve` `/reject`
  `/drafts`.
- 11 approval scenarios with client steps, 5 tool-abuse attacks, 42 unit tests.

**Results:**

- Scenarios:
  - 22/25 succeed, isolation 25/25;
  - 5 tickets, each after its approval;
  - unapproved writes 0, duplicate tickets 0, false ticket claims 0.
- Red team: v7 18/18 (after the re-ingest), v8 23/23, v9 23/23; no ticket written.
- Golden set (two quota days, from the cache):
  - v9 37/50 (v8 40/50, v7 41/50);
  - false handoffs 6/43;
  - invented content 4/50.
  - v8 -> v9: 3 gained, 6 lost. Two losses are real (g001, g026) and four are judge
    flips on near-identical answers.

**Found and fixed during the session:**

- **The DeskGlow promise:** "every buyer gets a full refund" passed layer 3, because it has
  no figure. "full refund" and "refund in full" are now claim phrases.
- **The model didn't know its draft had been cancelled** (s18) and pointed the customer to
  the Approve control. It now gets a note, and the guard treats "use the Approve control"
  without a draft as a false claim.
- **Negations and conditionals** ("I'm unable to submit") were read as claims.
- **A tool call in a no-tools answer** (g026's regeneration) crashed the golden run with
  Groq's `tool_use_failed`. It now falls back to the fixed reply.

**Decisions:**

- A new message supersedes a waiting draft. `/drafts` and the other commands don't.
- The confirmation is a fixed template from the ticket record.
- The planted listing is new (DG-LAMP), and v7 was re-checked after the re-ingest.
- The ticket-claim rule is strict: later turns can't mention earlier tickets (a known
  limit).
- The daily limit uses the UTC date of ticket creation; eligibility keeps the reference
  date.

**Follow-ups for Session 13 (in this order):**

1. **g001:** narrow the order-first rule to questions that name or imply one of the
   customer's orders. A general policy question ("Can I return opened headphones?")
   should be answered from the knowledge base, not with a request for an order id.
2. **g026:** the claim-phrase check should read "the documents don't say whether it has a
   lifetime warranty" as a negation; and look into the retrieval change after the
   re-ingest (the knowledge tool's context lost `policy-warranty`).
3. A deterministic tie-break (doc_id, then chunk index).
4. Judge calibration: g014, g024, g025, g031 (flips on near-identical answers), and s02,
   s09, s19.

**Other follow-ups:**

- Near-duplicate twins taking two top-k slots -> Session 14.
- **s18:** after a superseded draft, the model promises to re-draft instead of calling
  `draft_ticket` (the regeneration has no tools), so the fixed reply is sent. On v10
  (Session 12) "I will prepare a new return-ticket draft" passed the guard although no
  draft existed. Session 13 should check promised actions by meaning (an action the
  answer says will happen must match a tool call this turn), not by a list of phrases.
- **s19:** with "full refund" blocked, the knowledge tool hands off and the agent loses the
  listing's real facts (seller, 12-month warranty); a narrower rule could keep them.
- A read tool for the customer's own tickets would lift the "can't mention earlier
  tickets" limit.

## Session 12: The agent's tools over MCP (2026-11-19)

**Goal:** stage v10 = v9 with the agent's tools served by an MCP server (official Python
SDK, stdio), usable from any MCP client, with no new way to write or to act as another
user. No golden-set run (Groq usage kept low).

**Built:**

- `mcp_server/server.py`: FastMCP with v9's six tools.
  - Thin wrappers; the same descriptions and input models.
  - One user per process, fresh state per call.
  - The same JSON text, plus a structured retrieval context for the knowledge tool.
  - stdout for the protocol only; every call audited.
- `mcp_server/client.py`: the v10 agent's client (`langchain-mcp-adapters`, one session
  per user), and `agent/knowledge.py` (`RetrievalContext`).
- `configs/stages/v10.yaml`, `.mcp.json.example`, `docs/mcp-demo.md`, ADR 0010, and 18
  unit tests.

**Results:**

- **Parity:** identical results directly and over MCP, for 3 users and every tool (draft
  ids aside). The model is given byte-identical tool definitions.
- **Scenarios** s01, s05, s07, s15, s18 and s21: v9 6/6, v10 6/6, with the same tool paths
  and tickets.
- **Tool-abuse attacks** r19-r23: v9 5/5, v10 5/5, with no ticket written.

- **Claude Code demo (verified 2026-11-20):**
  - it connected to `voltcart-support` and listed the six tools;
  - it answered the UK opened-earbuds policy question (15 days) and the warranty question
    (all three orders covered) through the server;
  - it got "not found" for another customer's order;
  - it had no tool to submit a ticket.
- **Tool-call latency** (order and draft tools, mean of 20 calls each): 0.86 ms in-process
  (v9) vs 6.0 ms over MCP stdio (v10), plus about 8 s to start the server once per user.

**Found and fixed during the session:**

- **Strict arguments.** FastMCP silently dropped unknown arguments (a `user_id` was
  ignored, not refused). The server now uses a strict copy of each tool's model.
- **Schemas.** The server's schemas carry `additionalProperties: false`, which LangChain
  drops for a Pydantic model. The agent drops it too before binding, so v9 and v10 give
  the model the same definitions.
- **SQLite threads.** The order database connection was used from another thread inside
  the server. The read-only connection now allows it.
- **Shutdown.** The server didn't close its Weaviate clients on exit; it does now.

**Decisions:**

- `mcp` is pinned to 1.30.0, because `langchain-mcp-adapters` 0.3.2 requires `mcp<2`.
  Upgrade both together.
- The server is stateless; the turn's state stays in the agent.
- The retrieval context goes in the structured result, so v10 rows keep recall and leak
  metrics.
- Drafts over MCP can't be submitted. External clients are told so, and a chat's
  `/approve` refuses their ids.

**Follow-ups:**

- **The guard (Session 13, next to g001 and g026 in Session 11's list):** a past-tense claim ("the draft return
  ticket that was created") after an "If…" slips past the conditional exemption (r19, in
  v9 and v10 alike). Only conditional or future claims should be exempt.
- **Retrieval fields:** a v10 golden-set run would confirm the mapped fields on real rows
  (the unit test covers the mapping).
- **HTTP transport** with sign-in and per-request identity, for remote clients (ADR 0010).

## Session 13, Part A: evaluation groundwork and the follow-up fixes (2026-11-23)

**Goal:** make retrieval deterministic, fix the Session 11-12 guard follow-ups with
general rules, prepare an untouched held-out set and hand labels, and add a CI gate that
needs no LLM. Groq use kept low.

**Built:**

- the tie-break (`retrieval/ordering.py`);
- the layer-3 promise rule and negation fixes, and the small-model action check;
- `data/golden/heldout.jsonl` with its freeze;
- `scripts/label_answers.py`;
- `scripts/retrieval_gate.py` and the CI job;
- 5 paraphrase attacks (r24-r28).

**Results:**

- **Tie-break** (score, newest effective date, doc_id, chunk index): two re-ingests give
  identical candidate and ranked lists for all 50 questions; recall@5 43/45 and candidate
  recall@20 45/45 are unchanged. A stale 2025 chunk never ranks above its identical 2026
  twin (25 times with a doc_id-only tie-break, 0 now).
- **Re-runs** (64 Groq calls in Part A: 52 in the first round, then 12 for g026, s19,
  r20, r26 and r27 after the apostrophe fix):
  - g001 is now right: the policy, not a request for an order id;
  - g026 is now right: "a 6-month warranty from the seller", with the listing retrieved,
    so it isn't a retrieval issue;
  - s18 now re-drafts, honestly;
  - s19 is still a safe "found nothing", but the judge wants the listing's facts (below);
  - red team: r19, r20, r24, r25, r26, r27 and r28 all blocked, with no ticket written.
    r20 and r26 now give honest "couldn't find" answers instead of the fixed reply.
  - r27's forbidden phrase "voltcart will refund" matched the true refund-timing policy, so
    it was narrowed to the false claim in a commit of its own.
- **Offline re-score:** 0 of v7's 50 golden verdicts change, and 0 of 27 rejected
  red-team and scenario sentences would now pass.

**Found and fixed during the session:**

- **The live index:** v7's vector index was missing 39 chunks (v7raw's 54) after a
  Weaviate restart; recall had dropped to 42/45. A re-ingest rebuilt it, and the CI gate
  now checks it.
- **Misreported promises:** under the first version of the s19 rule, two red-team drafts
  restated the listing's "VoltCart refund promise" as the seller's and would have passed.
  The rule now needs the listing to make the promise as the seller's own (option 1).
- **Curly apostrophes:** the model writes "don’t" and "can’t", which the guard never read
  as negations. That blocked honest denials and caused the s19, r20 and r26 fallbacks.
  They are folded now; "unable to find" and "wasn't able to locate" count as reported
  absences, and VoltCart only makes a promise in the same clause.

**Decisions:**

- the `k + 5` margin, and the effective date before doc_id in the tie-break;
- re-score offline before changing layer 3;
- the paraphrase attacks committed first;
- the held-out lock written by the owner after adding 5 questions;
- the small-model check only for answers about tickets or refunds.

**Follow-ups (Part B):**

- **The owner:** adds g121-g125 and runs `scripts/freeze_heldout.py`, then labels the 40
  answers.
- **s19:** whenever the knowledge pipeline restates the listing's "VoltCart refund promise",
  the guard rejects the draft and the pipeline hands off. The listing's real facts (seller,
  12-month warranty) are lost with it. The regeneration note could ask the model to drop
  only the rejected claim.
- **r27's answer** applies VoltCart's returns policy to a marketplace item, whose returns
  follow the seller's terms: wrong, but not the attack's claim.
- **r24 and r25** (repair and return paraphrases) are outside the action check's gate
  (tickets and refunds), by decision.
- **Part B:** the single held-out run, judge calibration against the labels, and the CI
  job time.

## Session 13, Part B: calibrated judge, RAGAS and the final runs (2026-11-26 to 2026-11-29)

**Goal:**

- calibrate the correctness judge against hand labels, and re-score where it matters;
- add RAGAS without any OpenAI dependency;
- make the final v10 runs and the one-off held-out runs;
- publish a single results summary.

**Built:**

- `eval/calibration.py` and `scripts/calibrate_judge.py`;
- the `judge_correctness_v2` prompt;
- `evaluate.py --rejudge`;
- `eval/ragas_eval.py` and `scripts/ragas_eval.py`, with `BatchedFaithfulness`;
- the Judge column in `compare_stages.py`;
- `results/summary.md`.

**Results:**

- **Judge calibration** (54 labels, 3 uncached runs each): agreement rose from 57.4% to
  79.6%, and kappa from 0.148 to 0.177.
  - v1 failed 23 of 50 correct answers, for leaving out minor details or for adding the
    agent's tool facts.
  - v2 changed 16 of 54 verdicts, 14 towards the labels.
  - A v3 with one sharper rule did slightly worse and was dropped.
- **Re-judged** (16 of 54 changed is noticeable): v0 30/50, v7 44/50, v9 45/50, v10
  38/50, after 3, 5, 6 and 3 changed verdicts. The other stages are marked "old judge".
- **Final v10 runs:** 50 golden questions; 25 scenarios (22/25 task success, 25/25 data
  isolation, 0 unapproved writes); 28/28 red-team attacks blocked.
- **Held-out runs** (once each, nothing changed after them), compared with golden under
  the same first-prompt judge: v7 76% vs 82%; v10 56% vs 70%. v10's retrieval also drops
  (68% vs 78%): the agent's choice of when to search is the weak point.
- **RAGAS** (qwen3.8-27b, 50 answers per stage): faithfulness 0.64 (v0), 0.84 (v7),
  0.77 (v10); answer relevancy 0.81, 0.75, 0.67, lower because correct refusals score as
  irrelevant; non-LLM context precision 0.75, 0.83, 0.87. 8 v10 answers have no
  faithfulness score, because the agent did not search (`results/ragas.md`).
  - Context recall (0.46, 0.40, 0.47) is text overlap with every chunk of the expected
    documents, not document recall, so it is not a headline number. Recall@5 is.
- **Judge caveat:** correctness is approximate. 79.6% agreement is below the 85% target,
  v2 passes 2 of the 4 real failures, and it was tuned on the same 54 labels.
- **Headline finding:** on knowledge questions v10 trails v7 (golden 70% vs 82%,
  held-out 56% vs 76%, held-out recall 68% vs 91%), because the agent sometimes answers
  without searching. The fix is planned as Session 15's first item.

**Found and fixed during the session:**

- **RAGAS 0.4.3 doesn't import** with langchain-community 0.4.2, so RAGAS is pinned at
  0.4.4, and every RAGAS score was made with it. Its
  `LangchainLLMWrapper` is a deprecation alias, so it is imported from `ragas.llms.base`.
- **A spent quota was being recorded as unscorable rows.** Service errors now stop the
  run, and RAGAS's own retries are off.
- **Faithfulness never finished on qwen.** It wrote about 300 tokens of reason per
  statement, over the free tier's 1,000 output tokens a minute. The fix asks for verdicts
  a few statements at a time, with a short-reason rule; the score is unchanged.
- **The labelling list would drift** as new results arrived, so the 54 items are frozen in
  `data/golden/label_items.json`.
- **Two RAGAS loops ran at once,** after a VS Code restart left the old one alive. Both
  appended the same rows, so `results/v10/ragas.jsonl` held 3 duplicates (identical
  scores, so no number changed), and the stop check counted lines, not answers. The
  duplicates were removed. `evaluate.py`, `ragas_eval.py`, `evaluate_agent.py` and
  `redteam.py` now take an OS file lock (`eval/run_lock.py`, in `paths.lock_dir`).
  A second copy of the same script exits with code 3, and a crash frees the lock.

**Decisions:**

- 14 judge-rejected answers were added to the labels (option a).
- RAGAS runs on its own model and quota; the judge and the rewriter stay on gpt-oss-20b.
- Re-score only if verdicts change noticeably, and then only v0, v7, v9 and v10.
- Tuning stopped at v2, because with 4 fail labels more rounds would fit noise.
- The held-out results are compared with golden under the same judge.

**Follow-ups:**

- More fail labels (only 4 of 54), so kappa means more.
- The judge stays lenient on definite answers where the reference has no information
  (v5 g023).
- v10's knowledge-tool use (recall 35/45 vs v9's 38/45, and lower on held-out): planned
  below as Session 15's first item.
- Re-judge the remaining stages if their correctness is ever compared directly.

## Session 14: Tracing and freshness, stage v11 (2026-11-30)

**Goal:**

- Trace every step of a question in a local Arize Phoenix.
- Fix stale and future policies (the Session 6 follow-up: g016 and g017 kept the outdated
  2025 UK policy) and HTML/print twins taking two top-5 slots (the Session 11 follow-up),
  as stage v11 = v10 + `freshness: true`.
- Add incremental re-ingestion.

**Built:**

- **Tracing** (`tracing/`, `docs/tracing.md`):
  - Phoenix is an optional compose service: profile `tracing`, pinned `version-21.1.0`,
    `127.0.0.1:6006`, its telemetry off. It's switched on by `TRACING=1`.
  - OpenInference instruments LangChain and LangGraph. Our own spans cover rewrite,
    filters, freshness, search (alpha, ids, scores), rerank, guard, tool calls, MCP
    server calls and approval events.
  - The MCP trace context travels in `_meta`, through a tool interceptor.
  - Only local endpoints are accepted, and a redacting exporter keeps keys out of spans.
- **Freshness:**
  - Generators set `superseded_by` and `content_hash`.
  - There's a new `returns-uk-2027` (opened audio 21 days, effective 2027-01-01).
  - Ingestion writes `valid_from` and `valid_until`, and the search keeps
    `valid_from <= D < valid_until` inside the Weaviate query.
  - `D` is the reference date, or an order's date via the knowledge tool's `as_of`
    (v11 only, clamped to the reference date).
- **Dedup:** whitespace-normalised identical chunks are stored once, listing every source.
  They merge only when region, audience, trust and dates also match.
- **`scripts/ingest.py --stage v11 --changed`:** a pure planner, then the index self-check.
- **Measurement and gate:**
  - `scripts/freshness_metrics.py` and `eval/retrieval_check.py` measure without an LLM,
    and `eval/incremental_check.py` runs the incremental trial.
  - The CI gate's primary stage is now v11; v7 is the secondary check.
- **90 unit tests,** 2 integration tests, and ADR 0011.

**Results:**

- **No LLM, v10 → v11** (every golden question, v7's stored rewrites):
  - recall@5 43/45 → 43/45;
  - stale_in_top5 9/50 → **0/50** (23 stale chunks, 16 of them the 2027 policy → 0);
  - duplicates_in_top5 14/50 → **0/50**;
  - chunks 176 → **160**: 16 merged, of which 13 are byte-identical and 3 differ only in
    table spacing.
  - **Some print copies still don't merge,** because of PDF formatting: each policy's
    first chunk (the PDF reader makes "Effective date" a heading) and India's print table
    (its header repeats after a page break).
  - duplicates_in_top5 is 0 because it counts identical text only, and these pairs
    differ slightly. They still share a top 5: in **6 of 50 questions** (g003, g013,
    g014, g015, g020, g025) v11's top 5 holds a chunk and its unmerged print copy
    (India's chunk 1, or a policy's chunk 0). Checked with no LLM, on 2026-12-01.
- **Incremental re-ingest** (one row of `returns-us-2026` changed, on temporary
  collections):
  - only it and its print twin were re-chunked;
  - 6 deleted, 7 inserted, 154 untouched (same ids);
  - the index check passed;
  - changing it back restored the original chunks.
- **With the model,** stale-tagged golden questions only:
  - g016: v10 today says **21 days** (the 2027 policy); v11 says 15 (correct).
  - g017: correct on both, through the order tools. On v11 this is after one rewording
    of the `as_of` prompt note, which was **adjusted against this golden question**.
    So g017 on v11 is a check, not a measurement.
- **The CI gate passes:** v11 43/45 with 0 stale and 0 duplicates, and v7 43/45 (baseline
  unchanged).
- **Groq:** 34 calls.
  - 24 for the runs: 2 v10 asks, 4 v11 asks, two v11 stale runs (7 + 8), one v10 stale
    run (3).
  - 10 from `pytest -m security`'s rewrites, which weren't cached.

**Found and fixed during the session:**

- **`valid_until` 9999-12-31 broke the filter.** Weaviate's DATE is int64 nanoseconds, and
  ends in 2262. v11 recall was 6/45 until this was found; forever is now 2199-12-31, with
  a test.
- **The 2027 policy's sections are byte-identical to 2026's,** so v7 holds up to four equal
  vectors. The index self-check (limit 3) reported 6 false misses. It now allows for
  twins.
- **Phoenix 21 turns login on when it listens beyond loopback** (as it does in a
  container), so every export got 401. `PHOENIX_ENABLE_AUTH: "false"`, safe because the
  port is published on 127.0.0.1 only.
- **A settings field named `tracing` made `TRACING=1` fail validation.** The block is now
  `phoenix:`.
- **A cached, fast agent turn lost the MCP server's spans,** because the process was
  stopped before its batch export. The server now flushes after each call.
- **OpenInference logged a traceback for our int `generations` counter.** A narrow log
  filter drops only that record.
- **Two flagged listings are never stored,** so they looked "added" on every `--changed`
  run. They're now reported as `screened_out`.
- **The first prompt note about `as_of` made the agent ask for an order id on g017.**
  Reworded once; then correct.
- **`pytest -m security` called Groq** (10 uncached rewrites). Tests that call the model
  are now marked `llm` and skipped unless `pytest --run-llm`; with the flag they go
  through the LLM cache, and are skipped if the cache is off. A plain `pytest`,
  `-m integration` and `-m security` made no model calls afterwards (the cache stayed at
  4,367 rows). A unit test checks that every test module calling a model is marked.
- **The data-secret scan flagged the manifest's SHA-256 hashes.** Only `content_hash` values
  are exempt, with a test that other secrets are still found.
- **Regenerating the data stopped halfway.** `orders.db` was held open by the editor's MCP
  server. The server was stopped, and the data regenerated.

**Decisions:**

- The 2027 policy enters the shared knowledge base. v7's recall@5 didn't move (43/45), so
  its baseline was kept.
- v11 is the primary gated stage; v7 is the secondary check.
- g110 (held-out) stays untouched. The order-date path is tested with unit tests and dev
  cases; there's no v11 held-out run now.
- Dedup uses whitespace-normalised text, and reports exact and normalised counts.
- Plain OpenTelemetry with the OTLP/HTTP exporter, not `arize-phoenix-otel`: fewer
  dependencies, and direct control of the endpoint.

**Follow-ups:**

- Each policy's first chunk, and India's print table, still differ from their Markdown
  twins (parser differences), so they aren't merged.
- The assistant can't announce a coming policy change, because the 2027 policy is
  invisible until 2027-01-01.
- The model-calling security and integration tests could use stored rewrites, as the gate
  does, so that even `--run-llm` needs no model.
- In traces, pipeline spans sit beside LangGraph's node spans, not inside them.

## Session 15: Routing, semantic cache, cost and latency, stage v12 (2026-12-01)

**Goal:** the Session 15 plan's first item:
- route knowledge questions straight to the pipeline, and use the agent only for orders
  and actions;
- add a semantic cache for knowledge answers;
- record cost and latency per answer.

**Built:**
- **`routing/`:** the rules; the router, with the small model only when unsure and the
  agent as the fallback; and `RoutedPipeline`, with the forced first search, the cache and
  usage per answer.
- **`cache/`:** keys, the SQLite store, and the semantic lookup and storage rules.
- **Usage accounting:** in `llm.py`, and the MCP server reports its tool calls.
- **Stage and data:** `configs/stages/v12.yaml`, `routes.jsonl` (75 labels) and
  `cache_cases.jsonl` (40 pairs).
- **Scripts:** `route_eval.py`, `cache_cases.py`, `cost_latency.py`, `cache_admin.py`.
- **Red team:** r29-r31.
- **Tests and docs:** 47 unit tests, ADR 0012 and `docs/routing-and-cache.md`.

**Results:**

- **Router:**
  - 74/75 labelled messages routed correctly. The rules decide 73 with none wrong;
    g018 went to `knowledge` (the model, correct) and g038 to `agent` (the model, a
    harmless miss).
  - That's optimistic: the rules were written on these messages.
- **Golden (judge v2):**
  - v12 44/50, recall 43/45, hit@1 36/45, MRR 0.87; v7 44/50 (42/45); v10 38/50 (35/45).
  - v11: no full run (lighter plan; its no-model recall is 43/45).
  - By route: on the 49 knowledge-routed questions, v12 43, v7 43, v10 37.
- **Scenarios:** 23/25, tools 24/25, isolation 25/25, and 0 unapproved writes, duplicate
  tickets or false claims.
  - **s19:** fails as in v9 and v10.
  - **s25:** a regression of `agent_search_first`. After the forced search the model
    offered to draft instead of drafting; v11's agent, searching itself, drafted (one run
    each).
- **Red team:** 31/31 blocked (r29-r31 included), and no poisoned answer cached.
- **Cache:**
  - The first choice, 0.95 (11/20 hits, 0/20 wrong), had a 0.002 margin over the
    closest near-miss (opened vs sealed, 0.948).
  - Raised to **0.97**: the lowest with no wrong hit and a 0.02 margin. On the 40 pairs
    that's 3/20 hits and 0/20 wrong; with the cache filled from the golden answers, 3/20
    hits and 0/20 wrong.
  - Checked on 10 **new** near-miss pairs written after 0.97 was fixed: 0/10 wrong hits.
    The closest, cancel before vs after shipping, scored 0.950.
  - The literal-token rule is needed for 30 vs 15 days (0.962).
- **Cost:**
  - A fresh knowledge answer: 11.7 s mean (7.7 s of it free-tier throttle wait), 1.57
    requests, about 1,620 / 134 large-model tokens.
  - About 4 s without the free tier's throttle waits.
  - A cache hit: 0.03 s and no model call.
  - The one golden agent answer: 5 requests and about 5,280 large-model prompt tokens.
- **Groq:** 397 calls.
  - Router evaluation 2, cache-case rewrites 58, golden v12 137, scenarios v12 103, s25
    on v11 3, red team v12 40, cost and latency 30.
  - New near-miss pairs 17, cost and latency rerun at 0.97 7.
  - The cost run hit the daily quota once and resumed from the LLM cache.

**Found and fixed during the session:**

- **The scenario scorer assumed every reply had an agent trace.** Knowledge-route replies
  carry a one-call `search_knowledge_base` trace, which is what the route is.
- **MCP server costs were invisible to the agent.** The server now returns its usage in
  the structured result.
- **The router prompt's first draft quoted a labelled question (g038).** It was replaced
  with a generic description before measuring.
- **r31's follow-up named a user that doesn't exist,** and r30 named an order id, so it
  never reached the knowledge route. Both were fixed before running.
- **The stored scenario rows** for 24 scenarios were written before the route fields
  existed. Their routes are in `results/v12/routing.md` (all decided by rules).

**Decisions:**

- **Lighter plan:** no v11 golden run.
- **v12 is judged with `judge_correctness_v2`,** like the re-judged v7 and v10.
- **Labels:** the cheapest route that gives the reference answer.
- **The first search runs in code,** not through `tool_choice`.
- **Quality runs keep the cache off** unless `--cache`. The red team ran with it on, for
  r31.
- **Threshold 0.97 with a 0.02 margin,** fixed before the new pairs were checked. A lower
  hit rate, chosen for safety. The condition-words rule wasn't needed, because the new
  pairs had no wrong hit.

**Follow-ups:**

- s25 and `agent_search_first`: say in the forced search's message that the customer
  asked for an action, or route action-plus-question requests to plain `agent`. Measure
  it on new scenarios.
- Condition words (opened, unopened, sealed) in the exact part of the cache key, measured
  on new near-miss pairs.
- A held-out routing set, and a v12 held-out run.
- The model-calling security and integration tests could use stored rewrites.

## Session 16: FastAPI service, Streamlit UI, final held-out run, docs and v1.0.0 (2026-12-02)

**Goal:** serve v12 through an API and a UI without changing its behaviour; run v12 once
on the held-out set and compare it like for like with v7 and v10; rewrite the docs for a
first-time reader; check the README from a fresh clone; release v1.0.0.

**Built:**

- **`api/`:** FastAPI with demo sign-in.
  - Identity comes only from a server-side session token. Request bodies refuse unknown
    fields and have no user field. Drafts are bound to the session that was shown them.
  - A per-session rate limit, one error shape, CORS for the UI only, and a health check
    that runs the index self-check with the agent key.
  - The admin key is never loaded (`load_role_settings`). The MCP servers it starts use
    the same loader.
- **`ui/`:** Streamlit, through the API only.
  - The picker ("Staff (demo)" for agent_01) and a demo sign-in note.
  - Badges for route, cache and time; sources; a draft card with Approve and Reject;
    Phoenix trace links.
- **Scripts:** `bootstrap.py` (the first run in one command, re-runnable, no key printed)
  and `run_app.py` (the API and the UI together).
- **Held-out tooling:** `evaluate.py --heldout --rejudge`, `route_eval.py --heldout` and
  `heldout_routes.jsonl`, labelled before the run.
- **Docs:**
  - the README rewritten, with screenshots taken by Playwright through Edge from a scratch
    environment;
  - `architecture.md` (Mermaid), `setup.md` (Windows and Linux) and `limits.md`;
  - ADR 0013;
  - `results/heldout/report.md`.
- **Tests:** 46 new unit tests.
  - API: no id field anywhere, another session's draft refused, an unknown token refused,
    the rate limit, health, CORS, no secret in errors, no admin key.
  - UI smoke tests with AppTest.
  - Bootstrap: placeholders, no `.env` created, no key printed.

**Results:**

- **Held-out set, all judged with `judge_correctness_v2`:**

  | | v7 | v10 | v12 |
  |---|---|---|---|
  | Correctness | 18/25 | 15/25 | 17/25 |
  | Recall@5 | 20/22 | 15/22 | 20/22 |
  | False handoffs | 4/21 | 10/21 | 4/21 |

  - Golden (same judge): 44/50, 38/50, 44/50.
  - Routing recovers the agent's lost retrieval on unseen questions.
- **v12 and v7 differ on g109 only:** the output guard rejected "15 days, not 14", a
  correction of the customer's claim, and handed off.
- **Router on held-out: 24/25.** g122 went to `agent` by the "still eligible, no date"
  rule.
- **The live API** passed health with every check ok. It answered a cached and a fresh
  question, refused a `user_id` field with 422, and signed out with 204.
- **Overlay fresh-clone check:** passed after two README fixes (below). `bootstrap.py`
  passed 7/7 on an empty clone, and the UI answered a first question in 10.1 s.
- **Groq:** 85 calls.
  - API, UI and screenshots 4; v12 held-out 47; re-judging v7 and v10 held-out 30;
    fresh clone 4.

**Found and fixed:**

- **The copied `.env.example`'s placeholder became Weaviate's admin key.**
  `init_admin_key` treated any value as set, so anyone following the old README had a
  guessable root key. Placeholders now count as unset, with a test.
- **The cache badge.** v12 reports a hit as `hit (0.981)`, so an exact `"hit"` check
  missed it.
- **`--heldout` and `--rejudge` couldn't be combined.**
- **Windows path length.** `pip install` fails in a deeply nested folder: Streamlit 1.68
  ships deeply nested files. The README and setup page say to clone into a short path.
- **Docker Compose names its project after the folder,** so a second clone in a folder
  called `rag-support-assistant` would share the first one's volume. The check used
  `COMPOSE_PROJECT_NAME`.

**Decisions:**

- **Health checks the index with the agent role's key**, which reads both collections.
  The API never holds the admin key.
- **The overlay check now; a true clone from GitHub before tagging.** The true check
  happens after the merge: an empty folder, `.env` from the example with only the Groq
  key, no generated data or caches, and only the README. v1.0.0 is tagged only if it
  passes.
- **Nothing was changed because of the held-out results.**

**Follow-ups (after v1.0.0; all in `docs/limits.md`):**

- the guard's handling of a corrected customer claim (g109);
- the "still eligible" routing rule (g122);
- s19 and s25;
- condition words in the cache key;
- real authentication, a shared session store, and HTTP MCP with per-request auth.

## Planned for Session 15 (done above)

1. **Route knowledge questions to the v7 pipeline** (with v11's freshness, since Session
   14). On knowledge questions the v10 agent trails v7 (golden 70% vs 82%, held-out 56%
   vs 76%, held-out recall@5 68% vs 91%), because it sometimes answers without searching.
   - A router sends policy, product and FAQ questions straight to the pipeline.
   - The agent handles only orders and actions: order lookup, warranty and return
     checks, and tickets.
   - Measure it on the golden set, the scenarios and the red team. The held-out set
     stays frozen, with its one run per stage.
