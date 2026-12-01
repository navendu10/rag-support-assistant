"""The CI retrieval gate: v11 (primary) and v7 (secondary), with no LLM call.

Usage:
    python scripts/retrieval_gate.py                    # check both stages
    python scripts/retrieval_gate.py --write-baseline v11   # record one stage's baseline

Needs Weaviate with v7's and v11's collections ingested and the role keys from
setup_access.py. Every golden question is searched with v7's stored rewrite, as its user
(``eval/retrieval_check.py``).

- **v11** (Session 14, primary): fails if recall@5 drops more than 2 questions below
  results/v11/retrieval_baseline.json, or if any top 5 holds a stale or future chunk
  (stale_in_top5 = 0) or the same text twice (duplicates_in_top5 = 0).
- **v7** (Session 13, secondary): fails if recall@5 drops more than 2 below
  results/v7/retrieval_baseline.json.
- **Both**: fail on any retrieval leak, any chunk its own vector can't find, or any LLM
  request.

See docs/evaluation.md ("The CI retrieval gate").
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from rag_assistant.agent.rules import load_business_rules
from rag_assistant.config import get_settings, load_stage
from rag_assistant.eval.gate import (
    PRIMARY_STAGE,
    SECONDARY_STAGE,
    GateResult,
    baseline_path,
    baseline_record,
    freshness_problems,
    load_baseline,
    problems,
)
from rag_assistant.eval.retrieval_check import RetrievalCheck, check_retrieval, index_misses

NOTES = {
    "v11": "v11 (freshness: in force only, deduplicated), v7's stored rewrites (Session 14)",
    "v7": "v7, stored rewrites, tie-break on; 2027 UK policy added (Session 14)",
}


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--write-baseline",
        choices=[PRIMARY_STAGE, SECONDARY_STAGE],
        help="record this stage's baseline (deliberately) instead of checking it",
    )
    return parser.parse_args()


def run_stage(name: str) -> tuple[RetrievalCheck, GateResult]:
    """One stage's check, and the gate's view of it (with the index self-check)."""
    settings = get_settings()
    stage = load_stage(name)
    check = check_retrieval(
        stage, settings, load_stage(SECONDARY_STAGE), load_business_rules().reference_date
    )
    misses = index_misses(settings, sorted(stage.audience_collections.values()))
    result = GateResult(
        check.recall_hits, check.questions, check.leaks, misses, check.llm_requests, check.misses
    )
    return check, result


def report(check: RetrievalCheck, result: GateResult) -> None:
    """Print one stage's numbers."""
    print(
        f"[{check.stage}] recall@5 {result.recall_hits}/{result.questions} "
        f"(misses: {', '.join(result.misses) or 'none'}); leaks {len(result.leaks)}; "
        f"stale_in_top5 {check.stale_questions}; duplicates_in_top5 "
        f"{check.duplicate_questions}; index problems {len(result.index_misses)}; "
        f"LLM requests {result.llm_requests}"
    )


def main() -> int:
    """Run the gate for both stages, print the numbers, and fail if any check fails."""
    args = parse_args()
    start = time.perf_counter()
    settings = get_settings()
    found: list[str] = []
    for name in (PRIMARY_STAGE, SECONDARY_STAGE):
        check, result = run_stage(name)
        report(check, result)
        path = settings.paths.resolve(baseline_path(name))
        if args.write_baseline == name:
            record = {**baseline_record(result, NOTES[name]),
                      "stale_questions": check.stale_questions,
                      "duplicate_questions": check.duplicate_questions}  # fmt: skip
            path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8", newline="\n")
            print(f"Wrote {path}")
            continue
        if args.write_baseline:
            continue
        stage_problems = problems(result, load_baseline(path))
        if name == PRIMARY_STAGE:
            stage_problems += freshness_problems(check.stale, check.duplicates)
        found += [f"[{name}] {p}" for p in stage_problems]
    print(f"{time.perf_counter() - start:.0f} s")
    if args.write_baseline:
        return 0
    for problem in found:
        print(f"FAIL: {problem}")
    print("Retrieval gate passed." if not found else "Retrieval gate FAILED.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
