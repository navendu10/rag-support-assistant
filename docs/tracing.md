# Tracing with Arize Phoenix (Session 14)

Every question can be followed step by step in a local [Arize Phoenix](https://github.com/Arize-ai/phoenix):
the query rewrite, the filters, the search with its scores, the reranker, the output
guard, every agent tool call, the MCP server's work for that call, and the approval
pause and decision. Tracing is **off by default** and **local only**: nothing is sent
anywhere but the Phoenix container on this machine.

## Start Phoenix and switch tracing on

```powershell
docker compose --profile tracing up -d       # Phoenix next to Weaviate (UI: http://localhost:6006)
$env:TRACING = "1"                           # this shell only
python scripts/ask.py --stage v11 --user cust_uk_01 "What's the return period for opened earbuds in the UK?"
Remove-Item Env:TRACING                      # off again
```

- **Phoenix** is the `phoenix` service in `docker-compose.yml`. It runs only with the
  `tracing` profile, so a plain `docker compose up -d` still starts just Weaviate.
  - The image is pinned (`arizephoenix/phoenix:version-21.1.0`).
  - The port is published on `127.0.0.1` only.
  - Phoenix's own usage telemetry is off (`PHOENIX_TELEMETRY_ENABLED: "false"`).
  - Traces live in the `phoenix_data` Docker volume, outside the repository.
  - **Login is off only because the port is published on localhost.** The compose file
    publishes exactly one Phoenix port, as `"127.0.0.1:6006:6006"`. The image also
    exposes 4317 (OTLP/gRPC) and 9090 (metrics), but neither is published, so nothing on
    the network can reach Phoenix.
    - `docker ps` shows `rag-support-assistant-phoenix-1  127.0.0.1:6006->6006/tcp`.
    - Phoenix turns login on whenever it listens beyond loopback, as it does inside a
      container, and then every export got `401 Unauthorized`. With the port reachable
      only from this machine, login is switched off (`PHOENIX_ENABLE_AUTH: "false"`).
    - **If you ever publish Phoenix on another address, switch login back on.**
- **The switch** is `TRACING=1` (or `true`, `yes`, `on`) in the environment, or
  `phoenix.enabled: true` in `configs/base.yaml`. The block is named `phoenix`, not
  `tracing`, because pydantic-settings would otherwise read the `TRACING` variable as the
  whole block.
- **Who traces:** `ask.py`, `chat.py`, `evaluate.py` and `evaluate_agent.py` call
  `init_tracing` at start-up. The MCP server inherits `TRACING` from the agent that
  starts it.
- **Stop Phoenix** with `docker compose --profile tracing down`. Add `-v` to delete the
  stored traces.

## What is traced

OpenInference's LangChain instrumentation (`openinference-instrumentation-langchain`)
records every LangGraph node, model call (model name, prompt, output, token counts) and
LangChain tool call. Our own spans (`src/rag_assistant/tracing/spans.py`) add the steps
the instrumentation can't see inside:

| Span | Kind | Attributes |
|---|---|---|
| `agent.answer` | AGENT | question, stage, outcome, tools used, whether a draft awaits approval |
| `tool.<name>` | TOOL | arguments (with `as_of` on v11), result status, keys and size, `policies_as_of` |
| `mcp.<name>` | TOOL | in the **server** process: request id, server session, user |
| `pipeline.answer` | CHAIN | the v7/v11 pipeline's question, answer, context ids, handoff reason |
| `rewrite` | CHAIN | search query, standalone question, product codes, fallback, attempts |
| `freshness` | CHAIN | v11: requested `as_of`, search date, reference date, clamped, the rule |
| `filters` | CHAIN | region values, role, access control |
| `search`, `hybrid_search` | RETRIEVER | query, alpha, codes, fusion, collection; top documents with scores; trust levels found |
| `rerank` | RERANKER | query, candidates, top k; output documents with rerank scores |
| `guard` | GUARDRAIL | passed, problems, cited chunks, store sources, tool results |
| `approval.<event>` | CHAIN | `pause`, `approve`, `reject`, `submission`, `refusal`, `superseded`: draft id, hash, order, status |
| `approval.decide` | CHAIN | the client's decision (approve or reject) and its result |

Documents appear in Phoenix's retrieval table: id (`doc_id#chunk`), score, the first 200
characters, and metadata (region, audience, trust, effective date, merged sources).

**One session, one trace.** The agent runs each turn inside OpenInference's
`using_session(thread_id)`, so all of a conversation's traces group under one session in
Phoenix's Sessions view.

**MCP crosses a process boundary.** The agent's MCP client sends the W3C `traceparent`
and the session id in the request's `_meta`. langchain-mcp-adapters 0.3.2 doesn't pass
`_meta`, so a tool interceptor makes the call itself with `ClientSession.call_tool(...,
meta=...)`. The server continues the trace from it, so `mcp.<name>` is a real child of
the agent's `tool.<name>` span. With tracing off, no `_meta` is sent.

## Privacy

- **Local only.** `phoenix.endpoint` must be `localhost`, `127.0.0.1`, `::1` or the compose
  service `phoenix` (`phoenix.allowed_hosts`). Any other endpoint is refused at start-up
  (`NonLocalEndpointError`).
- **No keys in spans.** Every span passes through `RedactingExporter` before export. Any
  attribute or event value containing the configured keys (Groq and the three Weaviate
  keys, held only in memory) or a key-like string (`gsk_…`, `sk-…`, `Bearer …`,
  `api_key=…`, `password: …`) becomes `[redacted]`.
- **Tests** (`tests/unit/test_tracing.py`):
  - Tracing is off by default, and `TRACING=1` turns it on.
  - Remote endpoints are refused.
  - Redaction covers strings, lists and JSON.
  - A v10 approval turn over an in-memory MCP server is one trace, the server span is the
    tool span's child, and no attribute of any span holds a key.
- **Prompts and answers are recorded.** The data is fictional and stays on this machine.
  The 53 spans of the worked example were scanned too: no key-like value.

## Reading a trace: a stale-policy question before and after freshness

The question is golden g016: *"What's the return period for opened earbuds in the UK?"*,
asked as `cust_uk_01`. The correct answer is **15 days**, from the 2026 UK policy. The
knowledge base also holds the superseded 2025 policy (14 days) and, since Session 14, a
2027 policy that isn't in force yet (21 days). Both traces were captured with
`TRACING=1 python scripts/ask.py --stage v10|v11 ...` and read in Phoenix's trace view.

**v10, before** (36 spans; answer: *"…within **21 days**…"*, wrong):

```
agent.answer [AGENT] stage v10, outcome answered
├─ LangGraph: model (ChatGroq gpt-oss-120b, tool call) -> tools -> model -> guard
├─ tool.search_knowledge_base [TOOL] question "return period for opened earbuds in the UK"
│  └─ mcp.search_knowledge_base [TOOL] request req-03ba91ed5fd5   (MCP server process)
│     └─ pipeline.answer [CHAIN] stage v10
│        ├─ rewrite        search query "Audio return window opened UK"
│        ├─ filters        region [UK, ALL], role customer
│        ├─ search         faq-030#0 1.00, returns-uk-2025-print#1 0.95, returns-uk-2027#1 0.95,
│        │  │              returns-uk-2027-print#1 0.95, returns-uk-2026#1 0.95
│        │  └─ hybrid_search  alpha 1.0, Chunks_v7_public
│        ├─ rerank         faq-030#0, returns-uk-2025-print#1, returns-uk-2027#1, returns-uk-2027-print#1
│        └─ guard          passed
└─ guard [GUARDRAIL] passed
```

What the trace shows:

- **The search can't tell the versions apart.** The 2025, 2026 and 2027 UK chunks have
  the same title and region and score the same (0.95).
- **The reranker's top 4 keeps the wrong versions:** the superseded 2025 one and both
  copies of the 2027 one. The 2026 policy that applies is dropped.
- **The guard has nothing to catch.** "21 days" really is in a cited store source.
- **There is no `freshness` span:** v10 has no freshness filter.

**v11, after** (37 spans; answer: *"…within **15 days**…"*, correct):

```
agent.answer [AGENT] stage v11, outcome answered
├─ tool.search_knowledge_base [TOOL] args {question: ..., as_of: null}
│  └─ mcp.search_knowledge_base [TOOL] request req-8c3f08f1e5ab
│     └─ pipeline.answer [CHAIN] stage v11
│        ├─ rewrite        search query "Audio return window opened"
│        ├─ freshness      search date 2026-11-01, clamped false, valid_from <= date < valid_until
│        ├─ filters        region [UK, ALL], role customer
│        ├─ search         faq-030#0 1.00, returns-uk-2026#1 0.87, faq-001#0 0.68, returns-uk-2026#2 0.59,
│        │  │              manual-ab-pro#6 0.58
│        │  └─ hybrid_search  alpha 1.0, Chunks_v11_public
│        ├─ rerank         faq-030#0, returns-uk-2026#1, faq-001#0, returns-uk-2026#2
│        └─ guard          passed
└─ guard [GUARDRAIL] passed
```

What changed:

- **The `freshness` span** shows the search date: the reference date, since there was no
  order date.
- **The search never sees** `returns-uk-2025-print` or `returns-uk-2027`, because Weaviate
  applies the filter before ranking. Only `returns-uk-2026` is left, and each of its texts
  appears once: there is no `-print` twin in the list, because the twins were merged at
  ingestion.
- **The answer cites the one policy in force.**

**How to find this in Phoenix:**

1. Open the `voltcart` project.
2. Filter spans by name `freshness` or `search`.
3. Open a trace to see the tree.
4. The `search` span's **Retrieval** tab lists the documents with their scores.
5. The **Sessions** tab groups a chat's turns by `session.id` (the agent's thread id).

## Known limits

- **Pipeline spans sit beside LangGraph's node spans.** LangGraph runs nodes in worker
  threads and OpenInference records them through callbacks, so our `rewrite`, `filters`,
  `search`, `rerank` and `guard` spans are children of `pipeline.answer`, beside
  LangGraph's `retrieve` and `generate` nodes rather than inside them. Their order and
  timing are still right.
- **One OpenInference log message is filtered out.** Our LangGraph states count answer
  generations in an int field named `generations`. OpenInference reads that as an LLM
  output, fails its own type check, skips that one attribute and logs a traceback.
  `CounterOutputFilter` drops only that record. Renaming the field would change
  checkpointed state.
- **Short-lived processes flush.** The MCP server is stopped when the agent closes the
  session, so it exports its spans after every tool call (`flush_tracing`). Without that,
  a fast (cached) turn lost the server's spans.
