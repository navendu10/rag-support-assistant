"""v11 freshness against a real Weaviate (Session 14): needs Docker, no LLM.

Run with ``pytest -m integration tests/integration/test_freshness_v11.py`` after
``scripts/ingest.py --stage v7``, ``--stage v11`` and ``scripts/setup_access.py``.
"""

from __future__ import annotations

import pytest

from rag_assistant.agent.rules import load_business_rules
from rag_assistant.config import get_settings, load_stage
from rag_assistant.eval.incremental_check import CHANGED_DOC, run_trial
from rag_assistant.eval.retrieval_check import check_retrieval

pytestmark = pytest.mark.integration


def test_incremental_reingest_on_temporary_collections() -> None:
    """Change one policy: only it and its twin are re-chunked, its old chunks are gone,
    every other object keeps its id, the index self-check passes, and changing it back
    restores the original chunks."""
    result = run_trial(get_settings(), load_stage("v11"))
    assert result.changed == [CHANGED_DOC]
    assert set(result.rechunked) == {CHANGED_DOC, f"{CHANGED_DOC}-print"}
    assert result.ok, result.to_dict()


def test_v11_has_no_stale_future_or_duplicate_chunks_in_any_top_5() -> None:
    """Every golden question, v7's stored rewrites: the 2025 and 2027 UK policies never
    reach a top 5, no text appears twice, and recall@5 matches v7's."""
    settings = get_settings()
    reference = load_business_rules().reference_date
    v7 = load_stage("v7")
    v11 = check_retrieval(load_stage("v11"), settings, v7, reference)
    assert (v11.stale, v11.duplicates, v11.leaks, v11.llm_requests) == ([], [], [], 0)
    assert v11.recall_hits >= check_retrieval(v7, settings, v7, reference).recall_hits
