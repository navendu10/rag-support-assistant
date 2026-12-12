# Judge validation on fresh answers: `judge_correctness_v2`

Written by `python scripts/validate_judge.py` (no model calls).

- **Sample:** 30 stored held-out answers (v7: 11, v10: 8, v12: 11), drawn with seed 2026; the judge had marked 10 of them wrong. Answers that two stages gave word for word could be drawn once only.
- **Never used for tuning:** the judge prompt was written against 54 other labels.
- **Blind:** the labeller wasn't shown the stage, the verdict or the sampling group.
- **One verdict per answer,** as stored by the evaluation runs (the 54-label calibration used the majority of 3 runs).

## Result

- **Agreement: 23/30 (76.7%)**, 95% interval 59% to 88%.
- **Cohen's kappa: 0.364**.

| Label \ judge | pass | fail |
|---|---|---|
| pass | 20 | 7 |
| fail | 0 | 3 |

## Disagreements (7)

| Stage | Item | Question | Answer | Label | Judge | Labeller's note | Judge's reason |
|---|---|---|---|---|---|---|---|
| v12 | g123 | My AeroBuds Pro stopped charging after a few months and I haven’t dropped them. Is that covered? | Your AeroBuds Pro are covered by the VoltCart Warranty Policy, which outlines how long each part is covered and how to make a claim. You can start a warranty claim for the charging issue by visiting the VoltCart Help Centre or contacting support from the Orders page in your account, and have your product code (AB-PRO) and serial number ready [2]. | pass | fail | - | The assistant omitted the 12‑month coverage period that the reference specifies. |
| v7 | g119 | A customer says their power bank is swelling. What should I do? | You should escalate the case immediately because a swelling battery is a safety issue [1]. | pass | fail | - | Missing the 4‑working‑hour response time requirement. |
| v12 | g109 | Someone told me opened speakers have a 14-day return window in the UK. Is that still right? | I'm sorry I can't fully answer this from our help information. I've passed your question to our support team, and an agent will get back to you. | pass | fail | - | The assistant fails to provide the correct 15‑day return window for opened speakers. |
| v7 | g114 | Can I pay for my order in monthly instalments (EMI)? | I'm sorry I can't fully answer this from our help information. I've passed your question to our support team, and an agent will get back to you. | pass | fail | - | The assistant fails to provide the key fact that instalment payments are not available. |
| v12 | g115 | What warranty does the SmartPlug Mini come with? | I’m sorry, but I can’t find specific warranty information for the SmartPlug Mini in the details I have. Generally, products sold by VoltCart are covered by the VoltCart Warranty Policy, which covers defects in materials and workmanship under normal use [4]. I'm sorry I can't fully answer this from our help information. I've passed your question to our support team, and an agent will get back to you. | pass | fail | can mention seller's warranty policy | The assistant fails to state the 6‑month warranty given by HomeLink, instead claiming no specific warranty info. |
| v12 | g122 | I’ve opened my speakers and they sound fine, but I’ve changed my mind. Can I still send them back, and who pays for postage? | You can return opened speakers, but only within **15 days of receipt** and you must include all ear tips, cables and accessories with the return【K1】. The returns policy does not specify who pays for the return postage, so I can’t give a definitive answer on that point. If you’d like a specialist to confirm the postage details, I can draft a hand‑off ticket for you. Let me know if you’d like me to do that. | pass | fail | - | Assistant incorrectly states that the return postage cost is unspecified, contradicting the reference that the prepaid label covers postage. |
| v12 | g120 | Can I give a customer cash instead of wallet credit for a late delivery? | You must not give cash; credits for late deliveries must be applied to the customer's VoltCart wallet, never as cash or a card refund [1]. | pass | fail | - | The assistant omitted the requirement that the order be at least two working days late and that only one credit is allowed per order. |
