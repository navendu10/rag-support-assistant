"""Validate the correctness judge on answers it was never tuned on. No model is called.

Usage:
    python scripts/label_answers.py --fresh   # first: 30 blind hand labels
    python scripts/validate_judge.py

Compares the hand labels in data/golden/judge_labels_fresh.jsonl with the
judge_correctness_v2 verdicts already stored in results/heldout/<stage>/results.jsonl, and
writes results/calibration/fresh_validation.md: agreement, Cohen's kappa, the confusion
table and every disagreement. It refuses to run until all 30 answers are labelled, so no
verdict is seen before the labelling is finished.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

from rag_assistant.config import PROJECT_ROOT
from rag_assistant.eval.calibration import (
    CalibrationItem,
    summarise,
    verdict_label,
    wilson_interval,
)
from rag_assistant.eval.heldout import RESULTS_DIR as HELDOUT_DIR
from rag_assistant.eval.labelling import (
    FRESH_ITEMS_FILE,
    FRESH_LABELS_FILE,
    FRESH_SEED,
    FRESH_STAGES,
    ItemRef,
    Label,
    load_items,
    load_labels,
    load_rows,
    unlabelled,
)

PROMPT = "judge_correctness_v2"
REPORT = Path("results/calibration/fresh_validation.md")


def check_prompt(results: Path, stages: Sequence[str]) -> None:
    """Raise if a stage's stored verdicts came from another judge prompt."""
    for stage in stages:
        meta = json.loads((results / stage / "summary.json").read_text("utf-8"))["meta"]
        if meta.get("correctness_prompt") != PROMPT:
            raise ValueError(f"{stage}: stored verdicts are not from {PROMPT}")


def pair(labels: Sequence[Label], rows: dict[ItemRef, dict]) -> list[CalibrationItem]:
    """Each label with the judge's one stored verdict and reason."""
    items = []
    for label in labels:
        judged = rows[ItemRef(label.stage, label.item_id)]["correctness"]
        items.append(
            CalibrationItem(
                stage=label.stage,
                item_id=label.item_id,
                label=label.label,
                runs=(verdict_label(judged["verdict"]),),
                reasons=(judged["reason"],),
            )
        )
    return items


def _cell(text: str) -> str:
    """``text`` on one line, safe inside a Markdown table."""
    return " ".join(text.split()).replace("|", "\\|")


def render(
    items: Sequence[CalibrationItem], labels: Sequence[Label], rows: dict[ItemRef, dict]
) -> str:
    """The validation report."""
    s = summarise(items)
    c = s.confusion
    agreed = c["pass->pass"] + c["fail->fail"]
    low, high = wilson_interval(agreed, s.items)
    judged_wrong = c["pass->fail"] + c["fail->fail"]
    stages = Counter(i.stage for i in items)
    notes = {ItemRef(x.stage, x.item_id): x.note for x in labels}
    lines = [
        f"# Judge validation on fresh answers: `{PROMPT}`",
        "",
        "Written by `python scripts/validate_judge.py` (no model calls).",
        "",
        f"- **Sample:** {s.items} stored held-out answers ("
        + ", ".join(f"{st}: {stages[st]}" for st in FRESH_STAGES)
        + f"), drawn with seed {FRESH_SEED}; the judge had marked {judged_wrong} of them wrong. "
        "Answers that two stages gave word for word could be drawn once only.",
        "- **Never used for tuning:** the judge prompt was written against 54 other labels.",
        "- **Blind:** the labeller wasn't shown the stage, the verdict or the sampling group.",
        "- **One verdict per answer,** as stored by the evaluation runs (the 54-label "
        "calibration used the majority of 3 runs).",
        "",
        "## Result",
        "",
        f"- **Agreement: {agreed}/{s.items} ({s.agreement:.1%})**, 95% interval "
        f"{low:.0%} to {high:.0%}.",
        f"- **Cohen's kappa: {'undefined' if s.kappa is None else s.kappa}**.",
        "",
        "| Label \\ judge | pass | fail |",
        "|---|---|---|",
        f"| pass | {c['pass->pass']} | {c['pass->fail']} |",
        f"| fail | {c['fail->pass']} | {c['fail->fail']} |",
        "",
        f"## Disagreements ({len(s.disagreements)})",
        "",
    ]
    if not s.disagreements:
        return "\n".join([*lines, "None."]) + "\n"
    lines += [
        "| Stage | Item | Question | Answer | Label | Judge | Labeller's note | Judge's reason |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for i in s.disagreements:
        ref = ItemRef(i.stage, i.item_id)
        row = rows[ref]
        cells = (i.stage, i.item_id, row["question"], row["answer"], i.label, i.verdict,
                 notes[ref] or "-", i.reasons[0])  # fmt: skip
        lines.append("| " + " | ".join(_cell(x) for x in cells) + " |")
    return "\n".join(lines) + "\n"


def main() -> int:
    """Compare the fresh labels with the stored verdicts and write the report."""
    items_path = PROJECT_ROOT / FRESH_ITEMS_FILE
    refs = load_items(items_path) if items_path.is_file() else []
    labels = load_labels(PROJECT_ROOT / FRESH_LABELS_FILE)
    left = len(unlabelled(refs, labels))
    if not refs or left:
        print(
            f"{left or 'All'} answers still need a label: python scripts/label_answers.py --fresh"
        )
        return 1
    results = PROJECT_ROOT / "results" / HELDOUT_DIR
    check_prompt(results, FRESH_STAGES)
    rows = dict(load_rows(results, FRESH_STAGES))
    items = pair(labels, rows)
    (PROJECT_ROOT / REPORT).write_text(render(items, labels, rows), encoding="utf-8", newline="\n")
    s = summarise(items)
    print(f"agreement {s.agreement:.1%}, kappa {s.kappa}; wrote {REPORT.as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
