# Stale-tagged golden questions, with the model (Session 14)

The two `stale` golden questions (g016, g017), run with
`python scripts/evaluate.py --stage <stage> --tag stale` on 2026-11-30. Copied here from
the git-ignored `results/<stage>/subset/`.

- `v11.jsonl`: v11, after the one rewording of the `as_of` prompt note. Both correct.
- `v10_today.jsonl`: v10 on today's knowledge base, which includes the 2027 UK policy.
  g016 is wrong (21 days, from the 2027 policy); g017 is correct.

v10's Session 13 answers are in `results/v10/results.jsonl`. The comparison is in
[docs/failures/04-query-and-region.md](../../../docs/failures/04-query-and-region.md#freshness-session-14-stage-v11).
