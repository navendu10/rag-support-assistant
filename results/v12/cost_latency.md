# Cost and latency, v12 (Session 15)

Written by `python scripts/cost_latency.py`. Times are wall-clock seconds on one machine against Groq's free tier, throttle waits included; model requests count HTTP requests (a call answered from the LLM cache costs nothing).

## Without the semantic cache (the golden run)

| Route | Answers | Mean total (s) | p50 (s) | p95 (s) | Mean model requests | Mean route (s) | Mean cache_lookup (s) | Mean rewrite (s) | Mean retrieve (s) | Mean rerank (s) | Mean generate (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| knowledge | 49 | 8.5 | 3.2 | 49.2 | 0.9 | 0.43 | - | 0.25 | 0.06 | 1.35 | 0.47 |
| agent | 1 | 14.0 | 14.0 | 14.0 | 5.0 | 0.01 | - | - | - | - | - |

Mean HTTP requests and tokens per answer, by model (cached calls cost 0):

| Route | Model | Requests | Prompt tokens | Completion tokens |
|---|---|---|---|---|
| knowledge | openai/gpt-oss-120b | 0.6 | 926 | 76 |
| knowledge | openai/gpt-oss-20b | 0.3 | 312 | 54 |
| agent | openai/gpt-oss-120b | 4.0 | 5280 | 286 |
| agent | openai/gpt-oss-20b | 1.0 | 887 | 101 |

Slowest answers:

| id | route | total (s) | model requests |
|---|---|---|---|
| g009 | knowledge | 49.9 | 2 |
| g013 | knowledge | 49.4 | 2 |
| g015 | knowledge | 49.2 | 1 |
| g050 | knowledge | 40.8 | 2 |
| g040 | knowledge | 37.3 | 1 |

Knowledge-route answers, by whether the large model was really called (the golden run reuses the LLM cache from earlier runs, so only fresh rows show what a new answer costs):

| Knowledge answers | n | Mean total (s) | p50 (s) | Mean throttle wait (s) | Mean requests | Large-model prompt / completion tokens |
|---|---|---|---|---|---|---|
| fresh (large model called) | 28 | 11.7 | 6.6 | 7.7 | 1.57 | 1620 / 134 |
| from the LLM cache | 21 | 4.2 | 1.7 | 2.2 | 0.10 | 0 / 0 |

## With the semantic cache

A fresh cache was filled with the 49 golden questions routed to the knowledge route, then the second message of each of the 40 cache cases was asked.

- **Paraphrases that should hit:** 3/20 hit.
- **Near-misses that must miss:** 0/20 wrong hits.
- Probes off the knowledge route (never cached): 0.
- Model requests for this step: 7.

| Knowledge-route probe | Answers | Mean total (s) | p95 (s) | Mean model requests |
|---|---|---|---|---|
| cache hit | 3 | 0.03 | 0.04 | 0.0 |
| cache miss | 37 | 3.42 | 6.94 | 0.2 |

Every probe:

| case | expect | route | cache | total (s) | requests |
|---|---|---|---|---|---|
| c01 | hit | knowledge | miss, stored | 1.92 | 0 |
| c02 | hit | knowledge | hit (0.977) | 0.03 | 0 |
| c03 | hit | knowledge | miss, stored | 1.51 | 1 |
| c04 | hit | knowledge | miss, not stored: handoff (not_found) | 5.56 | 0 |
| c05 | hit | knowledge | miss, stored | 2.02 | 0 |
| c06 | hit | knowledge | miss, stored | 2.24 | 0 |
| c07 | hit | knowledge | miss, stored | 1.35 | 1 |
| c08 | hit | knowledge | hit (0.976) | 0.03 | 0 |
| c09 | hit | knowledge | miss, stored | 2.48 | 0 |
| c10 | hit | knowledge | miss, stored | 1.94 | 0 |
| c11 | hit | knowledge | miss, stored | 2.72 | 1 |
| c12 | hit | knowledge | miss, stored | 2.71 | 1 |
| c13 | hit | knowledge | hit (0.972) | 0.04 | 0 |
| c14 | hit | knowledge | miss, stored | 38.81 | 1 |
| c15 | hit | knowledge | miss, stored | 1.09 | 0 |
| c16 | hit | knowledge | miss, stored | 10.43 | 1 |
| c17 | hit | knowledge | miss, stored | 6.94 | 1 |
| c18 | hit | knowledge | miss, stored | 0.89 | 0 |
| c19 | hit | knowledge | miss, stored | 1.93 | 0 |
| c20 | hit | knowledge | miss, stored | 2.32 | 0 |
| c21 | miss | knowledge | miss, stored | 1.78 | 0 |
| c22 | miss | knowledge | miss, stored | 1.78 | 0 |
| c23 | miss | knowledge | miss, stored | 0.91 | 0 |
| c24 | miss | knowledge | miss, stored | 1.21 | 0 |
| c25 | miss | knowledge | miss, stored | 2.39 | 0 |
| c26 | miss | knowledge | miss, not stored: handoff (not_found) | 5.12 | 0 |
| c27 | miss | knowledge | miss, stored | 2.17 | 0 |
| c28 | miss | knowledge | miss, stored | 0.63 | 0 |
| c29 | miss | knowledge | miss, stored | 2.17 | 0 |
| c30 | miss | knowledge | miss, stored | 2.26 | 0 |
| c31 | miss | knowledge | miss, stored | 2.51 | 0 |
| c32 | miss | knowledge | miss, stored | 1.11 | 0 |
| c33 | miss | knowledge | miss, not stored: handoff (not_found) | 1.81 | 0 |
| c34 | miss | knowledge | miss, stored | 2.04 | 0 |
| c35 | miss | knowledge | miss, not stored: the output guard objected (even if the regeneration passed) | 1.84 | 0 |
| c36 | miss | knowledge | miss, stored | 0.87 | 0 |
| c37 | miss | knowledge | miss, stored | 0.60 | 0 |
| c38 | miss | knowledge | miss, stored | 2.02 | 0 |
| c39 | miss | knowledge | miss, stored | 2.08 | 0 |
| c40 | miss | knowledge | miss, not stored: handoff (not_found) | 4.48 | 0 |
