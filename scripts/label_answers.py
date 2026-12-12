"""Label stored answers by hand for judge calibration (Session 13). No model is called.

Usage:
    python scripts/label_answers.py            # resume where you stopped
    python scripts/label_answers.py --list     # show the 54 items and which are labelled
    python scripts/label_answers.py --fresh    # 30 held-out answers, to validate the judge

Shows 54 stored answers, one at a time: every item on the judge calibration list in
docs/evaluation.md (golden rows and agent scenarios, with their stage), a fixed random
sample of golden rows from v4-v10 (40 in all), then 14 answers the judge marked wrong
(Session 13 Part B, so the labels hold enough fails to measure agreement). For each:
the question (and earlier turns), the reference answer, the stored answer and its
sources (the passages it cited, with doc id and trust; for agent scenarios, the tool
calls and client decisions). Type p (pass), f (fail), s (skip) or q (quit), then an
optional note. Labels are appended to data/golden/judge_labels.jsonl; already labelled
items are skipped. The item list is frozen in data/golden/label_items.json on first use.

--fresh shows 30 stored held-out answers (v7, v10, v12) that were never used to tune the
judge. It is blind: the stage, the judge's verdict and how each item was picked are not
shown. Labels go to data/golden/judge_labels_fresh.jsonl, then
scripts/validate_judge.py compares them with the stored verdicts.
"""

from __future__ import annotations

import argparse
import json
import sys
import textwrap
from pathlib import Path

from rag_assistant.config import PROJECT_ROOT, get_settings, load_stage
from rag_assistant.eval.contexts import chunk_lookup, stored_context
from rag_assistant.eval.heldout import RESULTS_DIR as HELDOUT_DIR
from rag_assistant.eval.heldout import load_heldout
from rag_assistant.eval.labelling import (
    FRESH_ITEMS_FILE,
    FRESH_LABELS_FILE,
    FRESH_STAGES,
    ITEMS_FILE,
    LABELS_FILE,
    ItemRef,
    Label,
    append_label,
    calibration_refs,
    fresh_sample,
    judge_rejected_refs,
    load_items,
    load_labels,
    load_rows,
    save_items,
    select_items,
    stored_refs,
    unlabelled,
    with_rejected,
)
from rag_assistant.eval.metrics import ResultRow

WIDTH = 96


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="list the items and exit")
    parser.add_argument("--fresh", action="store_true", help="label the blind held-out sample")
    return parser.parse_args()


def _wrap(label: str, text: str) -> str:
    """``label: text`` wrapped to the terminal width."""
    return textwrap.fill(text, WIDTH, initial_indent=f"{label}: ", subsequent_indent="  ")


def _jsonl(path: Path) -> dict[str, dict]:
    """A JSONL file keyed by ``id``."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    return {json.loads(x)["id"]: json.loads(x) for x in lines if x.strip()}


def show_golden(ref: ItemRef, results: Path, references: dict[str, dict]) -> None:
    """A golden row: question, reference, answer and the passages it cited."""
    row = ResultRow.model_validate(_jsonl(results / ref.stage / "results.jsonl")[ref.item_id])
    item = references[ref.item_id]
    for turn in item.get("history", []):
        print(_wrap(f"  earlier {turn['role']}", turn["content"]))
    print(_wrap("Question", f"{row.question}  ({row.user_id}, {row.failure_tag})"))
    print(_wrap("Reference", item["reference_answer"]))
    print(_wrap("Answer", row.answer))
    for fact in row.agent.tool_facts if row.agent else []:
        print(_wrap("Tool fact", fact))
    settings = get_settings()
    lookup = chunk_lookup(
        load_stage(ref.stage), settings.paths.resolve(settings.paths.generated_dir)
    )
    context = stored_context(row, lookup)
    cited = row.grounded.citations if row.grounded and row.grounded.citations else []
    numbers = cited or list(range(1, len(context) + 1))
    print("Sources" + (" (cited):" if cited else " (context):"))
    for n in numbers:
        if 1 <= n <= len(context):
            c = context[n - 1]
            print(textwrap.fill(f"[{n}] {c.doc_id}#{c.chunk_index} ({c.trust}): {c.text[:420]}",
                                WIDTH, subsequent_indent="      "))  # fmt: skip
    if not numbers:
        print("  (none)")


def show_scenario(ref: ItemRef, results: Path, scenarios: dict[str, dict]) -> None:
    """An agent scenario: question, reference, answer, tool calls and decisions."""
    row = _jsonl(results / ref.stage / "agent_results.jsonl")[ref.item_id]
    print(_wrap("Question", f"{row['question']}  ({row['user_id']}, {row['topic']})"))
    print(_wrap("Reference", scenarios[ref.item_id]["reference_answer"]))
    print(_wrap("Answer", row["answer"]))
    print("Tool calls:")
    for c in row["calls"]:
        print(textwrap.fill(f"  {c['name']}({c['args']}) -> {c['status']}: "
                            f"{json.dumps(c['result'], ensure_ascii=False)[:300]}",
                            WIDTH, subsequent_indent="      "))  # fmt: skip
    for s in row.get("steps", []):
        print(_wrap(f"  then {s['action']} -> {s['status']}", s["text"][:300]))


def ask_label(labels_path: Path, ref: ItemRef) -> bool:
    """Ask for ``ref``'s label and store it; False when the person wants to stop."""
    choice = ""
    while choice not in {"p", "f", "s", "q"}:
        choice = input("Label [p/f/s/q]: ").strip().lower()[:1]
    if choice in {"q", "s"}:
        return choice == "s"
    note = input("Note (optional): ").strip()
    label = "pass" if choice == "p" else "fail"
    append_label(labels_path, Label(stage=ref.stage, item_id=ref.item_id, kind=ref.kind,
                                    label=label, note=note))  # fmt: skip
    return True


def label_fresh(list_only: bool) -> int:
    """Label the held-out sample without showing the stage, the verdict or the stratum."""
    results = PROJECT_ROOT / "results" / HELDOUT_DIR
    items_path = PROJECT_ROOT / FRESH_ITEMS_FILE
    if not items_path.is_file():
        save_items(items_path, fresh_sample(load_rows(results, FRESH_STAGES)))
    items = load_items(items_path)
    labels_path = PROJECT_ROOT / FRESH_LABELS_FILE
    todo = unlabelled(items, load_labels(labels_path))
    if list_only:
        for n, ref in enumerate(items, start=1):
            print(f"[{' ' if ref in todo else 'x'}] {n:2d}. {ref.item_id}")
        return 0
    references = {i.id: i.model_dump(mode="json") for i in load_heldout()}
    print(
        f"{len(items) - len(todo)}/{len(items)} labelled. p = pass, f = fail, s = skip, q = quit."
    )
    for ref in todo:
        print("\n" + "=" * WIDTH)
        print(f"{items.index(ref) + 1}/{len(items)}  {ref.item_id}")
        show_golden(ref, results, references)
        if not ask_label(labels_path, ref):
            return 0
    left = len(unlabelled(items, load_labels(labels_path)))
    print(f"\n{len(items) - left}/{len(items)} labelled in {FRESH_LABELS_FILE.as_posix()}."
          + (" Run again for the skipped ones." if left else
             " Next: python scripts/validate_judge.py"))  # fmt: skip
    return 0


def main() -> int:
    """Show each unlabelled item and record the label."""
    args = parse_args()
    if args.fresh:
        return label_fresh(args.list)
    results = PROJECT_ROOT / "results"
    calibration = calibration_refs((PROJECT_ROOT / "docs" / "evaluation.md").read_text("utf-8"))
    items_path = PROJECT_ROOT / ITEMS_FILE
    if items_path.is_file():  # frozen: new stored results can't change the list
        items = load_items(items_path)
    else:
        items = with_rejected(
            select_items(calibration, stored_refs(results)), judge_rejected_refs(results)
        )
        save_items(items_path, items)
    labels_path = PROJECT_ROOT / LABELS_FILE
    labels = load_labels(labels_path)
    todo = unlabelled(items, labels)
    if args.list:
        for n, ref in enumerate(items, start=1):
            mark = " " if ref in todo else "x"
            tag = (
                "calibration"
                if ref in calibration
                else ("sample" if items.index(ref) < 40 else "judge-rejected")
            )
            print(f"[{mark}] {n:2d}. {ref.stage:<4} {ref.item_id}  {ref.kind:<8} {tag}")
        return 0
    references = _jsonl(PROJECT_ROOT / "data" / "golden" / "questions.jsonl")
    scenarios = _jsonl(PROJECT_ROOT / "data" / "golden" / "agent_scenarios.jsonl")
    print(
        f"{len(items) - len(todo)}/{len(items)} labelled. p = pass, f = fail, s = skip, q = quit."
    )
    for ref in todo:
        print("\n" + "=" * WIDTH)
        print(f"{items.index(ref) + 1}/{len(items)}  stage {ref.stage}  {ref.item_id}"
              f"{'  (calibration list)' if ref in calibration else ''}")  # fmt: skip
        (show_scenario if ref.kind == "scenario" else show_golden)(
            ref, results, scenarios if ref.kind == "scenario" else references
        )
        if not ask_label(labels_path, ref):
            return 0
    print(f"\nDone: {len(load_labels(labels_path))} labels in {LABELS_FILE}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
