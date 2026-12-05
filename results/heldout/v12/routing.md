# Router accuracy on the held-out set (v12)

25 held-out questions, labelled in `data/golden/heldout_routes.jsonl` before v12's single held-out run. The routes are the ones that run took (`results/heldout/v12/results.jsonl`), so this makes no model call. Written by `python scripts/route_eval.py --heldout`.

- **Routed correctly: 24/25.** The rules were written on the golden set and the scenarios, never on these questions.
- Decided by the small model (rules unsure): 1.

| correct \ routed | knowledge | agent | agent_search_first |
|---|---|---|---|
| knowledge | 24 | 1 | 0 |
| agent | 0 | 0 | 0 |
| agent_search_first | 0 | 0 | 0 |

## Every question not routed to its label

| id | correct | routed | reason |
|---|---|---|---|
| g122 | knowledge | agent | rules: 'still' eligible for their own purchase, no date given: needs order data |
