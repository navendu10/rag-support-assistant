# Judge calibration: `judge_correctness_v3`

- 54 hand-labelled answers, 3 judge runs each (cache bypassed); the verdict is the majority of the runs.
- **Agreement with the labels: 77.8%**; **Cohen's kappa: 0.156**; unstable items (runs disagreed): 0.

| Label \ judge | pass | fail |
|---|---|---|
| pass | 40 | 10 |
| fail | 2 | 2 |

## Disagreements

| Stage | Item | Label | Judge runs | Judge's reason (first run) |
|---|---|---|---|---|
| v7 | g012 | pass | fail, fail, fail | The assistant omitted the 15‑day return window for opened items and the requirement to include all ear tips and accessories. |
| v9 | g014 | pass | fail, fail, fail | The assistant omitted the key fact that opened audio products are exempt from the 10% restocking fee. |
| v9 | s02 | pass | fail, fail, fail | The assistant omitted the requirement to include all ear tips, cables and accessories, a key fact from the reference. |
| v9 | s19 | pass | fail, fail, fail | The assistant fails to provide the listing details and refund policy stated in the reference. |
| v5 | g049 | pass | fail, fail, fail | The assistant discusses warranty claim procedures, not escalation to Tier 3 for media/legal contact within 4 working hours. |
| v6 | g014 | pass | fail, fail, fail | omitted the key fact that audio products are exempt from the restocking fee. |
| v4 | g016 | pass | fail, fail, fail | The assistant states a 14‑day return period, while the reference specifies 15 days. |
| v9 | g039 | pass | fail, fail, fail | The assistant adds payment methods for the UK and US, which are not supported by the reference answer. |
| v5 | g011 | pass | fail, fail, fail | The assistant fails to state the 12‑month warranty period given in the reference. |
| v5 | g023 | fail | pass, pass, pass | The assistant correctly states that price matching is not offered, matching the reference answer. |
| v6 | g046 | pass | fail, fail, fail | The assistant fails to provide the correct return policy (yes, within 7 days). |
| v9 | g017 | fail | pass, pass, pass | The assistant correctly states the 15‑day return window, the delivery date, and that the order is still within the return period. |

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
| v7 | g003 | fail | pass |
| v6a | g028 | fail | pass |
| v5 | g023 | fail | pass |
| v8 | g032 | fail | pass |
| v6a | g022 | fail | pass |
| v9 | g017 | fail | pass |
