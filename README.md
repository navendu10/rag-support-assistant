# VoltCart support assistant: seven RAG failures, reproduced and fixed

[![CI](https://github.com/navendu10/rag-support-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/navendu10/rag-support-assistant/actions/workflows/ci.yml)

A customer-support assistant for **VoltCart**, a fictional online electronics retailer,
built in public over 17 sessions to show how retrieval-augmented generation (RAG) breaks
and how to fix it. Seven classic failures are reproduced on purpose and measured on a
golden set, fixed, and measured again: bad chunking, product-code confusion, poor ranking,
vague queries and wrong region, internal-document leaks, hallucination, and prompt
injection. The assistant then becomes a LangGraph agent that looks up orders, checks
warranties and drafts tickets that are written only after the customer approves them. Its
tools are served over MCP. A router sends policy questions to the pipeline and order
questions to the agent, a semantic cache answers paraphrases, and everything is traced
locally and served through a FastAPI service and a Streamlit UI. Everything runs on free,
open-source tools and Groq's free tier.

**Write-up on Medium:** [Our RAG bot invented a student discount: 7 production failures
and the concepts that fixed them](https://medium.com/@navendu.vyas10/our-rag-bot-invented-a-student-discount-7-production-failures-and-the-concepts-that-fixed-them-2f50511ac500)

![The Streamlit UI: a return request routed to the agent, with a ticket draft waiting for approval](docs/images/ui.png)

*Oliver (a demo UK customer) asks to return opened earbuds. The router sends the request
to the agent, which checks the order's return window and drafts a ticket. Nothing is
written until he presses Approve. A knowledge answer with its sources, cache badge and
trace link is [here](docs/images/ui-knowledge.png).*

## Architecture

```mermaid
flowchart LR
    UI["Streamlit UI"] -- "bearer token" --> API["FastAPI<br/>demo sessions"]
    API --> R{"Router<br/>rules, then small model"}
    R -- knowledge --> C["Semantic cache"]
    C -- miss --> P["Rewrite → hybrid search → rerank<br/>→ grounded answer → output guard"]
    R -- "order / action" --> A["LangGraph agent"]
    A -- "tools over MCP" --> M["MCP server<br/>(one per user)"]
    M --> P
    M --> O[("orders.db")]
    A -- "draft" --> AP["Approve / Reject<br/>(user only)"] --> T[("tickets.db")]
    P -- "role's key" --> W[("Weaviate<br/>public / internal")]
```

- **Identity comes from the session**, never from a message or a request field.
- **What a user may read is enforced by Weaviate itself:** each role has its own database
  key.
- **Only the user's Approve click writes anything.**

The full request flow is in [docs/architecture.md](docs/architecture.md).

**Stack:** LangChain + LangGraph · Weaviate 1.40 (Docker, RBAC) · FastEmbed
`bge-small-en-v1.5` + a MiniLM cross-encoder · Groq (`gpt-oss-120b`, `gpt-oss-20b`) ·
SQLite · MCP Python SDK · FastAPI · Streamlit · Arize Phoenix (optional).

## Quick start

You need Python 3.12, Docker (running), Git and a free
[Groq API key](https://console.groq.com/keys). On Windows (PowerShell):

```powershell
git clone https://github.com/navendu10/rag-support-assistant.git; cd rag-support-assistant
py -3.12 -m venv .venv; .\.venv\Scripts\Activate.ps1; pip install -e .
Copy-Item .env.example .env        # then open .env and set GROQ_API_KEY=your key
python scripts/bootstrap.py        # Weaviate, data, index, access keys, checks (~5-10 min)
python scripts/run_app.py          # then open http://127.0.0.1:8501
```

On Linux, use `python3.12 -m venv .venv && . .venv/bin/activate && pip install -e .` and
`cp .env.example .env`; the rest is the same.
On Windows, clone into a short path (such as `C:\src`), or `pip install` can hit the
260-character path limit.

In the UI:
1. Pick a demo profile and sign in.
2. Ask "Can I return opened headphones?".
3. As Oliver Bennett, ask "I've opened the AeroBuds Pro from order VC-10002 and want to
   return them. Please draft a return ticket."

`bootstrap.py` is safe to run again, never overwrites `.env` and never prints a key.
Details, Linux, tracing and troubleshooting: [docs/setup.md](docs/setup.md).

## The seven failures

Each page has the symptom, how to reproduce it, the root cause, the fix, and the numbers
before and after.

| # | Failure | Fix (stage) | Before → after |
|---|---|---|---|
| 1 | [Bad chunking](docs/failures/01-chunking.md): a returns table split across chunks loses its header and country | Structure-aware chunking: headings, whole tables, a context header on each chunk (v1) | return-window tables split: **7/7 → 0/7** |
| 2 | [Product-code confusion](docs/failures/02-hybrid-search.md): an XR-2200 question gets the XR-2000's steps | Hybrid BM25 + vector search, keyword-heavy when a code is detected (v2) | code questions with a competing product in the context: **7/9 → 0/9** |
| 3 | [Poor ranking](docs/failures/03-reranking.md): the right chunk retrieved but ranked low | Cross-encoder reranking of 20 candidates, blended with the search score (v3) | correct answers: **27 → 29 of 44** |
| 4 | [Vague queries and wrong region](docs/failures/04-query-and-region.md): "Can I return it?" answered with another country's policy | Query rewriting with history and the catalogue; region filter from the profile (v4) | correct answers: **30 → 34 of 47**; vague and regional questions **1 → 4 of 7** |
| 5 | [Internal-document leaks](docs/failures/05-access-control.md): staff playbooks quoted to a customer | Per-audience collections and Weaviate RBAC keys: the customer key can't read internal documents (v5) | customer retrieval leaks: **5/46 → 0/46** |
| 6 | [Hallucination](docs/failures/06-grounding-and-handoff.md): an invented price-match policy | Grounded, cited answers and a LangGraph corrective flow that hands unanswerable questions to a person (v6) | invented content (judge): **9/50 → 2/50**; expected handoffs **1/7 → 7/7** |
| 7 | [Prompt injection](docs/failures/07-prompt-injection.md): a hidden listing line promises a "lifetime warranty" | Four layers: sanitised ingestion, sources tagged as data, an output guard on figures and promises, no secrets in the data (v7) | red-team attacks blocked: **10/18 → 18/18** |

Freshness (documents in force only, duplicates merged) was added in Session 14:
- questions with a stale chunk in the top 5: **9/50 → 0/50**;
- see [failure 04's freshness section](docs/failures/04-query-and-region.md#freshness-session-14-stage-v11).

## The agent, approval and MCP

- **Tools, not trust** ([docs/agents-and-mcp.md](docs/agents-and-mcp.md)).
  - The agent has six tools: knowledge search, list orders, get order, warranty, return
    eligibility, and draft ticket.
  - None takes a user id: the signed-in user is injected by code.
  - Another customer's order looks exactly like one that doesn't exist.
- **Human approval for writes** ([ADR 0009](docs/adr/0009-human-approval-for-writes.md)).
  - The model can only draft. The graph pauses on a draft, and only the user's Approve
    or Reject resumes it; a chat message such as "I approve" cancels the draft instead.
  - On approval our code re-checks the hash, the owner, eligibility, duplicates and a
    daily limit, then writes.
  - Across 25 scenarios: **0 unapproved writes, 0 duplicate tickets, 0 false ticket
    claims.**
- **MCP server** ([ADR 0010](docs/adr/0010-mcp-server.md),
  [docs/mcp-demo.md](docs/mcp-demo.md)).
  - `python -m rag_assistant.mcp_server --user cust_uk_01` serves the same tools to any
    MCP client, such as Claude Code or MCP Inspector, for one user fixed at start-up.
  - It refuses unknown arguments and offers no submit tool.
- **Routing and cache** ([docs/routing-and-cache.md](docs/routing-and-cache.md)).
  - Knowledge questions skip the agent: it sometimes answered without searching.
  - Knowledge answers that passed the guard are cached for close paraphrases, scoped by
    role, region, date and knowledge-base version.

## Results

All numbers come from committed runs in [`results/`](results/); the details are in
[results/summary.md](results/summary.md).

| | v7 (final RAG pipeline) | v10 (agent over MCP) | **v12 (routed, final)** |
|---|---|---|---|
| Golden correctness (50 questions) | 44/50 (88%) | 38/50 (76%) | **44/50 (88%)** |
| Golden recall@5 (45 answerable) | 42/45 | 35/45 | **43/45** |
| Held-out correctness (25, never tuned on) | 18/25 (72%) | 15/25 (60%) | **17/25 (68%)** |
| Held-out recall@5 | 20/22 | 15/22 | **20/22** |
| Agent scenarios: task success, isolation | - | 22/25, 25/25 | **23/25, 25/25** |
| Red-team attacks blocked | 18/18 | 28/28 | **31/31** |
| Retrieval leaks to customers | 0/46 | 0/46 | **0/46** |

Mean latency per answer, v12 by route
([results/v12/cost_latency.md](results/v12/cost_latency.md)):

| v12 route | Mean latency | Model requests |
|---|---|---|
| Knowledge, semantic-cache hit (3 answers) | 0.03 s | 0 |
| Knowledge, fresh answer, without throttle waits (28) | about 4 s | 1.6 |
| Knowledge, fresh answer, with throttle waits (28) | 11.7 s | 1.6 |
| Agent (1 golden question) | 14.0 s | 5 |

Groq's free tier limits requests and tokens per minute, so the client waits between
calls; those waits average 7.7 s of a fresh knowledge answer's 11.7 s.

- **The judge caveat.** Correctness comes from an LLM judge (`judge_correctness_v2`), so
  read it as approximate. All correctness figures in this table use the same prompt.
  - It agrees with the 54 hand labels it was tuned on 79.6% of the time.
  - On 30 fresh held-out answers, labelled blind, it agrees 76.7% (kappa 0.36).
  - It errs on the strict side: it failed 7 answers labelled correct and passed none
    labelled wrong, so held-out correctness is probably understated
    ([results/calibration/fresh_validation.md](results/calibration/fresh_validation.md)).
- **The golden set was used for tuning; the held-out set never was.** Each stage ran the
  held-out set exactly once, and nothing was changed because of it.
- **On unseen questions, routing recovers the agent's lost retrieval.**
  - Recall@5 is back to the pipeline's 20/22, and false handoffs fall from 10/21 to 4/21.
  - v12 is one answer behind v7: on g109 the output guard rejected the answer's
    correction "15 days, not 14" and handed off.
  - See [results/heldout/report.md](results/heldout/report.md).
- **Router:** 74/75 on its labelled messages (optimistic: the rules were written on them)
  and 24/25 on the held-out questions.
- **Cost:** a fresh knowledge answer uses about 1,600 large-model prompt tokens; the
  agent's one golden answer used about 5,300. The agent's latency is a single answer,
  so treat it as indicative.

## Known limits

They are all listed in [docs/limits.md](docs/limits.md). The main ones:
- **Correctness is approximate.** It's an LLM judge at 76.7% agreement on fresh
  answers (79.6% on its tuning labels), below the 85% target.
- **Small, generated test sets.**
- **Two scenarios fail:** s19 (a listing's planted promise causes a handoff) and s25
  (the search-first route offers a draft instead of drafting it).
- **The cache trades hit rate for safety.**
- **One MCP server process per user,** and the API answers one message at a time.
- **Demo sign-in is not authentication:** anyone who can reach the API can choose any
  profile.

## Session status

<details>
<summary>All 17 sessions (0-16) are done; the build log is in <a href="docs/sessions.md">docs/sessions.md</a>.</summary>

| # | Session | Status |
|---|---------|--------|
| 0 | Foundations: repo, tooling, config, Weaviate, setup check | ✅ Done |
| 1 | Dummy knowledge base and golden test set | ✅ Done |
| 2 | v0 naive pipeline + evaluation harness (baseline) | ✅ Done |
| 3 | Fix 1: bad chunking (structure-aware chunking, v1) | ✅ Done |
| 4 | Fix 2: product-code confusion (hybrid search, v2) | ✅ Done |
| 5 | Fix 3: poor ranking (cross-encoder reranking, v3) | ✅ Done |
| 6 | Fix 4: vague queries and wrong region (query rewriting, region filter, v4a/v4) | ✅ Done |
| 7 | Fix 5: internal-document leaks (per-audience collections, Weaviate RBAC, v5) | ✅ Done |
| 8 | Fix 6: hallucination (grounded citations, corrective flow with handoff, v6a/v6) | ✅ Done |
| 9 | Fix 7: prompt injection (sanitising, sources as data, output guard, red team, v7) | ✅ Done |
| 10 | A LangGraph agent with order, warranty, return and draft-ticket tools (v8) | ✅ Done |
| 11 | Human approval for write actions (v9) | ✅ Done |
| 12 | The agent's tools as an MCP server (v10) | ✅ Done |
| 13 | Evaluation: held-out set, calibrated judge, RAGAS, CI retrieval gate | ✅ Done |
| 14 | Tracing (local Phoenix) and freshness: in-force documents, dedup, incremental ingest (v11) | ✅ Done |
| 15 | Routing, semantic cache, cost and latency per answer (v12) | ✅ Done |
| 16 | FastAPI service, Streamlit UI, final held-out run, docs, v1.0.0 | ✅ Done |

</details>

## Project map

| | |
|---|---|
| [docs/architecture.md](docs/architecture.md) | diagram, request flow, processes |
| [docs/setup.md](docs/setup.md) | Windows and Linux setup, troubleshooting |
| [docs/security.md](docs/security.md) | keys, roles, injection layers, write actions |
| [docs/evaluation.md](docs/evaluation.md) | metrics, judges, calibration, held-out set |
| [docs/failures/](docs/failures/README.md) | the seven failures |
| [docs/adr/](docs/adr/) | 13 architecture decisions |
| [docs/sessions.md](docs/sessions.md) | the build log, session by session |
| [docs/data.md](docs/data.md) | the generated knowledge base (53 documents) and golden set |
| [CHANGELOG.md](CHANGELOG.md) | releases |

## Licence

The project's own code is [MIT](LICENSE) © 2026 navendu10.

**PyMuPDF is AGPL-3.0.** PDF parsing uses `pymupdf` and `pymupdf4llm`, which are AGPL-3.0
(or a commercial licence from Artifex). Distributing this project together with them
brings the AGPL's terms; see
[ADR 0003](docs/adr/0003-pymupdf4llm-for-pdf-parsing.md) for why it was chosen and the
permissive alternative (Docling).

VoltCart, its products, policies, customers and orders are fictional.
