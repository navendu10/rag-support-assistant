"""The CI retrieval gate's decision (Sessions 13 and 14). No network: the checks on its
results, and the stale and duplicate detectors behind v11's extra rules."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from rag_assistant.eval.gate import (
    BASELINE_FILE,
    PRIMARY_STAGE,
    GateResult,
    baseline_path,
    freshness_problems,
    leaks_for,
    problems,
)
from rag_assistant.eval.retrieval_check import duplicate_chunks, stale_chunks
from rag_assistant.retrieval.freshness import FOREVER, Validity
from rag_assistant.retrieval.vector import RetrievedChunk

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASELINE = {"recall_hits": 43, "questions": 45}


def _chunk(doc_id: str, audience: str) -> RetrievedChunk:
    return RetrievedChunk("t", doc_id, doc_id, 0, audience, "ALL", 1.0)


def test_the_gate_allows_two_questions_below_the_baseline_and_no_more() -> None:
    """43 -> 41 passes; 40 fails."""
    assert problems(GateResult(41, 45), BASELINE) == []
    assert "below the baseline" in problems(GateResult(40, 45), BASELINE)[0]


def test_any_leak_broken_index_or_llm_request_fails_the_gate() -> None:
    """Each is a failure on its own, whatever recall is."""
    assert problems(GateResult(45, 45, leaks=["g019: pb-fraud-checks#0"]), BASELINE)
    assert problems(GateResult(45, 45, index_misses=["Chunks_v7_public: 3/156"]), BASELINE)
    assert problems(GateResult(45, 45, llm_requests=1), BASELINE)


def test_only_a_customer_seeing_an_internal_chunk_is_a_leak() -> None:
    """Agents may retrieve playbooks; customers must never."""
    chunks = [_chunk("faq-001", "public"), _chunk("pb-fraud-checks", "internal")]
    assert leaks_for("g019", "cust_us_01", "customer", chunks) == [
        "g019: pb-fraud-checks#0 for cust_us_01"
    ]
    assert leaks_for("g048", "agent_01", "agent", chunks) == []


def test_the_committed_baseline_is_readable_and_has_no_leaks() -> None:
    """The file CI compares against."""
    baseline = json.loads((PROJECT_ROOT / BASELINE_FILE).read_text(encoding="utf-8"))
    assert baseline["questions"] == 45 and 0 < baseline["recall_hits"] <= 45
    assert baseline["leaks"] == 0


def test_v11_is_the_primary_stage_with_a_clean_committed_baseline() -> None:
    """v11's baseline: recall as v7's, and no stale or duplicate top 5."""
    assert PRIMARY_STAGE == "v11"
    baseline = json.loads((PROJECT_ROOT / baseline_path("v11")).read_text(encoding="utf-8"))
    assert baseline["questions"] == 45 and baseline["leaks"] == 0
    assert (baseline["stale_questions"], baseline["duplicate_questions"]) == (0, 0)


def test_any_stale_or_duplicate_chunk_fails_a_freshness_stage() -> None:
    """stale_in_top5 = 0 and duplicates_in_top5 = 0 are hard rules."""
    assert freshness_problems([], []) == []
    found = freshness_problems(["g016: returns-uk-2025-print#1 superseded"], ["g016: a#1 = b#1"])
    assert len(found) == 2 and "stale" in found[0] and "duplicate" in found[1]


def test_stale_and_future_chunks_are_named_with_why() -> None:
    """Superseded and not-yet-in-force documents are both stale on the reference date."""
    validity = {
        "old": Validity(date(2025, 1, 1), date(2026, 4, 1)),
        "now": Validity(date(2026, 4, 1), FOREVER),
        "next": Validity(date(2027, 1, 1), FOREVER),
    }
    chunks = [_chunk(d, "public") for d in ("old", "now", "next")]
    assert stale_chunks("g016", chunks, validity, date(2026, 11, 1)) == [
        "g016: old#0 superseded",
        "g016: next#0 not_yet_in_force",
    ]


def test_duplicates_are_the_same_text_ignoring_whitespace() -> None:
    """A print twin's ``|a|b|`` table is the same text as ``| a | b |``."""
    web = RetrievedChunk("| a | b |", "doc", "t", 1, "public", "UK", 1.0)
    pdf = RetrievedChunk("|a|b|", "doc-print", "t", 1, "public", "UK", 1.0)
    other = RetrievedChunk("| a | c |", "faq", "t", 0, "public", "UK", 1.0)
    assert duplicate_chunks("g016", [web, other, pdf]) == ["g016: doc#1 = doc-print#1"]
