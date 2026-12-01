"""Incremental re-ingestion (Session 14): replace only what changed.

``python scripts/ingest.py --stage v11 --changed`` compares each document's content hash
in the manifest with the hashes stored on its chunks (``source_hashes``), then:

- a **changed** document's chunks are deleted and its new chunks inserted;
- a **removed** document's chunks are deleted;
- an **added** document's chunks are inserted;
- every other chunk is left exactly as it is (same object, same id).

Merged chunks make this a little more careful, because one stored chunk can belong to
several documents (a policy and its print twin):

- deleting a merged chunk of a changed document also takes it from its unchanged twin,
  so the twin is re-chunked too, and gets the chunk back on its own if the texts differ
  now, or merged again if they still match;
- a new chunk that matches a chunk left in place is merged with it, so the old one is
  replaced;
- a document whose **successor** changed is re-chunked, because its ``valid_until`` comes
  from the successor's date even though its own file is unchanged.

``plan_changes`` is a pure function of what is stored, the manifest, and a function that
chunks documents, so it is tested without Weaviate. The result is the same set of chunks
a full re-ingest would store (``tests/unit/test_incremental.py`` checks this).
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field

from rag_assistant.ingestion.chunker import Chunk


@dataclass(frozen=True)
class StoredChunk:
    """What incremental ingestion needs to know about one stored chunk."""

    uuid: str
    collection: str
    dedup_key: str
    sources: tuple[str, ...]
    source_hashes: tuple[str, ...]  # "doc_id=hash"


@dataclass(frozen=True)
class DocChanges:
    """Documents whose content hash differs from what is stored."""

    changed: list[str] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    @property
    def any(self) -> bool:
        """Whether anything changed."""
        return bool(self.changed or self.added or self.removed)


@dataclass(frozen=True)
class IncrementalPlan:
    """What to delete and insert, per collection, and why."""

    changes: DocChanges
    deletes: dict[str, list[str]]  # collection -> uuids
    inserts: dict[str, list[Chunk]]  # collection -> chunks
    rechunked: list[str]  # every document chunked again (changed, added and their twins)
    untouched: int  # stored chunks left exactly as they were
    # Documents with nothing to store: every chunk was screened out at ingestion (v7's
    # flagged third-party listings). They are never stored, so they would otherwise look
    # "added" on every run.
    screened_out: list[str] = field(default_factory=list)


def stored_hashes(stored: Sequence[StoredChunk]) -> dict[str, str]:
    """doc_id -> the content hash its stored chunks carry."""
    found: dict[str, str] = {}
    for chunk in stored:
        for entry in chunk.source_hashes:
            doc_id, _, digest = entry.partition("=")
            found[doc_id] = digest
    return found


def diff_documents(stored: Mapping[str, str], manifest: Mapping[str, str]) -> DocChanges:
    """Changed, added and removed documents (sorted)."""
    return DocChanges(
        changed=sorted(d for d in manifest if d in stored and stored[d] != manifest[d]),
        added=sorted(d for d in manifest if d not in stored),
        removed=sorted(d for d in stored if d not in manifest),
    )


def successors_affected(successors: Mapping[str, str | None], touched: Collection[str]) -> set[str]:
    """Documents whose ``superseded_by`` is in ``touched`` (their ``valid_until`` may move)."""
    return {doc for doc, nxt in successors.items() if nxt is not None and nxt in touched}


def plan_changes(
    stored: Sequence[StoredChunk],
    manifest: Mapping[str, str],
    successors: Mapping[str, str | None],
    chunk_docs: Callable[[set[str]], list[Chunk]],
    route: Callable[[Chunk], str],
) -> IncrementalPlan:
    """The deletes and inserts that bring ``stored`` up to date with ``manifest``.

    Args:
        stored: every chunk now in the stage's collections.
        manifest: doc_id -> content hash for every document that should be stored.
        successors: doc_id -> its ``superseded_by`` (None if current).
        chunk_docs: chunks, annotates and deduplicates the given documents exactly as a
            full ingest does.
        route: the collection a chunk belongs in (by its audience).
    """
    changes = diff_documents(stored_hashes(stored), manifest)
    touched = {*changes.changed, *changes.added, *changes.removed}
    stale = {*changes.changed, *changes.removed}
    rechunk = {*changes.changed, *changes.added}
    rechunk |= successors_affected(successors, touched) & set(manifest)
    remaining = list(stored)
    deleted: list[StoredChunk] = []
    new: list[Chunk] = []
    while True:
        drop = [s for s in remaining if set(s.sources) & (stale | rechunk)]
        deleted += drop
        remaining = [s for s in remaining if s not in drop]
        rechunk |= {d for s in drop for d in s.sources} & set(manifest)
        new = chunk_docs(set(rechunk)) if rechunk else []
        keys = {(route(c), c.dedup_key) for c in new}
        clash = [s for s in remaining if (s.collection, s.dedup_key) in keys]
        if not clash:
            break
        rechunk |= {d for s in clash for d in s.sources} & set(manifest)
    produced = {d for c in new for d in (c.sources or (c.doc_id,))}
    known = stored_hashes(stored)
    screened_out = sorted(d for d in rechunk if d not in produced and d not in known)
    changes = DocChanges(
        changes.changed, [d for d in changes.added if d not in screened_out], changes.removed
    )
    deletes: dict[str, list[str]] = {}
    for chunk in deleted:
        deletes.setdefault(chunk.collection, []).append(chunk.uuid)
    inserts: dict[str, list[Chunk]] = {}
    for chunk in new:
        inserts.setdefault(route(chunk), []).append(chunk)
    rechunked = sorted(set(rechunk) - set(screened_out))
    return IncrementalPlan(changes, deletes, inserts, rechunked, len(remaining), screened_out)
