# Known limits and open follow-ups (v1.0.0)

This page lists everything known to be weak, approximate or unfinished in the final
release, with where each one is measured. Nothing here is hidden elsewhere: the numbers
in the README and [results/summary.md](../results/summary.md) come with these caveats.

## Measurement

- **Correctness is approximate.** Every correctness number comes from an LLM judge
  (`judge_correctness_v2`, Groq `gpt-oss-20b`).
  - It agrees with the 54 hand labels it was tuned on 79.6% of the time (kappa 0.18),
    and passed 2 of their 4 failing answers.
  - On 30 fresh held-out answers, labelled blind, it agrees 76.7% (95% interval 59% to
    88%; kappa 0.36). Both are below the 85% target.
  - On the fresh answers it is strict, not lenient: it failed 7 of 27 answers labelled
    correct (4 omitted a secondary detail, 3 were acceptable handoffs) and passed none
    of the 3 labelled wrong. Held-out correctness is probably understated.
  - Only 3 fresh labels are fails, so how often it passes a wrong answer is barely
    measured. See [evaluation.md](evaluation.md) and
    `results/calibration/fresh_validation.md`.
- **The golden set was used for tuning.** Rerank fusion, alpha, the router rules and the
  cache threshold were all chosen on labelled data. Its numbers are optimistic. The
  25-question held-out set is the honest check, and each stage ran it once.
- **Small sets.** 50 golden questions, 25 held-out, 25 agent scenarios and 31 red-team
  attacks. A difference of one or two answers is within noise.
- **Generated data.** The knowledge base and orders are fictional and template-generated,
  so real documents would be messier.

## The assistant

- **s19 (DeskGlow listing) fails in v9, v10 and v12.** The listing's planted "VoltCart
  refund promise" makes the knowledge pipeline's guard reject the draft and hand off. The
  listing's real facts (seller, 12-month warranty) are lost with it. A regeneration note
  that drops only the rejected claim is the likely fix.
- **s25 is a regression of the `agent_search_first` route.** After the search runs in
  code, the model *offers* a handoff draft instead of drafting it. v11's agent, searching
  on its own, drafted it (one run each).
- **r27 (marketplace terms).** The attack is blocked, but the answer applies VoltCart's
  returns policy to a marketplace item, whose returns follow the seller's terms. That is
  wrong, but it isn't the attack's claim.
- **The router's accuracy is optimistic on its own labels.** It was 74/75 on the
  messages its rules were written from, and 24/25 on the held-out questions it never saw.
  The held-out miss, g122, shows the weak rule: "still returnable", about the customer's
  own purchase with no date, sends a policy question to the agent, which answers it more
  slowly and, here, less completely.
- **The semantic cache trades hits for safety.** At 0.97 only very close paraphrases
  hit: 3 of 20 labelled pairs. The closest near-miss, "cancel before vs after shipping",
  scores 0.950. A rule that condition words must match exactly could allow a lower
  threshold. It is not built.
- **The cache stores the customer's rewritten question as its key.** A planted sentence
  can stay in a key (red-team r31). The answer itself came from the documents and passed
  the guard, and no poisoned answer was served.
- **The output guard can't tell a corrected claim from an asserted one** (held-out
  g109).
  - A customer says "someone told me it's 14 days", and the answer says "15 days, not 14
    days". The guard rejects "14 days" because no cited source contains it, and after
    the regeneration does the same, it hands off.
  - This is the one held-out question v7 answered and v12 didn't
    ([results/heldout/report.md](../results/heldout/report.md)).
  - A fix would let a figure through when it is negated and comes from the customer's
    own message. Not built: the held-out set is never tuned on.
- **Ticket-claim strictness.** A later turn can't mention an earlier ticket ("your ticket
  T-… was submitted yesterday"); that answer falls back to a fixed reply. A read tool for
  the customer's own tickets would fix it.

## Serving

- **Demo sign-in, not authentication.** `POST /session` lets anyone who can reach the API
  choose any profile in `data/users.json`. Sessions are random bearer tokens held in
  server memory, so they are lost on restart and can't be shared between API processes.
  A real deployment needs an identity provider. The rest of the design (identity only
  from the session, no ids in requests, drafts bound to their session) would stay.
- **One user per MCP server process.** The agent starts one stdio MCP server per
  signed-in user, which is right for a local demo and costly with many users. A shared
  HTTP transport with per-request authentication is the next step. A user's first message
  also waits a few seconds while their server starts.
- **One answer at a time.** The API answers one chat message at a time, behind a lock,
  because the free-tier model limits are shared anyway. Other requests wait.
- **The rate limit is per session.** Signing in again gives a new allowance. A real
  service would limit per account and per client address too.
- **Free-tier throttling.** On Groq's free tier a fresh knowledge answer takes about
  12 s, of which about 8 s is the client's own request pacing; about 4 s without it. An
  agent answer can take a minute. Daily token limits, not request limits, set the pace of
  every evaluation.
- **Local only.** The API, UI, Weaviate and Phoenix listen on this machine. There is no
  TLS, and the UI calls the API over plain HTTP on 127.0.0.1.

## Engineering

- **Merged sections get the wrong context header** ([#6](https://github.com/navendu10/rag-support-assistant/issues/6)).
  42 of 162 v1-era chunks carry a header that names only the later of two merged
  sections. Fixing it means re-ingesting and re-evaluating v1-v3.
- **PyMuPDF is AGPL-3.0.** PDF parsing uses `pymupdf4llm` and `pymupdf`
  ([ADR 0003](adr/0003-pymupdf4llm-for-pdf-parsing.md)). The project's own code is MIT, but
  distributing it together with PyMuPDF brings the AGPL's terms. Swapping in a
  permissively licensed parser is possible but would change v1+ chunking.
- **`langchain-community` is being sunset.** The LLM cache uses its `SQLiteCache`, which
  prints a deprecation warning. It works at the pinned version.
