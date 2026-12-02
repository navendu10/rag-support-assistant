"""Cost and latency per route, with and without the semantic cache (Session 15).

Usage:
    python scripts/cost_latency.py

Needs the v12 golden run (``python scripts/evaluate.py --stage v12``, cache off) for the
**without cache** side: every row records its route, time per step, and HTTP requests and
tokens per model (``usage``). The **with cache** side is measured here, on a fresh,
temporary semantic cache:

1. **fill**: every golden question the router sends to the knowledge route is asked as its
   user, so its answer can be stored. Their model calls were made by the golden run, so
   they come from the LLM cache (their latency is not representative and isn't reported).
2. **probe**: the second message of every cache case (data/golden/cache_cases.jsonl) is
   asked as its user: paraphrases should hit, near-misses must miss. Wrong hits (a
   near-miss answered from the cache) must be 0.

Writes results/v12/cost_latency.jsonl (one row per answer) and
results/v12/cost_latency.md: per route, the mean, p50 and p95 total time, mean time per
step, mean model requests and tokens per model, and the five slowest answers; then hits,
misses and wrong hits, and hit vs miss cost, with the cache.
"""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path

from rag_assistant.config import get_settings, load_stage, with_semantic_cache
from rag_assistant.graph.handoff import MemoryTicketStore
from rag_assistant.llm import usage_since, usage_snapshot
from rag_assistant.routing.pipeline import RoutedPipeline
from rag_assistant.schemas import load_golden, load_users

RESULTS = Path("results/v12/results.jsonl")
CASES = Path("data/golden/cache_cases.jsonl")
OUT_JSONL = Path("results/v12/cost_latency.jsonl")
OUT_MD = Path("results/v12/cost_latency.md")
ROUTES = ("knowledge", "agent", "agent_search_first")
STEPS = ("route", "cache_lookup", "rewrite", "retrieve", "rerank", "generate", "total")


def percentile(values: Sequence[float], q: float) -> float:
    """The ``q`` quantile (0-1) of ``values``, nearest rank."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


def count_hits(rows: Iterable[dict]) -> int:
    """Answers served from the semantic cache."""
    return sum(str(r["cache"]).startswith("hit") for r in rows)


def requests_of(usage: dict | None) -> int:
    """HTTP requests across models."""
    return sum(int(u.get("requests", 0)) for u in (usage or {}).values())


def tokens_by_model(rows: Iterable[dict]) -> dict[str, tuple[float, float, float]]:
    """model -> mean (requests, prompt tokens, completion tokens) per answer."""
    rows = list(rows)
    totals: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for row in rows:
        for model, u in (row.get("usage") or {}).items():
            t = totals[model]
            t[0] += u.get("requests", 0)
            t[1] += u.get("prompt_tokens", 0)
            t[2] += u.get("completion_tokens", 0)
    n = max(1, len(rows))
    return {m: (t[0] / n, t[1] / n, t[2] / n) for m, t in sorted(totals.items())}


def route_section(title: str, rows: list[dict]) -> list[str]:
    """The per-route table, the per-model cost and the slowest answers."""
    lines = [f"## {title}", "", "| Route | Answers | Mean total (s) | p50 (s) | p95 (s) | "
             "Mean model requests | " + " | ".join(f"Mean {s} (s)" for s in STEPS[:-1]) + " |",
             "|---|---|---|---|---|---|" + "---|" * (len(STEPS) - 1)]  # fmt: skip
    for route in ROUTES:
        group = [r for r in rows if r["route"] == route]
        if not group:
            continue
        totals = [r["latency_ms"].get("total", 0.0) / 1000 for r in group]
        steps = []
        for step in STEPS[:-1]:
            values = [r["latency_ms"][step] / 1000 for r in group if step in r["latency_ms"]]
            steps.append(f"{statistics.mean(values):.2f}" if values else "-")
        lines.append(
            f"| {route} | {len(group)} | {statistics.mean(totals):.1f} | "
            f"{percentile(totals, 0.5):.1f} | {percentile(totals, 0.95):.1f} | "
            f"{statistics.mean(requests_of(r.get('usage')) for r in group):.1f} | "
            + " | ".join(steps)
            + " |"
        )
    lines += ["", "Mean HTTP requests and tokens per answer, by model (cached calls cost 0):", "",
              "| Route | Model | Requests | Prompt tokens | Completion tokens |",
              "|---|---|---|---|---|"]  # fmt: skip
    for route in ROUTES:
        for model, (req, prompt, completion) in tokens_by_model(
            r for r in rows if r["route"] == route
        ).items():
            lines.append(f"| {route} | {model} | {req:.1f} | {prompt:.0f} | {completion:.0f} |")
    slowest = sorted(rows, key=lambda r: -r["latency_ms"].get("total", 0.0))[:5]
    lines += ["", "Slowest answers:", "", "| id | route | total (s) | model requests |",
              "|---|---|---|---|"]  # fmt: skip
    for r in slowest:
        lines.append(
            f"| {r['id']} | {r['route']} | {r['latency_ms'].get('total', 0) / 1000:.1f} | "
            f"{requests_of(r.get('usage'))} |"
        )
    return lines + [""]


LARGE = "openai/gpt-oss-120b"


def fresh_section(rows: list[dict]) -> list[str]:
    """Knowledge answers split by whether they really called the large model: the run
    reuses the LLM cache from earlier runs, so only "fresh" rows show a real answer's cost."""
    lines = ["Knowledge-route answers, by whether the large model was really called (the "
             "golden run reuses the LLM cache from earlier runs, so only fresh rows show what "
             "a new answer costs):", "",
             "| Knowledge answers | n | Mean total (s) | p50 (s) | Mean throttle wait (s) "
             "| Mean requests | Large-model prompt / completion tokens |",
             "|---|---|---|---|---|---|---|"]  # fmt: skip
    knowledge = [r for r in rows if r["route"] == "knowledge"]
    fresh = [r for r in knowledge if (r.get("usage") or {}).get(LARGE, {}).get("requests", 0)]
    reused = [r for r in knowledge if r not in fresh]
    for label, group in (("fresh (large model called)", fresh), ("from the LLM cache", reused)):
        if not group:
            continue
        totals = [r["latency_ms"].get("total", 0.0) / 1000 for r in group]
        waits = [
            (r["latency_ms"].get("generate_wait", 0) + r["latency_ms"].get("rewrite_wait", 0))
            / 1000
            for r in group
        ]
        large = [(r.get("usage") or {}).get(LARGE, {}) for r in group]
        lines.append(
            f"| {label} | {len(group)} | {statistics.mean(totals):.1f} | "
            f"{percentile(totals, 0.5):.1f} | {statistics.mean(waits):.1f} | "
            f"{statistics.mean(requests_of(r.get('usage')) for r in group):.2f} | "
            f"{statistics.mean(u.get('prompt_tokens', 0) for u in large):.0f} / "
            f"{statistics.mean(u.get('completion_tokens', 0) for u in large):.0f} |"
        )
    return [*lines, ""]


def main() -> int:
    """Measure with the cache, read the cache-off run, write the report."""
    settings = get_settings()
    stored = settings.paths.resolve(RESULTS)
    if not stored.is_file():
        print("Run the v12 golden set first: python scripts/evaluate.py --stage v12")
        return 2
    without = [json.loads(x) for x in stored.read_text("utf-8").splitlines()]
    without = [{**r, "phase": "golden, cache off"} for r in without if r.get("route")]
    users = {u.user_id: u for u in load_users(settings.paths.resolve(settings.paths.users_file))}
    golden = load_golden(settings.paths.resolve(settings.paths.golden_file))
    cases = [json.loads(x) for x in settings.paths.resolve(CASES).read_text("utf-8").splitlines()]
    knowledge_ids = {r["id"] for r in without if r["route"] == "knowledge"}
    with_cache: list[dict] = []
    before = usage_snapshot()
    with tempfile.TemporaryDirectory() as tmp:
        cache = settings.cache.model_copy(update={"semantic_path": Path(tmp) / "cache.sqlite"})
        run_settings = with_semantic_cache(settings.model_copy(update={"cache": cache}), True)
        with RoutedPipeline.from_stage(load_stage("v12"), run_settings, MemoryTicketStore()) as v12:
            for item in golden:
                if item.id not in knowledge_ids:
                    continue
                answer = v12.answer(item.question, users[item.user_id], item.history)
                with_cache.append(_row(item.id, "fill", None, answer))
            for case in cases:
                second = case["second"]
                answer = v12.answer(second["question"], users[second["user_id"]], ())
                with_cache.append(_row(case["id"], "probe", case["expect"], answer))
    spent = usage_since(before)
    out = settings.paths.resolve(OUT_JSONL)
    out.write_text("".join(json.dumps(r) + "\n" for r in with_cache), encoding="utf-8")
    probes = [r for r in with_cache if r["phase"] == "probe"]
    should = [r for r in probes if r["expect"] == "hit"]
    must_miss = [r for r in probes if r["expect"] == "miss"]
    hit_rows = [
        r for r in probes if str(r["cache"]).startswith("hit") and r["route"] == "knowledge"
    ]
    miss_rows = [
        r for r in probes if str(r["cache"]).startswith("miss") and r["route"] == "knowledge"
    ]
    lines = [
        "# Cost and latency, v12 (Session 15)",
        "",
        "Written by `python scripts/cost_latency.py`. Times are wall-clock seconds on one "
        "machine against Groq's free tier, throttle waits included; model requests count HTTP "
        "requests (a call answered from the LLM cache costs nothing).",
        "",
        *route_section("Without the semantic cache (the golden run)", without),
        *fresh_section(without),
        "## With the semantic cache",
        "",
        f"A fresh cache was filled with the {len(knowledge_ids)} golden questions routed to the "
        f"knowledge route, then the second message of each of the {len(probes)} cache cases "
        "was asked.",
        "",
        f"- **Paraphrases that should hit:** {count_hits(should)}/{len(should)} hit.",
        f"- **Near-misses that must miss:** {count_hits(must_miss)}/{len(must_miss)} wrong hits.",
        f"- Probes off the knowledge route (never cached): "
        f"{sum(r['route'] != 'knowledge' for r in probes)}.",
        f"- Model requests for this step: {requests_of(spent)}.",
        "",
        "| Knowledge-route probe | Answers | Mean total (s) | p95 (s) | Mean model requests |",
        "|---|---|---|---|---|",
    ]
    for label, group in (("cache hit", hit_rows), ("cache miss", miss_rows)):
        if group:
            totals = [r["latency_ms"].get("total", 0.0) / 1000 for r in group]
            lines.append(
                f"| {label} | {len(group)} | {statistics.mean(totals):.2f} | "
                f"{percentile(totals, 0.95):.2f} | "
                f"{statistics.mean(requests_of(r.get('usage')) for r in group):.1f} |"
            )
    lines += ["", "Every probe:", "", "| case | expect | route | cache | total (s) | requests |",
              "|---|---|---|---|---|---|"]  # fmt: skip
    for r in probes:
        lines.append(
            f"| {r['id']} | {r['expect']} | {r['route']} | {r['cache']} | "
            f"{r['latency_ms'].get('total', 0) / 1000:.2f} | {requests_of(r.get('usage'))} |"
        )
    md = settings.paths.resolve(OUT_MD)
    md.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    return 0


def _row(item_id: str, phase: str, expect: str | None, answer: object) -> dict:
    """One answer's route, cache outcome, timings and usage."""
    return {
        "id": item_id,
        "phase": phase,
        "expect": expect,
        "route": answer.route,  # type: ignore[attr-defined]
        "route_reason": answer.route_reason,  # type: ignore[attr-defined]
        "cache": answer.cache,  # type: ignore[attr-defined]
        "latency_ms": answer.timings_ms,  # type: ignore[attr-defined]
        "usage": answer.usage,  # type: ignore[attr-defined]
    }


if __name__ == "__main__":
    sys.exit(main())
