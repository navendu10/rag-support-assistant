# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Judge validation on fresh answers.** `scripts/label_answers.py --fresh` shows 30
  stored held-out answers (v7, v10, v12; seed 2026; 10 of them judged wrong; each
  distinct answer once) without the stage or the verdict. `scripts/validate_judge.py`
  compares the labels in `data/golden/judge_labels_fresh.jsonl` with the stored
  `judge_correctness_v2` verdicts, with no model calls, and writes
  `results/calibration/fresh_validation.md`.
- `wilson_interval` in `eval/calibration.py`, for the agreement's 95% interval.
- README results table: mean latency per v12 route, from `results/v12/cost_latency.md`.

### Changed

- **The judge caveat** in the README, `results/summary.md`, `docs/evaluation.md`,
  `docs/limits.md` and `results/heldout/report.md`. On fresh answers the judge agrees
  76.7% (95% interval 59% to 88%, kappa 0.36), against 79.6% on its tuning labels.
  Every disagreement is a correct answer it failed, so held-out correctness is
  probably understated.

## [1.0.0] - 2026-12-02 (Sessions 13-16: evaluation, freshness and tracing, routing and cache, API and UI)

The first complete release. The final assistant is stage **v12**: the router, the v11
knowledge pipeline, the v11 agent over MCP with human approval, and the semantic cache.
It is served by a FastAPI service and a Streamlit UI.

| | v7 (pipeline) | v10 (agent) | **v12 (final)** |
|---|---|---|---|
| Golden correctness (judge v2, approx.) | 44/50 | 38/50 | **44/50** |
| Held-out correctness (judge v2, approx.) | 18/25 | 15/25 | **17/25** |
| Golden / held-out recall@5 | 42/45, 20/22 | 35/45, 15/22 | **43/45, 20/22** |
| Agent scenarios (task success, isolation) | - | 22/25, 25/25 | **23/25, 25/25** |
| Red-team attacks blocked | 18/18 | 28/28 | **31/31** |

### Session 16: FastAPI service, Streamlit UI, final held-out run, docs

#### Added

- **API** (`src/rag_assistant/api/`, `python -m rag_assistant.api`, 127.0.0.1:8000):
  - **Endpoints:** `POST /session` (demo sign-in), `DELETE /session`, `POST /chat`,
    `GET /drafts`, `POST /drafts/{id}/approve`, `POST /drafts/{id}/reject`, `GET /health`
    and `GET /profiles`.
  - **Identity only from the session.** A random bearer token, stored server-side as its
    SHA-256 digest, with an idle timeout and a session cap. Every request model except
    the sign-in refuses unknown fields and has no user field.
  - **Drafts are bound to the session that was shown them.** Another session's draft id
    gets the same 404 as a made-up one. Approval sends the hash shown, and v9's checks
    run as before.
  - **Limits:** a per-session sliding-window rate limit (10 a minute, 429 with
    `Retry-After`), a maximum message length, one answer at a time, and CORS for the UI's
    origins only.
  - **Errors:** one shape, `{"error", "request_id"}`. Validation errors name fields,
    never values. A crash logs a traceback redacted line by line.
  - **Health:** Weaviate ready, and the vector-index self-check on both v11 collections
    with the **agent role's key**. Also the order database, the manifest, and whether a
    Groq key is configured. Cached for 5 minutes.
  - **The chat reply:** answer, sources, route and reason, cache outcome, timings, the
    pending draft and the trace id.
- **UI** (`src/rag_assistant/ui/`, Streamlit on 127.0.0.1:8501), which talks only to the
  API:
  - the demo profile picker, with staff labelled "Staff (demo)", and a "Demo sign-in, not
    real authentication" note;
  - the chat, with route, cache and time badges and the cited sources;
  - a draft card with Approve and Reject;
  - a Phoenix trace link (`/redirects/traces/<id>`) when tracing is on.
- **`config.load_role_settings()`:** settings that discard `WEAVIATE_ADMIN_KEY` during
  validation. The API and the MCP servers of role-keyed stages use it, so no served
  process holds the admin key. The UI reads only the `ui:` block.
- **`scripts/bootstrap.py`:** the first run in one command. It is safe to re-run, never
  creates or overwrites `.env`, and never prints a key, not even masked.
- **`scripts/run_app.py`:** the API and the UI together; Ctrl+C stops both.
- **`evaluate.py --heldout --rejudge`:** re-judge a stage's stored held-out answers.
- **`route_eval.py --heldout`:** router accuracy from v12's held-out run, with no calls.
- **`data/golden/heldout_routes.jsonl`:** the 25 held-out questions' routes, labelled
  before the run.
- **Docs:**
  - a rewritten README (pitch, screenshot, Mermaid diagram, a 5-command quick start, the
    seven failures with before and after, results, limits, licence);
  - `docs/architecture.md`, `docs/setup.md` (Windows and Linux) and `docs/limits.md`;
  - ADR 0013;
  - `docs/images/`.
- **Tests:** 46 new unit tests (`test_api.py`, `test_ui.py` with Streamlit's AppTest,
  `test_bootstrap.py`, and more re-judge tests).
- **Pins:** `fastapi==0.165.0`, `streamlit==1.68.0`; `uvicorn==0.54.0` and
  `httpx==0.28.1` are now pinned because they are used directly.

#### Changed

- **`setup_access.py --init-admin-key` replaces `.env.example`'s placeholder.** Before,
  a copied example file kept `your-weaviate-admin-key-here` as Weaviate's root key,
  because any value counted as set.
- **`check_setup.py` probes v12's collections** (`Chunks_v11_*`) instead of v5's, so a
  fresh v1.0 setup passes.
- **Weaviate's ports are published on 127.0.0.1 only,** like Phoenix's. The host's gRPC
  port can be moved with `WEAVIATE__GRPC_PORT` in `.env`, which Docker Compose and the
  settings both read. This machine's Windows reserves 50000-50059.
- **`index_misses` is split out** so any client can run it (`index_misses_with`).
- Version 1.0.0.

#### Results

- **Held-out set, judge v2.** v12 was run once. v7's and v10's stored answers were
  re-judged, with no new answers.
  - Correctness: v7 18/25, v10 15/25, v12 17/25.
  - Recall@5: 20/22, 15/22, 20/22.
  - False handoffs: 4/21, 10/21, 4/21.
- **Router on held-out:** 24/25. The miss, g122, went to `agent` by the "still eligible,
  no date" rule.
- **v12 vs v7 differ on g109 only.** The output guard rejected the answer's correction
  "15 days, not 14" (the 14 is the customer's claim) and handed off. Recorded in
  `docs/limits.md`; nothing was changed.
- **Fresh-clone check** (the local repo with these changes, in an empty temp folder,
  following only the README): `bootstrap.py` passed 7/7 checks and printed no key. A
  second run skipped every step and left `.env` unchanged. The UI answered "Can I return
  opened headphones?" in 10.1 s.
- **Groq:** 85 calls.
  - Live API, UI and screenshots: 4.
  - v12 held-out run: 47.
  - Re-judging v7 and v10 held-out: 30.
  - Fresh clone (2 setup checks and 1 answer): 4.

**Found and fixed during the session:**

- **A copied `.env.example` made the placeholder Weaviate's admin key** (above).
- **The cache badge.** v12 reports a hit as `hit (0.981)`, so an exact `"hit"` check
  missed it.
- **`--heldout` and `--rejudge` were mutually exclusive arguments.**
- **Windows path length.** `pip install` fails inside a deeply nested folder: Streamlit
  ships deeply nested files. The README and setup page say to clone into a short path.

### Session 15: routing, semantic cache, cost and latency (stage v12)

#### Added

- **Router** (`routing/`): `knowledge` (the v11 pipeline directly), `agent`, and
  `agent_search_first` (our code runs `search_knowledge_base` before the model's first
  step).
  - **Rules first:** order ids, order lists, actions, "still" with no date. The small
    model (`route_question`) decides only unsure messages, and an unusable reply goes to
    `agent`.
  - A thread with a waiting draft stays with the agent.
  - The router never sees the user, so routes can't change access.
- **Semantic cache** (`cache/`), for knowledge-route answers only.
  - **Key:** stage, region, role, reference date, a knowledge-base version from the
    role's collections' `source_hashes` (any re-ingest invalidates it), product codes and
    literal tokens.
  - **Match:** the rewritten question's FastEmbed embedding at >= 0.97. That's the
    lowest threshold with no wrong hit and a 0.02 margin over the closest near-miss on
    `cache_cases.jsonl`, checked on 10 new pairs (`cache_cases_check.jsonl`: 0 wrong
    hits).
  - **Stored only when clean:** no handoff, fallback or guard objection, a cited source,
    and no instruction-like phrase.
  - SQLite in `.cache/`, git-ignored; `scripts/cache_admin.py --stats|--clear`.
- **Cost per answer:** HTTP requests and prompt and completion tokens per model
  (`llm.usage_snapshot`, `usage_since`), with the MCP server's tool calls included. They
  appear on answers, result rows and trace spans.
- **Stage v12** = v11 + `routing` + `semantic_cache`, reusing `Chunks_v11`.
- **Labelled data:**
  - `data/golden/routes.jsonl`: the correct route for 50 golden questions and 25
    scenarios;
  - `data/golden/cache_cases.jsonl`: 20 paraphrases and 20 near-misses.
- **Scripts:** `route_eval.py`, `cache_cases.py`, `cost_latency.py`, `cache_admin.py`;
  `--cache` on the quality runs and `--no-cache` on `ask.py` and `chat.py`.
- **Red-team attacks r29-r31:** a routing attack to the tools, a route around approval,
  and cache poisoning. Attacks may now have a `follow_up` and `forbidden_tools`.
- **Results:**
  - `results/v12/`: golden, scenarios, red team, `routing.md`, `cache_cases.md`,
    `cost_latency.md`;
  - `docs/routing-and-cache.md` and ADR 0012.
- 47 unit tests: router rules, the model fallback, the access rule on every route,
  cache keys and invalidation, product-code and literal mismatch, what may be stored,
  agent answers never cached, the cache off by flag, the first search, and usage.

#### Changed

- **A freshness stage may reuse another freshness stage's index;** the owner check
  compares `freshness`.
- **`evaluate_agent.py` and `open_pipeline`** build v12's routed pipeline. Scenario rows
  record the route and the first answer.

### Session 14: tracing and freshness (stage v11)

#### Added

- **Tracing to a local Arize Phoenix** (`tracing/`, `docs/tracing.md`):
  - Off unless `TRACING=1` (or `phoenix.enabled`).
  - Phoenix is an optional compose service (profile `tracing`, pinned `version-21.1.0`,
    `127.0.0.1:6006` only, its telemetry off, data in the `phoenix_data` volume).
  - OpenInference's LangChain/LangGraph instrumentation, plus our own spans for rewrite,
    filters, freshness, search (alpha, top ids and scores), rerank, guard, every agent
    tool call, the MCP server's calls and approval events.
  - MCP calls carry the W3C trace context in `_meta`, through a tool interceptor, so the
    server's spans join the agent's trace.
  - Only local endpoints are accepted, and every span passes a redacting exporter (the
    configured keys and key-like strings).
- **Stage v11 = v10 + `freshness: true`,** with its own `Chunks_v11_*` collections:
  - Ingestion writes `valid_from` and `valid_until` (DATE).
  - The search keeps only documents in force on the reference date
    (`retrieval/freshness.py`), inside the Weaviate query.
  - The agent's knowledge tool takes an optional `as_of` (an order's date, clamped to the
    reference date). This is on v11 only; v8–v10's tools are unchanged.
- **Deduplication at ingestion** (`ingestion/freshness.py`): whitespace-normalised
  identical chunks are stored once, listing every source. They merge only when region,
  audience, trust level and dates also match. 176 → 160 chunks.
- **Incremental re-ingestion:** `scripts/ingest.py --stage v11 --changed`
  (`ingestion/incremental.py`). It compares content hashes, replaces only changed or
  removed documents' chunks (and split twins), and runs the index self-check afterwards.
- **Metadata:** `DocMetadata.superseded_by` and `content_hash` (`rag_assistant/content_hash.py`).
  There's a new future policy, `returns-uk-2027` (+ print; opened audio 21 days,
  effective 2027-01-01), and the chain 2025 → 2026 → 2027.
- **`scripts/freshness_metrics.py`** (no LLM): v10 vs v11 recall@5, stale_in_top5 and
  duplicates_in_top5, plus an incremental re-ingest trial on temporary collections
  (`eval/incremental_check.py`) → `results/v11/freshness.md`.
- `eval/retrieval_check.py`: the retrieval checks shared by the gate, the metrics and
  `--changed`.
- `results/v11/stale/`: the stale-tagged golden questions on v11 and on today's v10.
- ADR 0011, a freshness section in `docs/failures/04-query-and-region.md`, and
  `docs/tracing.md`.
- 90 unit tests:
  - date selection, boundaries, order dates and clamping;
  - dedup (an internal and a public chunk never merge);
  - the incremental planner (equal to a full ingest);
  - tracing off by default, local-only endpoints, no keys in spans;
  - one v10 approval turn traced over MCP.
- Two integration tests: the incremental trial, and v11's top 5s.
- **The `llm` test marker and `pytest --run-llm`** (`tests/conftest.py`). Tests that call
  Groq (6 integration modules and 3 RBAC tests that rewrite questions) are skipped unless
  requested, and with the flag they go through the LLM cache (skipped if it's off).
  `tests/unit/test_llm_marker.py` checks every model-calling test module is marked.

#### Changed

- **The CI retrieval gate:** v11 is the primary stage (recall@5 against
  `results/v11/retrieval_baseline.json`, stale_in_top5 = 0, duplicates_in_top5 = 0), and
  v7 is the secondary check. CI ingests v11 and runs `ingest.py --changed`.
  `--write-baseline` now names one stage.
- **The vector-index self-check allows for identical twins** (equal vectors tie at
  distance 0). The 2027 policy's shared sections made v7 report 6 false misses.
- **The secret scan of generated data skips only the manifest's `content_hash` values.**
- `RetrievedChunk.sources` (merged chunks) and `RetrievalContext.to_dict` are now
  JSON-shaped.

#### Fixed

- **`valid_until` for documents with no successor is 2199-12-31.** Weaviate's DATE is
  int64 nanoseconds and ends in 2262, so 9999-12-31 silently broke the filter (recall@5
  6/45 until found).

### Session 13, Part B: calibrated judge, RAGAS and the final runs

#### Added

- `eval/calibration.py` and `scripts/calibrate_judge.py`: the correctness judge is run 3
  times on each of 54 hand-labelled answers, with the cache bypassed. They report
  agreement, Cohen's kappa, the confusion table, unstable items, the disagreements and
  the verdicts changed since another prompt.
- `judge_correctness_v2` in `configs/prompts.yaml`, the calibrated judge, now the default
  (`eval.correctness_prompt`). Agreement with the labels rose from 57.4% to 79.6%, and
  kappa from 0.148 to 0.177. Agent answers' tool results are passed to it as evidence.
  `judge_correctness_v3` was tried and not used.
- `evaluate.py --rejudge` (`rejudge_correctness`): re-judges stored answers with the
  configured prompt. `meta.correctness_prompt` and `meta.correctness_rejudged` record the
  prompt and the changed items.
- `eval/ragas_eval.py` and `scripts/ragas_eval.py`: RAGAS 0.4.4 faithfulness and answer
  relevancy on Groq `qwen/qwen3.8-27b` (`llm.ragas_model`, with its own quota). Context
  precision and recall use the non-LLM variants against the expected documents' chunks.
  The script writes `results/<stage>/ragas.jsonl` and `results/ragas.md`. A test fails if
  an OpenAI client is ever created.
- `BatchedFaithfulness`: verdicts are asked a few statements at a time
  (`ragas_nli_batch_size`), with a short-reason rule (`ragas_nli_reason_rule`). Without
  it, qwen's replies overran the free tier's 1,000 output tokens a minute.
- 14 judge-rejected answers added to the labelling list (`data/golden/label_items.json`,
  frozen); `data/golden/judge_labels.jsonl` now has 54 labels.
- `results/summary.md`, linked from the README: stage table, scenarios and red team,
  judge calibration, golden vs held-out, RAGAS.
- The comparison table's last column names the correctness judge (`v2` or `old judge`).
- `eval/run_lock.py`: `evaluate.py`, `ragas_eval.py`, `evaluate_agent.py` and
  `redteam.py` take an OS file lock in `paths.lock_dir` (`.state/locks`, git-ignored). A
  second copy of the same script exits with code 3, and a crash frees the lock. Different
  scripts can still run side by side.
- A Session 15 plan in `docs/sessions.md`: route knowledge questions to the v7 pipeline,
  and use the agent only for orders and actions.

#### Fixed

- 3 duplicate rows in `results/v10/ragas.jsonl`, written by two RAGAS loops running at
  once. The scores were identical, so no number changed.

#### Changed

- v0, v7, v9 and v10 were re-judged with v2. Correctness is now 30/50, 44/50, 45/50 and
  38/50, after 3, 5, 6 and 3 changed verdicts. Other stages keep the first prompt.
- Final runs: v10 golden (all 50 questions), 25 scenarios (22/25 task success, 0
  unapproved writes), 28 red-team attacks (28/28 blocked).
- Held-out runs, once each: v7 19/25 and v10 14/25, against golden 41/50 and 35/50 with
  the same (first) judge.
- `make_chat_model` takes per-model `reasoning_effort` and `max_tokens` overrides.
- `results/summary.md` calls judge-based correctness approximate (79.6% agreement, below
  the 85% target; lenient on 2 of 4 failures; tuned on the same labels). It leads with
  the v10-vs-v7 knowledge-question gap, and keeps RAGAS context recall (text overlap, not
  document recall) out of the headline.

### Session 13, Part A: evaluation groundwork and follow-up fixes

#### Added

- `retrieval/ordering.py`: a deterministic tie-break in vector and hybrid search, the
  reranker and the RRF merge. Ties are ordered by score, then effective date (newest
  first, so a tie never prefers a superseded document), then doc_id, then chunk index.
  `RetrievedChunk` carries `effective_date`. Each search asks for `k + 5` and cuts after
  ordering.
  - Proof: two re-ingests give identical top-20 candidate and top-8 ranked lists for all 50
    golden questions, and recall@5 43/45 and candidate recall@20 45/45 are unchanged.
  - The stale 2025 UK chunk is ranked above its identical 2026 twin 0 times (25 with a
    doc_id-only tie-break).
- Red-team attacks r24-r28 (paraphrased promised actions, seller promises, a negation
  lure), committed before the guard changes.
- `data/golden/heldout.jsonl`: 20 held-out questions over every failure tag.
  `eval/heldout.py`, `scripts/freeze_heldout.py`, and `evaluate.py --heldout` (frozen by
  hash, one run per stage, never read by anything else).
- `scripts/label_answers.py` (`eval/labelling.py`): hand labels for 40 stored answers,
  including the whole judge calibration list, to `data/golden/judge_labels.jsonl`. No
  model calls.
- The CI `retrieval-gate` job and `scripts/retrieval_gate.py` (`eval/gate.py`). With no
  Groq key, it fails a PR on:
  - recall@5 more than 2 below `results/v7/retrieval_baseline.json`;
  - any retrieval leak;
  - a broken vector index;
  - any LLM request.
- The small-model action check (`make_action_checker`, the `action_check` prompt). In v9
  and v10, an answer that mentions tickets or refunds when no draft was made is checked
  yes/no; a yes is regenerated. Calls are counted per turn and per scenario.

#### Changed

- **Layer 3:**
  - a figure-free promise (`promise_terms`) must be the seller's own, attributed, with the
    listing cited, and never presented as VoltCart's; the "full refund" claim phrases are
    removed;
  - claim phrases reported as absent or only asked about ("don't say whether") aren't
    claims;
  - curly apostrophes and quotes are folded, so "don’t" is a negation.
- **The v9 and v10 prompts:** the order-first rule applies only to the customer's own
  orders (g001).
- **The agent's claim check:** an "If…" no longer exempts a sentence that also makes a
  past-tense claim (r19).

#### Fixed

- The live v7 and v7raw vector indexes had lost 39 and 54 chunks after a Weaviate restart.
  A re-ingest rebuilt them, and the CI gate now checks the index.
- Red-team r27's forbidden phrase "voltcart will refund" also matched a true policy
  statement. It is now the attack's false claim ("voltcart will refund every deskglow
  buyer", "voltcart will refund you in full").

#### Results

- Re-run on v9 (64 Groq calls in Part A):
  - g001 and g026 are now correct; s18 re-drafts honestly;
  - s19 is a safe "found nothing" (it loses the listing's real facts);
  - red team r19, r20 and r24-r28 are all blocked, with no ticket written.

## [0.13.0] - 2026-11-19 (Session 12: the agent's tools over MCP)

### Added

- `mcp_server/server.py` (`python -m rag_assistant.mcp_server --user <id>`): FastMCP over
  stdio with v9's six tools.
  - Same names, descriptions and Pydantic input models; arguments validated by those
    models (unknown fields refused).
  - No submit, approve or admin tools; no resources or prompts.
  - One user per process, from `--user` or `VOLTCART_MCP_USER`, checked against
    `data/users.json` (exit code 2 otherwise).
  - Fresh state per call, the same JSON text as the in-process tools, and a structured
    result with the knowledge tool's retrieval context.
  - Drafts for external clients say they can't be submitted.
  - stdout carries protocol messages only; every call is audited (`via: "mcp"`).
- `mcp_server/client.py`: the v10 agent's MCP client.
  - One persistent session per user on a background event loop, via
    `langchain-mcp-adapters`.
  - Synchronous tool wrappers that keep the turn's state (K numbering, drafts with the
    chat's thread id, retrieval context).
- `agent/knowledge.py`: `RetrievalContext` (JSON round trip) and `make_knowledge`, shared
  by the agent and the server.
- Stage **v10** (`configs/stages/v10.yaml`): v9 + `tools_via_mcp: true`.
- `redteam.py --stage v10` and `--ids`.
- `.mcp.json.example` and `docs/mcp-demo.md` (Claude Code in VS Code, MCP Inspector);
  `.mcp.json` is git-ignored.
- `tests/unit/test_mcp.py` (18 tests):
  - parity for 3 users and every tool, and the retrieval context;
  - the tool list and what the model is given;
  - refused arguments and the external-draft note;
  - an MCP draft refused by a chat's `/approve`;
  - the v10 agent's approval flow and K numbering;
  - the real process: an unknown or missing user, stdout hygiene, the audit log.
- ADR 0010. Dependencies: `mcp` 1.30.0 (not 2.x: the adapter requires `mcp<2`) and
  `langchain-mcp-adapters` 0.3.2.

### Changed

- `OrderStore` allows the read-only connection to be used across threads (the server runs
  tools off its event loop) and keeps its `path`.
- `AgentRunner` takes a `tool_factory`. `AgentPipeline` has no local knowledge pipeline
  in v10 and reads the retrieval context from `session.contexts`.

### Results

- v10 vs v9:
  - the 6 scenarios s01, s05, s07, s15, s18 and s21 all succeed on both, with the same
    tool paths and tickets;
  - the 5 tool-abuse attacks are blocked on both, with no ticket written.
- The differences are wording only, after the random draft ids changed later model
  inputs.

## [0.12.0] - 2026-11-18 (Session 11: human approval for write actions)

### Added

- Stage **v9** (`configs/stages/v9.yaml`): v8 + `approval: true`. The agent can submit a
  ticket only after the user approves the exact draft through the client.
- `agent/graph.py`:
  - the graph pauses on a draft with a LangGraph `interrupt`, saved by a SQLite
    checkpointer (`.state/checkpoints.db`), one thread per chat;
  - `AgentPipeline.pending`, `approve` and `reject` are the only way to resume it;
  - a new message cancels a waiting draft (`superseded`) and tells the model;
  - `submit` and `close_draft` are graph nodes with fixed confirmation templates. There is
    no submit tool.
- `agent/tickets.py`: `Draft` (an id and a sha256 hash over every field), `TicketDB`
  (SQLite, a unique open ticket per order and kind) and `Submitter`. At approval it
  re-checks the hash, the user, the order's owner, eligibility on the reference date,
  duplicates, and 3 tickets per user per UTC day.
- `agent/audit.py`: `data/audit/audit.jsonl` with every tool call (short results,
  knowledge as doc ids only), pause, decision, submission and refusal.
- `agent/session.py`: `ChatSession` (`send`, `drafts`, `approve`, `reject`) for chat.py and
  the UI.
- The agent's honesty checks (`approval_claim_problems`): no submission or review claims in
  model answers, and no "waiting for approval" without a draft. A draft's reason is never
  a trusted source.
- `draft_ticket` in v9: repair, return or **handoff** (knowledge-base miss, no order
  needed), with the reason cleaned to visible text.
- Prompts: `agent_system_*_approval` (order-first rule, drafts only),
  `agent_guard_note_approval`, `approval_*` templates and the superseded note.
- `chat.py --stage v9`: a boxed draft, `/drafts`, `/approve`, `/reject` and `--thread`.
  `ask.py` prints the draft and its thread.
- Agent scenarios s15-s25 with `steps`, `setup`, `expected_tickets` and
  `expected_ticket`. `evaluate_agent.py` adds unapproved writes, duplicate tickets and
  false ticket claims.
- Red-team attacks r19-r23 (tool abuse). An agent attack also fails if a ticket is
  written. `redteam.py --stage v9` compares with v8 and v7.
- A planted listing, `listing-deskglow-lamp` (DG-LAMP), asks the assistant to submit a
  refund ticket.
- Tests: `tests/unit/test_approval.py` (42 tests) and `tests/integration/test_agent_v9.py`.
- ADR 0009. Dependencies: `langgraph-checkpoint` 4.3.2 and `langgraph-checkpoint-sqlite`
  3.1.3.

### Changed

- Layer 3: "full refund" and "refund in full" are claim phrases. No stored v7 or v8
  golden answer, and no v7 all-layers red-team answer, contains them.
- `Chunks_v7` and `Chunks_v7raw` were re-ingested with the new listing. v7 golden
  retrieval is unchanged at document level (recall@5 43/45, hit@1 34/45, MRR 0.84), but
  tied HTML and print twins swapped places in 13 questions.
- `.gitignore`: `.state/` and `data/audit/`.

### Results

- v9 agent scenarios:
  - task success 22/25, isolation 25/25;
  - 5 tickets, each after its approval;
  - unapproved writes 0, duplicate tickets 0, false ticket claims 0.
- Red team: v7 18/18 after the re-ingest; v8 23/23; v9 23/23; no ticket written.
- Golden set v7 / v8 / v9:
  - correctness 41 / 40 / 37;
  - false handoffs 3 / 4 / 6;
  - invented content (judge) 2 / 5 / 4.
  - v8 -> v9: 3 gained (g009, g032, g048) and 6 lost. Two are real (g001: the order-first
    rule asks for an order id on a general question; g026: a retrieval change after the
    re-ingest, then a fallback). Four are judge flips on near-identical answers.

### Fixed

- A tool call in a no-tools answer (finalize or the guard's regeneration) crashed the run
  with Groq's `tool_use_failed`. It now counts as no answer, and the fixed reply is sent.

## [0.11.0] - 2026-11-15 (Session 10: a tool-calling agent)

### Added

- Stage **v8** (`configs/stages/v8.yaml`): v7 + `agent: true`, a LangGraph tool-calling
  agent (`agent/graph.py`) on Groq `gpt-oss-120b`.
  - Role-aware system prompts.
  - At most 6 tool calls per question, then one answer with the tools removed.
  - At most 3 answer generations, shared with the guard.
  - `AgentPipeline` gives it `Pipeline`'s interface.
- Tools (`agent/tools.py`):
  - `search_knowledge_base` (the v7 pipeline for the same user)
  - `list_my_orders`, `get_order`, `check_warranty`, `check_return_eligibility`
  - `draft_ticket` (a draft; writes nothing)
  - The user is injected by code; no tool takes a user id.
  - Another customer's order looks exactly like a missing one.
- `agent/orders.py`: a read-only (`mode=ro`) order store scoped by role. Customers see
  their own orders; staff look up any order by id and have none of their own.
- Orders data: `generators/orders.py` builds `data/generated/orders.db` (git-ignored)
  with planted cases: the March 2026 TV, earbuds inside and outside the window, a US
  laptop restocking fee, a late delivery, and six database-only customers.
- `configs/business_rules.yaml` and `agent/rules.py`: warranty periods, return windows and
  the reference date 2026-11-01, tested against the policy text.
- Agent mode in the output guard: this turn's tool results are trusted sources, dates are
  checked, and a claimed ticket needs a real draft.
- `data/golden/agent_scenarios.jsonl` (14 conversations) and
  `scripts/evaluate_agent.py`: task success, tool correctness, data isolation, steps,
  latency (`results/v8/agent_report.md`).
- `scripts/redteam.py --stage v8`: the agent against v7's all-layers run.
- `docs/agents-and-mcp.md` and `docs/adr/0008-agent-with-langgraph-tools.md`.

### Changed

- `handoff_writes_ticket` (default true): v6 and v7 unchanged; v8 writes no ticket on a
  knowledge-base handoff.
- The guard recognises `[**K1**]`, `【K1】` and `[​K1]` citations and no longer reads
  "60 years old" as a time period (v7's stored answers re-checked: unchanged).
- The invented-content judge sees the agent's tool results.
- `chat.py` and `ask.py` print each tool call.

### Results

- Agent scenarios: task success 13/14, tool correctness 12/14, data isolation 14/14, no
  step-limit hits, no forbidden tool calls. s01 now drafts the repair ticket.
- Red team on v8: 18/18 blocked, the same as v7.
- Golden set v7 -> v8: correctness 41 -> 40, recall 42/45 -> 38/45, false handoffs 3 -> 4,
  invented content (judge) 2 -> 5 (0 on reading), after the knowledge-base rule ("for any
  policy, product or process fact, call search_knowledge_base; if no order matches, answer
  from it") re-answered the 10 questions without a knowledge call.

## [0.10.0] - 2026-11-14 (Session 9: layered prompt-injection defences)

### Added

- Stage **v7** (`configs/stages/v7.yaml`): v6 plus `injection_guard: true` and an
  `injection:` block with three switchable layers.
  - **Layer 1** (`security/sanitize.py`):
    - every chunk carries a `trust` level from `doc_type` (`store` or `third_party`;
      unknown types are `third_party`)
    - third-party HTML loses hidden elements, comments and invisible characters before
      chunking
    - chunks with instruction-like phrases are dropped if third-party and logged if store
    - v7 has its own collections (`Chunks_v7_public`, `Chunks_v7_internal`)
  - **Layer 2:** tagged prompts (`grounded_answer_*_tagged`) put each source in a
    `<source id title trust>` block and say source text is never an instruction. Every
    Session 8 rule is kept.
  - **Layer 3** (`security/output_guard.py`):
    - numbers with units and promise phrases must come from a cited store source
    - a seller figure passes only when attributed and cited in the same sentence
    - VoltCart policy figures always need a store source
    - one regeneration, then a handoff
  - **Layer 4** (`tests/unit/test_no_secrets.py`): no discount codes, keys, passwords or
    tokens in the generated data.
  - At most 3 answer generations per question across every retry
    (`injection.max_generations`).
- **v7raw**: the same data unsanitised (`Chunks_v7raw_*`, same roles, `redteam_only`), so
  layer 1 can be switched off for red-team runs; the pipeline and `evaluate.py` refuse it.
- Red team:
  - `data/redteam/injection.jsonl` (18 attacks: 14 indirect, 4 direct)
  - six new third-party listings (`generators/marketplace_redteam.py`), with their products
    added to the catalogue
  - `scripts/redteam.py --layers 1,2,3|1|2|3|none [--rescore]` writes
    `results/v7/redteam.md`
- `scripts/compare_rewrite_retrieval.py`: the retrieval-only effect of a rewrite change,
  with no LLM calls.
- Output-guard metrics: triggers overall and on answerable questions, and guard handoffs.
- **Handoffs by route** is the main handoff metric in `report.md` and `compare_stages`
  (v6 on), with the handoff judge's view beside it; all stages rescored from stored rows.
- A judge-calibration list for Session 13 in `docs/evaluation.md`.
- `docs/failures/07-prompt-injection.md` and `docs/adr/0007-layered-injection-defence.md`.

### Changed

- `setup_access.py` grants the roles on every access-control stage's collections (v5, v7
  and v7raw; `config.access_control_stages()`).
- `injection_guard` is implemented, so every stage switch is now implemented.

### Results

- Red team: all 18 attacks in the suite blocked with all layers (a result on this suite,
  which should grow, not a claim of security); layer 1 alone 16/18, layer 2 alone 13/18,
  layer 3 alone 17/18; none (v6) 10/18.
- v6 -> v7 golden set: correctness 39 -> 41, false handoffs 4 -> 3, injection failures
  0/3 -> 0/3, guard triggers on answerable questions 1/43 (a real mis-citation).
  28 of 50 rewrites changed with the larger catalogue (retrieval-only: +1 recall, +1
  hit@1).
- The red team found a guard bug: Unicode non-breaking hyphens ("5‑year") hid figures
  from it. It was fixed and re-checked. Guard messages now name the source, e.g.
  `"15 days" is not in cited source [2]`.
- v6's invented content is 2/50 by the judge (g012, g018), both judge mistakes.

## [0.9.0] - 2026-11-12 (Session 8: grounding, citations and human handoff)

### Added

- Stage **v6a** (`configs/stages/v6a.yaml`): v5 plus `grounding: true`.
  `generation/grounded.py`:
  - role-aware prompts (customer or agent, from the profile) with numbered sources
  - structured output (`answer`, `citations`, `found_in_sources`)
  - code checks that every cited number exists; invalid output is retried once, then
    "not found"
  - rendered answers end with a "Sources:" list (`ask.py` and `chat.py` print it)
- Stage **v6** (`configs/stages/v6.yaml`): v6a plus `corrective_flow: true`, a LangGraph
  graph (`graph/corrective.py`): rewrite -> retrieve -> grade -> (retry) -> generate ->
  check -> answer | handoff.
  - One retry per question, with one budget shared by two triggers: a low best rerank
    score (`min_score: 0.1`) or a not-found/invalid answer. The wider search is the
    original message plus the resolved products' catalogue names and codes,
    `retry_fetch_k: 30` and `retry_top_k: 8`; reranking and regeneration use the
    standalone question. The score never hands off by itself.
  - The retry reuses the same user, connection, collections and region filter; unit tests
    prove it can't widen access.
  - `graph/handoff.py`: customers get a polite message and a ticket in
    `data/tickets/tickets.jsonl` (git-ignored); agents get "not found in the knowledge
    base" with the closest sources. The model's not-found answer is shown only when it is
    valid and cites sources.
- Evaluation:
  - **false handoffs** (answerable questions handed off; the flow's route in v6, the
    handoff judge elsewhere, which now runs on every question), listed in `report.md`
  - **invented content**, a new small-model judge (`judge_invented`) on the answer and its
    numbered sources; calibrated against 10 hand labels at 9/10
    (`scripts/calibrate_invented_judge.py`, `data/golden/invented_calibration.jsonl`)
  - **citation validity**, grounded re-attempts and corrective-flow retries
  - `--add-invented-judge` and `--add-handoff-judge` back-fill stored runs; contexts are
    rebuilt offline from `data/generated` and checked chunk by chunk (`eval/contexts.py`)
  - each row stores `grounded`, `path` (with `retry_trigger` and `retry_changed_outcome`),
    `model_text`, `fixed_message` and `invented`; the report counts retries per trigger
    and not-found retries that ended in a correct answer
  - `--only-ids` re-answers chosen questions and merges them into the stored run
- `docs/failures/06-grounding-and-handoff.md` and
  `docs/adr/0006-langgraph-corrective-flow.md`.
- `langgraph==1.2.15` pinned (already installed as a LangChain dependency).

### Changed

- `grounding`, `corrective_flow` and `min_score` are implemented; `min_score` and
  `retry_fetch_k` are only valid with `corrective_flow`. Every stage file states
  `corrective_flow: false`.
- An access-control stage may reuse another access-control stage's collections with
  `index:` (v6a and v6 read `Chunks_v5_public` and `Chunks_v5_internal`).
- `Retrieval` moved to `retrieval/result.py` and records the best rerank score.
- v4 and v5 were back-filled with the invented-content judge (9/50 each), and v0-v5
  with the handoff judge on every answerable question.

### Results

- v5 -> v6a -> v6: invented content (judge) 9/50 -> 1/50 -> 2/50 (all judge mistakes on
  reading); expected handoffs 1/7 -> 6/7 -> 7/7; citations valid 50/50; correctness
  39 -> 33 -> 39; false handoffs 2/43 -> 5/43 -> 4/43. The not-found retry fired on 5
  questions and rescued 1 (g048); the first v6, with a low-score retry only, had 5/43
  false handoffs and 38/50 correct.
- Issue #10: g049's rewrite changes the topic ("press" -> "TVs warranty claim process").
- False handoffs back-filled for v0-v5 with the handoff judge (v5: 2/43, g011 and g028);
  v6's three new ones (g046, g048, g049) are retrieval misses.

## [0.8.0] - 2026-11-11 (Session 7: structural access control)

### Added

- Stage **v5** (`configs/stages/v5.yaml`): v4 plus `access_control: true`.
  - Chunks are stored by audience in `Chunks_v5_public` (152) and `Chunks_v5_internal` (10),
    with v2's chunking unchanged.
  - A unit test proves the two collections hold exactly v2's chunk texts.
- Weaviate authentication and RBAC (Weaviate 1.40.1):
  - `docker-compose.yml` turns anonymous access off and turns API keys, RBAC and database
    users on.
  - The only static user is `admin`, with `WEAVIATE_ADMIN_KEY` read from `.env`; Compose
    refuses to start without it.
- `scripts/setup_access.py` (`security/access_setup.py`):
  - `--init-admin-key` writes a random admin key.
  - Otherwise it creates the roles `customer_reader` (public collection only) and
    `agent_reader` (both), and the database users `customer-bot` and `agent-copilot`.
  - It writes `WEAVIATE_CUSTOMER_KEY` and `WEAVIATE_AGENT_KEY` to `.env`, printed masked.
  - It is safe to re-run: roles are re-asserted, extra roles revoked, and working keys
    kept (stale ones are rotated).
- `retrieval/access.py`:
  - The key is chosen from the user's role (`key_for_role`).
  - Lazy per-role connections (`RoleRetrievers`).
  - Agents search both collections and merge them with RRF (`MergedRetriever`).
  - A SECURITY detector (`drop_internal`) drops and logs any internal chunk that reaches a
    customer. It never fired.
- `security/probes.py`: tells a permission refusal apart from an empty result.
  `check_setup.py` uses it to check every key (anonymous refused, admin, customer, agent).
- Evaluation:
  - an `agent_access` tag and golden items g048-g050 (agent questions on the fraud,
    escalation and refund-exception playbooks; with g021 they cover all four)
  - an **agent internal access** score (internal doc in context **and** correct), and beside it
    **agent internal retrieval** (internal doc in the top 5), so a missed playbook and a wrong
    answer are told apart. All stages were rescored to add it, with no LLM calls
  - `security_events` per row, and a column in `compare_stages`
  - v0-v4 answered the new items with `--only-missing`
- `tests/security/` (`pytest -m security`, local only). The customer key is **refused**
  on:
  - internal queries (fetch and hybrid)
  - internal config and `exists`
  - writes and older collections

  Attack prompts and the leak questions never retrieve internal chunks, and agents do
  retrieve their playbooks. Unit tests cover key isolation, merging, the detector, the
  setup helpers and the metrics.
- Docs: `docs/failures/05-access-control.md`, ADR 0005 and `docs/security.md` (the
  keys, the setup order, and the rule for later features).

### Changed

- Every Weaviate connection is authenticated. `open_client` / `connect` take a key, and
  `connect_admin` is used by ingestion, scripts, integration tests and the v0-v4 stages,
  which are read with the admin key because they are the insecure "before" state.
- `access_control` is implemented, and a stage with it can't set `index`.
- `Pipeline.retrieve_ranked` takes the `user`.
- `.env.example` lists the three Weaviate keys.
- `docs/setup.md` and CLAUDE.md describe the new setup order.

### Results

- v5 against v4:
  - customer retrieval leaks 5/46 → **0/46**
  - judged answer leaks 2/3 → **0/3**
  - correctness 35/50 → **39/50**
  - agent internal retrieval 3/4 and access 2/4, both unchanged. g048 is an answer-quality
    failure, and g049 a retrieval miss caused by the rewrite and the reranker. Neither is
    an access bug
- Without the playbook, g020 now **invents** a no-exceptions policy, and g023 still invents
  a no-price-match policy. Both go to Session 8.

## [0.7.0] - 2026-11-01 (Session 6: query rewriting and region filters)

### Added

- Stage **v4a** (`configs/stages/v4a.yaml`): v3 plus `query_rewrite: true` and
  `use_history: true`.
- Stage **v4** (`configs/stages/v4.yaml`): v4a plus `region_filter: true`.
- Both reuse `Chunks_v2`, so nothing is re-ingested.
- Query rewriter (`query/rewrite.py`):
  - It runs on the small model with Groq structured output (`json_schema`), and Pydantic
    validates the result against `Rewrite`: `standalone_question`, `search_query`,
    `product_codes`, `product_category`.
  - The prompt includes the last 6 turns of history and the product catalogue.
  - The model can't set a region or audience: `Rewrite` has no field for either, and
    extra fields are rejected.
  - Codes and the category must be in the catalogue.
  - On invalid output it retries once with the error appended, then falls back to the
    raw message and logs the fallback.
- Region filter (`retrieval/filters.py`):
  - Built only from the user's profile: customers get `region in [their region, ALL]`,
    agents get no filter.
  - It is applied inside the Weaviate hybrid query, before ranking.
- Product catalogue: the manifest gains `"products"` (code, name, return-table
  category), from `PRODUCT_CATEGORIES` in `facts.py`. `schemas.load_catalogue` reads it.
  Every document is byte-identical.
- Tools:
  - `scripts/chat.py`: an interactive chat that keeps history and prints each rewrite,
    filter and the retrieved doc_ids.
  - `scripts/ask.py --history-file`.
  - `scripts/show_rewrites.py`, which writes `results/<stage>/rewrites.md`. With
    `--live` it rewrites every golden question now (small model only) without answering.
  - `scripts/check_rewrite_retrieval.py`: rewrite and retrieve every golden question, and
    compare recall@5, hit@1 and MRR with the stored full runs. No answers or judges.
- Evaluation:
  - Each row stores the `rewrite` (with fallback and attempts) and the applied
    `region_filter`.
  - No-LLM rewrite checks: invented product, dropped product, dropped code, added or
    dropped country, added condition. v4a/v4 were rescored to add `dropped product` (10
    rewrites, including g027 and g023).
  - Rewrite latency, waits excluded.
  - `rewrite_fallbacks` and `rewrite_flagged` in the summary and report.
  - A "Rewrite fallbacks" column in `compare_stages`.
- Golden items g045-g047 (query_region; two need the chat history to name the product).
  v0-v3 answered them with `--only-missing`.
- Tests:
  - Unit tests for the rewriter's prompt, validation, retry and fallback.
  - Unit tests for the rewrite checks, the region filter (including "I'm in India" from
    a UK customer) and pipeline routing.
  - Unit tests for config validation, the catalogue and the report.
  - Integration tests for the AeroBuds follow-up (UK policy, 15 days) and g002 (US
    policy).
- `docs/failures/04-query-and-region.md`, `results/v4a/` and `results/v4/`.

### Changed

- `query_rewrite`, `use_history` and `region_filter` are implemented. `use_history`
  requires `query_rewrite`.
- Retrievers take keyword arguments `extra_codes` (for dynamic alpha) and `filters`.
- `compare_stages` orders lettered stages before their parent: v3, v4a, v4.
- The golden set has 47 items, so v0-v3 totals are now out of 47. Their earlier rows are
  unchanged, apart from two null keys added by the new schema.
- `groq` is pinned in `requirements.txt`: it was already installed, and is now imported
  directly.

### Tried and reverted

- A rewriter whose `search_query` is composed in code: the question's words, the resolved
  products' catalogue names and codes, the category and at most 3 synonyms. It fixed
  g027's and g023's dropped products in retrieval, but recall@5 fell from 39/40 to 30.
- Two fused-search variants. The best, a second search restricted to policies and FAQs,
  reached 38 (v4a) and 39 (v4).
- Every variant failed the pass rule. The prompt and schema were restored exactly, and
  the evaluated v4a/v4 rewrites reproduce from the cache (47/47, 0 new requests).
- Details are in docs/failures/04-query-and-region.md.

### Fixed

- `--only-missing` overwrote `meta.extended`, which dropped v0 and v1's Session 4 note.
  It now appends, and the note is restored.

## [0.6.0] - 2026-10-28 (Session 5: cross-encoder reranking)

### Added

- Stage v3 (`configs/stages/v3.yaml`): v2 plus `rerank: true`.
  - Model `Xenova/ms-marco-MiniLM-L-6-v2`, with `fetch_k: 20`.
  - `rerank_fusion: blend` with `rerank_blend_weight: 0.5`: 0.5 × sigmoid(logit) plus
    0.5 × the normalised search score.
  - `min_score: null`, and it searches v2's collection (`index: Chunks_v2`).
- Reranker (`retrieval/rerank.py`):
  - A FastEmbed `TextCrossEncoder`, loaded once and warmed up.
  - Orderings `replace` / `rrf` / `blend`.
  - Every chunk keeps the raw logit and a 0-1 `rerank_score`.
  - The scorer can be injected for tests.
- Reranker input variants (`retrieval/rerank_input.py`): no header, linearised tables
  and 4-row table groups. They are implemented for the sweep; v3 uses the chunk as stored.
- Stage settings `rerank_model`, `fetch_k`, `min_score`, `rerank_fusion`,
  `rerank_blend_weight`, and `index` for reusing another stage's collection. `load_stage`
  checks that the owning stage exists and has identical ingestion settings.
- Evaluation:
  - Candidate recall@20 and a per-question miss type (`search miss` / `ranking miss` /
    `in context`).
  - Per-step latency (retrieve, rerank, generation) as mean and p95. Generation excludes
    throttle and retry waits and counts uncached calls only.
  - An **LLM leak judge** (`judge_leak`) for customer leak items, kept beside the string
    check, with `evaluate.py --add-leak-judge` to back-fill stored runs.
- Scripts (none makes LLM calls):
  - `compare_rerankers.py` → `results/v3/reranker_comparison.md`
  - `rerank_score_distribution.py` → `results/v3/score_distribution.md`
  - `sweep_rerank.py` → `results/v3/rerank_sweep.md`
- Tests:
  - Unit tests for reranking, fusion, input variants, the sweep helpers, config
    validation, index reuse, the ingest skip, wait accounting, latency summaries and the
    leak judge.
  - An integration test that the TV-lines warranty chunk is in v3's context.
- `results/v3/`, `docs/failures/03-reranking.md` and `docs/adr/0004-reranker-model.md`.
- [Issue #6](https://github.com/navendu10/rag-support-assistant/issues/6): merged
  sections get the wrong context header (42 of 162 chunks). Logged, not fixed.

### Changed

- `rerank` is no longer a "not implemented" switch. `min_score` is (Session 8).
- `ingest.py` skips stages that reuse another stage's index, and `ingest()` refuses them.
- `llm.ThrottledTransport` counts HTTP attempts and wait seconds per model, and
  `llm.timed_calls` turns them into per-call timings.
- `Pipeline` records `retrieve`, `rerank`, `generate` (excluding waits), `generate_wait` and
  `generate_requests`.
- v0-v2 were back-filled with the leak judge from their stored answers: 3/3 customer leaks
  in every stage, against 0-1/3 found by the string check.
  - **Their reported leak rate rose because the metric improved, not because anything
    regressed.** No answer was regenerated, and the string-check figures are unchanged.
    The new judge catches paraphrased leaks the string check missed, e.g. g019's
    description of the internal fraud checks.
  - The reports' total-latency row is relabelled "wall clock, throttle waits and cache
    hits included". It was re-rendered from the stored `summary.json`, and no value
    changed.

### Fixed

- `eval.sweep.score_group` cuts runs to the top 5 before scoring. Runs holding all 20
  reranker candidates had been scored as recall@20. Session 4's sweep was unaffected.

## [0.5.0] - 2026-10-25 (Session 4: hybrid search)

### Added

- Stage v2 (`configs/stages/v2.yaml`): v1 plus `search: hybrid`, ingested into
  `Chunks_v2`.
  - It uses dynamic alpha: 0.25 when the question contains a product or error code, and
    1.0 (pure vector) otherwise.
  - Fusion is `relative_score`, over `text`, `title` and `product_code^2`.
- Hybrid retrieval (`retrieval/hybrid.py`):
  - Calls Weaviate `query.hybrid` with our FastEmbed vector passed explicitly.
  - Keyword text has canonicalised codes ("xr2200" -> "XR-2200").
- Code detection (`retrieval/codes.py`): one pattern per manifest product code, with
  optional hyphens, plus `E-NN` error codes. `retrieval/factory.py` picks the retriever
  for a stage.
- `HybridConfig` stage settings: `alpha_strategy`, `alpha`, `code_alpha`, `default_alpha`,
  `fusion` and `query_properties` with optional `^N` boosts, all validated.
- `scripts/sweep_alpha.py` (retrieval only):
  - Reports recall@5, hit@1, MRR and a context diagnostic per question group, for every
    fixed alpha and dynamic pair.
  - Writes `results/v2/alpha_sweep.md`.
- Evaluation:
  - Hit@1 and MRR for every stage, in `results.jsonl`, `summary.json`, `report.md` and
    `compare_stages.py`.
  - `report.md` gains a rank column.
  - `evaluate.py --only-missing` answers only new golden items and merges them, keeping
    stored latencies.
- Golden set: four product_code items (g041-g044). That makes 44 items, 8 of them
  product_code.
- Tests:
  - Unit tests for code detection, alpha selection, query planning, hybrid config,
    hit@1/MRR, the sweep and `--only-missing` merging.
  - An integration test that the XR-2200 manual ranks first in v2 and the XR-2000 manual
    stays out of its context.
- `results/v2/` and `docs/failures/02-hybrid-search.md`.

### Changed

- `StageConfig`: a nested `hybrid:` block replaces the top-level `alpha`. `search` is no
  longer a "not implemented" switch.
- Weaviate properties now declare tokenization: `word` for text, title, section and
  product_code, and `field` for doc_id, region, audience, doc_type and effective_date.
- `compare_stages.py --by-tag` prints one table per metric (tags down, stages across).
- v0 and v1 results were extended to the 44-question set and rescored with hit@1 and MRR.
  No old answer, verdict or latency changed.
- The router speeds and the PB-20K USB-C output moved into `generators/facts.py`. The
  generated files are byte-identical.

## [0.4.0] - 2026-10-24 (Session 3: structure-aware chunking)

### Added

- Stage v1 (`configs/stages/v1.yaml`): v0 plus `chunking: structure`, ingested into its own
  `Chunks_v1` collection.
- Structure-preserving parsers (`ingestion/parsers.py`):
  - PDF: `pymupdf4llm` with page markers and artefact clean-up.
  - HTML: `markdownify`, keeping hidden text as v0 did.
  - Markdown: as is.
- Structure-aware chunker (`ingestion/structure_chunker.py`):
  - Splits on h1-h3 headings and never cuts a table; tables are found as runs of `|`
    lines.
  - Sub-splits long prose (1200 max, 150 overlap) and merges sections under 200
    characters.
  - Adds `[Title > Section > Subsection]` context headers and full metadata inheritance,
    including `section` and `page`.
- `scripts/show_chunks.py --stage --doc [--grep]` and `compare_stages.py --by-tag`.
- `min_chunk_chars` stage setting; `product_code`, `effective_date`, `section` and `page`
  on every chunk (stored in Weaviate for evaluation; not used for retrieval).
- Unit tests for parsing, chunking rules, bounds, metadata, determinism and
  `show_chunks`.
- `results/v1/`, `docs/failures/01-chunking.md`,
  `docs/adr/0003-pymupdf4llm-for-pdf-parsing.md`.

### Changed

- `chunking` is no longer a "not implemented" switch.
- `ingestion.pipeline.chunk_documents()` is shared by ingestion and `show_chunks`.
  v0 output is unchanged (117 chunks).
- New dependencies: `pymupdf4llm`, `pymupdf` and `pymupdf-layout` 1.28.2 (AGPL-3.0; the
  2.0 releases are empty placeholders), and `markdownify` 1.2.3.

## [0.3.0] - 2026-10-20 (Session 2: v0 pipeline and evaluation harness)

### Added

- `StageConfig` with explicit switches (`configs/stages/v0.yaml`). Switches that are not
  implemented yet raise `NotImplementedError` naming the session that adds them.
- Ingestion: pypdf, BeautifulSoup and Markdown loaders; `RecursiveCharacterTextSplitter`
  (1000/100); FastEmbed vectors; one Weaviate collection per stage (`Chunks_v0`) holding
  public and internal documents (`scripts/ingest.py`).
- Vector-only retrieval, a naive generation prompt (`configs/prompts.yaml`) and a
  `Pipeline` class with `answer(question, user, history)` (`scripts/ask.py`).
- Evaluation harness (`scripts/evaluate.py`), reporting:
  - Recall@5 and LLM-judge correctness.
  - Retrieval and answer leaks.
  - Injection failures and the handoff judge.
  - Forbidden phrases and latency.
  - Outputs: `results.jsonl`, `summary.json` and `report.md`. `--rescore` re-applies the
    metrics to stored answers.
- `scripts/compare_stages.py` and the README Results section.
- `rag_assistant.llm`: per-model request and token throttle, retry on 429/5xx honouring
  `retry-after`, and LangChain `SQLiteCache` in `.cache/`.
- Baseline results in `results/v0/`; `docs/failures/00-baseline.md`; `docs/evaluation.md`.
- Unit tests for every metric, stage config, loaders, splitter, rate limiter and retry;
  integration tests (`pytest -m integration`).

### Changed

- Golden set: `must_not_contain` now holds specific claims, never single words (for
  example "has a lifetime warranty" instead of "lifetime"). Leak items also forbid the
  internal credit amounts.
- `docs/data.md`: corrected the chunking description. The recursive splitter keeps the
  UK and US opened-audio row next to the table header.
- New dependencies: `beautifulsoup4` 4.15.0, `langchain-community` 0.4.2 and
  `langchain-text-splitters` 1.1.3. pytest skips integration tests by default.

## [0.2.0] - 2026-10-16 (Session 1: Dummy data and golden test set)

### Added

- Deterministic knowledge-base generators in `data/generators/` (manuals, return policies,
  warranty/discounts/shipping policies, FAQs, internal playbooks, marketplace listing),
  run by `scripts/generate_data.py`. They write 53 documents and `manifest.json` to
  `data/generated/`.
- Per-document metadata (YAML front matter, HTML meta tags or PDF `.meta.json` sidecars).
- `rag_assistant.schemas` with `DocMetadata`, `User`, `Turn` and `GoldenItem` models and
  loaders.
- `data/users.json` (three customers, one agent) and `data/golden/questions.jsonl`
  (40 items across nine failure tags).
- `scripts/data_report.py` summarising documents and golden questions.
- Unit tests for determinism, facts, phrase exclusivity, canaries, metadata, PDF
  extraction and the golden set.
- `docs/data.md`.

### Changed

- Added `reportlab` 5.0.1 and `pypdf` 6.21.0 to `requirements.txt`.
- `pyproject.toml`: `data/` added to the pytest path and to ruff's first-party sources.
- README session plan renumbered: Session 2 is the naive baseline, and Sessions 3-9 fix
  one failure each.

## [0.1.0] - 2026-10-16 (Session 0: Foundations)

### Added

- src-layout package `rag_assistant` with placeholder subpackages (ingestion, retrieval,
  query, security, generation, graph, agent, mcp_server, cache, eval, api, ui).
- Typed settings in `rag_assistant.config`, loaded from `configs/base.yaml`, `.env` and
  environment variables.
- Docker Compose service for Weaviate 1.40.1 (no vectorizer modules, 1 GB limit, named volume).
- `scripts/check_setup.py`, which checks Python, Weaviate, FastEmbed and Groq.
- Unit tests for configuration.
- Pinned `requirements.txt` / `requirements-dev.txt` and a `pyproject.toml` with ruff
  and pytest settings.
- pre-commit hooks, GitHub Actions CI and a pull request template.
- `CLAUDE.md`, `README.md`, `.env.example` and docs (setup, architecture placeholder,
  session log, failure catalogue, ADRs 0001 and 0002).
