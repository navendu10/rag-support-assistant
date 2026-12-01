"""An end-to-end incremental re-ingest trial on temporary collections (Session 14).

1. Ingest v11 in full into ``Chunks_<trial>_public`` and ``_internal``.
2. Copy the generated data to a temporary folder and change one policy line there (the
   manifest's hash for that document is updated to match).
3. ``ingest_changed`` against the copy, then check that only that document (and its print
   twin, whose shared chunks are split) was touched, that its old chunks are gone, that
   every other object kept its id, and that the vector index self-check passes.
4. ``ingest_changed`` against the original data again, and check the collections hold the
   original chunks once more.
5. Delete the temporary collections.

Only the admin key is used, and only the temporary collections are written.
``scripts/freshness_metrics.py`` reports the result; ``tests/integration`` runs it too.
"""

from __future__ import annotations

import json
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

from rag_assistant.config import Settings, StageConfig
from rag_assistant.content_hash import file_hash
from rag_assistant.embeddings import Embedder
from rag_assistant.eval.retrieval_check import index_misses
from rag_assistant.ingestion.incremental import IncrementalPlan
from rag_assistant.ingestion.pipeline import ingest, ingest_changed
from rag_assistant.ingestion.store import connect_admin

TRIAL_STAGE = "v11inctrial"
CHANGED_DOC = "returns-us-2026"
OLD_LINE = "| Audio | Headphones, earbuds and speakers | Opened | 15 days |"
NEW_LINE = "| Audio | Headphones, earbuds and speakers | Opened | 20 days |"


@dataclass(frozen=True)
class Snapshot:
    """uuid -> (text, sources) for every object in the trial collections."""

    objects: dict[str, tuple[str, tuple[str, ...]]]

    def with_source(self, doc_id: str) -> set[str]:
        """Ids of objects that list ``doc_id`` as a source."""
        return {u for u, (_, sources) in self.objects.items() if doc_id in sources}

    def content(self) -> set[tuple[str, tuple[str, ...]]]:
        """Texts and sources, ids aside."""
        return set(self.objects.values())


@dataclass
class TrialResult:
    """What the trial found (``ok`` only if every check passed)."""

    full_chunks: int = 0
    changed: list[str] = field(default_factory=list)
    rechunked: list[str] = field(default_factory=list)
    deleted: int = 0
    inserted: int = 0
    untouched: int = 0
    old_text_gone: bool = False
    new_text_present: bool = False
    others_unchanged: bool = False
    index_problems: list[str] = field(default_factory=list)
    restored: bool = False
    restore_deleted: int = 0
    restore_inserted: int = 0

    @property
    def ok(self) -> bool:
        """Every check passed."""
        return (
            self.changed == [CHANGED_DOC]
            and self.old_text_gone
            and self.new_text_present
            and self.others_unchanged
            and not self.index_problems
            and self.restored
        )

    def to_dict(self) -> dict:
        """JSON-ready."""
        return {**asdict(self), "ok": self.ok}


def snapshot(settings: Settings, stage: StageConfig) -> Snapshot:
    """Every object's id, text and sources in the stage's collections."""
    objects: dict[str, tuple[str, tuple[str, ...]]] = {}
    with connect_admin(settings) as client:
        for name in stage.audience_collections.values():
            for obj in client.collections.get(name).iterator(return_properties=["text", "sources"]):
                objects[str(obj.uuid)] = (
                    str(obj.properties["text"]),
                    tuple(obj.properties.get("sources") or ()),
                )
    return Snapshot(objects)


def edited_copy(settings: Settings, into: Path) -> Settings:
    """Settings whose generated data is a copy with ``CHANGED_DOC`` edited.

    Raises:
        ValueError: if the line to change isn't in the document.
    """
    source = settings.paths.resolve(settings.paths.generated_dir)
    shutil.copytree(source, into, dirs_exist_ok=True)
    manifest_path = into / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = next(d for d in manifest["documents"] if d["doc_id"] == CHANGED_DOC)
    path = into / entry["source_path"]
    text = path.read_text(encoding="utf-8")
    if OLD_LINE not in text:
        raise ValueError(f"{CHANGED_DOC} has no line {OLD_LINE!r}")
    path.write_text(text.replace(OLD_LINE, NEW_LINE, 1), encoding="utf-8", newline="\n")
    entry["content_hash"] = file_hash(path)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    paths = settings.paths.model_copy(update={"generated_dir": into})
    return settings.model_copy(update={"paths": paths})


@contextmanager
def trial_stage(settings: Settings, v11: StageConfig) -> Iterator[StageConfig]:
    """v11's settings under a temporary name; its collections are deleted afterwards."""
    stage = v11.model_copy(update={"name": TRIAL_STAGE})
    try:
        yield stage
    finally:
        with connect_admin(settings) as client:
            for name in stage.audience_collections.values():
                if client.collections.exists(name):
                    client.collections.delete(name)


def count(plan: IncrementalPlan, part: str) -> int:
    """How many objects a plan deletes or inserts."""
    groups = plan.deletes if part == "deletes" else plan.inserts
    return sum(len(v) for v in groups.values())


def run_trial(settings: Settings, v11: StageConfig) -> TrialResult:
    """The whole trial (see the module docstring)."""
    result = TrialResult()
    embedder = Embedder(settings.embedding)
    with trial_stage(settings, v11) as stage, tempfile.TemporaryDirectory() as tmp:
        result.full_chunks = ingest(stage, settings, embedder).chunks
        before = snapshot(settings, stage)
        edited = edited_copy(settings, Path(tmp) / "generated")
        plan = ingest_changed(stage, edited, embedder)
        after = snapshot(settings, stage)
        result.changed = plan.changes.changed
        result.rechunked = plan.rechunked
        result.deleted, result.inserted = count(plan, "deletes"), count(plan, "inserts")
        result.untouched = plan.untouched
        touched = set().union(*(before.with_source(d) for d in plan.rechunked))
        result.others_unchanged = all(
            after.objects.get(u) == v for u, v in before.objects.items() if u not in touched
        )
        texts = [t for t, sources in after.objects.values() if CHANGED_DOC in sources]
        result.old_text_gone = not any(OLD_LINE in t for t in texts)
        result.new_text_present = any(NEW_LINE in t for t in texts)
        result.index_problems = index_misses(settings, sorted(stage.audience_collections.values()))
        back = ingest_changed(stage, settings, embedder)
        result.restore_deleted, result.restore_inserted = (
            count(back, "deletes"),
            count(back, "inserts"),
        )
        result.restored = snapshot(settings, stage).content() == before.content()
    return result
