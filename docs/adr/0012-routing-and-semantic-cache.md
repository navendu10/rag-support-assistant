# ADR 0012: A router before the agent, and a semantic cache for knowledge answers (v12)

- **Status:** Accepted
- **Date:** 2026-12-01
- **Versions:** FastEmbed `BAAI/bge-small-en-v1.5` (the cache's question embeddings, the
  same model as retrieval); SQLite (the cache store).

## Context

Session 13 found that on knowledge questions the agent trails the plain pipeline:

- golden correctness 70% (v10) against 82% (v7);
- held-out correctness 56% against 76%;
- held-out recall@5 68% against 91%.

The agent sometimes answers a policy question without searching. Its own work (orders,
tickets, approval) is sound. Every knowledge question also pays for the agent's model
calls on top of the pipeline's.

Many customer questions are paraphrases of one another. Their answers depend only on the
documents, the customer's region and role, and the date, so they could be reused.

## Decision

1. **A router with three routes** (`routing/`):
   - `knowledge` goes to the v11 pipeline directly;
   - `agent` goes to the v11 agent;
   - `agent_search_first` goes to the agent, but our code runs `search_knowledge_base`
     before the model's first step, through the session's own tool. That makes the
     search deterministic and unskippable, and it costs no extra model call; forcing
     `tool_choice` would cost one.
2. **Rules first, then the small model only when the rules are unsure.**
   - **The rules** look at order ids, order lists, "which of them", action requests
     (draft or ticket), and "still eligible" about the customer's own purchase when no
     date was given. With a stated date ("last week"), the policy answers it.
   - **The small model** returns validated JSON. Anything unusable goes to `agent`, the
     safe default: it can both search and look up orders.
   - **A thread with a draft waiting for approval** always goes to the agent, so the
     approval step is never skipped.
3. **Routes never change access.** The router gets only the conversation text and returns
   only a route name. Every route searches as the signed-in user, with that profile's
   Weaviate key, collections and region filter. A test checks that the same profile
   object reaches the pipeline or the agent on all three routes.
4. **A semantic cache for knowledge-route answers only** (`cache/`).
   - **The exact part of the key:**
     - stage, region, role (which decides the collections), the reference date;
     - the **knowledge-base version**, a digest of every `source_hashes` value in the
       collections that role reads, with the role's own key. Any re-ingest, full or
       `--changed`, invalidates the cache;
     - the rewriter's **product codes**;
     - the **literal tokens**: the numbers and codes left in the question after product
       names are removed.
   - **The semantic part:** the rewritten standalone question's FastEmbed embedding must
     reach a cosine threshold of **0.97**. That's chosen on 40 labelled pairs as the
     lowest threshold with no wrong hit and a 0.02 margin over the closest near-miss,
     then checked on 10 new near-miss pairs (0 wrong hits).
   - **Stored only when the answer is clean:** a final model answer, with no handoff or
     fallback, that passed the output guard first time and cites a source, with no
     security event, for a message without instruction-like phrases.
5. **Cost per answer:** HTTP requests and tokens per model, from the transport's `usage`
   fields. The MCP server reports what its tool calls cost, so agent answers include the
   knowledge tool's rewrite and generation.
6. **v12 = v11 + `routing` + `semantic_cache`,** reusing v11's collections. A reused index
   must now come from a stage with the same `freshness`.

## Alternatives considered

- **Always the agent, with a stronger "search first" prompt.** Session 13 showed prompt
  wording alone is fragile (g017 in Session 14), and it still pays the agent's calls on
  every knowledge question.
- **The small model routes every message.** It adds a model call to every message, and a
  classification step that can be argued with. Rules decide 73 of the 75 labelled
  messages for free.
- **`tool_choice` to force the first search.** It costs a model call, and the model still
  writes the search query. Running the tool in code is cheaper and deterministic.
- **An exact-match cache** (same text only). It's safe but rarely hits; customers phrase
  the same question many ways.
- **A semantic cache keyed on the raw message.** Follow-ups ("Can I return it?") mean
  different things in different conversations. The rewritten standalone question carries
  the conversation's context.
- **Caching agent answers.** They depend on the customer's orders and on actions, and a
  cached "your ticket is drafted" would be a false claim.
- **A lower threshold.** At 0.94, 12 of 20 paraphrases hit, but 2 near-misses hit too.
  At 0.95 there were no wrong hits and 11 hits, but only 0.002 above the closest
  near-miss. A new pair (cancel before vs after shipping) scored 0.950 (`results/v12/`).

## Consequences

- **Safety over hit rate.** At 0.97 only very close paraphrases hit: 3 of 20 labelled
  pairs, and 3 of 20 in the filled-cache run. One-word condition changes ("before"
  vs "after shipping", 0.950; opened vs sealed, 0.948) are the cache's main risk. A rule
  that condition words must match exactly could allow a lower threshold. It is a
  follow-up, to measure on new pairs.
- **Literal tokens are essential.** "Within 30 days" vs "within 15 days" scores 0.962, and
  only the literal rule separates them.
- **The rules were written while reading the labelled messages,** so their accuracy here
  (73 of 75 decided, none wrong) is optimistic.
- **The cache's rewrite runs before the lookup.** On a miss, the pipeline's own rewrite
  comes from the LLM cache, so a miss costs no extra call.
