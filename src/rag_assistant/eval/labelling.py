"""Hand labels for judge calibration (Session 13): what scripts/label_answers.py shows.

``select_items`` picks 40 stored answers: every item on the judge calibration list in
``docs/evaluation.md`` (golden rows and agent scenarios, with their stage), then a fixed
random sample (seed 13) of golden rows from v4-v10. ``load_item`` turns one into what a
person needs to judge it: question, reference, answer and sources. Labels are appended to
``data/golden/judge_labels.jsonl`` and are never written by a model.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LABELS_FILE = Path("data/golden/judge_labels.jsonl")
CALIBRATION_HEADING = "## Judge calibration list"
SAMPLE_STAGES = ("v4", "v5", "v6", "v6a", "v7", "v8", "v9", "v10")
TOTAL = 40
SEED = 13
_ID = re.compile(r"\b([gs]\d{2,3})\b")


@dataclass(frozen=True, order=True)
class ItemRef:
    """One stored answer: a stage and a golden id (g...) or scenario id (s...)."""

    stage: str
    item_id: str

    @property
    def kind(self) -> Literal["golden", "scenario"]:
        """Golden row or agent scenario."""
        return "scenario" if self.item_id.startswith("s") else "golden"


class Label(BaseModel):
    """One hand label."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    stage: str
    item_id: str
    kind: Literal["golden", "scenario"]
    label: Literal["pass", "fail"]
    note: str = ""
    labelled: str = Field(default_factory=lambda: date.today().isoformat())


def calibration_refs(evaluation_md: str) -> list[ItemRef]:
    """Every (stage, item) on the calibration list table, in table order, once each."""
    section = evaluation_md.split(CALIBRATION_HEADING, 1)[1].split("\n## ", 1)[0]
    refs: list[ItemRef] = []
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not cells[0].startswith("v"):
            continue
        for stage in (s.strip() for s in cells[0].split(",")):
            for item in _ID.findall(cells[1]):
                ref = ItemRef(stage, item)
                if ref not in refs:
                    refs.append(ref)
    return refs


def select_items(
    calibration: Sequence[ItemRef],
    available: Sequence[ItemRef],
    total: int = TOTAL,
    seed: int = SEED,
    sample_stages: Sequence[str] = SAMPLE_STAGES,
) -> list[ItemRef]:
    """The calibration items (those with a stored answer), then a seeded sample of the
    other stored golden rows of ``sample_stages``, up to ``total``."""
    have = set(available)
    chosen = [r for r in calibration if r in have]
    rest = sorted(
        r
        for r in available
        if r not in set(chosen) and r.kind == "golden" and r.stage in sample_stages
    )
    chosen += random.Random(seed).sample(rest, max(0, min(total - len(chosen), len(rest))))
    return chosen[:total]


def stored_refs(results_dir: Path) -> list[ItemRef]:
    """Every stored golden row and agent scenario under ``results_dir`` (from each stage's
    results.jsonl and agent_results.jsonl)."""
    refs = []
    for stage_dir in sorted(p for p in results_dir.iterdir() if p.is_dir()):
        for name in ("results.jsonl", "agent_results.jsonl"):
            path = stage_dir / name
            if path.is_file():
                for line in path.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        refs.append(ItemRef(stage_dir.name, json.loads(line)["id"]))
    return refs


def load_labels(path: Path) -> list[Label]:
    """Labels recorded so far (none if the file doesn't exist)."""
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [Label.model_validate_json(x) for x in lines if x.strip()]


def append_label(path: Path, label: Label) -> None:
    """Add one label (the file is append-only)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as f:
        f.write(label.model_dump_json() + "\n")


def unlabelled(items: Sequence[ItemRef], labels: Sequence[Label]) -> list[ItemRef]:
    """The items without a label yet (so a session can be resumed)."""
    done = {(x.stage, x.item_id) for x in labels}
    return [r for r in items if (r.stage, r.item_id) not in done]


EXTRA = 14  # Session 13 Part B: answers the judge marked wrong, to balance the labels
EXTRA_SEED = 1313


def judge_rejected_refs(results_dir: Path, stages: Sequence[str] = SAMPLE_STAGES) -> list[ItemRef]:
    """Stored golden rows of ``stages`` that the correctness judge marked INCORRECT."""
    refs = []
    for stage in stages:
        path = results_dir / stage / "results.jsonl"
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                if (row.get("correctness") or {}).get("verdict") == "INCORRECT":
                    refs.append(ItemRef(stage, row["id"]))
    return refs


def with_rejected(
    items: Sequence[ItemRef],
    rejected: Sequence[ItemRef],
    extra: int = EXTRA,
    seed: int = EXTRA_SEED,
) -> list[ItemRef]:
    """``items`` followed by ``extra`` judge-rejected answers not already among them, one
    per golden id where possible (a seeded sample, so the list is the same every time)."""
    chosen = set(items)
    pool = sorted(r for r in rejected if r not in chosen)
    random.Random(seed).shuffle(pool)
    picked: list[ItemRef] = []
    seen_ids = {r.item_id for r in items}
    for ref in pool:  # distinct questions first
        if len(picked) < extra and ref.item_id not in seen_ids:
            picked.append(ref)
            seen_ids.add(ref.item_id)
    for ref in pool:  # then any, if there weren't enough distinct ones
        if len(picked) < extra and ref not in picked:
            picked.append(ref)
    return [*items, *picked]


ITEMS_FILE = Path("data/golden/label_items.json")


def save_items(path: Path, items: Sequence[ItemRef]) -> None:
    """Freeze the item list, so later runs (new stored results) can't change it."""
    data = [{"stage": r.stage, "item_id": r.item_id} for r in items]
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


def load_items(path: Path) -> list[ItemRef]:
    """The frozen item list."""
    return [ItemRef(d["stage"], d["item_id"]) for d in json.loads(path.read_text("utf-8"))]


# Fresh validation: held-out answers, which were never used to tune the judge.
FRESH_ITEMS_FILE = Path("data/golden/label_items_fresh.json")
FRESH_LABELS_FILE = Path("data/golden/judge_labels_fresh.jsonl")
FRESH_STAGES = ("v7", "v10", "v12")
FRESH_TOTAL = 30
FRESH_REJECTED = 10  # about a third: answers the judge marked wrong
FRESH_SEED = 2026


def load_rows(results_dir: Path, stages: Sequence[str]) -> list[tuple[ItemRef, dict]]:
    """Every stored golden-format row of ``stages`` under ``results_dir``."""
    return [
        (ItemRef(stage, row["id"]), row)
        for stage in stages
        for line in (results_dir / stage / "results.jsonl").read_text("utf-8").splitlines()
        if line.strip()
        for row in [json.loads(line)]
    ]


def fresh_sample(
    rows: Sequence[tuple[ItemRef, dict]],
    total: int = FRESH_TOTAL,
    rejected: int = FRESH_REJECTED,
    seed: int = FRESH_SEED,
) -> list[ItemRef]:
    """A seeded sample of ``total`` stored answers, ``rejected`` of them judged wrong.

    Two stages often gave the same answer word for word (v12 reuses v7's cached
    generations). Labelling it twice would count one judgement twice, so only one copy,
    chosen at random, can be drawn. The result is shuffled, so an item's position says
    nothing about its verdict.
    """
    rng = random.Random(seed)
    pool = sorted(rows, key=lambda pair: pair[0])
    rng.shuffle(pool)
    seen: set[tuple[str, str]] = set()
    wrong: list[ItemRef] = []
    right: list[ItemRef] = []
    for ref, row in pool:
        key = (ref.item_id, row["answer"])
        if key in seen:
            continue
        seen.add(key)
        (right if row["correctness"]["verdict"] == "CORRECT" else wrong).append(ref)
    if len(wrong) < rejected or len(right) < total - rejected:
        raise ValueError("not enough distinct stored answers for the sample")
    chosen = wrong[:rejected] + right[: total - rejected]
    rng.shuffle(chosen)
    return chosen
