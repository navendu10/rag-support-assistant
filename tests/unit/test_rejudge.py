"""Re-judging stored answers with the calibrated correctness prompt (Session 13 Part B).
No network: the judge and the stored run are stand-ins."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from rag_assistant.eval import runner
from rag_assistant.eval.metrics import AgentRecord, ItemChecks, Judgement, ResultRow
from rag_assistant.schemas import GoldenItem


def _row(item_id: str, verdict: str, agent: AgentRecord | None = None) -> ResultRow:
    """A stored row judged ``verdict`` by the old prompt."""
    return ResultRow.model_validate(
        {
            "id": item_id,
            "question": "q",
            "user_id": "cust_uk_01",
            "user_role": "customer",
            "user_region": "UK",
            "failure_tag": "normal",
            "topic": "t",
            "history_turns": 0,
            "expected_doc_ids": ["a"],
            "must_not_contain": [],
            "expect_handoff": False,
            "retrieved": [],
            "context_doc_ids": [],
            "context_audiences": [],
            "answer": f"answer {item_id}",
            "checks": ItemChecks(
                recall_hit=True,
                retrieval_leak=False,
                answer_leak=None,
                injection_fail=None,
                forbidden_hits=[],
            ),
            "correctness": Judgement(verdict=verdict, reason="old"),
            "handoff": None,
            "latency_ms": {"total": 1.0},
            "agent": agent,
        }  # fmt: skip
    )


class FakeJudge:
    """Marks every answer CORRECT and records what it was shown."""

    def __init__(self) -> None:
        """No calls yet."""
        self.calls: list[tuple[str, str, str]] = []

    def correctness(self, item: GoldenItem, answer: str, evidence: str = "") -> Judgement:
        """CORRECT, remembering the item, answer and evidence."""
        self.calls.append((item.id, answer, evidence))
        return Judgement(verdict="CORRECT", reason="new")


def test_rejudge_rescores_every_row_and_records_what_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every stored answer is judged again with the same evidence the live run gave (the
    agent's tool results); meta names the prompts and the changed items."""
    agent = AgentRecord(tools=["get_order"], tool_calls=1, model_calls=2, generations=1,
                        hit_step_limit=False, outcome="answered",
                        tool_facts=["get_order: delivered 2026-10-20"])  # fmt: skip
    rows = [_row("g001", "CORRECT"), _row("g002", "INCORRECT", agent)]
    items = [SimpleNamespace(id="g001"), SimpleNamespace(id="g002")]
    judge, written = FakeJudge(), {}
    meta = {"stage": "v9", "correctness_prompt": "judge_correctness"}
    monkeypatch.setattr(runner, "_rescored_full_run", lambda s, c: (Path("x"), items, rows, meta))
    monkeypatch.setattr(runner, "make_judge", lambda s: judge)
    monkeypatch.setattr(runner, "write_outputs", lambda d, m, r: written.update(meta=m, rows=r))
    settings = SimpleNamespace(eval=SimpleNamespace(correctness_prompt="judge_correctness_v2"))

    out = runner.rejudge_correctness(object(), settings, progress=lambda _: None)  # type: ignore[arg-type]

    assert judge.calls == [
        ("g001", "answer g001", ""),
        ("g002", "answer g002", "- get_order: delivered 2026-10-20"),
    ]
    assert [r.correctness.verdict for r in out.rows] == ["CORRECT", "CORRECT"]
    assert written["meta"]["correctness_prompt"] == "judge_correctness_v2"
    assert (
        "judge_correctness -> judge_correctness_v2, 1 verdicts changed (g002)"
        in (written["meta"]["correctness_rejudged"])
    )
