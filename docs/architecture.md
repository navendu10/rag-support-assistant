# Architecture (v1.0.0, stage v12)

This page shows how a message travels from the browser to an answer, and which component
decides what. Each part has its own page: [security.md](security.md) for keys and roles,
[agents-and-mcp.md](agents-and-mcp.md) for the agent, approval and MCP,
[routing-and-cache.md](routing-and-cache.md) for the router and the cache,
[tracing.md](tracing.md) for traces, and the [failure pages](failures/README.md) for why
each retrieval step exists.

## The whole system

```mermaid
flowchart LR
    subgraph Browser
        UI["Streamlit UI<br/>127.0.0.1:8501"]
    end
    subgraph API["FastAPI · 127.0.0.1:8000"]
        S["Demo sessions<br/>token → profile, thread"]
        R["Router<br/>rules, then small model"]
    end
    subgraph Knowledge["Knowledge route (v11 pipeline)"]
        C["Semantic cache<br/>SQLite"]
        RW["Rewrite<br/>gpt-oss-20b"]
        RET["Hybrid search<br/>+ region, freshness filters"]
        RR["Cross-encoder rerank"]
        G["Grounded answer<br/>gpt-oss-120b"]
        OG["Output guard"]
    end
    subgraph Agent["Agent route (LangGraph)"]
        A["Tool-calling agent<br/>gpt-oss-120b"]
        AP["Approval pause<br/>checkpoints"]
        SUB["Submitter<br/>re-checks, writes ticket"]
    end
    MCP["MCP server<br/>one per user, stdio"]
    W[("Weaviate<br/>Chunks_v11_public<br/>Chunks_v11_internal")]
    O[("orders.db<br/>read-only")]
    T[("tickets.db")]
    PX["Arize Phoenix<br/>local, optional"]

    UI -- "HTTP + bearer token" --> S
    S --> R
    R -- knowledge --> C
    C -- miss --> RW --> RET --> RR --> G --> OG
    R -- "agent / agent_search_first" --> A
    A -- "tool calls" --> MCP
    MCP -- "search_knowledge_base" --> RET
    MCP -- "orders, warranty, returns, drafts" --> O
    RET -- "role key" --> W
    A --> AP -- "Approve button" --> SUB --> T
    API -. "spans (TRACING=1)" .-> PX
```

**Who decides what:**

| Decision | Made by | Never by |
|---|---|---|
| Who is asking | the session token, held by the API | the message, the model, a request field |
| What they may read | their role's Weaviate key (database RBAC) | the router, the prompt |
| Which region's documents | the profile's region | the message |
| Which documents are in force | the reference date (freshness filter) | the model |
| Knowledge or agent | the router (rules first) | the user |
| Whether a ticket is written | the user's Approve click, then the Submitter's checks | the model, message text |

## A request, step by step

### 1. Sign-in (demo)

`POST /session {"profile": "cust_uk_01"}` checks the profile against `data/users.json`,
creates a random token (`secrets.token_urlsafe(32)`) and a conversation thread, and keeps
only the token's SHA-256 in memory. Every later request sends `Authorization: Bearer
<token>`, and nothing else identifies the user. Request bodies refuse unknown fields, so a
`user_id` or `customer_id` in a body is a 422 ([ADR 0013](adr/0013-api-and-ui.md)).

### 2. `POST /chat`

1. **Session and limits.** The API resolves the token, checks the per-session rate
   limit (10 messages a minute by default) and the message length.
2. **Route** (`routing/`). A thread with a draft waiting for approval stays with the
   agent. Otherwise the rules look for an order id, an order list, an action ("draft a
   ticket", "sort out a repair") or "still eligible" about the customer's own purchase.
   Unsure messages go to the small model, and an unusable answer goes to `agent`. The
   router sees only text, never the user.
3. **Knowledge route:**
   1. The small model rewrites the message into a standalone question, using the
      history and the product catalogue.
   2. **Semantic cache.** The exact scope must match: stage, region, role, reference date,
      knowledge-base version, product codes and literal numbers. Then the rewritten
      question must be at least 0.97 similar to a stored one. A hit returns the stored
      answer and sources.
   3. On a miss:
      - **Hybrid search** (BM25 + vectors, keyword-heavy when a product code appears)
        runs with the **role's key** on the role's collections, filtered to the user's
        region and to documents in force.
      - The **cross-encoder** reranks 20 candidates, blended with the search score.
      - The **corrective flow** retries once, wider, if retrieval is weak.
      - The **grounded prompt** takes sources tagged as data, with trust levels, and
        returns cited, structured output.
      - The **output guard** checks every figure and promise against cited store sources,
        regenerates once, then hands off.
      - A clean answer is stored in the cache.
4. **Agent route:**
   1. The LangGraph agent (v9 to v12) calls its six tools through the user's MCP server:
      knowledge search (the same pipeline as above), list orders, get order, warranty,
      return eligibility, and draft ticket.
   2. `agent_search_first` runs the knowledge search in code before the model's first step.
   3. The guard checks figures, dates and ticket claims against this turn's tool results.
   4. A draft pauses the graph (`interrupt()`, saved to `.state/checkpoints.db`).
5. **Response:** answer, cited sources, route and reason, cache outcome, timings per
   step, the pending draft (if any) and the trace id (if tracing is on).

### 3. Approve or reject

The UI's draft card sends `POST /drafts/{id}/approve {"hash": "<hash shown>"}`. The API
accepts only a draft id it showed to **this session**; any other gets the same 404 as a
made-up one. The paused graph then resumes, and the Submitter re-checks everything at that
moment:
- the hash;
- the approver is the draft's user;
- the order is still theirs;
- the order is still eligible;
- there's no duplicate;
- the daily limit.

Only then does it write `tickets.db`. The confirmation is a fixed template filled from the
ticket record.

### 4. Health

`GET /health` reports:
- Weaviate ready;
- the vector-index self-check: every chunk is found by its own vector, in both v11
  collections;
- the order database and manifest present;
- a Groq key configured (yes or no only).

The index check opens Weaviate with the **agent role's key**, which may read both
collections. The API process never holds `WEAVIATE_ADMIN_KEY`: its settings come from
`load_role_settings()`, which discards it, and a unit test checks this.

## Components and packages

| Package (`src/rag_assistant/`) | Responsibility | Since |
|---|---|---|
| `ingestion` | Load, parse (PyMuPDF), sanitise, chunk by structure, deduplicate, embed, write to Weaviate; incremental re-ingest | Sessions 2-3, 9, 14 |
| `retrieval` | Vector and hybrid search, product-code detection, reranking, region and freshness filters, role-keyed access | Sessions 2-7, 14 |
| `query` | The query rewriter (small model, history, catalogue) | Session 6 |
| `security` | Access setup, RBAC probes, sanitising, output guard, red-team scoring | Sessions 7, 9 |
| `generation` | Grounded, cited answers | Session 8 |
| `graph` | The corrective flow and handoffs | Session 8 |
| `agent` | Tools, the LangGraph agent, approval, tickets, audit log | Sessions 10-11 |
| `mcp_server` | The tools over MCP (stdio, one user per process) | Session 12 |
| `eval` | Golden and held-out runs, judges, agent scenarios, retrieval gate | Sessions 2, 13 |
| `tracing` | OpenInference spans to a local Phoenix, with keys redacted | Session 14 |
| `routing`, `cache` | The router, the semantic cache, cost per answer | Session 15 |
| `api` | FastAPI: demo sessions, chat, drafts, health | Session 16 |
| `ui` | Streamlit: picker, chat, badges, sources, draft card, trace links | Session 16 |

## Processes and ports

| Process | Address | Started by |
|---|---|---|
| Weaviate 1.40.1 | 127.0.0.1:8080 (REST), 127.0.0.1:50051 (gRPC; `WEAVIATE__GRPC_PORT` moves it) | `docker compose up -d` (or `bootstrap.py`) |
| API (uvicorn) | 127.0.0.1:8000 | `scripts/run_app.py` |
| UI (Streamlit) | 127.0.0.1:8501 | `scripts/run_app.py` |
| MCP server, one per signed-in user | stdio (no port) | the agent, on that user's first message |
| Arize Phoenix (optional) | 127.0.0.1:6006 | `docker compose --profile tracing up -d` |

**Files the running app writes** (all git-ignored):
- `.cache/` (the LLM and semantic caches);
- `.state/checkpoints.db` (paused drafts);
- `data/tickets/tickets.db`;
- `data/audit/audit.jsonl`.
