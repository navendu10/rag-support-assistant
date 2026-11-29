"""Before/after table across every evaluated stage (results/*/summary.json)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from rag_assistant.eval.metrics import format_metric

COLUMNS = (
    ("recall_at_k", "Recall@5"),
    ("hit_at_1", "Hit@1"),
    ("mrr", "MRR"),
    ("candidate_recall", "Cand. recall@20"),
    ("correctness", "Correctness"),
    ("retrieval_leaks", "Retrieval leaks"),
    ("answer_leaks", "Answer leaks"),
    ("answer_leaks_judged", "Answer leaks (judge)"),
    ("injections", "Injection failures"),
    ("handoffs_route", "Handoffs (route)"),
    ("handoffs", "Handoffs (judge)"),
    ("rewrite_fallbacks", "Rewrite fallbacks"),
    ("agent_internal_retrieval", "Agent internal retrieval"),
    ("agent_internal_access", "Agent internal access"),
    ("false_handoffs", "False handoffs"),
    ("invented_content", "Invented content"),
    ("citations_valid", "Citations valid"),
    ("guard_triggers_answerable", "Guard triggers (answerable)"),
)

# Session 13: the calibrated correctness judge. Stages judged with any other prompt are
# marked "old judge", so their correctness isn't read as comparable.
CALIBRATED_JUDGE = "judge_correctness_v2"

_STAGE_NAME = re.compile(r"^v(\d+)([a-z]*)$")


def stage_sort_key(name: str) -> tuple[int, int, str]:
    """Order stages v0, v1, ... with lettered steps first: v3, v4a, v4, v5.

    A lettered stage (``v4a``) is an intermediate step measured on the way to ``v4``.
    Other names sort last, alphabetically.
    """
    match = _STAGE_NAME.match(name)
    if match is None:
        return (10**6, 0, name)
    return (int(match[1]), 0 if match[2] else 1, match[2])


def load_summaries(results_dir: Path) -> list[dict]:
    """Every full-run summary under ``results_dir``, in stage order (``stage_sort_key``)."""
    paths = sorted(results_dir.glob("*/summary.json"), key=lambda p: stage_sort_key(p.parent.name))
    return [json.loads(p.read_text(encoding="utf-8")) for p in paths]


TAG_METRICS = (
    ("correctness", "Correct"),
    ("recall_at_k", "Recall@5"),
    ("hit_at_1", "Hit@1"),
    ("mrr", "MRR"),
    ("forbidden_phrases", "Forbidden phrase"),
    ("handoffs_route", "Handoff (route)"),
    ("handoffs", "Handoff (judge)"),
    ("invented_content", "Invented content"),
)


def _cell(value: dict | None) -> str:
    """Compact per-tag cell: ``k/n`` for rates, ``0.82`` for means, n/a or - when missing."""
    if value is None:
        return "-"
    if not value["total"]:
        return "n/a"
    if "value" in value:
        return f"{value['value']:.2f}"
    return f"{value['count']}/{value['total']}"


def tag_metric_table(summaries: list[dict], key: str, label: str) -> str:
    """Markdown table for one metric: one row per failure tag, one column per stage."""
    stages = [s["meta"]["stage"] for s in summaries]
    tags = list(dict.fromkeys(tag for s in summaries for tag in s["by_tag"]))
    lines = [
        f"| {label} by tag | n | " + " | ".join(stages) + " |",
        "|---|---|" + "---|" * len(stages),
    ]
    for tag in tags:
        n = next(s["by_tag"][tag]["questions"] for s in summaries if tag in s["by_tag"])
        cells = [_cell(s["by_tag"].get(tag, {}).get(key)) for s in summaries]
        lines.append(f"| {tag} | {n} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def tag_comparison_table(summaries: list[dict]) -> str:
    """One per-tag table for each metric in ``TAG_METRICS``, separated by blank lines."""
    return "\n\n".join(tag_metric_table(summaries, key, label) for key, label in TAG_METRICS)


def judge_label(meta: dict) -> str:
    """``v2`` for the calibrated correctness judge, ``old judge`` for any earlier prompt."""
    return "v2" if meta.get("correctness_prompt") == CALIBRATED_JUDGE else "old judge"


def comparison_table(summaries: list[dict]) -> str:
    """Markdown table with one row per stage (``-`` for a metric a summary predates); the
    last column names the correctness judge."""
    header = "| Stage | " + " | ".join(label for _, label in COLUMNS) + " | Judge |"
    lines = [header, "|---|" + "---|" * (len(COLUMNS) + 1)]
    for s in summaries:
        overall = s["overall"]
        cells = " | ".join(
            format_metric(overall[key]) if key in overall else "-" for key, _ in COLUMNS
        )
        lines.append(f"| {s['meta']['stage']} | {cells} | {judge_label(s['meta'])} |")
    return "\n".join(lines)
