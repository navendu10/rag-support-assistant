"""Ingest the generated knowledge base into the stage's Weaviate collection.

Usage:
    python scripts/ingest.py --stage v0
    python scripts/ingest.py --stage v11 --changed   # Session 14: only what changed

A stage with ``index:`` set (e.g. v3 searches Chunks_v2) has nothing to ingest: the
script says which stage owns the collection and exits without changing it.

``--changed`` (freshness stages, v11) compares each document's content hash in the
manifest with the hashes stored on its chunks, replaces only the chunks of changed,
added and removed documents, then runs the vector-index self-check (every chunk must be
found by its own vector). It exits 1 if the self-check fails.
"""

from __future__ import annotations

import argparse
import sys
import time

from rag_assistant.config import get_settings, load_stage
from rag_assistant.eval.retrieval_check import index_misses
from rag_assistant.ingestion.pipeline import ingest, ingest_changed


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--stage", required=True, help="stage name, e.g. v0")
    parser.add_argument(
        "--changed", action="store_true", help="only re-ingest changed documents (v11)"
    )
    return parser.parse_args()


def run_changed(stage_name: str) -> int:
    """Incremental ingestion, then the index self-check."""
    settings = get_settings()
    stage = load_stage(stage_name)
    start = time.perf_counter()
    plan = ingest_changed(stage, settings)
    changes = plan.changes
    print(
        f"Changed: {', '.join(changes.changed) or 'none'}; added: "
        f"{', '.join(changes.added) or 'none'}; removed: {', '.join(changes.removed) or 'none'}"
    )
    deleted = sum(len(v) for v in plan.deletes.values())
    inserted = sum(len(v) for v in plan.inserts.values())
    print(
        f"Re-chunked {len(plan.rechunked)} documents; deleted {deleted} chunks, inserted "
        f"{inserted}, left {plan.untouched} untouched, in {time.perf_counter() - start:.1f}s"
    )
    if plan.screened_out:
        print(f"Nothing to store (every chunk screened out): {', '.join(plan.screened_out)}")
    problems = index_misses(settings, sorted(stage.audience_collections.values()))
    for problem in problems:
        print(f"INDEX PROBLEM: {problem}")
    print("Index self-check passed." if not problems else "Index self-check FAILED.")
    return 1 if problems else 0


def main() -> int:
    """Run ingestion and print what was stored."""
    args = parse_args()
    stage = load_stage(args.stage)
    if args.changed:
        return run_changed(args.stage)
    if stage.reuses_index:
        print(
            f"Stage {stage.name} reuses {stage.collection_name} (built by stage "
            f"{stage.index_owner}); nothing to ingest. To rebuild it, run: "
            f"python scripts/ingest.py --stage {stage.index_owner}"
        )
        return 0
    start = time.perf_counter()
    stats = ingest(stage, get_settings())
    print(
        f"Ingested {stats.documents} documents as {stats.chunks} chunks into "
        f"{stats.collection} in {time.perf_counter() - start:.1f}s"
    )
    for audience, count in sorted(stats.chunks_by_audience.items()):
        print(f"  {audience:<9} {count} chunks")
    if stats.dedup is not None:
        d = stats.dedup
        print(
            f"  deduplicated: {d.chunks_in} -> {d.chunks_out} ({d.removed} removed, "
            f"{d.removed_exact} byte-identical; {d.merged_groups} merged chunks)"
        )
    for flag in stats.flags:
        action = "DROPPED" if flag.dropped else "kept (store)"
        print(
            f"  flagged {flag.doc_id}#{flag.chunk_index} [{flag.trust}] {action}: {flag.phrase!r}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
