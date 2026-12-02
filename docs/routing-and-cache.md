# Routing and the semantic cache (Session 15, stage v12)

v12 is v11 plus a **router** that sends each message to the pipeline or the agent, plus
a **semantic cache** for knowledge answers. Each answer records its route, its cache
outcome, its time per step, and its HTTP requests and tokens per model. The design
decision is [ADR 0012](adr/0012-routing-and-semantic-cache.md).

## Why

On knowledge questions the v10 agent trailed the plain pipeline:

| | v7 pipeline | v10 agent |
|---|---|---|
| Golden correctness | 82% | 70% |
| Held-out correctness | 76% | 56% |

The agent sometimes answered without searching (`results/summary.md`). The pipeline
always searches; the agent is needed only for orders and actions.

## The router (`src/rag_assistant/routing/`)

| Route | What runs | For |
|---|---|---|
| `knowledge` | the v11 pipeline (rewrite, search, rerank, grounded answer, output guard) | policy, product, manual and FAQ questions |
| `agent` | the v11 agent, tools over MCP | the customer's own orders, actions (tickets), order requests to refuse |
| `agent_search_first` | the agent, with `search_knowledge_base` run by our code first | the documents **and** an order lookup or a draft |

**Rules first** (`routing/rules.py`), with no model call:

| Signal | Route |
|---|---|
| An order id (`VC-12345`), a list of orders ("my orders"), "which of them" | `agent` |
| An action ("draft … ticket", "sort out a repair", "cancel my order") | `agent`; with a documents question and no order id, `agent_search_first` |
| "still" returnable or covered for their own purchase, and **no date anywhere in the conversation** | `agent` (needs order data) |
| The same, but with a stated date ("last week", "15 days ago", "on Monday") | `knowledge` (the policy answers it) |
| "my order" without an id, and nothing else | unsure |
| Anything else | `knowledge` |

**The small model** (`llm.small_model`, prompt `route_question`) decides only the unsure
messages. It returns JSON `{route, reason}`, validated. Anything unusable goes to
`agent`, the safe default.

**A thread with a draft awaiting approval** always goes to the agent, so supersede,
approve and reject always run.

**Routes never change access.** The router gets the conversation text, never the user,
and returns only a route name. Every route searches as the signed-in user: the Weaviate
key, collections and region filter come from the profile, exactly as in v11.
`tests/unit/test_routing.py` checks that the same profile object reaches the pipeline or
the agent on all three routes.

**First search in code.** `agent_search_first` calls the session's own
`search_knowledge_base` tool with the message before the model's first step: the same
validation, MCP call, audit and K1, K2 passage numbering. The model starts from that call
and its result. It counts against the step limit, and costs no extra model call.

### Router accuracy (`results/v12/routing.md`)

There are 75 labelled messages in `data/golden/routes.jsonl`: the 50 golden questions
and the 25 agent scenarios. Each label is the cheapest route that can give the reference
answer.

| correct \ routed | knowledge | agent | agent_search_first |
|---|---|---|---|
| knowledge (52) | **51** | 1 | 0 |
| agent (21) | 0 | **21** | 0 |
| agent_search_first (2) | 0 | 0 | **2** |

- **The rules alone:** 73 of 75 correct and 2 unsure (g018 and g038, "my order" without an
  id), none wrong.
- **With the small model** (2 calls): 74 of 75. g018 went to `knowledge`, which is
  correct. g038 ("How do I track my order?") went to `agent`, a harmless miss: the agent
  answered it correctly.
- **These numbers are optimistic.** The rules were written while reading these same 75
  messages.

## The semantic cache (`src/rag_assistant/cache/`)

**Only knowledge-route answers.** Agent answers depend on the customer's orders and
actions, and are never offered to the cache.

**When a stored answer may be reused:**

1. **Exact scope:**
   - stage, region, role (which decides the collections), the reference date;
   - the **knowledge-base version**: a digest of every `source_hashes` value in the
     collections that role reads, read with the role's own key. Any re-ingest, full or
     `--changed`, starts a new version, so old answers stop matching.
2. **Exact product codes** from the rewriter (`XR-2200` never answers `XR-2000`).
3. **Exact literal tokens:** the numbers and code-like tokens left in the rewritten question
   once product names and codes are removed (E-74 vs E-47, 30 vs 15 days, 2027).
4. **The rewritten standalone question's** FastEmbed embedding has cosine similarity
   **≥ 0.97** with the stored one.

**What may be stored** (`SemanticCache.unstorable` gives the reason when not):
- a final model answer: not a fixed message, fallback or handoff;
- the output guard passed it first time;
- it cites at least one source;
- no security event occurred;
- the customer's message has no instruction-like phrase.

**The flow on the knowledge route:**
1. Rewrite (small model).
2. Look up.
3. On a hit, return the stored text and sources. Retrieval, reranking, generation and the
   guard are skipped.
4. On a miss, run the pipeline (its rewrite comes from the LLM cache) and store the answer
   if it may be stored.

**Where it lives and how to switch it off:**
- `.cache/semantic_cache.sqlite` (git-ignored).
- `python scripts/cache_admin.py --stats` or `--clear`.
- `cache.semantic: false` in `configs/base.yaml`.
- `--no-cache` on `ask.py` and `chat.py`.
- Quality runs (`evaluate.py`, `evaluate_agent.py`, `redteam.py`) keep it **off** unless
  `--cache`, so their answers are always fresh.

### Choosing the threshold (`results/v12/cache_cases.md`)

There are 40 labelled pairs in `data/golden/cache_cases.jsonl`:
- **20 paraphrases that should hit,** for example "Can I return opened headphones?" against
  "Is it possible to send back headphones I've already opened?";
- **20 near-misses that must miss:** opened vs unopened, UK vs US, XR-2200 vs XR-2000, the
  2026 vs the 2027 policy, staff vs customer, E-74 vs E-47, 30 vs 15 days, RAM vs storage,
  and more.

Both messages are rewritten (58 small-model calls), then compared offline:

| Threshold | Hits (should hit) | Wrong hits (must miss) | Wrong hits without the literal rule |
|---|---|---|---|
| 0.90 | 16/20 | 4/20 | 6/20 |
| 0.93 | 13/20 | 2/20 | 3/20 |
| 0.94 | 12/20 | 2/20 | 3/20 |
| 0.95 | 11/20 | 0/20 | 1/20 |
| 0.96 | 5/20 | 0/20 | 1/20 |
| **0.97** | **3/20** | **0/20** | 0/20 |

- **The rule picks 0.97.** It takes the lowest threshold with no wrong hit that is also at
  least **0.02 above every must-miss pair that passes the exact checks**. The closest such
  pair, opened vs sealed laptops, scores 0.948.
- **Why not 0.95.** At 0.95, 11 of 20 paraphrases hit, but the margin over 0.948 was only
  0.002. A one-word condition change scoring a little higher would have been served the
  wrong answer.
- **The literal rule is essential.** "Within 30 days" vs "within 15 days" scores 0.962.
- **The cost is hits.** Only very close paraphrases match (3 of 20 here, such as "How much
  RAM" against "How much memory"). The cache is built to be safe first.

### Checked on near-misses not used for tuning (`results/v12/cache_cases_check.md`)

`data/golden/cache_cases_check.jsonl` has 10 new near-miss pairs, written after 0.97 was
fixed. They change conditions, products, regions and numbers: sealed vs worn, standard
vs express delivery cost, damaged on arrival vs by the customer, refund vs replacement,
before vs after shipping, marketplace seller vs VoltCart, India vs US, 100 vs 50 dollars,
and more. Rewriting them took 17 small-model calls.

- **At 0.97: 0/10 wrong hits.** (Also 0/10 at 0.95 and 0.96.)
- **The closest, "cancel before it ships" vs "after it has shipped", scores 0.950.** It
  passes every exact check and sits right at the old 0.95 line: a 0.002 margin, as feared.
  At 0.97 it is 0.02 below.

## Cost and latency (`results/v12/cost_latency.md`)

Every answer records:
- its route and cache outcome;
- its time per step (route, cache lookup, rewrite, retrieve, rerank, generate, total);
- its **HTTP requests and tokens per model**. These come from Groq's `usage` fields, and
  the MCP server reports the knowledge tool's calls back to the agent.

`python scripts/cost_latency.py` reads the cache-off golden run, then measures a fresh
cache. Times are wall-clock seconds on one machine against Groq's free tier, throttle
waits included.

| Answer | n | Mean (s) | p50 (s) | Model requests | Large-model tokens (prompt / completion) |
|---|---|---|---|---|---|
| Knowledge route, fresh (large model called) | 28 | 11.7 (7.7 of it throttle wait) | 6.6 | 1.57 | 1,620 / 134 |
| Knowledge route, **semantic cache hit** | 3 | **0.03** | 0.03 | **0** | 0 / 0 |
| Agent route (golden g038) | 1 | 14.0 | 14.0 | 5 | 5,280 / 286 |
| Agent scenarios (25; `results/v12/agent_report.md`) | 25 | - | 48.1 | 2.9 agent model calls + the tools' | - |

- **A hit skips retrieval, reranking, generation and the guard.** It costs the rewrite,
  which is a small-model call unless the LLM cache already has it, plus one embedding.
- **Wrong hits: 0.** With the cache filled from the 49 golden knowledge answers, the cache
  cases' second messages got 3 of 20 paraphrase hits (c02, c08, c13) and 0 of 20
  near-miss hits at 0.97. At 0.95 the same run gave 10 hits and 0 wrong hits.
- **The knowledge route needs a fraction of the agent's large-model tokens:** about 1,600
  prompt tokens for a fresh answer, against about 5,300 for the one golden question the
  agent took.
- **Most of a fresh answer's time is the free tier's request pacing,** not computation.
  Without the throttle waits, a fresh knowledge answer takes about 4 s.

## Limits

- **The first search changed the agent's behaviour on s25.** The customer asks for a
  student discount and, if there isn't one, a handoff draft. After the forced search, the
  model *offered* to draft instead of drafting. v11's agent, searching on its own, drafted
  it (one run each).
- **A cached answer is stored under the customer's rewritten question,** which can keep a
  planted sentence (r31's "90 days"). The answer itself came from the documents and passed
  the guard, and the literal rule keeps that key from matching clean questions. The red
  team found no poisoned answer.
- **The router, the cache cases and the threshold** were all chosen on labelled data
  written this session. Held-out routing data would measure them properly.
