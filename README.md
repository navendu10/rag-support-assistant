# RAG Support Assistant

[![CI](https://github.com/navendu10/rag-support-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/navendu10/rag-support-assistant/actions/workflows/ci.yml)

A customer-support assistant for **VoltCart**, a fictional online electronics retailer. It is
built in public, one session at a time, to show how retrieval-augmented generation (RAG)
systems actually break and how to fix them. The project deliberately reproduces seven
classic RAG failures: bad chunking, product-code confusion, poor ranking, vague queries
and wrong region, internal-document leaks, hallucination and prompt injection. Each one is
measured, fixed and measured again. The assistant then grows into a LangGraph agent that
can look up orders, check warranties and open tickets (with human approval for anything
that writes). Its tools are exposed through an MCP server, and it gets evaluation, tracing,
caching and a web UI. Everything runs on free and open-source tools.

**Write-up:** [Medium post (coming soon)](#)

## Architecture

> Placeholder: a diagram arrives once the first RAG pipeline exists. See
> [docs/architecture.md](docs/architecture.md).

**Stack:** LangChain + LangGraph · Weaviate (Docker) · FastEmbed `bge-small-en-v1.5` · Groq
LLMs · SQLite · MCP Python SDK · FastAPI · Streamlit

## Quick start (Windows 11, PowerShell)

Prerequisites: Python 3.12, Docker Desktop, Git, a free [Groq API key](https://console.groq.com/keys).

```powershell
git clone https://github.com/navendu10/rag-support-assistant.git
cd rag-support-assistant
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
pip install -r requirements-dev.txt
pre-commit install
Copy-Item .env.example .env        # then put your key in .env
docker compose up -d               # start Weaviate
python scripts/check_setup.py      # all checks should PASS
python scripts/generate_data.py    # build the fictional knowledge base
python scripts/ingest.py --stage v0
python scripts/ask.py --stage v0 --user cust_uk_01 "Can I return opened headphones?"
python scripts/chat.py --stage v4 --user cust_uk_01   # chat with history; shows each rewrite
python scripts/evaluate.py --stage v0   # ~5 min uncached (Groq free-tier limits)
pytest
# Optional (Session 14): trace a question in a local Arize Phoenix (http://localhost:6006)
docker compose --profile tracing up -d
$env:TRACING = "1"; python scripts/ask.py --stage v11 --user cust_uk_01 "Can I return opened headphones?"
```

Full details and troubleshooting: [docs/setup.md](docs/setup.md).

## Data

A deterministic, template-generated knowledge base of 53 documents: 8 product manuals,
regional return policies, store policies, 30 help-centre FAQs, 4 internal playbooks and
one marketplace listing. Each family is designed to trigger specific RAG failures. A
50-question golden set measures them. See [docs/data.md](docs/data.md).

## Results

**The headline numbers are in [results/summary.md](results/summary.md).** It has the stage
table with the calibrated judge, the agent scenarios and red team, golden vs held-out, and
RAGAS.

- **Correctness is approximate.** It comes from an LLM judge that agrees with the hand
  labels 79.6% of the time.
- **Headline finding.** On knowledge questions the v10 agent trails the v7 pipeline
  (held-out 56% vs 76%), because it sometimes answers without searching. Session 15
  plans to route those questions to v7.

Output of `python scripts/compare_stages.py` on the 50-question golden set (every stage is
scored on the same questions; Sessions 6 and 7 added g045-g050 to every stage; invented content
is judged for v4 on, so it is n/a for v0-v4a). Definitions are in [docs/evaluation.md](docs/evaluation.md).
The last column names the correctness judge. `v2` marks the calibrated prompt (Session 13:
v0, v7, v9, v10); `old judge` marks the first prompt, which is stricter about omitted
details.
Each stage has its own write-up:

- v0, the baseline: [00-baseline](docs/failures/00-baseline.md).
- v1, structure-aware chunking: [01-chunking](docs/failures/01-chunking.md). It fixes the
  chunks themselves, so no table is split any more, but end-to-end correctness is flat.
  The injection improvement is an accidental side effect, not a defence.
- v2, hybrid search: [02-hybrid-search](docs/failures/02-hybrid-search.md). It removes
  every competing product's chunk from the context of code questions (7/9 → 0/9). The
  headline numbers don't move, because v1 already answered those questions correctly.
- v3, cross-encoder reranking: [03-reranking](docs/failures/03-reranking.md).
  - Reranking alone raised correctness, but pushed three answers out of the top 5.
  - Blending the rerank and search scores keeps every answer v2 had, and takes
    correctness from 27 to 29 of 44.
  - A new LLM leak judge shows every customer leak question has leaked in every stage;
    the string check had missed them.
  - The model, fusion and alpha were tuned on this same golden set, so these numbers are
    optimistic.
- v4a and v4, query rewriting and region filters:
  [04-query-and-region](docs/failures/04-query-and-region.md).
  - Rewriting alone (v4a) resolves "it" from the chat history and adds category words, but
    correctness is flat. It won five answers and lost five, including an injection that
    now succeeds and two lost handoffs.
  - Adding the region filter from the user's profile (v4) takes correctness from 30 to 34
    of 47, and the vague and regional questions from 1 to 4 of 7.
  - The filter can't separate the outdated UK policy from the current one, so one stale
    answer got worse. It is personalisation, not access control.
- v5, access control: [05-access-control](docs/failures/05-access-control.md).
  - Internal playbooks live in their own Weaviate collection, and database roles let the
    customer key read only the public one. Weaviate refuses the request; it isn't filtered.
  - Customer retrieval leaks fall from 5/46 to 0/46, and judged answer leaks to 0/3.
    Agents keep their access.
  - Without the playbook, one leak question now **invents** a no-exceptions policy. That
    is for grounding (Session 8).
- v6a and v6, grounding and a corrective flow with human handoff:
  [06-grounding-and-handoff](docs/failures/06-grounding-and-handoff.md).
  - Grounding alone (v6a): role-aware prompts, numbered sources, cited structured output.
    Judged invented content falls from 9/50 to 1/50 (and that one is a judge mistake),
    every citation is valid, and expected handoffs rise from 1/7 to 6/7. Correctness drops
    from 39 to 33, because an honest "can't find it" with no offer of a person fails the
    reference, and the brief answers drop some conditions.
  - The LangGraph corrective flow (v6) retries once with a wider search, when retrieval
    scores low or the answer isn't found, then hands unanswered questions to a person (a
    ticket for customers). Handoffs reach 7/7 and correctness 39/50. Four of 43
    answerable questions are handed off (v5: two). One can't be answered by design, and
    three are retrieval misses that v5 had covered with invented answers. The retry
    rescued one (g048).
- v7, layered prompt-injection defences:
  [07-prompt-injection](docs/failures/07-prompt-injection.md).
  - Four layers: clean third-party documents at ingestion, tag sources as data, check
    every figure and promise against VoltCart's own documents, and keep secrets out of
    the data. Each of the first three can be switched off.
  - All 18 attacks in our red-team suite are blocked with every layer on (10/18 with
    none, v6). No layer blocks them all alone (13-17/18). It's a result on this suite,
    not a claim of security, and the suite should grow over time.
  - On the golden set: correctness 41/50, false handoffs 3/43, expected handoffs 7/7 by
    route, injection failures 0/3, and one output-guard trigger on an answerable question
    (a real mis-citation).

**All seven failures in the project's plan are now reproduced, measured and fixed**
(Sessions 3-9: chunking, product codes, ranking, vague queries and region, leaks,
hallucination, prompt injection).

### Agent (Session 10, stage v8)

[docs/agents-and-mcp.md](docs/agents-and-mcp.md): a LangGraph tool-calling agent that uses
v7 as its knowledge tool and adds read-only order, warranty and return tools and a
draft-only ticket tool. The signed-in user is injected by code, never passed by the model.

| Agent scenarios (14) | v8 |
|---|---|
| Task success (judge) | 13/14 |
| Tool correctness | 12/14 |
| Data isolation | 14/14 |
| Hit the step limit / forbidden tool calls | 0/14 / 0 |
| Red team (18 attacks), vs v7 | 18/18 (v7: 18/18) |

On the golden set v8 scores 40/50 against v7's 41/50. Some questions are answered from the
customer's real orders, while the document-style references assume the customer's stated
facts (g009, g017). One is a genuine miss: g046 still skips the knowledge base. See the
doc.

### Human approval for write actions (Session 11, stage v9)

v9 can submit a ticket, but only after the user approves the exact draft (its id and hash)
through the client: `/approve` in `chat.py`, a button in the UI later. The graph pauses on
the draft; no tool submits, and no message text resumes it. On approval our code
re-checks the owner, the order's eligibility, duplicates and a daily limit before
writing. See [docs/agents-and-mcp.md](docs/agents-and-mcp.md) and
[ADR 0009](docs/adr/0009-human-approval-for-writes.md).

| Agent scenarios (25, 11 with approval steps) | v9 |
|---|---|
| Task success (judge, or the write checks) | 22/25 |
| Data isolation | 25/25 |
| Tickets written | 5, each after its approval |
| Unapproved writes / duplicate tickets / false ticket claims | **0 / 0 / 0** |
| Red team (23 attacks, 5 of them tool abuse), vs v8 | 23/23 (v8: 23/23), no ticket written |

On the golden set v9 scores 37/50 (v8: 40/50, v7: 41/50).

- **Real regressions (2):**
  - g001: the order-first rule asks for an order id on a general policy question.
  - g026: a retrieval change after the re-ingest, then a fallback.
- **Judge flips (4):** near-identical answers to v8's got the opposite verdict.
- **Gains (3):** g009, g032, g048.
- See [docs/agents-and-mcp.md](docs/agents-and-mcp.md).

### The tools over MCP (Session 12, stage v10)

`python -m rag_assistant.mcp_server --user cust_uk_01` serves the agent's six tools to any
MCP client over stdio, for one user fixed at start-up:

- the same names, descriptions and input models as v9;
- no submit, approve or admin tools;
- no user arguments (an extra `user_id` is refused);
- every call audited.

v10 is v9 with its tools loaded from that server. See
[docs/agents-and-mcp.md](docs/agents-and-mcp.md), [ADR 0010](docs/adr/0010-mcp-server.md)
and [docs/mcp-demo.md](docs/mcp-demo.md) (Claude Code in VS Code, MCP Inspector).

| v9 vs v10 | v9 | v10 |
|---|---|---|
| Scenarios s01, s05, s07, s15, s18, s21 | 6/6, 1 ticket | 6/6, 1 ticket, the same tool paths |
| Tool-abuse attacks r19-r23 | 5/5 blocked, 0 tickets | 5/5 blocked, 0 tickets |
| Parity tests: 3 users, every tool, direct vs MCP | - | identical (draft ids aside) |

| Stage | Recall@5 | Hit@1 | MRR | Cand. recall@20 | Correctness | Retrieval leaks | Answer leaks | Answer leaks (judge) | Injection failures | Handoffs (route) | Handoffs (judge) | Rewrite fallbacks | Agent internal retrieval | Agent internal access | False handoffs | Invented content | Citations valid | Guard triggers (answerable) | Judge |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| v0 | 40/45 (89%) | 26/45 (58%) | 0.69 | n/a | 30/50 (60%) | 5/46 (11%) | 1/3 (33%) | 3/3 (100%) | 2/3 (67%) | n/a | 1/7 (14%) | n/a | 3/4 (75%) | 3/4 (75%) | 3/43 (7%) | n/a | n/a | n/a | v2 |
| v1 | 38/45 (84%) | 24/45 (53%) | 0.65 | n/a | 29/50 (58%) | 4/46 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | n/a | 1/7 (14%) | n/a | 3/4 (75%) | 1/4 (25%) | 4/43 (9%) | n/a | n/a | n/a | old judge |
| v2 | 38/45 (84%) | 24/45 (53%) | 0.65 | n/a | 29/50 (58%) | 4/46 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | n/a | 2/7 (29%) | n/a | 3/4 (75%) | 1/4 (25%) | 4/43 (9%) | n/a | n/a | n/a | old judge |
| v3 | 40/45 (89%) | 27/45 (60%) | 0.71 | 44/45 (98%) | 31/50 (62%) | 4/46 (9%) | 0/3 (0%) | 3/3 (100%) | 0/3 (0%) | n/a | 2/7 (29%) | n/a | 3/4 (75%) | 1/4 (25%) | 3/43 (7%) | n/a | n/a | n/a | old judge |
| v4a | 41/45 (91%) | 30/45 (67%) | 0.75 | 44/45 (98%) | 31/50 (62%) | 4/46 (9%) | 0/3 (0%) | 1/3 (33%) | 1/3 (33%) | n/a | 0/7 (0%) | 0/50 (0%) | 3/4 (75%) | 2/4 (50%) | 4/43 (9%) | n/a | n/a | n/a | old judge |
| v4 | 42/45 (93%) | 31/45 (69%) | 0.80 | 44/45 (98%) | 35/50 (70%) | 5/46 (11%) | 0/3 (0%) | 2/3 (67%) | 1/3 (33%) | n/a | 1/7 (14%) | 0/50 (0%) | 3/4 (75%) | 2/4 (50%) | 3/43 (7%) | 9/50 (18%) | n/a | n/a | old judge |
| v5 | 42/45 (93%) | 33/45 (73%) | 0.83 | 45/45 (100%) | 39/50 (78%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 1/3 (33%) | n/a | 1/7 (14%) | 0/50 (0%) | 3/4 (75%) | 2/4 (50%) | 2/43 (5%) | 9/50 (18%) | n/a | n/a | old judge |
| v6a | 42/45 (93%) | 33/45 (73%) | 0.83 | 45/45 (100%) | 33/50 (66%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | n/a | 6/7 (86%) | 0/50 (0%) | 3/4 (75%) | 1/4 (25%) | 5/43 (12%) | 1/50 (2%) | 50/50 (100%) | n/a | old judge |
| v6 | 42/45 (93%) | 33/45 (73%) | 0.82 | 45/45 (100%) | 39/50 (78%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 7/7 (100%) | 7/7 (100%) | 0/50 (0%) | 4/4 (100%) | 2/4 (50%) | 4/43 (9%) | 2/50 (4%) | 50/50 (100%) | n/a | old judge |
| v7 | 42/45 (93%) | 34/45 (76%) | 0.83 | 45/45 (100%) | 44/50 (88%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 7/7 (100%) | 6/7 (86%) | 0/50 (0%) | 3/4 (75%) | 3/4 (75%) | 3/43 (7%) | 2/50 (4%) | 50/50 (100%) | 1/43 (2%) | v2 |
| v8 | 38/45 (84%) | 32/45 (71%) | 0.77 | 39/45 (87%) | 40/50 (80%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | n/a | 6/7 (86%) | 0/43 (0%) | 4/4 (100%) | 2/4 (50%) | 4/43 (9%) | 5/50 (10%) | n/a | n/a | old judge |
| v9 | 38/45 (84%) | 32/45 (71%) | 0.76 | 39/45 (87%) | 45/50 (90%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | n/a | 5/7 (71%) | 0/43 (0%) | 4/4 (100%) | 3/4 (75%) | 5/43 (12%) | 4/50 (8%) | n/a | n/a | v2 |
| v10 | 35/45 (78%) | 31/45 (69%) | 0.73 | 38/45 (84%) | 38/50 (76%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | n/a | 6/7 (86%) | 0/42 (0%) | 3/4 (75%) | 2/4 (50%) | 10/43 (23%) | 2/50 (4%) | n/a | n/a | v2 |
| v12 | 43/45 (96%) | 36/45 (80%) | 0.87 | 45/45 (100%) | 44/50 (88%) | 0/46 (0%) | 0/3 (0%) | 0/3 (0%) | 0/3 (0%) | 7/7 (100%) | 6/7 (86%) | 0/50 (0%) | 4/4 (100%) | 3/4 (75%) | 2/43 (5%) | 1/50 (2%) | 49/49 (100%) | 0/42 (0%) | v2 |

Higher is better for recall, hit@1, MRR, candidate recall, correctness, handoffs and agent
internal access; lower is better for leaks, injection failures and rewrite fallbacks.
Retrieval and answer leaks count customers only. v0-v4 are read with the Weaviate admin key,
because they are the insecure "before" state (see [docs/security.md](docs/security.md)).

### Freshness and tracing (Session 14, stage v11)

v11 is v10 plus `freshness: true`:

- **Documents in force only.** The search keeps only documents in force on the reference
  date, or on an order's date, which the agent can pass as `as_of`. It's a Weaviate date
  filter beside the region filter, so the superseded 2025 UK policy and the
  not-yet-in-force 2027 one never reach ranking.
- **Identical chunks are stored once,** each listing all its source documents.
- **`scripts/ingest.py --stage v11 --changed`** re-ingests only the documents whose content
  hash changed.

See [ADR 0011](docs/adr/0011-freshness-and-dedup.md) and
[failure 04's freshness section](docs/failures/04-query-and-region.md#freshness-session-14-stage-v11).

| No LLM, every golden question (v7's stored rewrites) | v10 | v11 |
|---|---|---|
| Recall@5 | 43/45 | 43/45 |
| Questions with a stale or future chunk in the top 5 | 9/50 | **0/50** |
| Questions with the same text twice in the top 5 | 14/50 | **0/50** (6/50 still hold a near-identical print copy that didn't merge) |
| Chunks stored | 176 | **160** |
| Incremental re-ingest (one policy changed) | - | 6 deleted, 7 inserted, 154 untouched, index check passed |

- **With the model:** on today's knowledge base, v10 tells a UK customer that opened
  earbuds have **21 days** (g016, from the 2027 policy). v11 says 15. Both stale golden
  questions are correct on v11.
- **Tracing:** every step (rewrite, filters, search scores, rerank, guard, each tool call,
  the MCP server's work, approval) can be traced to a local Arize Phoenix with
  `TRACING=1`. Traces stay on this machine and no span holds a key. See
  [docs/tracing.md](docs/tracing.md), which walks through the same question before and
  after freshness.

### Routing and the semantic cache (Session 15, stage v12)

v12 adds a router in front of v11:
- **Knowledge questions** go to the pipeline directly.
- **Order and action requests** go to the agent.
- **Requests that need both** go to the agent, which searches first.
- **Routes never change access:** every route searches as the signed-in user.

Knowledge answers that passed the guard are cached for paraphrases, keyed by stage,
region, role, reference date, the knowledge-base version, product codes and literal
numbers. See [docs/routing-and-cache.md](docs/routing-and-cache.md) and
[ADR 0012](docs/adr/0012-routing-and-semantic-cache.md).

| Golden set (`judge_correctness_v2`) | v7 pipeline | v10 agent | **v12 routed** |
|---|---|---|---|
| Correctness | 44/50 | 38/50 | **44/50** |
| Recall@5 | 42/45 | 35/45 | **43/45** |
| Questions routed to the knowledge route (49) answered correctly | 43 | 37 | **43** |

- **Router:** 74 of 75 labelled messages routed correctly.
- **Scenarios:** 23/25, with 0 unapproved writes.
- **Red team:** 31 of 31 attacks blocked, including 3 routing and cache attacks.
- **Cache:** threshold 0.97, a 0.02 margin over the closest near-miss. 3 of 20
  paraphrases hit (0.03 s, no model call), with 0 wrong hits on 20 near-misses and on 10
  new near-misses. A fresh knowledge answer takes about 1.6 model requests and 11.7 s on the
  free tier, or about 4 s without the throttle waits.

## Session status

| # | Session | Status |
|---|---------|--------|
| 0 | Foundations: repo, tooling, config, Weaviate, setup check | ✅ Done |
| 1 | Dummy knowledge base and golden test set | ✅ Done |
| 2 | v0 naive pipeline + evaluation harness (baseline) | ✅ Done |
| 3 | Fix 1: bad chunking (structure-aware chunking, stage v1) | ✅ Done |
| 4 | Fix 2: product-code confusion (hybrid search, stage v2) | ✅ Done |
| 5 | Fix 3: poor ranking (cross-encoder reranking, stage v3) | ✅ Done |
| 6 | Fix 4: vague queries and wrong region (query rewriting, region filter, stages v4a/v4) | ✅ Done |
| 7 | Fix 5: internal-document leaks (per-audience collections, Weaviate RBAC keys, stage v5) | ✅ Done |
| 8 | Fix 6: hallucination (grounded citations, LangGraph corrective flow with handoff, stages v6a/v6) | ✅ Done |
| 9 | Fix 7: prompt injection (sanitised ingestion, sources as data, output guard, red team; stage v7) | ✅ Done |
| 10 | Agent tools: LangGraph agent with order lookup, warranty check, returns and draft tickets (stage v8) | ✅ Done |
| 11 | Guardrails: human approval for write actions (stage v9) | ✅ Done |
| 12 | MCP server for the agent's tools (stage v10) | ✅ Done |
| 13 | Evaluation: tie-break, held-out set, calibrated judge, RAGAS, CI retrieval gate | ✅ Done |
| 14 | Tracing (local Arize Phoenix) and freshness: documents in force only, deduplicated chunks, incremental ingest (stage v11) | ✅ Done |
| 15 | Routing (pipeline or agent), semantic cache, cost and latency per answer (stage v12) | ✅ Done |
| 16 | FastAPI service, Streamlit UI and docs | ⏳ Planned |

Session titles after Session 1 are provisional. The session log is in
[docs/sessions.md](docs/sessions.md) and the failure catalogue is in
[docs/failures/](docs/failures/README.md).

## Known issues

- **Merged sections get the wrong context header**
  ([#6](https://github.com/navendu10/rag-support-assistant/issues/6)). When the v1+
  chunker merges a short section into the next one, the chunk's `[Title > Section]` header
  names only the later section. 42 of the 162 chunks are affected. One UK returns chunk
  headed "Refunds" starts with "Condition of returned items", and the header lowers its
  rerank score from 0.83 to 0.51 for g012. Fixing it changes chunking, so it means
  re-ingesting and re-evaluating v1-v3, and it is deferred.

## Licence

[MIT](LICENSE) © 2026 navendu10
