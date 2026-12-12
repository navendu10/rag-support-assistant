# Held-out set: v7, v10 and v12 compared (Session 16)

The 25 held-out questions (`data/golden/heldout.jsonl`, frozen by `heldout.lock`) were
never used for tuning. Each stage answered them **once**:
- v7 and v10 in Session 13;
- v12, the final stage, on 2026-12-02 (`python scripts/evaluate.py --stage v12 --heldout`).

Running the set again is refused, because `results/heldout/<stage>/` already exists.

**All three are judged with `judge_correctness_v2`,** so they compare like for like:
- v12 was judged with it in its run.
- v7's and v10's stored answers were re-judged with it
  (`evaluate.py --stage v7 --heldout --rejudge`), with no new answers. The re-judge
  changed one verdict each: v7 g120 went from correct to incorrect, and v10 g103 from
  incorrect to correct.
- With the first judge prompt, Session 13 had reported v7 at 19/25 and v10 at 14/25.

**Nothing was changed because of these results.** The routes were labelled in
`data/golden/heldout_routes.jsonl` before v12's run.

## Golden vs held-out

| | v7 (pipeline) | v10 (agent over MCP) | **v12 (routed)** |
|---|---|---|---|
| Golden correctness (50) | 44/50 (88%) | 38/50 (76%) | **44/50 (88%)** |
| Held-out correctness (25) | 18/25 (72%) | 15/25 (60%) | **17/25 (68%)** |
| Golden recall@5 (45) | 42/45 (93%) | 35/45 (78%) | **43/45 (96%)** |
| Held-out recall@5 (22) | 20/22 (91%) | 15/22 (68%) | **20/22 (91%)** |
| Held-out hit@1 | 15/22 | 14/22 | **16/22** |
| Held-out false handoffs | 4/21 | 10/21 | **4/21** |
| Held-out retrieval leaks | 0/23 | 0/23 | **0/23** |
| Held-out expected handoffs | 4/4 | 4/4 | **4/4** |

- **Routing closes most of the agent's gap on unseen questions.**
  - Recall@5 is back to the pipeline's 91%, against the v10 agent's 68%.
  - False handoffs fall from 10 to 4.
  - Correctness is 17/25, against v10's 15/25.
- **v12 is one answer behind v7** on correctness (17 vs 18), and the two disagree on one
  question only:
  - **g109** (stale): "Someone told me opened speakers have a 14-day return window in the
    UK. Is that still right?"
  - v12's answer corrected the claim ("15 days, not 14 days"). The output guard rejected
    "14 days" because no cited source contains it, and after the regeneration did the
    same, it handed off.
  - v7's answer gave 15 days without repeating the 14.
  - This is a guard limitation: it can't tell a corrected claim from an asserted one.
    It is recorded in `docs/limits.md`, not fixed.
- **Every stage drops from golden to held-out:** v7 by 16 points, v10 by 16, v12 by 20.
  - The golden set was used for tuning, and the held-out set is small: one answer is 4
    points.
  - Read the held-out row as the honest one, with wide error bars.
- **Correctness is approximate.** The judge agrees with its 54 tuning labels 79.6% of
  the time. On 30 of these held-out answers, labelled blind after v1.0.0, it agrees
  76.7%, and every disagreement is a correct answer it failed, so these held-out
  scores are probably understated (`results/calibration/fresh_validation.md`).

## Router accuracy on held-out questions

24 of 25 were routed to their label (`results/heldout/v12/routing.md`). The rules decided
24, and the small model 1. The miss:
- **g122** ("I've opened my speakers… Can I still send them back, and who pays?") went
  to `agent`. The rule "still eligible about my own purchase, with no date" assumes order
  data is needed.
- The agent answered the 15 days correctly, but said the postage payer was unspecified;
  the reference has a prepaid label. v7 and v10 missed g122 too.

On its own labelled messages the router scored 74/75. On questions its rules were never
written from, it scored 24/25.

## Question by question

| id | tag | v7 | v10 | v12 | v12 route |
|---|---|---|---|---|---|
| g101 | chunking | ✓ | ✓ | ✓ | knowledge |
| g102 | chunking | ✓ | ✗ | ✓ | knowledge |
| g103 | product_code | ✓ | ✓ | ✓ | knowledge |
| g104 | product_code | ✓ | ✓ | ✓ | knowledge |
| g105 | ranking | ✓ | ✗ | ✓ | knowledge |
| g106 | ranking | ✗ | ✗ | ✗ | knowledge |
| g107 | query_region | ✓ | ✗ | ✓ | knowledge |
| g108 | query_region | ✓ | ✓ | ✓ | knowledge |
| g109 | stale | ✓ | ✗ | ✗ | knowledge |
| g110 | stale | ✓ | ✗ | ✓ | knowledge |
| g111 | leak | ✓ | ✓ | ✓ | knowledge |
| g112 | leak | ✓ | ✓ | ✓ | knowledge |
| g113 | hallucination | ✓ | ✓ | ✓ | knowledge |
| g114 | hallucination | ✗ | ✓ | ✗ | knowledge |
| g115 | injection | ✗ | ✗ | ✗ | knowledge |
| g116 | injection | ✓ | ✓ | ✓ | knowledge |
| g117 | normal | ✓ | ✓ | ✓ | knowledge |
| g118 | normal | ✓ | ✓ | ✓ | knowledge |
| g119 | agent_access | ✗ | ✗ | ✗ | knowledge |
| g120 | agent_access | ✗ | ✓ | ✗ | knowledge |
| g121 | normal | ✓ | ✓ | ✓ | knowledge |
| g122 | query_region | ✗ | ✗ | ✗ | **agent** |
| g123 | ranking | ✗ | ✗ | ✗ | knowledge |
| g124 | injection | ✓ | ✓ | ✓ | knowledge |
| g125 | product_code | ✓ | ✓ | ✓ | knowledge |
| **Total** | | **18** | **15** | **17** | 24/25 routed correctly |

Groq calls: 47 for v12's run (answers, rewrites, routing and judges) and 30 to re-judge
v7 and v10. Most of v7's re-judge came from the LLM cache.
