"""Ingest every document in the manifest into the stage's Weaviate collection(s).

Stages with ``access_control`` (v5 on) store each audience in its own collection
(``Chunks_v5_public``, ``Chunks_v5_internal``), so database roles can grant customers the
public one only. Chunking is the stage's usual chunking; only the routing differs.
Ingestion always connects with the admin key.

Session 14 (``freshness`` stages, v11): every chunk gets its validity dates and its
document's content hash, identical chunks are stored once (``ingestion/freshness.py``),
and ``ingest_changed`` replaces only what changed since the last ingest
(``ingestion/incremental.py``).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from rag_assistant.config import Settings, StageConfig
from rag_assistant.embeddings import Embedder
from rag_assistant.ingestion.chunker import Chunk, make_splitter, split_document
from rag_assistant.ingestion.freshness import DedupStats, annotate, dedupe, hashes_of
from rag_assistant.ingestion.incremental import IncrementalPlan, plan_changes
from rag_assistant.ingestion.loaders import load_text
from rag_assistant.ingestion.parsers import parse_structured
from rag_assistant.ingestion.store import (
    connect_admin,
    delete_ids,
    ensure_collection,
    insert_chunks,
    read_stored,
    recreate_collection,
)
from rag_assistant.ingestion.structure_chunker import chunk_markdown
from rag_assistant.retrieval.freshness import validity_map
from rag_assistant.schemas import DocMetadata, load_manifest
from rag_assistant.security.sanitize import (
    Flag,
    Screening,
    compile_patterns,
    screen_chunks,
    with_trust,
)


@dataclass(frozen=True)
class IngestStats:
    """What an ingestion run stored."""

    collection: str  # comma-separated when access_control splits the chunks
    documents: int
    chunks: int
    chunks_by_audience: dict[str, int]
    flags: list[Flag] = field(default_factory=list)  # Session 9: instruction-like chunks
    dedup: DedupStats | None = None  # Session 14: freshness stages only


def load_documents(generated_dir: Path) -> list[DocMetadata]:
    """Read the manifest, with a helpful error if the data has not been generated."""
    manifest = generated_dir / "manifest.json"
    if not manifest.is_file():
        raise FileNotFoundError(f"{manifest} missing. Run: python scripts/generate_data.py")
    return load_manifest(manifest)


def chunk_documents(
    stage: StageConfig, generated_dir: Path, doc_ids: Collection[str] | None = None
) -> list[Chunk]:
    """Load and split manifest documents exactly as ingestion does.

    Args:
        stage: the stage whose chunking settings apply.
        generated_dir: folder holding manifest.json and the documents.
        doc_ids: only these documents (all of them when None).

    Raises:
        KeyError: if a requested doc_id is not in the manifest.
    """
    docs = load_documents(generated_dir)
    if doc_ids is not None:
        missing = sorted(set(doc_ids) - {d.doc_id for d in docs})
        if missing:
            raise KeyError(f"Unknown doc_id(s): {', '.join(missing)}")
        docs = [d for d in docs if d.doc_id in doc_ids]
    return [chunk for meta in docs for chunk in chunk_document(stage, meta, generated_dir)]


def chunk_document(stage: StageConfig, meta: DocMetadata, generated_dir: Path) -> list[Chunk]:
    """Parse and chunk one document the way the stage says.

    ``fixed`` (v0): plain text and fixed-size chunks. ``structure`` (v1+): Markdown
    parsing and structure-aware chunks with context headers. From Session 9 every chunk
    carries its document's trust level, and stages with ``sanitize_ingestion`` remove
    hidden content from third-party HTML before chunking.
    """
    if stage.chunking == "structure":
        text = parse_structured(meta, generated_dir, sanitize=stage.sanitizes)
        return with_trust(chunk_markdown(text, meta, stage))
    return with_trust(split_document(load_text(meta, generated_dir), meta, make_splitter(stage)))


def build_chunks(
    stage: StageConfig, settings: Settings, doc_ids: Collection[str] | None = None
) -> Screening:
    """Load and split manifest documents (public AND internal; all of them when
    ``doc_ids`` is None).

    Stages with ``sanitize_ingestion`` (v7) then screen every chunk for instruction-like
    phrases: flagged third-party chunks are dropped, flagged store chunks kept and logged.
    Other stages keep every chunk.
    """
    generated = settings.paths.resolve(settings.paths.generated_dir)
    chunks = chunk_documents(stage, generated, doc_ids)
    if not stage.sanitizes:
        return Screening(chunks, [])
    if settings.injection is None:
        raise ValueError(f"stage {stage.name} sanitises, so configs need an injection: block")
    return screen_chunks(chunks, compile_patterns(settings.injection.patterns))


@dataclass(frozen=True)
class Prepared:
    """The chunks ingestion stores, the screening flags, and (freshness) the dedup counts."""

    chunks: list[Chunk]
    flags: list[Flag]
    dedup: DedupStats | None = None


def prepare_chunks(
    stage: StageConfig, settings: Settings, doc_ids: Collection[str] | None = None
) -> Prepared:
    """``build_chunks``, then for freshness stages: validity, hashes and deduplication."""
    screening = build_chunks(stage, settings, doc_ids)
    if not stage.freshness:
        return Prepared(screening.kept, screening.flags)
    docs = load_documents(settings.paths.resolve(settings.paths.generated_dir))
    annotated = annotate(screening.kept, validity_map(docs), hashes_of(docs))
    kept, stats = dedupe(annotated)
    return Prepared(kept, screening.flags, stats)


def split_by_audience(chunks: Sequence[Chunk], audiences: Sequence[str]) -> dict[str, list[Chunk]]:
    """Group chunks by their ``audience``, keeping order; an unknown audience is an error."""
    groups: dict[str, list[Chunk]] = {audience: [] for audience in audiences}
    for chunk in chunks:
        if chunk.audience not in groups:
            raise ValueError(f"{chunk.doc_id}: unknown audience {chunk.audience!r}")
        groups[chunk.audience].append(chunk)
    return groups


def collection_plan(stage: StageConfig, chunks: Sequence[Chunk]) -> dict[str, list[Chunk]]:
    """Collection name -> the chunks it receives: one collection, or one per audience."""
    if not stage.access_control:
        return {stage.collection_name: list(chunks)}
    names = stage.audience_collections
    groups = split_by_audience(chunks, list(names))
    return {names[audience]: group for audience, group in groups.items()}


def ingest(stage: StageConfig, settings: Settings, embedder: Embedder | None = None) -> IngestStats:
    """Replace the stage collection with freshly embedded chunks.

    Raises:
        ValueError: if the stage reuses another stage's index; ingest the owner instead.
    """
    if stage.reuses_index:
        raise ValueError(
            f"Stage {stage.name} reuses {stage.collection_name}; "
            f"ingest stage {stage.index_owner} instead"
        )
    prepared = prepare_chunks(stage, settings)
    chunks = prepared.chunks
    embedder = embedder or Embedder(settings.embedding)
    plan = collection_plan(stage, chunks)
    with connect_admin(settings) as client:
        for name, group in plan.items():
            vectors = embedder.embed([c.text for c in group])
            insert_chunks(recreate_collection(client, name), group, vectors)
    return IngestStats(
        collection=", ".join(plan),
        documents=len({c.doc_id for c in chunks}),
        chunks=len(chunks),
        chunks_by_audience=dict(Counter(c.audience for c in chunks)),
        flags=prepared.flags,
        dedup=prepared.dedup,
    )


def collection_for(stage: StageConfig) -> Callable[[Chunk], str]:
    """The collection a chunk belongs in (by its audience), for access-control stages."""
    names = stage.audience_collections

    def route(chunk: Chunk) -> str:
        return names[chunk.audience]

    return route


def ingest_changed(
    stage: StageConfig, settings: Settings, embedder: Embedder | None = None
) -> IncrementalPlan:
    """Bring a freshness stage's collections up to date with the manifest, changing only
    the chunks of changed, added and removed documents (``ingestion/incremental.py``).

    Raises:
        ValueError: if the stage isn't a freshness stage.
    """
    if not stage.freshness:
        raise ValueError(f"stage {stage.name} has no content hashes (freshness: false)")
    docs = load_documents(settings.paths.resolve(settings.paths.generated_dir))
    manifest = hashes_of(docs)
    successors = {d.doc_id: d.superseded_by for d in docs}
    route = collection_for(stage)
    with connect_admin(settings) as client:
        collections = {
            name: ensure_collection(client, name) for name in stage.audience_collections.values()
        }
        stored = [chunk for c in collections.values() for chunk in read_stored(c)]
        plan = plan_changes(
            stored,
            manifest,
            successors,
            lambda ids: prepare_chunks(stage, settings, ids).chunks,
            route,
        )
        embedder = embedder or Embedder(settings.embedding)
        for name, uuids in plan.deletes.items():
            delete_ids(collections[name], uuids)
        for name, group in plan.inserts.items():
            insert_chunks(collections[name], group, embedder.embed([c.text for c in group]))
    return plan
