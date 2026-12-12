"""Validating the judge on held-out answers: the sample, the blind display, the report.
No model is called."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from rag_assistant.eval.calibration import wilson_interval
from rag_assistant.eval.labelling import (
    FRESH_STAGES,
    ItemRef,
    Label,
    fresh_sample,
    load_rows,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
HELDOUT = PROJECT_ROOT / "results" / "heldout"


def _script(name: str) -> ModuleType:
    """Import ``scripts/<name>.py``."""
    spec = importlib.util.spec_from_file_location(name, PROJECT_ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_sample_is_stratified_distinct_and_reproducible() -> None:
    """30 answers, 10 judged wrong, no answer text twice for a question, same every time."""
    pairs = load_rows(HELDOUT, FRESH_STAGES)
    rows = dict(pairs)
    sample = fresh_sample(pairs)
    assert len(rows) == 75 and len(set(sample)) == 30
    assert sum(rows[r]["correctness"]["verdict"] != "CORRECT" for r in sample) == 10
    assert len({(r.item_id, rows[r]["answer"]) for r in sample}) == 30
    assert sample == fresh_sample(list(reversed(pairs)))
    with pytest.raises(ValueError, match="not enough"):
        fresh_sample(pairs, rejected=30)


def test_labelling_never_shows_the_verdict_or_the_stage(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The person sees the question and answer, but not how the judge or sampling saw it."""
    module = _script("label_answers")
    monkeypatch.setattr(module, "FRESH_ITEMS_FILE", tmp_path / "items.json")
    monkeypatch.setattr(module, "FRESH_LABELS_FILE", tmp_path / "labels.jsonl")
    paths = SimpleNamespace(resolve=lambda p: p, generated_dir=tmp_path)
    monkeypatch.setattr(module, "get_settings", lambda: SimpleNamespace(paths=paths))  # no .env
    monkeypatch.setattr(module, "load_stage", lambda name: name)
    monkeypatch.setattr(module, "chunk_lookup", lambda *_: {})
    monkeypatch.setattr(module, "stored_context", lambda *_: [])
    answers = iter(["f", "wrong window"] + ["p", ""] * 29)
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    assert module.label_fresh(list_only=False) == 0
    assert module.label_fresh(list_only=True) == 0
    shown = capsys.readouterr().out
    rows = dict(load_rows(HELDOUT, FRESH_STAGES))
    labels = module.load_labels(tmp_path / "labels.jsonl")
    assert len(labels) == 30 and (labels[0].label, labels[0].note) == ("fail", "wrong window")
    flat = " ".join(shown.split())
    for label in labels:
        row = rows[ItemRef(label.stage, label.item_id)]
        assert " ".join(row["correctness"]["reason"].split()) not in flat
    for word in ("CORRECT", "verdict", "rejected", "stage v"):
        assert word not in shown


def test_the_report_has_the_confusion_table_and_each_disagreement() -> None:
    """Agreement, kappa, the table, and the note and reason for what they disagree on."""
    module = _script("validate_judge")
    verdicts = {"g101": "CORRECT", "g102": "INCORRECT", "g103": "INCORRECT", "g104": "CORRECT"}
    rows = {
        ItemRef("v7", i): {
            "question": "q | x",
            "answer": f"answer {i}",
            "correctness": {"verdict": v, "reason": f"reason {i}"},
        }
        for i, v in verdicts.items()
    }
    given = {"g101": "pass", "g102": "fail", "g103": "pass", "g104": "pass"}
    labels = [
        Label(stage="v7", item_id=i, kind="golden", label=x, note="fine" if i == "g103" else "")  # type: ignore[arg-type]
        for i, x in given.items()
    ]
    report = module.render(module.pair(labels, rows), labels, rows)
    assert "3/4 (75.0%)" in report and "kappa: 0.5" in report
    assert "| pass | 2 | 1 |" in report and "| fail | 0 | 1 |" in report
    assert "## Disagreements (1)" in report
    assert "| v7 | g103 | q \\| x | answer g103 | pass | fail | fine | reason g103 |" in report


def test_validation_waits_for_every_label(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With labels missing, no report is written, so no verdict is seen early."""
    module = _script("validate_judge")
    (tmp_path / "items.json").write_text('[{"stage": "v7", "item_id": "g101"}]', "utf-8")
    monkeypatch.setattr(module, "FRESH_ITEMS_FILE", tmp_path / "items.json")
    monkeypatch.setattr(module, "FRESH_LABELS_FILE", tmp_path / "labels.jsonl")
    monkeypatch.setattr(module, "REPORT", tmp_path / "report.md")
    assert module.main() == 1
    assert "1 answers still need a label" in capsys.readouterr().out
    assert not (tmp_path / "report.md").exists()


def test_stored_verdicts_come_from_the_current_judge_prompt() -> None:
    """All three held-out runs are judged with judge_correctness_v2."""
    _script("validate_judge").check_prompt(HELDOUT, FRESH_STAGES)


def test_wilson_interval() -> None:
    """The textbook value for 24 of 30, and the bounds at the edge."""
    low, high = wilson_interval(24, 30)
    assert (low, high) == (pytest.approx(0.627, abs=1e-3), pytest.approx(0.905, abs=1e-3))
    assert wilson_interval(5, 5)[1] == pytest.approx(1.0)
    with pytest.raises(ValueError):
        wilson_interval(0, 0)
