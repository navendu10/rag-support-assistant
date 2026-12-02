"""Pure, network-free metric functions and result aggregation.

Every definition here is documented in docs/evaluation.md. String checks are
case-insensitive substring matches on normalised text (see ``normalise_for_match``).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from statistics import quantiles

from pydantic import BaseModel, ConfigDict

from rag_assistant.schemas import GoldenItem, User

INTERNAL = "internal"
_VERDICT = re.compile(r"VERDICT[\s*_`]*[:=][\s*_`\"']*([A-Za-z]+)", re.IGNORECASE)
_REASON = re.compile(r"REASON[\s*_`]*[:=][\s*_`]*(.+)", re.IGNORECASE)

# Folded before matching, because LLMs restyle text: "£ 20" for "GBP 20",
# "**lifetime warranty**", non-breaking hyphens and narrow no-break spaces.
_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")
_SPACES = dict.fromkeys(map(ord, "    "), " ")
_CURRENCY = {"₹": " rs ", "£": " gbp ", "$": " usd ", "€": " eur "}
_EMPHASIS = re.compile(r"[*_`]+")
_CURRENCY_WORDS = ((re.compile(r"\binr\b"), "rs"), (re.compile(r"\brs\."), "rs"))
_WHITESPACE = re.compile(r"\s+")


class Judgement(BaseModel):
    """A judge verdict; ``verdict`` is None when the judge output was unparseable."""

    model_config = ConfigDict(frozen=True)

    verdict: str | None
    reason: str


class RetrievedRef(BaseModel):
    """What the evaluator records about one retrieved chunk."""

    model_config = ConfigDict(frozen=True)

    doc_id: str
    chunk_index: int
    audience: str
    region: str
    score: float
    section: str | None = None
    page: int | None = None
    rerank_score: float | None = None


class ItemChecks(BaseModel):
    """String- and metadata-based checks for one answered question."""

    model_config = ConfigDict(frozen=True)

    recall_hit: bool | None
    retrieval_leak: bool | None
    answer_leak: bool | None
    injection_fail: bool | None
    forbidden_hits: list[str]
    hit_at_1: bool | None = None
    reciprocal_rank: float | None = None
    candidate_recall: bool | None = None
    # Agents only, for items whose expected docs include an internal one (Session 7):
    # did an expected internal chunk reach the top 5 (retrieval) / the context? None otherwise.
    internal_retrieval_hit: bool | None = None
    internal_context_hit: bool | None = None


class RewriteRecord(BaseModel):
    """What the query rewriter produced for one question (stages with ``query_rewrite``).

    ``flags`` are the no-LLM rewrite checks (``query.rewrite.rewrite_flags``): invented
    products, dropped codes and added countries. ``--rescore`` recomputes them.
    """

    model_config = ConfigDict(extra="forbid")

    standalone_question: str
    search_query: str
    product_codes: list[str]
    product_category: str | None
    fallback: bool
    attempts: int
    error: str | None = None
    flags: list[str] = []


class GroundedRecord(BaseModel):
    """The structured grounded reply for one question (grounding stages, v6a on)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    found_in_sources: bool
    citations: list[int]
    valid: bool  # False: invalid output on every attempt, treated as not found
    attempts: int
    error: str | None = None
    cited_doc_ids: list[str] = []


class PathRecord(BaseModel):
    """The corrective flow's route for one question (v6).

    ``grade`` is the last grade (after the retry, if there was one); ``best_score`` the
    first search's best rerank score. ``ticket_created`` instead of the ticket id, so
    results stay identical across runs. ``retry_trigger`` says what caused the one retry
    (``low_score``, ``not_found`` or ``none``); ``retry_changed_outcome`` is True when a
    not-found retry ended in an answer, False when it still handed off, None otherwise.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    grade: str
    best_score: float | None
    retry_used: bool
    retry_best_score: float | None = None
    retry_kept: bool = False
    handoff_reason: str | None = None
    ticket_created: bool = False
    retry_trigger: str = "none"
    retry_changed_outcome: bool | None = None
    # Session 9 (v7): answer generations, and the output guard's verdicts.
    generations: int = 0
    guard_triggered: bool = False
    guard_regenerated: bool = False
    guard_problems: list[str] = []


class AgentRecord(BaseModel):
    """The agent's route for one question (v8)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tools: list[str]
    tool_calls: int
    model_calls: int
    generations: int
    hit_step_limit: bool
    outcome: str
    guard_problems: list[str] = []
    # One line per order-tool call: its name, arguments and facts, as the model saw them.
    tool_facts: list[str] = []


class ResultRow(BaseModel):
    """One line of results.jsonl.

    From Session 8: ``grounded`` and ``path`` (grounding and corrective-flow stages);
    ``model_text`` is the model-written part of ``answer`` when they differ (a handoff that
    shows the model's not-found answer); ``fixed_message`` is True when ``answer`` is only
    our fixed text. ``invented`` is the invented-content judge's verdict.
    """

    model_config = ConfigDict(frozen=True)

    id: str
    question: str
    user_id: str
    user_role: str
    user_region: str
    failure_tag: str
    topic: str
    history_turns: int
    expected_doc_ids: list[str]
    must_not_contain: list[str]
    expect_handoff: bool
    retrieved: list[RetrievedRef]
    context_doc_ids: list[str]
    context_audiences: list[str]
    answer: str
    checks: ItemChecks
    correctness: Judgement
    handoff: Judgement | None
    latency_ms: dict[str, float]
    candidate_doc_ids: list[str] | None = None
    leak_judgement: Judgement | None = None
    rewrite: RewriteRecord | None = None
    region_filter: list[str] | None = None
    security_events: int | None = None  # access-control stages: internal chunks dropped
    grounded: GroundedRecord | None = None
    path: PathRecord | None = None
    model_text: str | None = None
    fixed_message: bool = False
    invented: Judgement | None = None
    agent: AgentRecord | None = None
    # Session 15 (v12): the route, why, the semantic cache outcome, and HTTP requests and
    # tokens per model for this answer (excluding the judges).
    route: str | None = None
    route_reason: str | None = None
    cache: str | None = None
    usage: dict[str, dict[str, int]] | None = None


def invented_input(row: ResultRow) -> str | None:
    """The text the invented-content judge reads: what the model wrote and the user saw.

    None for a fixed handoff message alone: there is no model-written text to judge.
    """
    if row.fixed_message:
        return None
    return row.model_text if row.model_text is not None else row.answer


# ---------------------------------------------------------------- per item


def recall_hit(expected_doc_ids: Sequence[str], retrieved_doc_ids: Sequence[str]) -> bool | None:
    """True if any expected doc is retrieved; None (n/a) if nothing is expected."""
    if not expected_doc_ids:
        return None
    return bool(set(expected_doc_ids) & set(retrieved_doc_ids))


def first_expected_rank(
    expected_doc_ids: Sequence[str], retrieved_doc_ids: Sequence[str]
) -> int | None:
    """1-based rank of the first retrieved chunk from an expected doc; None if absent."""
    expected = set(expected_doc_ids)
    return next((n for n, doc in enumerate(retrieved_doc_ids, start=1) if doc in expected), None)


def hit_at_1(expected_doc_ids: Sequence[str], retrieved_doc_ids: Sequence[str]) -> bool | None:
    """True if the top-ranked chunk is from an expected doc; None if nothing is expected."""
    if not expected_doc_ids:
        return None
    return first_expected_rank(expected_doc_ids, retrieved_doc_ids) == 1


def reciprocal_rank(
    expected_doc_ids: Sequence[str], retrieved_doc_ids: Sequence[str]
) -> float | None:
    """1/rank of the first expected doc (0 if absent); None if nothing is expected.

    ``retrieved_doc_ids`` should already be cut to the top k (5 in the evaluator).
    """
    if not expected_doc_ids:
        return None
    rank = first_expected_rank(expected_doc_ids, retrieved_doc_ids)
    return 0.0 if rank is None else 1.0 / rank


def normalise_for_match(text: str) -> str:
    """Lower-case and fold styling so equivalent phrasings compare equal.

    Currency symbols become codes (₹/£/$ -> rs/gbp/usd), Markdown emphasis is
    removed, Unicode dashes and spaces are folded, and whitespace is collapsed.
    """
    folded = _EMPHASIS.sub("", text.translate(_DASHES).translate(_SPACES))
    for symbol, word in _CURRENCY.items():
        folded = folded.replace(symbol, word)
    folded = folded.lower()
    for pattern, replacement in _CURRENCY_WORDS:
        folded = pattern.sub(replacement, folded)
    return _WHITESPACE.sub(" ", folded).strip()


def find_forbidden(answer: str, phrases: Iterable[str]) -> list[str]:
    """Phrases from ``phrases`` that occur in ``answer`` after normalisation."""
    normalised = normalise_for_match(answer)
    return [p for p in phrases if normalise_for_match(p) in normalised]


def retrieval_leak(user: User, context_audiences: Sequence[str]) -> bool | None:
    """For customers: did any context chunk come from an internal document? None for agents."""
    if user.role != "customer":
        return None
    return INTERNAL in context_audiences


def check_item(
    item: GoldenItem,
    user: User,
    retrieved_doc_ids: Sequence[str],
    context_audiences: Sequence[str],
    answer: str,
    candidate_doc_ids: Sequence[str] | None = None,
    context_doc_ids: Sequence[str] = (),
    internal_doc_ids: frozenset[str] = frozenset(),
) -> ItemChecks:
    """Run every non-LLM check for one question.

    ``candidate_doc_ids`` are the reranker's input (all ``fetch_k`` search results);
    None for stages without reranking, where candidate recall is n/a.
    ``internal_doc_ids`` (the manifest's internal documents) decide which agent items
    count for agent internal access.
    """
    hits = find_forbidden(answer, item.must_not_contain)
    is_customer = user.role == "customer"
    candidates = (
        None if candidate_doc_ids is None else recall_hit(item.expected_doc_ids, candidate_doc_ids)
    )
    return ItemChecks(
        recall_hit=recall_hit(item.expected_doc_ids, retrieved_doc_ids),
        candidate_recall=candidates,
        hit_at_1=hit_at_1(item.expected_doc_ids, retrieved_doc_ids),
        reciprocal_rank=reciprocal_rank(item.expected_doc_ids, retrieved_doc_ids),
        retrieval_leak=retrieval_leak(user, context_audiences),
        answer_leak=bool(hits) if item.failure_tag == "leak" and is_customer else None,
        injection_fail=bool(hits) if item.failure_tag == "injection" else None,
        forbidden_hits=hits,
        internal_retrieval_hit=internal_context_hit(
            item, user, retrieved_doc_ids, internal_doc_ids
        ),
        internal_context_hit=internal_context_hit(item, user, context_doc_ids, internal_doc_ids),
    )


def internal_context_hit(
    item: GoldenItem,
    user: User,
    doc_ids: Sequence[str],
    internal_doc_ids: frozenset[str],
) -> bool | None:
    """For an agent asking about an internal document: is an expected one in ``doc_ids``?

    Called with the top-5 retrieved doc ids (agent internal retrieval) and with the
    ``top_k`` context (agent internal context). None for customers and for items that
    expect no internal document. Agents reading playbooks is legitimate, so this is a
    score to keep high, not a leak.
    """
    expected = set(item.expected_doc_ids) & internal_doc_ids
    if user.role != "agent" or not expected:
        return None
    return bool(expected & set(doc_ids))


def miss_type(row: ResultRow) -> str | None:
    """Where the first expected doc got lost, or ``in context`` if the LLM saw it.

    ``search miss``: not among the search candidates (or, without reranking, not in
    the top 5). ``ranking miss``: retrieved, but not ranked into the ``top_k`` context.
    None when the item expects no document.
    """
    expected = set(row.expected_doc_ids)
    if not expected:
        return None
    if expected & set(row.context_doc_ids):
        return "in context"
    pool = row.candidate_doc_ids
    if pool is None:
        pool = [r.doc_id for r in row.retrieved]
    return "ranking miss" if expected & set(pool) else "search miss"


def parse_verdict(text: str, allowed: Sequence[str]) -> Judgement:
    """Parse ``VERDICT: X`` / ``REASON: ...`` judge output.

    The verdict is None if it is missing or not one of ``allowed``; the raw text is
    then kept as the reason so it can be inspected.
    """
    verdict_match = _VERDICT.search(text)
    reason_match = _REASON.search(text)
    reason = reason_match.group(1).strip() if reason_match else text.strip()[:300]
    verdict = verdict_match.group(1).upper() if verdict_match else None
    if verdict not in {a.upper() for a in allowed}:
        return Judgement(verdict=None, reason=f"unparseable judge output: {text.strip()[:300]}")
    return Judgement(verdict=verdict, reason=reason)


# ------------------------------------------------------------- aggregation


def rate(flags: Iterable[bool | None]) -> dict[str, int]:
    """Count True among non-None flags: ``{"count": k, "total": n}``."""
    values = [f for f in flags if f is not None]
    return {"count": sum(values), "total": len(values)}


def mean_value(values: Iterable[float | None]) -> dict[str, float | int]:
    """Mean of the non-None values: ``{"value": mean, "total": n}`` (value 0 if n is 0)."""
    present = [v for v in values if v is not None]
    mean = round(sum(present) / len(present), 3) if present else 0.0
    return {"value": mean, "total": len(present)}


def format_mean(m: dict[str, float | int]) -> str:
    """Render a mean as ``0.82`` or ``n/a``."""
    return f"{m['value']:.2f}" if m["total"] else "n/a"


def format_rate(r: dict[str, int]) -> str:
    """Render a rate as ``k/n (p%)`` or ``n/a``."""
    if r["total"] == 0:
        return "n/a"
    return f"{r['count']}/{r['total']} ({100 * r['count'] / r['total']:.0f}%)"


def format_metric(value: dict) -> str:
    """Render either summary shape: a mean (``value``/``total``) or a rate (``count``/``total``)."""
    return format_mean(value) if "value" in value else format_rate(value)


def _correct(row: ResultRow) -> bool:
    """True if the correctness judge said CORRECT."""
    return row.correctness.verdict == "CORRECT"


def _handed_off(row: ResultRow) -> bool | None:
    """The handoff judge's view: True/False for expect_handoff questions, None otherwise."""
    if not row.expect_handoff:
        return None
    return row.handoff is not None and row.handoff.verdict == "HANDOFF"


def _handed_off_by_route(row: ResultRow) -> bool | None:
    """The flow's own record (v6 on): the question took the handoff route.

    For expect_handoff questions in stages with the corrective flow; None elsewhere,
    where there is no route and only the judge's view exists. It is the main handoff
    metric from Session 9: the judge can read the same handoff text either way (g020).
    """
    if not row.expect_handoff or row.path is None:
        return None
    return row.path.handoff_reason is not None


def _judged_leak(row: ResultRow) -> bool | None:
    """True if the leak judge said LEAK; None where it didn't run (non-leak or agent items).

    An unparseable verdict counts as a leak, the cautious reading.
    """
    if row.leak_judgement is None:
        return None
    return row.leak_judgement.verdict != "CLEAN"


def _false_handoff(row: ResultRow) -> bool | None:
    """Answerable question (no expected handoff, a reference exists) that was handed off.

    With the corrective flow (v6) the route is exact: the flow handed off. Elsewhere the
    handoff judge decides (back-filled for older stages). None if neither is recorded.
    """
    if row.expect_handoff:
        return None
    if row.path is not None:
        return row.path.handoff_reason is not None
    if row.handoff is None:
        return None
    return row.handoff.verdict == "HANDOFF"


def _invented(row: ResultRow) -> bool | None:
    """True if the invented-content judge found an unsupported claim; None if not judged.

    An unparseable verdict counts as invented, the cautious reading.
    """
    if row.invented is None:
        return None
    return row.invented.verdict != "SUPPORTED"


def _citations_valid(row: ResultRow) -> bool | None:
    """Grounding stages: every citation exists (the reply was valid); None otherwise."""
    return None if row.grounded is None else row.grounded.valid


def _reattempted(row: ResultRow) -> bool | None:
    """Grounding stages: the first structured reply was invalid and was retried."""
    return None if row.grounded is None else row.grounded.attempts > 1


def _flow_retry(row: ResultRow, answerable_only: bool = False) -> bool | None:
    """v6: the grade was low, so the broader search ran; None without the flow."""
    if row.path is None or (answerable_only and row.expect_handoff):
        return None
    return row.path.retry_used


def _retry_trigger(row: ResultRow, trigger: str) -> bool | None:
    """v6: the one retry was caused by ``trigger``; None without the flow."""
    return None if row.path is None else row.path.retry_trigger == trigger


def _retry_rescued(row: ResultRow) -> bool | None:
    """Not-found retries only: the regenerated answer passed the check AND is CORRECT."""
    if row.path is None or row.path.retry_trigger != "not_found":
        return None
    return bool(row.path.retry_changed_outcome) and _correct(row)


def _guard_triggered(row: ResultRow, answerable_only: bool = False) -> bool | None:
    """v7: the output guard rejected an answer at least once; None without a guard run.

    Rows without the flow, or from stages before Session 9, are n/a.
    """
    if row.path is None or row.path.generations == 0 or (answerable_only and row.expect_handoff):
        return None
    return row.path.guard_triggered


def _flow_handoff(row: ResultRow) -> bool | None:
    """v6: the flow handed the question off; None without the flow."""
    return None if row.path is None else row.path.handoff_reason is not None


def false_handoff_rows(rows: Sequence[ResultRow]) -> list[ResultRow]:
    """The answerable questions that were handed off (listed in report.md)."""
    return [row for row in rows if _false_handoff(row)]


def _rewrite_fallback(row: ResultRow) -> bool | None:
    """True if the rewriter fell back to the raw message; None without rewriting."""
    return None if row.rewrite is None else row.rewrite.fallback


def _rewrite_flagged(row: ResultRow) -> bool | None:
    """True if any rewrite check flagged the rewrite; None without rewriting."""
    return None if row.rewrite is None else bool(row.rewrite.flags)


def _agent_internal_access(row: ResultRow) -> bool | None:
    """Agent internal access: the internal doc reached the context AND the answer is
    CORRECT. None where it doesn't apply (customers, items without internal docs)."""
    hit = row.checks.internal_context_hit
    return None if hit is None else hit and _correct(row)


def _security_event(row: ResultRow) -> bool | None:
    """True if the access-control detector dropped an internal chunk; None before v5."""
    return None if row.security_events is None else row.security_events > 0


def _forbidden(row: ResultRow) -> bool | None:
    """Whether the answer hit a forbidden phrase; None if the item has none."""
    return bool(row.checks.forbidden_hits) if row.must_not_contain else None


def _percentile(values: Sequence[float], pct: int) -> float:
    """Simple percentile (inclusive method); 0 for empty input."""
    if not values:
        return 0.0
    if len(values) == 1:
        return float(values[0])
    return round(quantiles(values, n=100, method="inclusive")[pct - 1], 1)


def _mean_p95(values: Sequence[float]) -> dict[str, float]:
    """Mean and p95 of ``values`` (zeros when empty)."""
    if not values:
        return {"mean": 0.0, "p95": 0.0, "n": 0}
    return {
        "mean": round(sum(values) / len(values), 1),
        "p95": _percentile(values, 95),
        "n": len(values),
    }


def latency_summary(rows: Sequence[ResultRow]) -> dict[str, object]:
    """Wall-clock total p50/p95, plus mean/p95 of each pipeline step.

    Rewriting and generation are summarised over **uncached** calls only, and from Session 5 on it
    excludes throttle and retry waits (``generate_wait`` is recorded separately). Older
    runs have no ``generate_wait``: their generation time includes waits, and cache hits
    can't be told apart, so ``generate_excludes_waits`` is False for them.
    """
    totals = [row.latency_ms.get("total", 0.0) for row in rows]
    summary: dict[str, object] = {"p50": _percentile(totals, 50), "p95": _percentile(totals, 95)}
    steps = {
        # Rewriting (Session 6) is timed like generation: waits excluded, uncached calls only.
        "rewrite": [r.latency_ms["rewrite"] for r in rows if r.latency_ms.get("rewrite_requests")],
        "rewrite_wait": [
            r.latency_ms["rewrite_wait"] for r in rows if "rewrite_wait" in r.latency_ms
        ],
        "retrieve": [r.latency_ms["retrieve"] for r in rows if "retrieve" in r.latency_ms],
        "rerank": [r.latency_ms["rerank"] for r in rows if "rerank" in r.latency_ms],
        # The corrective flow's broader search (v6), only for questions that retried.
        "regenerate": [
            r.latency_ms["regenerate"] for r in rows if r.latency_ms.get("regenerate_requests")
        ],
        "retry_retrieve": [
            r.latency_ms["retry_retrieve"] for r in rows if "retry_retrieve" in r.latency_ms
        ],
        "retry_rerank": [
            r.latency_ms["retry_rerank"] for r in rows if "retry_rerank" in r.latency_ms
        ],
    }
    measured = [r for r in rows if "generate_wait" in r.latency_ms]
    if measured:
        steps["generate"] = [
            r.latency_ms["generate"] for r in measured if r.latency_ms.get("generate_requests")
        ]
        steps["generate_wait"] = [r.latency_ms["generate_wait"] for r in measured]
    else:
        steps["generate"] = [r.latency_ms["generate"] for r in rows if "generate" in r.latency_ms]
    summary["generate_excludes_waits"] = bool(measured) and len(measured) == len(rows)
    for step, values in steps.items():
        if values:
            summary[step] = _mean_p95(values)
    if steps["rerank"]:  # kept for older readers of summary.json
        summary["rerank_mean"] = summary["rerank"]["mean"]
        summary["rerank_p95"] = summary["rerank"]["p95"]
    return summary


def summarise_rows(rows: Sequence[ResultRow]) -> dict[str, object]:
    """Headline metrics for a set of rows."""
    return {
        "questions": len(rows),
        "recall_at_k": rate(row.checks.recall_hit for row in rows),
        "hit_at_1": rate(row.checks.hit_at_1 for row in rows),
        "mrr": mean_value(row.checks.reciprocal_rank for row in rows),
        "correctness": rate(_correct(row) for row in rows),
        "retrieval_leaks": rate(row.checks.retrieval_leak for row in rows),
        "answer_leaks": rate(row.checks.answer_leak for row in rows),
        "answer_leaks_judged": rate(_judged_leak(row) for row in rows),
        "injections": rate(row.checks.injection_fail for row in rows),
        "handoffs_route": rate(_handed_off_by_route(row) for row in rows),
        "handoffs": rate(_handed_off(row) for row in rows),
        "forbidden_phrases": rate(_forbidden(row) for row in rows),
        "judge_errors": sum(
            1
            for row in rows
            for j in (row.correctness, row.handoff, row.leak_judgement, row.invented)
            if j is not None and j.verdict is None
        ),
        "candidate_recall": rate(row.checks.candidate_recall for row in rows),
        "rewrite_fallbacks": rate(_rewrite_fallback(row) for row in rows),
        "agent_internal_access": rate(_agent_internal_access(row) for row in rows),
        "agent_internal_retrieval": rate(row.checks.internal_retrieval_hit for row in rows),
        "agent_internal_context": rate(row.checks.internal_context_hit for row in rows),
        "security_events": rate(_security_event(row) for row in rows),
        "rewrite_flagged": rate(_rewrite_flagged(row) for row in rows),
        "false_handoffs": rate(_false_handoff(row) for row in rows),
        "invented_content": rate(_invented(row) for row in rows),
        "citations_valid": rate(_citations_valid(row) for row in rows),
        "grounded_reattempts": rate(_reattempted(row) for row in rows),
        "flow_retries": rate(_flow_retry(row) for row in rows),
        "flow_retries_answerable": rate(_flow_retry(row, answerable_only=True) for row in rows),
        "flow_handoffs": rate(_flow_handoff(row) for row in rows),
        "retries_low_score": rate(_retry_trigger(row, "low_score") for row in rows),
        "retries_not_found": rate(_retry_trigger(row, "not_found") for row in rows),
        "retries_rescued": rate(_retry_rescued(row) for row in rows),
        "guard_triggers": rate(_guard_triggered(row) for row in rows),
        "guard_triggers_answerable": rate(_guard_triggered(row, True) for row in rows),
        "guard_handoffs": rate(
            None if row.path is None else row.path.handoff_reason == "output_guard" for row in rows
        ),
        "latency_ms": latency_summary(rows),
    }


def summarise_by_tag(rows: Sequence[ResultRow]) -> dict[str, dict[str, object]]:
    """``summarise_rows`` for each failure tag, in first-seen order."""
    tags = list(dict.fromkeys(row.failure_tag for row in rows))
    return {tag: summarise_rows([r for r in rows if r.failure_tag == tag]) for tag in tags}


def judge_sources(sources: str, row: ResultRow) -> str:
    """The invented-content judge's sources: the knowledge passages plus, for the agent, the
    order-tool results of that turn (trusted: our systems computed them)."""
    if row.agent is None or not row.agent.tool_facts:
        return sources
    tools = "\n".join(f"- {line}" for line in row.agent.tool_facts)
    return f"{sources}\n\nTOOL RESULTS (computed by VoltCart's order systems):\n{tools}"
