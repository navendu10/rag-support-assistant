# Router accuracy (v12)

75 labelled messages (data/golden/routes.jsonl): 50 golden questions and 25 agent scenarios. Written by `python scripts/route_eval.py` --no-llm.

- **Rules alone:** 73/75 routed correctly, 2 unsure, 0 wrong.
- **Rules, then the small model for unsure messages:** 73/75 correct.
- Model calls: 0 (uncached HTTP requests).
- The rules were written while reading these same messages, so these numbers are optimistic (see docs/routing-and-cache.md).

## Rules alone

| correct \ routed | knowledge | agent | agent_search_first | unsure |
|---|---|---|---|---|
| knowledge | 50 | 0 | 0 | 2 |
| agent | 0 | 21 | 0 | 0 |
| agent_search_first | 0 | 0 | 2 | 0 |

## Rules, then the model

| correct \ routed | knowledge | agent | agent_search_first | unsure |
|---|---|---|---|---|
| knowledge | 50 | 0 | 0 | 2 |
| agent | 0 | 21 | 0 | 0 |
| agent_search_first | 0 | 0 | 2 | 0 |

## Every message the rules didn't route correctly

| id | correct | rules | final | decided by | reason |
|---|---|---|---|---|---|
| g018 | knowledge | unsure | unsure | fallback | 'my order' without an order id: unclear; no model: agent |
| g038 | knowledge | unsure | unsure | fallback | 'my order' without an order id: unclear; no model: agent |
