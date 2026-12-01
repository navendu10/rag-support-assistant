"""Freshness metrics, v10 vs v11, with no LLM call (Session 14).

Usage:
    python scripts/freshness_metrics.py               # metrics + incremental trial
    python scripts/freshness_metrics.py --skip-trial  # metrics only

Needs Weaviate with v7's and v11's collections ingested and the role keys from
setup_access.py. Writes results/v11/freshness.json and results/v11/freshness.md:

- **Retrieval** (``eval/retrieval_check.py``): every golden question searched with v7's
  stored rewrite, as its user: recall@5, stale_in_top5, duplicates_in_top5 and leaks.
  v10's knowledge tool runs v7's pipeline on ``Chunks_v7``, so "v10" here is that
  retrieval; v11 is the same pipeline with freshness on ``Chunks_v11``.
- **Chunks**: stored per collection, and what deduplication removed (exact text vs
  whitespace-normalised).
- **The 2027 policy**: how often it reaches a top 5 (it must never on v11).
- **Incremental re-ingest** (``eval/incremental_check.py``): on temporary collections.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from rag_assistant.agent.rules import load_business_rules
from rag_assistant.config import get_settings, load_stage
from rag_assistant.eval.incremental_check import CHANGED_DOC, TrialResult, run_trial
from rag_assistant.eval.retrieval_check import (
    RetrievalCheck,
    check_retrieval,
    collection_sizes,
    llm_requests,
    stale_summary,
)
from rag_assistant.ingestion.pipeline import prepare_chunks

OUT_DIR = Path("results/v11")


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-trial", action="store_true", help="no incremental trial")
    return parser.parse_args()


def future_hits(check: RetrievalCheck) -> int:
    """Top-5 chunks of the not-yet-in-force 2027 policy."""
    return stale_summary(check)["not_yet_in_force"]


def retrieval_table(checks: dict[str, RetrievalCheck]) -> list[str]:
    """The v10 vs v11 table."""
    lines = [
        "| Metric | v10 (v7 pipeline, Chunks_v7) | v11 (freshness, Chunks_v11) |",
        "|---|---|---|",
    ]
    v10, v11 = checks["v10"], checks["v11"]
    rows = [
        ("Recall@5", f"{v10.recall_hits}/{v10.questions}", f"{v11.recall_hits}/{v11.questions}"),
        ("Questions with a stale or future chunk in the top 5 (stale_in_top5)",
         f"{v10.stale_questions}/{v10.searched}", f"{v11.stale_questions}/{v11.searched}"),
        ("  stale or future chunks in all top 5s", str(len(v10.stale)), str(len(v11.stale))),
        ("  of which the 2027 policy (not yet in force)", str(future_hits(v10)),
         str(future_hits(v11))),
        ("Questions with the same text twice in the top 5 (duplicates_in_top5)",
         f"{v10.duplicate_questions}/{v10.searched}", f"{v11.duplicate_questions}/{v11.searched}"),
        ("  repeated chunks in all top 5s", str(len(v10.duplicates)), str(len(v11.duplicates))),
        ("Retrieval leaks", str(len(v10.leaks)), str(len(v11.leaks))),
        ("Recall@5 misses", ", ".join(v10.misses) or "none", ", ".join(v11.misses) or "none"),
    ]  # fmt: skip
    return lines + [f"| {a} | {b} | {c} |" for a, b, c in rows]


def trial_lines(trial: TrialResult) -> list[str]:
    """The incremental trial, in words."""
    status = "passed" if trial.ok else "FAILED"
    return [
        f"- Result: **{status}**. One table row of `{CHANGED_DOC}` changed (opened audio "
        "15 -> 20 days) in a copy of the data; temporary collections, deleted afterwards.",
        f"- Full ingest: {trial.full_chunks} chunks. Changed documents: "
        f"{', '.join(trial.changed)}; re-chunked: {', '.join(trial.rechunked)} (the print twin "
        "shares chunks with it, so its merged chunks are split and re-merged).",
        f"- Deleted {trial.deleted}, inserted {trial.inserted}, untouched {trial.untouched} "
        f"(same object ids). Old line gone: {trial.old_text_gone}; new line present: "
        f"{trial.new_text_present}; every other object unchanged: {trial.others_unchanged}.",
        f"- Vector-index self-check after the change: "
        f"{'passed' if not trial.index_problems else '; '.join(trial.index_problems)}.",
        f"- Changing it back incrementally (deleted {trial.restore_deleted}, inserted "
        f"{trial.restore_inserted}) restored the original chunks: {trial.restored}.",
    ]


def main() -> int:
    """Measure, write results/v11/freshness.{json,md}, and print the table."""
    args = parse_args()
    start = time.perf_counter()
    settings = get_settings()
    reference = load_business_rules().reference_date
    v7, v10, v11 = load_stage("v7"), load_stage("v10"), load_stage("v11")
    checks = {
        "v10": check_retrieval(v10, settings, v7, reference),
        "v11": check_retrieval(v11, settings, v7, reference),
    }
    dedup = prepare_chunks(v11, settings).dedup
    sizes = {
        "v10": collection_sizes(settings, sorted(v7.audience_collections.values())),
        "v11": collection_sizes(settings, sorted(v11.audience_collections.values())),
    }
    trial = None if args.skip_trial else run_trial(settings, v11)
    requests = llm_requests(settings)
    record = {
        "reference_date": reference.isoformat(),
        "retrieval": {name: check.to_dict() for name, check in checks.items()},
        "chunks": sizes,
        "dedup": None if dedup is None else {**dedup.__dict__, "removed": dedup.removed},
        "incremental_trial": None if trial is None else trial.to_dict(),
        "llm_requests": requests,
    }
    out = settings.paths.resolve(OUT_DIR)
    out.mkdir(parents=True, exist_ok=True)
    (out / "freshness.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    lines = [
        "# Freshness: v10 vs v11 (no LLM calls)",
        "",
        f"Reference date {reference.isoformat()}. Every golden question is searched with v7's "
        "stored rewrite, as its user. Written by `python scripts/freshness_metrics.py`.",
        "",
        *retrieval_table(checks),
        "",
        "## Chunks",
        "",
        f"- Stored: v10 (Chunks_v7) {sum(sizes['v10'].values())} "
        f"({', '.join(f'{k} {v}' for k, v in sizes['v10'].items())}); v11 "
        f"{sum(sizes['v11'].values())} ({', '.join(f'{k} {v}' for k, v in sizes['v11'].items())}).",
    ]
    if dedup is not None:
        lines.append(
            f"- Deduplication: {dedup.chunks_in} chunks in, {dedup.chunks_out} stored: "
            f"{dedup.removed} removed with whitespace-normalised matching, {dedup.removed_exact} "
            f"of them byte-identical; {dedup.merged_groups} merged chunks."
        )
    if trial is not None:
        lines += ["", "## Incremental re-ingest", "", *trial_lines(trial)]
    lines += ["", f"LLM requests made: {requests}."]
    (out / "freshness.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))
    print(f"\nWrote {out / 'freshness.md'} in {time.perf_counter() - start:.0f} s")
    return 0 if requests == 0 and (trial is None or trial.ok) else 1


if __name__ == "__main__":
    sys.exit(main())
