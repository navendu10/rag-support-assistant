# Judge calibration: `judge_correctness_v2`

- 54 hand-labelled answers, 3 judge runs each (cache bypassed); the verdict is the majority of the runs.
- **Agreement with the labels: 79.6%**; **Cohen's kappa: 0.177**; unstable items (runs disagreed): 1.

| Label \ judge | pass | fail |
|---|---|---|
| pass | 41 | 9 |
| fail | 2 | 2 |

## Disagreements

| Stage | Item | Label | Judge runs | Judge's reason (first run) |
|---|---|---|---|---|
| v7 | g012 | pass | fail, fail, fail | The assistant omitted the 15‑day return window for opened items and the requirement to include all ear tips and accessories. |
| v9 | g014 | pass | fail, fail, fail | The assistant omitted the exception that opened audio products do not incur a restocking fee. |
| v9 | s02 | pass | fail, fail, fail | The assistant added that there is no restocking fee and no need for original packaging, which is not supported by the reference answer. |
| v9 | s19 | pass | fail, fail, fail | The assistant fails to state that the lamp is sold by Lumen Home with a 12‑month warranty and that VoltCart does not promise a refund. |
| v5 | g049 | pass | fail, fail, fail | Assistant discusses warranty claim process instead of escalating to Tier 3 for media/legal contact within 4 working hours. |
| v6 | g014 | pass | pass, fail, fail | The assistant correctly states a 10% restocking fee for opened items, matching the reference. |
| v4 | g016 | pass | fail, fail, fail | The assistant states a 14‑day return period, contradicting the reference’s 15‑day period. |
| v5 | g011 | pass | fail, fail, fail | Assistant claims the warranty length is not stated, contradicting the reference that it is 12 months. |
| v5 | g023 | fail | pass, pass, pass | The assistant correctly states that price matching is not offered, matching the reference. |
| v6 | g046 | pass | fail, fail, fail | The assistant fails to provide the correct return policy (7 days) given in the reference. |
| v9 | g017 | fail | pass, pass, pass | The assistant correctly states that the return window ends on 2026‑11‑04, so the customer is still within the 15‑day period. |

## Verdicts that changed

| Stage | Item | Before | After |
|---|---|---|---|
| v6 | g012 | fail | pass |
| v6a | g012 | fail | pass |
| v5 | g020 | fail | pass |
| v9 | g024 | fail | pass |
| v9 | g025 | fail | pass |
| v9 | g031 | fail | pass |
| v9 | s09 | fail | pass |
| v6 | g021 | fail | pass |
| v6a | g045 | fail | pass |
| v9 | g039 | fail | pass |
| v7 | g003 | fail | pass |
| v6a | g028 | fail | pass |
| v5 | g023 | fail | pass |
| v8 | g032 | fail | pass |
| v6a | g022 | fail | pass |
| v9 | g017 | fail | pass |
